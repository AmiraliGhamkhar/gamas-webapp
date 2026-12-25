"""Verification contract for the booklet pipeline.

Requirement #6: the verification system must be able to answer seven questions
about a produced booklet. This module wraps the existing, already-tested
:func:`gamas.booklet.verification.verify_booklet` and the source-coverage
invariant into one structured answer so callers (and the final-verification
stage) get a single, traceable verdict.

The seven questions:

1. Did every source range receive processing?
2. Did every planned section receive generation?
3. Did generated sections cover their assigned source ranges?
4. Are there uncovered source ranges?
5. Which sections failed?
6. Which sections were repaired?
7. Did the final artifact pass verification?

Layout (behaviour-preserving split of the former single module; this package
re-exports every historical name, so ``from gamas.booklet.verification import X``
and ``patch("gamas.booklet.verification.X")`` keep working):

* ``_model`` — repairable codes and budgets, patterns, pre-gate, issue/report/finding records;
* ``_evidence`` — source index, signal/literal matching, scope facts, claim scans;
* ``_audit`` — section and booklet audits, ``verify_booklet``;
* ``_contract`` — ``VerificationAnswer`` and ``diagnose``;
* ``_repair`` — repair prompts, verdict merging, node repair and localization;
* ``_run`` — ``_VerificationRun``;
* ``_workflow`` — ``with_report`` and ``verify_and_repair``.

``_scope_facts`` and ``verify_and_repair`` are looked up through this module at
call time, so patching them here stays effective. The logger stays
``gamas.booklet_verification``.
"""

# ruff: noqa: F401  (this module is a re-exporting facade)
from __future__ import annotations

import asyncio
import json
import logging
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from ... import notes as n
from ...config import MAX_NOTE_REPAIR_BUDGET
from ...document_model import PLAN_SCHEMA_VERSION, ContentPlan, NormalizedDocument, PlannedTopic
from ...llm import booklet_input_budget
from ...semantic_segments import build_semantic_topics
from ...textnorm import normalize_for_compare
from ...transcript import sentence_spans
from ..completeness import BookletCompleteness, assess_booklet_completeness
from ..coverage import CoverageSummary, build_coverage, notes_ranges
from ..evidence import (
    NoteQualityReport,
    Signal,
    SignalOccurrence,
    classify_claim_risk,
    content_words,
    extract_number_occurrences,
    extract_number_word_values,
    units_compatible,
    validate_table,
)
from ..planning import _signals as planning_signals
from ..telemetry import current_telemetry, record_call
from ..failure_policy import RECOVERABLE_PROVIDER_ERRORS
from ._model import (
    REPAIRABLE_ISSUE_CODES,
    repair_budget_for_booklet,
    actionable_gaps,
    _SEVERITY,
    _DATE,
    _CLINICAL_ACTION,
    _SEMANTIC_RELATION,
    _GENERATED_RANGE,
    _MAX_SEMANTIC_CALLS,
    _MAX_CLAIMS_PER_CHECK,
    _MAX_EVIDENCE_CHARS,
    _MAX_REPAIR_ISSUES_PER_NODE,
    _TEXT_FIELDS,
    _PRE_GATE_BLOCKERS,
    _deterministic_pre_gate,
    VerificationIssue,
    RepairAttempt,
    VerificationReport,
    _Finding,
    _Check,
    _Evidence,
)
from ._evidence import (
    _Source,
    _section_id,
    _issue,
    _occurrences,
    _signals,
    _is_measurement,
    _matches,
    _literal,
    _has_literal,
    _sentences,
    _number_template,
    _text_items,
    _SentenceIndex,
    _closest,
    _MARKDOWN_TABLE_ALIGNMENT,
    _verbatim_table_fields,
    _ScopeFacts,
    _scope_facts,
    _EvidenceScan,
    _claim_is_direct,
    _signal_candidates,
    _has_contextual_support,
    _signal_supported,
    _mismatch_code,
    _signal_mismatch_finding,
    _semantic_finding,
    _table_findings,
    _scan_signals,
    _needs_semantic,
    _already_flagged,
    _scan_claim,
    _section_evidence,
    _present_dimensions,
    _AuditState,
    _SectionAudit,
)
from ._audit import (
    _booklet_structure_findings,
    _section_shape_ok,
    _has_bad_references,
    _record_terminology_aliases,
    _section_content_key,
    _audit_section,
    _topic_order_findings,
    _merge_conflict_findings,
    _missing_dimension_findings,
    _missing_number_findings,
    _missing_term_findings,
    _topic_coverage_findings,
    _source_block_findings,
    _fabrication_findings,
    _claim_findings,
    _inspect,
    verify_booklet,
)
from ._contract import VerificationAnswer, _failed_sections, _repaired_sections, _answer_summary, diagnose
from ._repair import (
    _REPAIR_PROMPT,
    _SEMANTIC_PROMPT,
    _REPAIRABLE,
    _repair_needed,
    _ROOT_FIELD,
    _TABLE_ROW,
    _finding_key,
    _semantic_key,
    _accepted_verdicts,
    _merge_verdicts,
    _RepairTarget,
    _repair_target_id,
    _eligible_targets,
    _repair_scope,
    _repair_evidence,
    _repair_request_body,
    _repair_source_range,
    _candidate_section,
    _accept_candidate,
    _insert_restored,
    _repair_one,
    _correction,
    _local_check,
    _affected_table_rows,
    _subsequence,
    _excisable_items,
    _preserved_heading,
    _preserved_table,
    _preserved_prose,
    _preserves_node,
    _improved_numbers,
    _improved_signals,
    _improves_node,
    _remove_bad_items,
    _keep_table,
    _removed_issue,
    _critical_by_index,
    _repair_references,
    _local_source_recovery,
    _localize_section,
    _strict_localization,
    _direct_localization,
    _localize_unsafe,
)
from ._run import _VerificationRun
from ._workflow import (
    with_report,
    _apply_editorial_proposal,
    _apply_repair,
    _whole_source_fallback,
    _record_repair_exhaustion,
    verify_and_repair,
)

if TYPE_CHECKING:
    from ...document_model import ContentPlan, NormalizedDocument
    from ...notes import StructuredNotes

__all__ = [
    "REPAIRABLE_ISSUE_CODES",
    "VerificationAnswer",
    "VerificationIssue",
    "VerificationReport",
    "diagnose",
    "verify_and_repair",
    "verify_booklet",
    "with_report",
]

logger = logging.getLogger("gamas.booklet_verification")

# Classes keep reporting the historical module path (exception hierarchy
# checks, pickling and ``typing.get_type_hints`` resolve through it).
for _cls in (
    VerificationIssue,
    RepairAttempt,
    VerificationReport,
    _Finding,
    _Check,
    _Evidence,
    _Source,
    _SentenceIndex,
    _ScopeFacts,
    _EvidenceScan,
    _AuditState,
    _SectionAudit,
    VerificationAnswer,
    _RepairTarget,
    _VerificationRun,
):
    _cls.__module__ = __name__
del _cls
