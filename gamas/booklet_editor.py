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

from .booklet.models import TABLE_CELL_MAX_CHARS, NoteTable, StructuredNotes
from .question_gen import QuestionInputError, SourceSection

MAX_HEADING_CHARS = 200
MAX_BODY_CHARS = 40_000
#: Editor bounds on one booklet's structure; more is refused, never trimmed.
MAX_SECTIONS_PER_PACK = 200
MAX_TABLES_PER_SECTION = 10
MAX_TABLE_COLUMNS = 12
MAX_TABLE_ROWS = 100
MAX_TABLE_CAPTION_CHARS = 200
MAX_TABLE_HEADER_CHARS = 200
MAX_TABLE_CELL_CHARS = TABLE_CELL_MAX_CHARS
_TABLE_KEYS = ("table", "tables")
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


def _clean_cell(value: Any, limit: int, code: str) -> str:
    if not isinstance(value, str) or "\x00" in value:
        raise QuestionInputError("invalid_table")
    clean = " ".join(value.split())
    if len(clean) > limit:
        raise QuestionInputError(code)
    return clean


def _validate_table(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise QuestionInputError("invalid_table")
    headers, rows = raw.get("headers"), raw.get("rows")
    if not isinstance(headers, list) or not isinstance(rows, list):
        raise QuestionInputError("invalid_table")
    if not headers or not rows:
        raise QuestionInputError("table_empty")
    if len(headers) > MAX_TABLE_COLUMNS or len(rows) > MAX_TABLE_ROWS:
        raise QuestionInputError("table_too_large")
    clean_headers = [_clean_cell(item, MAX_TABLE_HEADER_CHARS, "field_too_long") for item in headers]
    if not all(clean_headers):
        # An empty header would be dropped by the renderer and shift columns.
        raise QuestionInputError("table_header_required")
    clean_rows: list[list[str]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) != len(clean_headers):
            raise QuestionInputError("invalid_table")
        clean_rows.append([_clean_cell(cell, MAX_TABLE_CELL_CHARS, "field_too_long") for cell in row])
    caption = _clean_cell(raw.get("caption", ""), MAX_TABLE_CAPTION_CHARS, "field_too_long")
    return {"caption": caption, "headers": clean_headers, "rows": clean_rows}


def validate_tables(raw: Any) -> list[dict[str, Any]]:
    """Refuse (never truncate) an invalid or oversized list of section tables."""
    if not isinstance(raw, list):
        raise QuestionInputError("invalid_table")
    if len(raw) > MAX_TABLES_PER_SECTION:
        raise QuestionInputError("table_too_large")
    return [_validate_table(item) for item in raw]


def _extra(extra_json: str) -> dict[str, Any]:
    try:
        extra = json.loads(extra_json or "{}")
    except ValueError:
        return {}
    return extra if isinstance(extra, dict) else {}


def section_tables(extra_json: str) -> list[dict[str, Any]]:
    """The section's tables as the renderer will read them (primary first)."""
    extra = _extra(extra_json)
    raw: list[Any] = [extra.get("table")] if extra.get("table") is not None else []
    more = extra.get("tables")
    raw.extend([more] if isinstance(more, dict) else more if isinstance(more, list) else [])
    tables: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        table = NoteTable.from_payload(item)
        if table is None:
            continue
        payload = {"caption": table.caption, "headers": list(table.headers),
                   "rows": [list(row) for row in table.rows]}
        identity = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        if identity not in seen:
            seen.add(identity)
            tables.append(payload)
    return tables


def with_tables(extra_json: str, tables: list[dict[str, Any]]) -> str:
    """``extra_json`` with its tables replaced by ``tables`` (already validated)."""
    extra = {key: value for key, value in _extra(extra_json).items() if key not in _TABLE_KEYS}
    if tables:
        extra["tables"] = tables
    return json.dumps(extra, ensure_ascii=False)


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
