"""Presentation (slide + narration) source documents and the public ``structure_transcript`` / ``structure_presentation`` entry points.

Part of :mod:`gamas.notes`; import public names from there.
"""

from __future__ import annotations

import re
import aiohttp

from ..document_model import NormalizedDocument, SourceBlock, normalize_source_text
from ..config import Settings
from ..textnorm import to_persian_digits
from ..transcript import split_transcript
from ..booklet.models import StructuredNotes
from ._sections import CheckpointCallback, SectionCheckpoint
from ._pipeline import IncompleteCallback, MergedCallback, StageCallback, structure_document


_SLIDE_NUMBER_CHARS = "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩"
_SLIDE_NUMBER_ASCII = "01234567890123456789"
_SLIDE_NUMBER_TRANSLATION = str.maketrans(_SLIDE_NUMBER_CHARS, _SLIDE_NUMBER_ASCII)
_SLIDE_OUTLINE_RE = re.compile(
    r"(?m)^###\s+(?:ادامهٔ\s+)?اسلاید\s+([0-9۰-۹٠-٩]+)(?:\s*[—–-]\s*(.*))?\s*$"
)
_SLIDE_NARRATION_RE = re.compile(
    r"(?m)^###\s+گفتار مرتبط با اسلاید\s+([0-9۰-۹٠-٩]+)\s*$"
)
_UNASSIGNED_NARRATION_RE = re.compile(
    r"(?m)^###\s+(?:ادامهٔ\s+)?گفتار بدون نگاشت مطمئن به اسلاید.*$"
)
_UNALIGNED_SECTION_RE = re.compile(
    r"(?m)^##\s+متن پیاده‌سازی‌شدهٔ صدای ارائه[^\n]*$"
)
_PRESENTATION_BLOCK_RE = re.compile(
    r"(?m)^(?:"
    r"##\s+متن پیاده‌سازی‌شدهٔ صدای ارائه[^\n]*(?:\n+\s*###\s+(?:ادامهٔ\s+)?گفتار بدون نگاشت مطمئن به اسلاید)?"
    r"|###\s+(?:(?:ادامهٔ\s+)?اسلاید\s+[0-9۰-۹٠-٩]+|(?:ادامهٔ\s+)?گفتار بدون نگاشت مطمئن به اسلاید)"
    r")"
)


def _number_from_heading(value: str) -> int:
    return int(value.translate(_SLIDE_NUMBER_TRANSLATION))


def _slide_blocks(text: str) -> tuple[dict[int, tuple[str, str]], list[int], str]:
    matches = list(_SLIDE_OUTLINE_RE.finditer(text))
    blocks: dict[int, tuple[str, str]] = {}
    order: list[int] = []
    for index, match in enumerate(matches):
        number = _number_from_heading(match.group(1))
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        title = (match.group(2) or "").strip()
        body = text[match.end():end].strip()
        if number in blocks:
            prior_title, prior_body = blocks[number]
            extra_title = title if prior_title and title != prior_title else ""
            title = prior_title or title
            body = "\n\n".join(part for part in (prior_body, extra_title, body) if part)
        else:
            order.append(number)
        blocks[number] = (title, body)
    return blocks, order, text[:matches[0].start()].strip() if matches else text.strip()


def _slide_narration_blocks(text: str) -> tuple[dict[int, str], str, bool]:
    matches = sorted(
        [*(_SLIDE_NARRATION_RE.finditer(text)), *(_UNASSIGNED_NARRATION_RE.finditer(text))],
        key=lambda match: match.start(),
    )
    if not matches:
        return {}, "", False
    assigned: dict[int, str] = {}
    preamble = text[:matches[0].start()].strip()
    unassigned: list[str] = [preamble] if preamble else []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end():end].strip()
        if match.re is _SLIDE_NARRATION_RE:
            number = _number_from_heading(match.group(1))
            previous = assigned.get(number, "")
            assigned[number] = "\n\n".join(part for part in (previous, body) if part)
        else:
            if body:
                unassigned.append(body)
    return assigned, "\n\n".join(unassigned), bool(assigned)


def build_presentation_document(outline: str, transcript: str) -> str:
    """Build presentation input grouped by slide when narration timings allow it.

    Marked, timestamp-aligned narration is joined to its slide text. Plain or
    unaligned provider output stays in a clearly separate section; it is never
    heuristically assigned to a slide.
    """
    outline, transcript = normalize_source_text(outline), normalize_source_text(transcript)
    slide_blocks, slide_order, outline_preamble = _slide_blocks(outline)
    narration, unassigned, has_markers = _slide_narration_blocks(transcript)
    if has_markers:
        sections: list[str] = []
        if outline_preamble:
            sections.append("## متن اسلایدها\n\n" + outline_preamble)
        sections.append("## متن اسلایدها و گفتار ارائه به تفکیک اسلاید")
        order = list(dict.fromkeys([*slide_order, *sorted(narration)]))
        for number in order:
            title, slide_body = slide_blocks.get(number, ("", ""))
            header = f"### اسلاید {to_persian_digits(number)}"
            if title:
                header += f" — {title}"
            block = [header]
            if slide_body:
                block.append("متن اسلاید و یادداشت‌ها:\n\n" + slide_body)
            if narration.get(number):
                block.append("گفتار مرتبط با این اسلاید:\n\n" + narration[number])
            sections.append("\n\n".join(block))
        if unassigned:
            sections.append(
                "## متن پیاده‌سازی‌شدهٔ صدای ارائه (بدون نگاشت زمانی مطمئن)"
            )
            sections.append(
                "### گفتار بدون نگاشت مطمئن به اسلاید\n\n" + unassigned
            )
        return "\n\n".join(sections)

    sections = []
    if outline.strip():
        sections.append("## متن اسلایدها\n\n" + outline.strip())
    if transcript.strip():
        sections.append("## متن پیاده‌سازی‌شدهٔ صدای ارائه\n\n" + transcript.strip())
    return "\n\n".join(sections)


def _continuation_prefix_for_block(block: str, max_chars: int) -> str:
    """Build a bounded continuation heading for an oversized presentation block."""
    slide_match = _SLIDE_OUTLINE_RE.search(block)
    if slide_match is not None:
        number = to_persian_digits(_number_from_heading(slide_match.group(1)))
        title = (slide_match.group(2) or "").strip()
        short_prefix = f"### ادامهٔ اسلاید {number}\n\n"
        if title:
            with_title = f"### ادامهٔ اسلاید {number} — {title}\n\n"
            if len(with_title) <= max_chars // 3:
                return with_title
        return short_prefix if len(short_prefix) <= max_chars // 2 else ""
    if _UNASSIGNED_NARRATION_RE.search(block) or _UNALIGNED_SECTION_RE.search(block):
        unassigned_prefix = "### ادامهٔ گفتار بدون نگاشت مطمئن به اسلاید\n\n"
        return unassigned_prefix if len(unassigned_prefix) <= max_chars // 2 else ""
    return ""


def _presentation_pieces(text: str, max_chars: int) -> list[tuple[str, str]]:
    """Pack slide blocks as (prompt text, source body) pairs."""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    text = text.strip()
    if not text:
        return []
    headings = list(_PRESENTATION_BLOCK_RE.finditer(text))
    if not headings:
        return [(piece, piece) for piece in split_transcript(text, max_chars)]

    preamble = text[:headings[0].start()].strip()
    blocks = [
        text[match.start():(headings[index + 1].start() if index + 1 < len(headings) else len(text))].strip()
        for index, match in enumerate(headings)
    ]
    chunks: list[tuple[str, str]] = []
    if preamble:
        if blocks and len(preamble) + 2 < max_chars:
            blocks[0] = f"{preamble}\n\n{blocks[0]}"
        else:
            chunks.extend((part, part) for part in split_transcript(preamble, max_chars))
    current = ""

    def flush() -> None:
        nonlocal current
        if current.strip():
            chunks.append((current.strip(), current.strip()))
        current = ""

    for block in blocks:
        candidate = "\n\n".join(part for part in (current, block) if part)
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            flush()
        if len(block) <= max_chars:
            current = block
            continue

        prefix = _continuation_prefix_for_block(block, max_chars)
        piece_budget = max(1, max_chars - len(prefix))
        pieces = split_transcript(block, piece_budget) if prefix else split_transcript(block, max_chars)
        for index, piece in enumerate(pieces):
            if index and prefix:
                if len(prefix) + len(piece) <= max_chars:
                    chunks.append((prefix + piece, piece))
                else:
                    for continuation in split_transcript(piece, piece_budget):
                        chunks.append((prefix + continuation, continuation))
            else:
                chunks.append((piece, piece))
    flush()
    return chunks


def split_presentation_document(text: str, max_chars: int) -> list[str]:
    """Pack slide blocks; continuation headings are prompt-only annotations."""
    return [text for text, _body in _presentation_pieces(text, max_chars)]


def normalize_presentation_document(text: str) -> NormalizedDocument:
    headings = list(_PRESENTATION_BLOCK_RE.finditer(text))
    starts = sorted({0, *(match.start() for match in headings), len(text)})
    blocks = []
    for start, end in zip(starts, starts[1:], strict=False):
        body = text[start:end]
        marker = _SLIDE_OUTLINE_RE.match(body)
        number = _number_from_heading(marker.group(1)) if marker is not None else None
        blocks.append(SourceBlock(
            "", "slide" if number is not None else "paragraph", body, start, end,
            slide_number=number,
        ))
    return NormalizedDocument.from_blocks(blocks, source_type="pptx")


async def structure_transcript(
    text: str | NormalizedDocument,
    settings: Settings,
    session: aiohttp.ClientSession,
    *,
    mode: str = "full",
    on_merged: MergedCallback | None = None,
    on_stage: StageCallback | None = None,
    on_incomplete: IncompleteCallback | None = None,
    section_checkpoint: SectionCheckpoint | None = None,
    on_section_checkpoint: CheckpointCallback | None = None,
) -> StructuredNotes:
    """Transcript text (the cleaned LLM document) → structured notes."""
    return await structure_document(
        (text if isinstance(text, NormalizedDocument)
         else NormalizedDocument.from_source_text(text, source_type="audio", kind="transcript")),
        settings, session, mode=mode, presentation=False,
        on_merged=on_merged, on_stage=on_stage, on_incomplete=on_incomplete,
        section_checkpoint=section_checkpoint, on_section_checkpoint=on_section_checkpoint,
    )


async def structure_presentation(
    outline: str,
    transcript: str,
    settings: Settings,
    session: aiohttp.ClientSession,
    *,
    mode: str = "full",
    document: str | None = None,
    on_merged: MergedCallback | None = None,
    on_stage: StageCallback | None = None,
    on_incomplete: IncompleteCallback | None = None,
    section_checkpoint: SectionCheckpoint | None = None,
    on_section_checkpoint: CheckpointCallback | None = None,
) -> StructuredNotes:
    """Slide outline + narration transcript → structured notes."""
    resolved_document = (
        document
        if document is not None
        else build_presentation_document(outline, transcript)
    )
    return await structure_document(
        resolved_document,
        settings,
        session,
        mode=mode,
        presentation=True,
        on_merged=on_merged,
        on_stage=on_stage,
        on_incomplete=on_incomplete, section_checkpoint=section_checkpoint,
        on_section_checkpoint=on_section_checkpoint,
    )
