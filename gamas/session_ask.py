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


_GLOSSARY_KEYS = ("اصطلاح", "معنی", "تعریف", "واژه")
_SUMMARY_KEYS = ("شب امتحان", "خلاصه", "جمع‌بندی", "جمع بندی", "مهم‌ترین", "مهمترین")
_QUESTION_KEYS = ("نمونه‌سؤال", "نمونه سؤال", "سؤال مفهومی", "سوال مفهومی", "تست")
_NOT_FOUND = (
    "در متن و جزوهٔ این جلسه عبارت مستقیمی برای این پرسش پیدا نشد. می‌توانید کلیدواژهٔ دقیق‌تری از همین درس وارد کنید یا یکی از پیشنهادهای سریع بالا را بزنید."
)


def _term_line(term: str, term_en: str | None, definition: str) -> str:
    en = f" ({term_en})" if term_en else ""
    return f"• **{term}{en}:** {definition}"


def _glossary_answer(notes: StructuredNotes) -> str | None:
    terms = [_term_line(g.term, g.term_en, g.definition) for g in notes.glossary]
    for sec in notes.sections:
        for d in sec.definitions:
            line = _term_line(d.term, d.term_en, d.definition)
            if line not in terms:
                terms.append(line)
    if not terms:
        return None
    return "اصطلاح‌ها و تعاریف کلیدی این جلسه:\n\n" + "\n".join(terms[:12])


def _bulleted(title: str, items: Any, limit: int) -> list[str]:
    items = list(items)[:limit]
    return [title, *(f"• {item}" for item in items)] if items else []


def _summary_answer(notes: StructuredNotes) -> str | None:
    summary_notes = build_summary_notes(notes)
    lines: list[str] = [summary_notes.summary] if summary_notes.summary else []
    emphasis = [
        f"[{h['label']}] {h['body']}"
        for h in extract_highlights(notes)
        if h["kind"] in ("professor", "warning", "exam")
    ]
    lines += _bulleted("\n**تأکیدهای استاد و نکات آزمونی:**", emphasis, 6)
    lines += _bulleted("\n**نکات کلیدی مرور سریع:**", summary_notes.key_points, 6)
    lines += _bulleted("\n**مرور پایانی:**", summary_notes.final_review, 4)
    return "\n".join(lines) if lines else None


def _questions_answer(notes: StructuredNotes) -> str | None:
    if not (notes.practice_questions or notes.review_questions):
        return None
    lines = ["**پرسش‌های مفهومی و تمرینی این جلسه:**"]
    for idx, pq in enumerate(notes.practice_questions[:10], 1):
        lines.append(f"\n{idx}. **{pq.question}**")
        if pq.answer:
            lines.append(f"   پاسخ: {pq.answer}")
    used = len(notes.practice_questions)
    if used < 10:
        for idx, rq in enumerate(notes.review_questions[: 10 - used], used + 1):
            lines.append(f"\n{idx}. {rq}")
    lines.append("\nبرای ساخت سؤال‌های بیشتر یا تمرین تعاملی، از تب «سؤال‌ها» در همین صفحه استفاده کنید.")
    return "\n".join(lines)


def _section_matches(q: str, notes: StructuredNotes | None) -> list[str]:
    if notes is None:
        return []
    q_tokens = _tokens(q)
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
    points: list[str] = []
    for _score, heading, top in scored_sections[:2]:
        points.append(f"**بخش «{heading}»:**")
        points.extend(f"• {line}" for line in top)
    return points


def _retrieval_answer(matched_points: list[str], citations: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    if matched_points:
        parts.append("بر اساس محتوای علمی جزوه و سخنان استاد در این جلسه:\n" + "\n".join(matched_points))
    if citations:
        parts.append("\n**بخش‌های مرتبط در سخنان استاد:**")
        parts.extend(f"• [{c['timestamp']} · {c['speaker']}] {c['quote']}" for c in citations[:3])
    return "\n".join(parts)


def _intent_answer(q: str, notes: StructuredNotes | None) -> tuple[str, int] | None:
    """Answer a glossary, summary or practice-question intent; ``(text, citation_count)``."""
    if notes is None:
        return None
    intents = (
        (_GLOSSARY_KEYS, _glossary_answer, 3),
        (_SUMMARY_KEYS, _summary_answer, 3),
        (_QUESTION_KEYS, _questions_answer, 2),
    )
    for keys, build, cite in intents:
        if any(k in q for k in keys):
            answer = build(notes)
            if answer:
                return answer, cite
    return None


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
    citations = [_citation_from_segment(seg) for seg in _rank_segments(q, segments, limit=4)]

    intent = _intent_answer(q, notes)
    if intent is not None:
        answer, cite = intent
        return {"answer": answer, "citations": citations[:cite], "grounded": True}

    matched_points = _section_matches(q, notes)
    if matched_points or citations:
        return {
            "answer": _retrieval_answer(matched_points, citations),
            "citations": citations[:3],
            "grounded": True,
        }
    return {"answer": _NOT_FOUND, "citations": [], "grounded": True}


__all__ = [
    "QUICK_PROMPTS",
    "answer_session_question",
]
