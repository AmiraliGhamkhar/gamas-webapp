"""Verification vocabulary: repairable issue codes and budgets, severities and patterns, the pre-gate, and the issue/report/finding records.

Part of :mod:`gamas.booklet.verification`; import public names from there.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ... import notes as n
from ...config import MAX_NOTE_REPAIR_BUDGET
from ..evidence import NoteQualityReport


#: defects are included only when they can be corrected within the identified
#: section; global/title failures remain deterministic acceptance blockers.
REPAIRABLE_ISSUE_CODES = frozenset(
    {
        "number_mismatch",
        "unit_mismatch",
        "date_mismatch",
        "unsupported_term",
        "unsupported_claim",
        "unsupported_table",
        "semantic_contradiction",
        "missing_number",
        "missing_date",
        "missing_term",
        "missing_topic",
        "missing_source_block",
        "missing_dimension",
        "invalid_table_shape",
    }
)

def repair_budget_for_booklet(configured_budget: int, section_count: int, topic_count: int) -> int:
    """Return a bounded request allowance scaled to booklet size.

    The single operator setting is a ceiling. The per-booklet allowance grows
    by one request per two sections/topics, rounded up, and never exceeds the
    configured value or the hard safety ceiling.
    """
    configured = max(0, min(int(configured_budget), MAX_NOTE_REPAIR_BUDGET))
    if configured == 0:
        return 0
    size = max(1, int(section_count), int(topic_count))
    return min(configured, (size + 1) // 2)


def actionable_gaps(report: "VerificationReport | None") -> bool:
    """Whether the canonical verifier reports a defect its node repair can fix."""
    return bool(report and not report.passed and any(
        issue.code in REPAIRABLE_ISSUE_CODES or issue.code.startswith("missing_")
        for issue in report.issues
    ))

_SEVERITY = {"critical": 0, "high": 1, "medium": 2, "low": 3}
_DATE = re.compile(r"(?:\d{4}-\d{2}-\d{2}|\d{2}-\d{2}-\d{4})")
_CLINICAL_ACTION = re.compile(
    r"(?:باید|نباید|تجویز شود|مصرف شود|منع مصرف|ممنوع است|افزایش می‌دهد|کاهش می‌دهد|"
    r"\b(?:must|should|avoid|contraindicated|prescribe|administer|increases|decreases)\b)", re.I,
)
_SEMANTIC_RELATION = re.compile(
    r"(?:عبارت است از|تعریف می‌شود|طبقه[‌ ]بندی|دسته[‌ ]بندی می‌شود|"
    r"\b(?:is defined as|is classified as|is divided into)\b)", re.I,
)
_GENERATED_RANGE = re.compile(r"^([^:]+):(\d{1,12}):(\d{1,12}):\d+(?:~\d+)?$")
_MAX_SEMANTIC_CALLS = 2
_MAX_CLAIMS_PER_CHECK = 4
_MAX_EVIDENCE_CHARS = 12_000
_MAX_REPAIR_ISSUES_PER_NODE = 24
_TEXT_FIELDS = ("paragraphs", "bullets", "examples", "steps", "formulas", "key_points")

#: Deterministic defects for which a provider verdict on individual claims
#: cannot improve the artifact. Coverage gaps and mismatched measurements are
#: deliberately absent: they are repairable at node level and must still be
#: checked. The ordinary evidence scan already selects only ambiguous claims
#: for the semantic route, so no policy change is needed for clean drafts.
_PRE_GATE_BLOCKERS = frozenset({"empty_booklet", "duplicate_identifier", "identifier_conflict"})


def _deterministic_pre_gate(notes: n.StructuredNotes) -> str:
    """Cheap structural gate before any BOOKLET_VERIFY request."""
    if not notes.sections:
        return "empty_booklet"
    identifiers = [section.section_id for section in notes.sections if section.section_id]
    if len(identifiers) != len(set(identifiers)):
        return "duplicate_identifier"
    if any(conflict.kind in ("section_id", "topic_parent") for conflict in notes.merge_conflicts):
        return "identifier_conflict"
    return ""


@dataclass
class VerificationIssue:
    code: str
    severity: str  # critical | high | medium | low
    topic_id: str | None
    section_id: str | None
    description: str
    source_references: list[str]


@dataclass(frozen=True, slots=True)
class RepairAttempt:
    """Observable record of a single targeted repair attempt."""

    target_kind: str  # "section" | "topic"
    target_id: str
    issue_codes: tuple[str, ...]
    status: str  # "succeeded" | "failed" | "skipped_repeated"
    reason: str = ""


@dataclass
class VerificationReport:
    """Deterministic and semantic verification findings for one artifact.

    ``coverage_score`` is a verifier-local diagnostic ratio retained for API
    compatibility; it is not source-range coverage or semantic completeness.
    Those are reported independently by :class:`VerificationAnswer` and
    :class:`~gamas.booklet.completeness.BookletCompleteness`. Structural
    validity and evidence/content correctness likewise keep their own scores.
    """

    passed: bool
    issues: list[VerificationIssue]
    coverage_score: float
    structural_score: float
    evidence_score: float
    repair_attempts: tuple[RepairAttempt, ...] = ()
    verification_calls: int = 0
    repair_calls: int = 0
    repair_budget: int | None = None
    #: True when the configured allowance was depleted, or zero blocked an
    #: actionable repair; it can remain true even if deterministic cleanup
    #: later removes the assertion that motivated repair.
    repair_budget_exhausted: bool = False

    @property
    def repaired_targets(self) -> list[str]:
        """Target identifiers whose repair attempt succeeded."""
        seen: list[str] = []
        for attempt in self.repair_attempts:
            if attempt.status == "succeeded" and attempt.target_id not in seen:
                seen.append(attempt.target_id)
        return seen

    @property
    def failed_repairs(self) -> list[RepairAttempt]:
        """Repair attempts that failed or were rejected by local validation."""
        return [attempt for attempt in self.repair_attempts if attempt.status == "failed"]


@dataclass(frozen=True, slots=True)
class _Finding:
    issue: VerificationIssue
    index: int | None
    field: str = ""
    assertion: str = ""
    evidence: str = ""


@dataclass(frozen=True, slots=True)
class _Check:
    report: VerificationReport
    findings: list[_Finding]
    audit: NoteQualityReport
    evidence_total: int
    evidence_good: int


@dataclass(frozen=True, slots=True)
class _Evidence:
    refs: tuple[str, ...]
    text: str


