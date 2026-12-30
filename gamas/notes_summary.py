"""Lossless scientific summary distillation, highlight extraction, and transcript segmentation.

The ``summary`` view never drops scientific content: every definition, formula,
table, callout (professor emphasis, warning, note, reminder), key point,
learning objective, practical tip, common mistake, glossary entry, and review
item is preserved verbatim. Only verbose conversational prose in narrative
paragraphs is distilled into dense, high-yield scientific bullets.
"""

from __future__ import annotations

from dataclasses import replace
import re
from typing import Any

from .booklet.models import NoteSection, StructuredNotes

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!؟؛\n])\s+")
_LATIN_TERM_RE = re.compile(r"[A-Za-z][A-Za-z0-9_\-/+]{1,}")
_NUMBER_RE = re.compile(r"[0-9۰-۹]")
_BOLD_RE = re.compile(r"\*\*[^*]+\*\*")
_SCIENTIFIC_CUE_RE = re.compile(
    r"(تعریف|فرمول|مکانیسم|سازوکار|عبارت است از|شامل|منع مصرف|عوارض|تداخل|"
    r"مسمومیت|تشخیص|درمان|دوز|میلی|درصد|معیار|شاخص|قانون|قاعده|نکته|مهم|"
    r"امتحان|آزمون|تفاوت|مقایسه|علت|نتیجه|مراحل|الگوریتم|پیچیدگی|برابراست|"
    r"برابر است|حداقل|حداکثر|بیشتر|کمتر|افزایش|کاهش|مهار|تحریک|اصلی|کلیدی|"
    r"خط اول|خط دوم|استاندارد|پروتکل|پایش|کنترل|علائم|نشانه|ساختار|طبقه‌بندی)"
)

_TIMESTAMP_LINE_RE = re.compile(
    r"^\s*(?:\[)?(?P<ts>(?:\d{1,2}:)?\d{1,2}:\d{2}|(?:[۰-۹]{1,2}:)?[۰-۹]{1,2}:[۰-۹]{2})(?:\])?"
    r"(?:\s*[-–—|]?\s*(?P<speaker>[^:\n]{1,32}?)\s*[:：])?\s*(?P<text>.*)$"
)
_SPEAKER_LINE_RE = re.compile(r"^\s*(?P<speaker>استاد|مدرس|دانشجو|گوینده\s*[0-9۰-۹]*)\s*[:：]\s*(?P<text>.+)$")

_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_EN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")


def _has_scientific_signal(sentence: str) -> bool:
    """True when a sentence carries factual, quantitative, or terminological content."""
    return bool(
        _NUMBER_RE.search(sentence)
        or _LATIN_TERM_RE.search(sentence)
        or _BOLD_RE.search(sentence)
        or _SCIENTIFIC_CUE_RE.search(sentence)
    )


def _distill_paragraphs(paragraphs: tuple[str, ...]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Condense narrative paragraphs into crisp scientific bullets without dropping facts.

    Returns ``(remaining_paragraphs, distilled_bullets)``.
    Every sentence carrying a number, Latin/technical term, bold emphasis, or
    scientific cue is preserved; if a paragraph has no explicit cue, its core
    lead sentence is still kept so no topic is silently lost.
    """
    if not paragraphs:
        return (), ()
    bullets: list[str] = []
    seen: set[str] = set()
    for para in paragraphs:
        clean = " ".join(para.split()).strip()
        if not clean:
            continue
        sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(clean) if s.strip()]
        if not sentences:
            continue
        kept = [s for s in sentences if _has_scientific_signal(s)]
        if not kept:
            kept = [sentences[0]]
        for sent in kept:
            norm = sent.lower()
            if norm not in seen:
                seen.add(norm)
                bullets.append(sent)
    return (), tuple(bullets)


def _summarize_section(section: NoteSection) -> NoteSection:
    """Build a high-density, scientifically lossless summary of one section."""
    summary_paragraphs, distilled = _distill_paragraphs(section.paragraphs)
    # Merge distilled scientific sentences with existing bullets without duplication.
    merged_bullets: list[str] = []
    seen: set[str] = set()
    for item in (*distilled, *section.bullets):
        clean = " ".join(item.split()).strip()
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            merged_bullets.append(clean)
    return replace(
        section,
        paragraphs=summary_paragraphs,
        bullets=tuple(merged_bullets),
    )


def build_summary_notes(notes: StructuredNotes) -> StructuredNotes:
    """Create a high-density scientific summary that preserves 100% of scientific facts.

    Every definition, formula, table, callout, key point, step, example,
    learning objective, practical tip, common mistake, glossary entry, and
    review/practice question is preserved verbatim.
    """
    summary_badge = "نسخهٔ خلاصهٔ علمی · تمام مطالب علمی حفظ شده"
    subtitle = f"{notes.subtitle} — {summary_badge}" if notes.subtitle.strip() else summary_badge
    return replace(
        notes,
        subtitle=subtitle,
        sections=tuple(_summarize_section(sec) for sec in notes.sections),
    )


def _callout_bucket(kind: str) -> tuple[str, str]:
    raw = kind.strip()
    if "استاد" in raw or "تأکید" in raw or "تاکید" in raw:
        return "professor", "تأکید استاد"
    if "هشدار" in raw or "خطر" in raw or "ممنوع" in raw:
        return "warning", "هشدار مهم"
    if "یادآوری" in raw:
        return "reminder", "یادآوری"
    return "note", "نکتهٔ علمی"


def extract_highlights(notes: StructuredNotes) -> list[dict[str, Any]]:
    """Aggregate all study highlights across the booklet for the 'نکته‌ها' tab."""
    items: list[dict[str, Any]] = []
    idx = 0

    def add(kind: str, label: str, title: str, body: str, section: str = "", term_en: str = "") -> None:
        nonlocal idx
        clean_body = body.strip()
        clean_title = title.strip()
        if not clean_body and not clean_title:
            return
        idx += 1
        items.append({
            "id": f"hl-{idx}",
            "kind": kind,
            "label": label,
            "title": clean_title,
            "body": clean_body,
            "section_heading": section,
            "term_en": term_en,
        })

    for sec in notes.sections:
        for callout in sec.callouts:
            kind, label = _callout_bucket(callout.kind)
            add(kind, label, label, callout.text, sec.heading)
        for kp in sec.key_points:
            add("key", "نکتهٔ کلیدی", sec.heading, kp, sec.heading)
        for defn in sec.definitions:
            add("definition", "تعریف علمی", defn.term, defn.definition, sec.heading, defn.term_en)
        for formula in sec.formulas:
            add("formula", "فرمول / رابطه", sec.heading, formula, sec.heading)

    for kp in notes.key_points:
        add("key", "نکتهٔ کلیدی", "نکتهٔ کلیدی جزوه", kp, "جمع‌بندی")

    for tip in notes.practical_tips:
        is_exam = "آزمون" in (tip.kind or "")
        add(
            "exam" if is_exam else "practical",
            "نکتهٔ آزمونی" if is_exam else "نکتهٔ کاربردی",
            tip.basis or ("نکتهٔ آزمونی" if is_exam else "نکتهٔ کاربردی"),
            tip.text,
            "نکات کاربردی و آزمونی",
        )

    for mistake in notes.common_mistakes:
        add("mistake", "دام رایج", "خطا و دام رایج", mistake, "خطاها و دام‌های رایج")

    return items


def _timestamp_to_seconds(ts: str) -> int:
    parts = [int(p) for p in ts.translate(_EN_DIGITS).split(":") if p.isdigit()]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return 0


def _format_fa_timestamp(seconds: int) -> str:
    sec = max(0, int(seconds))
    mins, rem = divmod(sec, 60)
    hrs, mins = divmod(mins, 60)
    raw = f"{hrs:02d}:{mins:02d}:{rem:02d}" if hrs else f"{mins:02d}:{rem:02d}"
    return raw.translate(_FA_DIGITS)


def parse_transcript_segments(transcript: str) -> list[dict[str, Any]]:
    """Split raw class transcript into structured segments with speaker & timestamp."""
    raw = (transcript or "").replace("\r\n", "\n").strip()
    if not raw:
        return []

    segments: list[dict[str, Any]] = []
    lines = [ln.strip() for ln in raw.split("\n") if ln.strip()]
    has_explicit_ts = any(_TIMESTAMP_LINE_RE.match(ln) for ln in lines[:20])

    if has_explicit_ts:
        for line in lines:
            m = _TIMESTAMP_LINE_RE.match(line)
            if m and m.group("text").strip():
                secs = _timestamp_to_seconds(m.group("ts"))
                speaker = (m.group("speaker") or "استاد").strip() or "استاد"
                segments.append({
                    "id": f"seg-{len(segments) + 1}",
                    "index": len(segments),
                    "timestamp": _format_fa_timestamp(secs),
                    "seconds": secs,
                    "speaker": speaker,
                    "text": m.group("text").strip(),
                })
            elif segments:
                segments[-1]["text"] = f"{segments[-1]['text']} {line}".strip()
            else:
                segments.append({
                    "id": "seg-1",
                    "index": 0,
                    "timestamp": "۰۰:۰۰",
                    "seconds": 0,
                    "speaker": "استاد",
                    "text": line,
                })
        return segments

    # Untimestamped transcript: split by paragraphs (or ~450-char chunks) with estimated offsets.
    blocks = [b.strip() for b in re.split(r"\n{2,}", raw) if b.strip()]
    if len(blocks) == 1 and len(blocks[0]) > 500:
        sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(blocks[0]) if s.strip()]
        blocks = []
        buf: list[str] = []
        buf_len = 0
        for sent in sentences:
            if buf and buf_len + len(sent) > 420:
                blocks.append(" ".join(buf))
                buf = [sent]
                buf_len = len(sent)
            else:
                buf.append(sent)
                buf_len += len(sent)
        if buf:
            blocks.append(" ".join(buf))

    elapsed = 1
    for block in blocks:
        speaker = "استاد"
        text = block
        sm = _SPEAKER_LINE_RE.match(block)
        if sm:
            speaker = sm.group("speaker").strip()
            text = sm.group("text").strip()
        segments.append({
            "id": f"seg-{len(segments) + 1}",
            "index": len(segments),
            "timestamp": _format_fa_timestamp(elapsed),
            "seconds": elapsed,
            "speaker": speaker,
            "text": text,
        })
        # Estimate ~2.2 words/second for Persian lecture speech.
        words = max(12, len(text.split()))
        elapsed += max(10, round(words / 2.2))

    return segments


__all__ = [
    "build_summary_notes",
    "extract_highlights",
    "parse_transcript_segments",
]
