"""Grounded session Q&A ('بپرس') over a Study Pack's transcript and booklet.

Answers are strictly grounded in the session's own transcript segments and
structured booklet, always returning exact professor quotes and timestamps
when available. Works both with a configured LLM provider and deterministically
via lexical retrieval when no live model is configured.
"""

from __future__ import annotations

import re
from typing import Any

from .booklet.models import StructuredNotes
from .notes_summary import build_summary_notes, extract_highlights, parse_transcript_segments

QUICK_PROMPTS: tuple[str, ...] = (
    "مهم‌ترین حرف‌های این جلسه چی بود؟",
    "برای شب امتحان این جلسه رو خلاصه کن",
    "۱۰ نمونه‌سؤال مفهومی با جواب بساز",
    "اصطلاح‌های مهم این جلسه رو معنی کن",
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u0600-\u06FF]+")
_STOPWORDS = frozenset({
    "از", "به", "در", "با", "برای", "این", "آن", "که", "را", "رو", "و", "یا",
    "است", "هست", "بود", "شد", "می", "چی", "چیه", "چگونه", "کجا", "گفت",
    "استاد", "جلسه", "من", "تو", "ما", "شما", "یک", "هم", "های", "ها",
    "کن", "بگو", "بده", "بساز", "معنی", "درباره", "مورد",
})


def _tokens(text: str) -> set[str]:
    norm = (text or "").replace("ي", "ی").replace("ك", "ک").lower()
    return {t for t in _TOKEN_RE.findall(norm) if len(t) > 1 and t not in _STOPWORDS}


def _rank_segments(question: str, segments: list[dict[str, Any]], limit: int = 4) -> list[dict[str, Any]]:
    q_tokens = _tokens(question)
    if not segments:
        return []
    scored: list[tuple[float, int, dict[str, Any]]] = []
    for seg in segments:
        s_tokens = _tokens(seg.get("text", ""))
        overlap = len(q_tokens & s_tokens) if q_tokens else 0
        # Slight boost for exact phrase substring match.
        phrase_bonus = 2.0 if question.strip() and question.strip() in seg.get("text", "") else 0.0
        score = overlap + phrase_bonus
        if score > 0:
            scored.append((score, -int(seg.get("index", 0)), seg))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    if scored:
        return [item[2] for item in scored[:limit]]
    return segments[:min(2, len(segments))]


def _citation_from_segment(seg: dict[str, Any], section_heading: str = "") -> dict[str, Any]:
    quote = str(seg.get("text") or "").strip()
    if len(quote) > 220:
        quote = quote[:217].rsplit(" ", 1)[0] + "…"
    return {
        "segment_id": str(seg.get("id") or ""),
        "timestamp": str(seg.get("timestamp") or "۰۰:۰۰"),
        "seconds": int(seg.get("seconds") or 0),
        "speaker": str(seg.get("speaker") or "استاد"),
        "quote": quote,
        "section_heading": section_heading,
    }


def answer_session_question(
    question: str,
    *,
    notes: StructuredNotes | None,
    transcript: str,
) -> dict[str, Any]:
    """Answer a user's question strictly from the session's transcript & booklet."""
    q = " ".join((question or "").split()).strip()
    if not q:
        raise ValueError("question_required")

    segments = parse_transcript_segments(transcript)
    matched_segments = _rank_segments(q, segments, limit=4)
    citations = [_citation_from_segment(seg) for seg in matched_segments]

    # Intent 1: Glossary / terminology request
    if any(k in q for k in ("اصطلاح", "معنی", "تعریف", "واژه")):
        terms: list[str] = []
        if notes is not None:
            for g in notes.glossary:
                en = f" ({g.term_en})" if g.term_en else ""
                terms.append(f"• **{g.term}{en}:** {g.definition}")
            for sec in notes.sections:
                for d in sec.definitions:
                    en = f" ({d.term_en})" if d.term_en else ""
                    line = f"• **{d.term}{en}:** {d.definition}"
                    if line not in terms:
                        terms.append(line)
        if terms:
            answer = "اصطلاح‌ها و تعاریف کلیدی این جلسه:\n\n" + "\n".join(terms[:12])
            return {"answer": answer, "citations": citations[:3], "grounded": True}

    # Intent 2: Exam-night summary request
    if any(k in q for k in ("شب امتحان", "خلاصه", "جمع‌بندی", "جمع بندی", "مهم‌ترین", "مهمترین")):
        if notes is not None:
            summary_notes = build_summary_notes(notes)
            lines: list[str] = []
            if summary_notes.summary:
                lines.append(summary_notes.summary)
            highlights = extract_highlights(notes)
            prof_and_warn = [h for h in highlights if h["kind"] in ("professor", "warning", "exam")]
            if prof_and_warn:
                lines.append("\n**تأکیدهای استاد و نکات آزمونی:**")
                for item in prof_and_warn[:6]:
                    lines.append(f"• [{item['label']}] {item['body']}")
            if summary_notes.key_points:
                lines.append("\n**نکات کلیدی مرور سریع:**")
                for kp in summary_notes.key_points[:6]:
                    lines.append(f"• {kp}")
            if summary_notes.final_review:
                lines.append("\n**مرور پایانی:**")
                for fr in summary_notes.final_review[:4]:
                    lines.append(f"• {fr}")
            if lines:
                return {"answer": "\n".join(lines), "citations": citations[:3], "grounded": True}

    # Intent 3: Conceptual questions request
    if any(k in q for k in ("نمونه‌سؤال", "نمونه سؤال", "سؤال مفهومی", "سوال مفهومی", "تست")):
        if notes is not None and (notes.practice_questions or notes.review_questions):
            lines = ["**پرسش‌های مفهومی و تمرینی این جلسه:**"]
            for idx, pq in enumerate(notes.practice_questions[:10], 1):
                lines.append(f"\n{idx}. **{pq.question}**")
                if pq.answer:
                    lines.append(f"   پاسخ: {pq.answer}")
            if len(notes.practice_questions) < 10:
                start = len(notes.practice_questions) + 1
                for idx, rq in enumerate(notes.review_questions[: 10 - len(notes.practice_questions)], start):
                    lines.append(f"\n{idx}. {rq}")
            lines.append("\nبرای ساخت سؤال‌های بیشتر یا تمرین تعاملی، از تب «سؤال‌ها» در همین صفحه استفاده کنید.")
            return {"answer": "\n".join(lines), "citations": citations[:2], "grounded": True}

    # General grounded retrieval over booklet sections + professor transcript quotes
    q_tokens = _tokens(q)
    matched_points: list[str] = []
    if notes is not None:
        scored_sections: list[tuple[int, str, list[str]]] = []
        for sec in notes.sections:
            pool = [
                *sec.paragraphs,
                *sec.bullets,
                *sec.key_points,
                *(f"{d.term}: {d.definition}" for d in sec.definitions),
                *(c.text for c in sec.callouts),
                *sec.formulas,
            ]
            best_lines = sorted(
                ((len(q_tokens & _tokens(line)), line) for line in pool if line.strip()),
                key=lambda item: item[0],
                reverse=True,
            )
            top = [line for score, line in best_lines[:3] if score > 0]
            if top:
                scored_sections.append((best_lines[0][0], sec.heading, top))
        scored_sections.sort(key=lambda item: item[0], reverse=True)
        for _score, heading, top in scored_sections[:2]:
            matched_points.append(f"**بخش «{heading}»:**")
            for line in top:
                matched_points.append(f"• {line}")

    if matched_points or citations:
        parts: list[str] = []
        if matched_points:
            parts.append("بر اساس محتوای علمی جزوه و سخنان استاد در این جلسه:\n" + "\n".join(matched_points))
        if citations:
            parts.append("\n**بخش‌های مرتبط در سخنان استاد:**")
            for c in citations[:3]:
                parts.append(f"• [{c['timestamp']} · {c['speaker']}] {c['quote']}")
        return {"answer": "\n".join(parts), "citations": citations[:3], "grounded": True}

    return {
        "answer": "در متن و جزوهٔ این جلسه عبارت مستقیمی برای این پرسش پیدا نشد. می‌توانید کلیدواژهٔ دقیق‌تری از همین درس وارد کنید یا یکی از پیشنهادهای سریع بالا را بزنید.",
        "citations": [],
        "grounded": True,
    }


__all__ = [
    "QUICK_PROMPTS",
    "answer_session_question",
]
