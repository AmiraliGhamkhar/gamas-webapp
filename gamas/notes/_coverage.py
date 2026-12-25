"""Completeness validation, coverage-gap fill, compact payloads and the compile acceptance check.

Part of :mod:`gamas.notes`; import public names from there.
"""

from __future__ import annotations

import asyncio
import re
import aiohttp
from dataclasses import dataclass, replace

from ..document_model import NormalizedDocument
from .._prompt_block import COVERAGE_FILL_RULES, notes_system_prompt
from ..config import Settings
from ..notes_evidence import content_words, split_sentences
from ..textnorm import to_persian_digits
from ..booklet.models import (
    instructional_source_text,
    section_payload,
    section_plain_text,
    NoteSection,
    StructuredNotes,
)
from .. import notes as _facade
from ._base import LectureContext, headings_overlap


# ===========================================================================
# Completeness validator & coverage-gap fill (CR-4)
# ===========================================================================

# A 60% source match is a partial summary, not a complete booklet. These
# floors operate on instructional units and hard signals, never character
# similarity; a source-preserving fallback remains available after bounded repair.
COMPLETENESS_THRESHOLD = 0.85
#: A source unit counts as covered when a substantial share of its content words
#: appears in the draft (or its topic clearly overlaps a section heading).
COMPLETENESS_UNIT_RATIO = 0.65
#: Hard bound on targeted fill requests per booklet (a cost/loop guard).
MAX_COVERAGE_GAPS = 6
#: Characters of source text handed to one targeted fill request.
COVERAGE_GAP_CHARS = 700

#: Skeleton blocks that must all be present for a booklet to be "complete".
#: Structural blocks (cover, objectives, TOC, sections, key points, end summary,
#: glossary) are mandatory; the instructional block types (formulas, tables,
#: ...) are reported but optional because not every lecture contains all of them.
REQUIRED_SKELETON_BLOCKS: tuple[str, ...] = (
    "cover_title", "objectives", "toc", "sections",
    "key_points", "end_summary", "glossary",
)


@dataclass(frozen=True, slots=True)
class CompletenessReport:
    """A pure, deterministic assessment of a booklet against its source."""

    total_units: int
    covered_units: int
    coverage: float
    threshold: float
    skeleton: dict
    skeleton_complete: bool
    missing_units: tuple[str, ...]

    @property
    def meets_threshold(self) -> bool:
        return self.skeleton_complete and self.coverage >= self.threshold

    def summary(self) -> str:
        return (
            f"units={self.covered_units}/{self.total_units} "
            f"coverage={self.coverage:.2f} threshold={self.threshold:.2f} "
            f"skeleton={'ok' if self.skeleton_complete else 'incomplete'} "
            f"gaps={len(self.missing_units)}"
        )


# Presentation extractors preserve their own structure so the model can orient
# itself, but these labels are not lesson facts and must never become required
# booklet content. Keep the actual slide/narration prose intact; only explicit
# source mechanics (speaker identity and semester/session labels) are removed.
_SOURCE_METADATA_LINE = re.compile(
    r"^\s*(?:[-*•]\s*)?(?:گوینده|speaker|نیم[\s‌-]*سال)\s*[:：]",
    re.IGNORECASE,
)
_SPEAKER_NOTE_PREFIX = re.compile(r"^(\s*)یادداشت\s+گوینده\s*[:：]\s*", re.IGNORECASE)
_SLIDE_PREFIX = re.compile(
    r"^(\s*)#{1,6}\s*اسلاید\s*[0-9۰-۹٠-٩]+\s*[—–-]?\s*", re.IGNORECASE
)
_LESSON_LABEL_PREFIX = re.compile(r"^(\s*)[-*•]\s*درس\s*[:：]\s*", re.IGNORECASE)




def booklet_skeleton(notes: StructuredNotes) -> dict[str, bool]:
    """Report which skeleton blocks are present in a structured booklet."""
    sections = list(notes.sections)
    headings = [section.heading.strip() for section in sections if section.heading.strip()]
    return {
        # cover + lesson title
        "cover_title": bool(notes.title.strip()),
        # overall lesson objective
        "objectives": bool(notes.learning_objectives) or bool(notes.summary.strip()),
        # table of contents (derived from section headings by the exporter)
        "toc": bool(headings),
        # logical sections in source order
        "sections": bool(sections),
        "definitions": any(section.definitions for section in sections),
        "examples": any(section.examples for section in sections),
        "steps": any(section.steps for section in sections),
        "formulas": any(section.formulas for section in sections),
        "tables": any(section.all_tables for section in sections),
        "callouts": any(section.callouts for section in sections),
        "key_points": bool(notes.key_points) or any(s.key_points for s in sections),
        # A closing review is a real canonical field, not a renderer duplicate.
        "end_summary": bool(notes.final_review),
        # English-term glossary is rendered from glossary or section definitions
        "glossary": bool(notes.glossary) or any(s.definitions for s in sections),
    }


def _drafted_text(notes: StructuredNotes) -> str:
    parts: list[str] = [notes.title, notes.subtitle, notes.summary]
    parts.extend(notes.learning_objectives)
    parts.extend(notes.key_points)
    parts.extend(notes.review_questions)
    parts.extend(f"{qa.question} {qa.answer}" for qa in notes.practice_questions)
    parts.extend(notes.common_mistakes)
    parts.extend(notes.final_review)
    parts.extend(f"{tip.text} {tip.basis}" for tip in notes.practical_tips)
    parts.extend(f"{entry.term} {entry.definition}" for entry in notes.glossary)
    parts.extend(section_plain_text(section) for section in notes.sections)
    return "\n".join(part for part in parts if part)


def _unit_is_covered(
    unit: str,
    drafted_words: frozenset[str],
    section_headings: list[str],
    *,
    unit_ratio: float,
) -> bool:
    words = content_words(unit)
    if not words:
        return True
    if len(words & drafted_words) / len(words) >= unit_ratio:
        return True
    # Reuse the topic-overlap helper: a section heading that clearly shares the
    # unit's topic still counts as coverage under heavy (grounded) paraphrase.
    lead = " ".join(unit.split()[:12])
    return any(headings_overlap(lead, heading) for heading in section_headings)


def _coverage_inputs(notes: StructuredNotes, unit_ratio: float):
    drafted_words = content_words(_drafted_text(notes))
    section_headings = [s.heading for s in notes.sections if s.heading.strip()]
    def covered(unit: str) -> bool:
        return _unit_is_covered(unit, drafted_words, section_headings, unit_ratio=unit_ratio)
    return covered


def find_coverage_gaps(
    source: str,
    notes: StructuredNotes,
    *,
    max_gaps: int = MAX_COVERAGE_GAPS,
    unit_ratio: float = COMPLETENESS_UNIT_RATIO,
) -> tuple[str, ...]:
    """Legacy sentence-overlap diagnostic; not an acceptance or repair gate.

    The canonical booklet verifier uses plan/source-block obligations instead.
    This helper remains available for older callers that need the historical
    lexical estimate.
    """
    source = instructional_source_text(source)
    covered = _coverage_inputs(notes, unit_ratio)
    gaps: list[str] = []
    for unit in split_sentences(source):
        if not covered(unit):
            gaps.append(unit)
        if len(gaps) >= max_gaps * 3:  # bounded detection, still informative
            break
    return tuple(gaps)


def assess_completeness(
    source: str,
    notes: StructuredNotes,
    *,
    threshold: float = COMPLETENESS_THRESHOLD,
    unit_ratio: float = COMPLETENESS_UNIT_RATIO,
) -> CompletenessReport:
    """Return the historical lexical estimate (pure, no LLM).

    Kept for compatibility and diagnostics; it does not replace
    ``booklet.completeness.assess_booklet_completeness`` or the canonical
    verifier's acceptance report.
    """
    source = instructional_source_text(source)
    units = split_sentences(source)
    covered = _coverage_inputs(notes, unit_ratio)
    missing = tuple(unit for unit in units if not covered(unit))
    covered_count = len(units) - len(missing)
    coverage = 1.0 if not units else covered_count / len(units)
    skeleton = booklet_skeleton(notes)
    skeleton_complete = all(skeleton[name] for name in REQUIRED_SKELETON_BLOCKS)
    return CompletenessReport(
        total_units=len(units),
        covered_units=covered_count,
        coverage=coverage,
        threshold=threshold,
        skeleton=skeleton,
        skeleton_complete=skeleton_complete,
        missing_units=missing,
    )


def meets_completeness_threshold(
    report: CompletenessReport, *, threshold: float | None = None
) -> bool:
    """True when both the skeleton and the coverage floor are satisfied."""
    floor = report.threshold if threshold is None else threshold
    return report.skeleton_complete and report.coverage >= floor


#: Historical public prompt constant retained for compatibility. The live
#: coverage/repair path now delegates to booklet.verification and does not issue
#: a separate sentence-gap fill request.
COVERAGE_FILL_SYSTEM_PROMPT = notes_system_prompt() + COVERAGE_FILL_RULES

def build_fill_document(gaps, notes: StructuredNotes, source: str = "") -> str:
    """Build the historical fill payload for legacy callers; not used in-loop."""
    selected_gaps = list(gaps)[:MAX_COVERAGE_GAPS]
    units = "\n".join(
        "- " + str(gap)[:COVERAGE_GAP_CHARS] for gap in selected_gaps
    )
    excerpts: list[str] = []
    for gap in selected_gaps:
        words = [word for word in re.findall(r"[\w-]{4,}", str(gap)) if word]
        match_at = next((source.casefold().find(word.casefold()) for word in words
                         if source.casefold().find(word.casefold()) >= 0), -1)
        if match_at >= 0:
            excerpt = source[max(0, match_at - 250):match_at + 650].strip()
            if excerpt and excerpt not in excerpts:
                excerpts.append(excerpt)
    source_excerpt = "\n\n".join(excerpts[:MAX_COVERAGE_GAPS])[:8_000]
    headings = "، ".join(s.heading for s in notes.sections if s.heading.strip())[:600]
    return (
        "### واحد آموزشی جاافتاده\n" + units + "\n\n"
        "### گزیده‌های مرتبط از متن اصلی\n" + (source_excerpt or "(برای این شکاف گزیدهٔ متنی پیدا نشد)") + "\n\n"
        "### عنوان بخش‌های فعلی جزوه\n" + (headings or "(هنوز بخشی نیست)") + "\n\n"
        "### دستور\n"
        "فقط همین واحد را — همان‌گونه که در متن منبع آمده — در قالب JSON جزوه برگردان تا به "
        "بخش‌ها افزوده شود. هیچ مطلب تازه‌ای اضافه نکن."
    )


async def fill_coverage_gaps(
    session: aiohttp.ClientSession,
    settings: Settings,
    source: str,
    notes: StructuredNotes,
    *,
    semaphore: asyncio.Semaphore | None = None,
) -> StructuredNotes:
    """Compatibility entry point; coverage now uses the same per-node cap."""
    from ..booklet.verification import verify_and_repair

    document = NormalizedDocument.from_source_text(source)
    from ..booklet.planning import build_content_plan

    plan = await build_content_plan(document, settings, session)
    if len(plan.topics) == 1 and not any(section.topic_id for section in notes.sections):
        topic = plan.topics[0]
        notes = replace(notes, sections=tuple(replace(
            section, topic_id=topic.id, source_block_ids=topic.unit_ids,
        ) for section in notes.sections))
    router = _facade.SectionWriter(replace(settings, note_completeness_fill=True), session, semaphore=semaphore)
    return await verify_and_repair(notes, document, plan, router)


# ===========================================================================
# Compile (reduce) pass
# ===========================================================================






def compact_notes_payload(notes: StructuredNotes) -> dict:
    """The notes as a compact payload: empty fields are omitted."""
    payload: dict = {}
    if notes.title:
        payload["title"] = notes.title
    if notes.subtitle:
        payload["subtitle"] = notes.subtitle
    if notes.summary:
        payload["summary"] = notes.summary
    if notes.learning_objectives:
        payload["learning_objectives"] = list(notes.learning_objectives)
    sections: list[dict] = [section_payload(section) for section in notes.sections]
    payload["sections"] = sections
    if notes.key_points:
        payload["key_points"] = list(notes.key_points)
    if notes.practice_questions:
        payload["practice_questions"] = [
            {"question": qa.question, "answer": qa.answer, "kind": qa.kind}
            for qa in notes.practice_questions
        ]
    if notes.review_questions:
        payload["review_questions"] = list(notes.review_questions)
    if notes.common_mistakes:
        payload["common_mistakes"] = list(notes.common_mistakes)
    if notes.final_review:
        payload["final_review"] = list(notes.final_review)
    if notes.practical_tips:
        payload["practical_tips"] = [
            {"text": tip.text, "basis": tip.basis, "kind": tip.kind}
            for tip in notes.practical_tips
        ]
    if notes.glossary:
        payload["glossary"] = [
            {"term": e.term, "term_en": e.term_en, "definition": e.definition}
            if e.term_en
            else {"term": e.term, "definition": e.definition}
            for e in notes.glossary
        ]
    return payload


def build_source_digest(context: LectureContext) -> str:
    """The editorial orientation map; it is not source evidence.

    The compile request does not re-send the whole transcript (it would blow
    the budget); it sends the deterministic topic map for ordering only. The
    editorial prompt explicitly forbids treating it as evidence for new facts.
    """
    listed_topics = [
        f"({to_persian_digits(position)}) {topic}"
        for position, topic in enumerate(context.topics, start=1)
        if topic
    ]
    if not listed_topics:
        return "موضوع‌های درس به ترتیب در دسترس نیست."
    return "موضوع‌های درس به ترتیب: " + "، ".join(listed_topics)


def _notes_structured_item_count(notes: StructuredNotes) -> int:
    return (
        sum(
            len(section.definitions)
            + len(section.formulas)
            + len(section.steps)
            + len(section.examples)
            + len(section.all_tables)
            + len(section.callouts)
            for section in notes.sections
        )
        + len(notes.practical_tips)
        + len(notes.practice_questions)
    )


def _notes_body_chars(notes: StructuredNotes) -> int:
    total = 0
    for section in notes.sections:
        total += sum(len(p) for p in section.paragraphs)
        total += sum(len(b) for b in section.bullets)
        total += sum(len(d.term) + len(d.definition) for d in section.definitions)
        total += sum(len(e) for e in section.examples)
        total += sum(len(s) for s in section.steps)
        total += sum(len(f) for f in section.formulas)
        total += sum(len(k) for k in section.key_points)
        total += sum(len(c.text) for c in section.callouts)
        for table in section.all_tables:
            total += sum(len(h) for h in table.headers)
            total += sum(len(cell) for row in table.rows for cell in row)
    total += sum(len(tip.text) + len(tip.basis) for tip in notes.practical_tips)
    total += sum(len(qa.question) + len(qa.answer) for qa in notes.practice_questions)
    return total


def compile_accepts(compiled: StructuredNotes, merged: StructuredNotes) -> bool:
    """Check educational payload and owning references, not a size/shape proxy.

    Additive excerpts and annotations are validated separately by the edit
    interpreter. Original ordered bodies, steps, tables and booklet metadata
    cannot be replaced, even by a candidate with the same apparent coverage.
    """
    if not compiled.has_content or len(compiled.sections) != len(merged.sections):
        return False
    if replace(compiled, sections=(), title=merged.title, quality_state=merged.quality_state) != replace(merged, sections=()):
        return False
    if (compiled.input_ranges != merged.input_ranges or compiled.semantic_recoveries != merged.semantic_recoveries
            or compiled.failed_sections != merged.failed_sections or compiled.merge_conflicts != merged.merge_conflicts):
        return False

    def identity(section: NoteSection) -> tuple:
        return (section.section_id, section.topic_id, section.parent_topic_id,
                tuple(dict.fromkeys(section.paragraphs)), tuple(dict.fromkeys(section.bullets)),
                tuple(section.definitions), tuple(section.examples),
                tuple(section.steps), tuple(section.formulas))

    by_body: dict[tuple, list[NoteSection]] = {}
    for section in compiled.sections:
        by_body.setdefault(identity(section), []).append(section)
    for original in merged.sections:
        candidates = by_body.get(identity(original), [])
        for index, candidate in enumerate(candidates):
            if (set(original.key_points) <= set(candidate.key_points)
                    and set(original.callouts) <= set(candidate.callouts)
                    and all(table in candidate.all_tables for table in original.all_tables)
                    and set(original.source_locators) <= set(candidate.source_locators)
                    and set(original.source_block_ids) <= set(candidate.source_block_ids)):
                candidates.pop(index)
                break
        else:
            return False
    return True


# ===========================================================================
# Grounding gate and one-pass repair
# ===========================================================================















