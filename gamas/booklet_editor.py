"""Editable booklet sections and export assembly (pure, no I/O).

A section's editable body is a deliberately small, safe Markdown subset:
blank-line separated paragraphs and ``- `` bullet lines. Nothing else is
interpreted, so no HTML or script can enter the stored booklet; every other
validated section field (tables, definitions, formulas, ...) is preserved
unchanged in ``extra`` and rendered by the existing PDF/DOCX pipeline from the
same :class:`~gamas.booklet.models.StructuredNotes` domain model.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any

from .booklet.models import StructuredNotes
from .question_gen import QuestionInputError, SourceSection

MAX_HEADING_CHARS = 200
MAX_BODY_CHARS = 40_000
_EDITABLE_KEYS = ("heading", "paragraphs", "bullets")
_BULLET_PREFIXES = ("- ", "* ", "• ")
_PERSIAN_LETTERS = "الف ب ج د".split()
_EXPORT_KIND = {"essay": "تشریحی"}


@dataclass(frozen=True)
class SectionSeed:
    position: int
    heading: str
    body_md: str
    extra_json: str


def _strings(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if isinstance(item, str) and item.strip()]


def section_body_md(section: dict[str, Any]) -> str:
    """Paragraphs, then bullets, as the editable Markdown subset."""
    blocks = list(_strings(section.get("paragraphs")))
    bullets = _strings(section.get("bullets"))
    if bullets:
        blocks.append("\n".join(f"- {item}" for item in bullets))
    return "\n\n".join(blocks)


def parse_body_md(body_md: str) -> tuple[list[str], list[str]]:
    """``(paragraphs, bullets)`` from the editable Markdown subset."""
    paragraphs: list[str] = []
    bullets: list[str] = []
    for block in body_md.replace("\r\n", "\n").split("\n\n"):
        prose: list[str] = []
        for line in block.split("\n"):
            stripped = line.strip()
            if not stripped:
                continue
            prefix = next((p for p in _BULLET_PREFIXES if stripped.startswith(p)), "")
            if prefix:
                bullets.append(stripped[len(prefix):].strip())
            else:
                prose.append(stripped)
        if prose:
            paragraphs.append(" ".join(prose))
    return paragraphs, [item for item in bullets if item]


def seeds_from_notes(notes_json: str) -> list[SectionSeed]:
    """Editable rows for every section of a stored StructuredNotes payload."""
    try:
        payload = json.loads(notes_json)
    except (TypeError, ValueError):
        return []
    sections = payload.get("sections") if isinstance(payload, dict) else None
    if not isinstance(sections, list):
        return []
    seeds: list[SectionSeed] = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        heading = str(section.get("heading") or "").strip() or f"بخش {len(seeds) + 1}"
        extra = {key: value for key, value in section.items() if key not in _EDITABLE_KEYS}
        seeds.append(SectionSeed(
            position=len(seeds), heading=heading, body_md=section_body_md(section),
            extra_json=json.dumps(extra, ensure_ascii=False),
        ))
    return seeds


def validate_section_edit(heading: Any, body_md: Any) -> tuple[str, str]:
    """Refuse (never truncate) an invalid or oversized section edit."""
    if not isinstance(heading, str) or not isinstance(body_md, str):
        raise QuestionInputError("invalid_section")
    if "\x00" in heading or "\x00" in body_md:
        raise QuestionInputError("invalid_section")
    clean_heading = " ".join(heading.split())
    if not clean_heading:
        raise QuestionInputError("heading_required")
    if len(clean_heading) > MAX_HEADING_CHARS or len(body_md) > MAX_BODY_CHARS:
        raise QuestionInputError("field_too_long")
    return clean_heading, body_md.replace("\r\n", "\n").strip()


def source_section(row: dict[str, Any]) -> SourceSection:
    """Model-facing source text of one section (body plus preserved fields)."""
    paragraphs, bullets = parse_body_md(str(row.get("body_md") or ""))
    parts = [*paragraphs, *bullets]
    try:
        extra = json.loads(str(row.get("extra_json") or "{}"))
    except ValueError:
        extra = {}
    if isinstance(extra, dict):
        for key in ("definitions", "examples", "steps", "formulas", "key_points"):
            for item in extra.get(key) or []:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    parts.append(" ".join(str(v) for v in item.values() if isinstance(v, str)))
    return SourceSection(int(row["section_id"]), str(row["heading"]), "\n".join(parts))


def _question_text(question: dict[str, Any]) -> str:
    options = question.get("options") or []
    if not options:
        return str(question["stem"])
    labelled = "  ".join(
        f"{_PERSIAN_LETTERS[index] if index < len(_PERSIAN_LETTERS) else index + 1}) {text}"
        for index, text in enumerate(options)
    )
    return f"{question['stem']}  {labelled}"


def _question_answer(question: dict[str, Any]) -> str:
    options = question.get("options") or []
    index = question.get("correct_index")
    if options and isinstance(index, int) and 0 <= index < len(options):
        label = _PERSIAN_LETTERS[index] if index < len(_PERSIAN_LETTERS) else str(index + 1)
        answer = f"{label}) {options[index]}"
    else:
        answer = str(question.get("answer") or "")
    explanation = str(question.get("explanation") or "")
    return f"{answer} — {explanation}" if answer and explanation else answer or explanation


def export_notes(
    notes_json: str, sections: list[dict[str, Any]], questions: list[dict[str, Any]]
) -> StructuredNotes:
    """The edited booklet as the validated domain model the renderers consume.

    Edited sections replace the stored ones in their order; editor questions
    are appended to the booklet's practice questions.
    """
    payload = json.loads(notes_json)
    if not isinstance(payload, dict):
        raise ValueError("stored booklet is not an object")
    rebuilt: list[dict[str, Any]] = []
    for row in sorted(sections, key=lambda item: int(item["position"])):
        extra = json.loads(str(row.get("extra_json") or "{}"))
        paragraphs, bullets = parse_body_md(str(row.get("body_md") or ""))
        rebuilt.append({**(extra if isinstance(extra, dict) else {}),
                        "heading": row["heading"], "paragraphs": paragraphs, "bullets": bullets})
    payload["sections"] = rebuilt
    practice = list(payload.get("practice_questions") or [])
    practice.extend(
        {"question": _question_text(item), "answer": _question_answer(item),
         "kind": _EXPORT_KIND.get(str(item.get("qtype")), "آزمونی")}
        for item in questions
    )
    payload["practice_questions"] = practice
    return StructuredNotes.from_payload(payload)
