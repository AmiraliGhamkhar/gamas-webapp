"""Note generation: the note model, the prompts, and a map-reduce pipeline.

This replaces v2's ``structuring`` + ``editorial`` + ``qa`` stack (≈6,100
lines) with one module and a fixed call budget:

* **one map call per transcript chunk** — run concurrently (bounded by
  ``NOTE_CONCURRENCY``), each with a deterministic position/context block so
  nothing is lost at chunk edges;
* **one optional reduce pass** — the editorial compile that merges the chunk
  notes into a coherent booklet. A booklet too large for one request is
  compiled in groups of whole sections (bounded levels); if the pass fails, the
  deterministic merge is delivered instead;
* **bounded command-driven repair**, ordered by critical faithfulness,
  coverage, and structural cleanup (by default at most one call per identified
  node; the configured booklet repair budget caps all repair requests). Oversized
  requests carry only affected sections and source evidence; an unsupported
  span that cannot be repaired is deterministically removed and re-audited;
* **isolated map outcomes and deterministic recovery.** A failed provider or
  malformed chunk never discards successful chunks; an exhausted chain yields
  a source-preserving ``StructuredNotes`` fallback whenever source exists.

The note dataclasses, the Persian prompts and the conservative deterministic
merge are ported from v2 nearly verbatim: they encode the content-preservation
contract (numbers, units, English terms and examples are never dropped) that
the raw-text priority is built on.

Layout (behaviour-preserving split of the former single module; this package
re-exports every historical name, so ``from gamas.notes import X`` and
``patch("gamas.notes.X")`` keep working):

* ``_base`` — limits, repair codes, heading topic keys, response schema, lecture context;
* ``_coverage`` — completeness report, coverage-gap fill, compact payload, compile acceptance;
* ``_repair`` — repair issues/documents, unsupported-content scrubbing, repair ordering;
* ``_sections`` — structure repair, budgets, section checkpoints, ``SectionWriter``;
* ``_pipeline`` — per-piece map, compile decisions, ``structure_document``;
* ``_presentation`` — slide/narration documents, ``structure_transcript`` / ``structure_presentation``.

Names that tests patch on this module (``complete_json``, ``gate_notes``,
``_structure_piece``, the compile limits, ...) are looked up through this
module at call time by the submodules, so patching here stays effective.
"""

# ruff: noqa: F401  (this module is a re-exporting facade)
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import aiohttp
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field as dataclass_field, replace
from typing import TYPE_CHECKING, Any

try:
    import orjson as _orjson
except ImportError:  # pragma: no cover - optional fast-path
    _orjson = None  # type: ignore[assignment]

from ..document_model import (
    ContentPlan,
    NormalizedDocument,
    PlannedTopic,
    SourceBlock,
    SourceRange,
    normalize_source_text,
)
from .._prompt_block import (
    COMPILE_SYSTEM_PROMPT,
    CONTEXT_DIGEST_MAX_CHARS,
    CONTEXT_HEAD_CHARS,
    COVERAGE_FILL_RULES,
    DRAFT_HEADING,
    MODE_RULES,
    NEIGHBOUR_CONTEXT_CHARS,
    PRESENTATION_CHUNK_TOPIC_MAX_CHARS,
    PRESENTATION_PROMPT,
    SOURCE_DIGEST_HEADING,
    SINGLE_CHUNK_HEADER,
    build_chunk_message,
    build_compile_system_prompt,
    build_edit_message,
    build_system_prompt,
    build_presentation_system_prompt,
    edit_system_prompt,
    notes_system_prompt,
    section_writer_system_prompt,
    synthesis_system_prompt,
)
from ..booklet.telemetry import (
    BookletTelemetry,
    current_job_id,
    current_telemetry,
    enter_scope,
    exit_scope,
    record_call,
    record_lineage_event,
)
from ..config import Settings, resolve_note_mode
from ..llm import (
    LLMContextOverflowError,
    LLMError,
    LLMOutputBudgetError,
    booklet_input_budget,
    build_chunk_budget,
    complete_json,
)
from ..notes_evidence import (
    MIN_CLAIM_SUPPORT,
    NoteQualityReport,
    Signal,
    SignalAudit,
    audit_notes,
    classify_claim_risk,
    content_words,
    coverage_thresholds,
    evidence_windows,
    extract_number_occurrences,
    extract_signals,
    extract_term_occurrences,
    prose_claim_evidence,
    sentence_coverage,
    split_sentences,
)
from ..textnorm import to_persian_digits
from ..semantic_segments import (
    SemanticRecovery,
    SemanticSource,
    SemanticUnit,
    build_semantic_topics,
    chapter_map_for_plan,
    pack_semantic_units,
)
from ..textnorm import normalize_for_compare
from ..transcript import split_transcript
from ..booklet.failure_policy import is_recoverable_provider_failure
from ..booklet.fallback import _fallback_title, deterministic_fallback_notes, is_usable_transcript
from ..booklet.gate import (
    FINAL_SENTENCE_COVERAGE_FLOOR,
    MAX_PRACTICAL_TIPS,
    acceptance_failure,
    booklet_output_violations,
    enforce_final_acceptance,
    gate_notes,
    notes_need_repair,
    safety_failure,
    structurally_valid_booklet,
)
from ..booklet.merge import (
    _combine_sections,
    _literal_continuation_title,
    _section_reference,
    merge_structured_notes,
)
from ..booklet.models import (
    _GENERIC_BOOKLET_TITLES,
    instructional_source_text,
    section_payload,
    section_plain_text,
    FORBIDDEN_BOOKLET_METADATA_FIELDS,
    MAX_SOURCE_LOCATORS_PER_SECTION,
    MAX_TEXT_CHARS,
    MAX_TITLE_CHARS,
    PRACTICE_QUESTION_KINDS,
    QUALITY_DEGRADED,
    QUALITY_RECOVERED,
    QUALITY_REPAIRED,
    QUALITY_VERIFIED,
    TABLE_CELL_MAX_CHARS,
    TIP_KINDS,
    VALID_CALLOUT_KINDS,
    FailedSection,
    GlossaryEntry,
    MergeConflict,
    NoteCallout,
    NoteDefinition,
    NoteQualityError,
    NoteSection,
    NoteTable,
    PracticalTip,
    PracticeQuestion,
    RepairIssue,
    StructuredNotes,
    StructuringError,
    _as_list,
    _as_text,
    _bounded_text,
    _compare_key,
    _contains_forbidden_booklet_metadata,
    _looks_like_backend_report,
    _normalise_tables,
    _scrub_line,
    _string_list,
    _table_identity,
    scrub_backend_artifacts,
)
from ._base import (
    COMPILE_MIN_NOTES_CHARS,
    EDIT_MESSAGE_RESERVE_CHARS,
    COMPILE_HARD_MAX_CHARS,
    MAX_CONTEXT_SPLITS,
    MAX_NOTE_CHUNKS,
    MAX_REPAIR_SIGNALS,
    REPAIR_WINDOW_CHARS,
    REPAIR_UNSUPPORTED_CLAIM,
    REPAIR_MISSING_NUMBER,
    REPAIR_MISSING_TERM,
    REPAIR_MISSING_CONTENT,
    REPAIR_WRONG_NUMBER,
    REPAIR_WRONG_TERM,
    REPAIR_TABLE,
    REPAIR_LOCATOR,
    REPAIR_COVERAGE,
    REPAIR_CRITICAL_CODES,
    REPAIR_COVERAGE_CODES,
    TRUNCATION_MARKER,
    MIN_SHARED_TOPIC_WORDS,
    _CONTINUATION_MARKS,
    _CONTINUATION_PREFIX,
    _CONTINUATION_SUFFIX,
    _HEADING_STOPWORDS,
    heading_topic_key,
    heading_topic_words,
    _heading_numbers,
    headings_share_a_topic,
    headings_overlap,
    notes_response_schema,
    _response_schema,
    _load_json_payload,
    _SLIDE_TOPIC_HEADING_RE,
    _LEADING_WRAPPER_HEADINGS_RE,
    LectureContext,
    _SENTENCE_SPAN,
    _chunk_topic_summary,
    build_context,
    context_block_for,
)
from ._coverage import (
    COMPLETENESS_THRESHOLD,
    COMPLETENESS_UNIT_RATIO,
    MAX_COVERAGE_GAPS,
    COVERAGE_GAP_CHARS,
    REQUIRED_SKELETON_BLOCKS,
    CompletenessReport,
    _SOURCE_METADATA_LINE,
    _SPEAKER_NOTE_PREFIX,
    _SLIDE_PREFIX,
    _LESSON_LABEL_PREFIX,
    booklet_skeleton,
    _drafted_text,
    _unit_is_covered,
    _coverage_inputs,
    find_coverage_gaps,
    assess_completeness,
    meets_completeness_threshold,
    COVERAGE_FILL_SYSTEM_PROMPT,
    build_fill_document,
    fill_coverage_gaps,
    compact_notes_payload,
    build_source_digest,
    _notes_structured_item_count,
    _notes_body_chars,
    compile_accepts,
)
from ._repair import (
    _iter_section_text_fields,
    _signal_matches,
    _signal_occurrence,
    _section_for_evidence,
    build_repair_issues,
    _subset_notes,
    build_repair_document,
    _SCRUB_SENTENCE,
    _SCRUB_LOCAL_CLAUSE,
    _SCRUB_LEADING_CONNECTOR,
    _scrub_occurrence_matches,
    _clause_has_source_support,
    _remove_local_spans,
    _scrub_text,
    scrub_unsupported_content,
    scrub_fabricated_numbers,
    _critical_issue_count,
    _repair_priority,
    repair_improves,
)
from ._sections import (
    ensure_structured_booklet,
    effective_chunk_chars,
    effective_compile_max_chars,
    MAX_NOTE_CONCURRENCY,
    _note_semaphore,
    _SectionKey,
    _section_key,
    SectionCheckpoint,
    SectionGenerationError,
    CheckpointCallback,
    _SECTION_LOCATOR_LINE,
    _section_provenance,
    _MAX_SHARED_TERMINOLOGY,
    _chapter_for_topic,
    _section_prompt_metadata,
    SectionWriter,
    generate_section,
)
from ._pipeline import (
    _structure_piece,
    _merged_chars,
    compile_skip_reason,
    compile_will_run,
    _COMPILE_EDIT_CODES,
    booklet_needs_compile,
    synthesize_booklet,
    MergedCallback,
    StageCallback,
    IncompleteCallback,
    _structure_booklet,
    structure_document,
)
from ._presentation import (
    _SLIDE_NUMBER_CHARS,
    _SLIDE_NUMBER_ASCII,
    _SLIDE_NUMBER_TRANSLATION,
    _SLIDE_OUTLINE_RE,
    _SLIDE_NARRATION_RE,
    _UNASSIGNED_NARRATION_RE,
    _UNALIGNED_SECTION_RE,
    _PRESENTATION_BLOCK_RE,
    _number_from_heading,
    _slide_blocks,
    _slide_narration_blocks,
    build_presentation_document,
    _continuation_prefix_for_block,
    _presentation_pieces,
    split_presentation_document,
    normalize_presentation_document,
    structure_transcript,
    structure_presentation,
)

if TYPE_CHECKING:
    from ..booklet.verification import VerificationReport

logger = logging.getLogger("gamas.notes")

# Classes keep reporting the historical module path (exception hierarchy
# checks, pickling and ``typing.get_type_hints`` resolve through it).
for _cls in (
    LectureContext,
    CompletenessReport,
    SectionCheckpoint,
    SectionGenerationError,
    SectionWriter,
):
    _cls.__module__ = __name__
del _cls
