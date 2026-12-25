"""Repair issue/document construction, unsupported-content scrubbing and repair ordering.

Part of :mod:`gamas.notes`; import public names from there.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Sequence
from dataclasses import replace

from .._prompt_block import DRAFT_HEADING
from ..config import resolve_note_mode
from ..notes_evidence import (
    MIN_CLAIM_SUPPORT,
    NoteQualityReport,
    Signal,
    SignalAudit,
    classify_claim_risk,
    content_words,
    coverage_thresholds,
    evidence_windows,
    extract_number_occurrences,
    extract_signals,
    extract_term_occurrences,
    sentence_coverage,
    split_sentences,
)
from ..textnorm import to_persian_digits
from ..textnorm import normalize_for_compare
from ..booklet.gate import FINAL_SENTENCE_COVERAGE_FLOOR
from ..booklet.models import (
    section_plain_text,
    QUALITY_DEGRADED,
    GlossaryEntry,
    NoteCallout,
    NoteDefinition,
    NoteSection,
    NoteTable,
    PracticalTip,
    PracticeQuestion,
    RepairIssue,
    StructuredNotes,
)
from ._base import (
    MAX_REPAIR_SIGNALS,
    REPAIR_COVERAGE_CODES,
    REPAIR_CRITICAL_CODES,
    REPAIR_LOCATOR,
    REPAIR_MISSING_CONTENT,
    REPAIR_MISSING_NUMBER,
    REPAIR_MISSING_TERM,
    REPAIR_TABLE,
    REPAIR_UNSUPPORTED_CLAIM,
    REPAIR_WINDOW_CHARS,
    REPAIR_WRONG_NUMBER,
    REPAIR_WRONG_TERM,
)
from ._coverage import COVERAGE_GAP_CHARS, compact_notes_payload, find_coverage_gaps

logger = logging.getLogger("gamas.notes")


def _iter_section_text_fields(section: NoteSection, section_index: int):
    """Yield displayable section fields with stable paths for issue reports."""
    yield section_index, f"sections[{section_index}].heading", section.heading
    for field_name in (
        "paragraphs", "bullets", "examples", "steps", "formulas", "key_points",
        "source_locators",
    ):
        for item_index, value in enumerate(getattr(section, field_name)):
            yield section_index, f"sections[{section_index}].{field_name}[{item_index}]", value
    for item_index, definition in enumerate(section.definitions):
        yield section_index, f"sections[{section_index}].definitions[{item_index}].term", definition.term
        yield section_index, f"sections[{section_index}].definitions[{item_index}].definition", definition.definition
    for table_index, table in enumerate(section.all_tables):
        for header_index, value in enumerate(table.headers):
            yield section_index, f"sections[{section_index}].tables[{table_index}].headers[{header_index}]", value
        for row_index, row in enumerate(table.rows):
            for cell_index, value in enumerate(row):
                yield section_index, f"sections[{section_index}].tables[{table_index}].rows[{row_index}][{cell_index}]", value
    for item_index, callout in enumerate(section.callouts):
        yield section_index, f"sections[{section_index}].callouts[{item_index}].text", callout.text


def _signal_matches(candidate: object, expected: object) -> bool:
    return (
        getattr(candidate, "kind", "") == getattr(expected, "kind", "")
        and getattr(candidate, "value", "") == getattr(expected, "value", "")
        and (
            not getattr(candidate, "unit", "")
            or not getattr(expected, "unit", "")
            or getattr(candidate, "unit", "") == getattr(expected, "unit", "")
        )
    )


def _signal_occurrence(notes: StructuredNotes, signal: object) -> tuple[int, str, str]:
    """Locate the first artifact field that asserts *signal*, if any."""
    for section_index, field, text in (
        item
        for index, section in enumerate(notes.sections)
        for item in _iter_section_text_fields(section, index)
    ):
        if any(_signal_matches(found, signal) for found in extract_signals(text, mask=False)):
            return section_index, field, text[:1_000]
    return -1, "", ""


def _section_for_evidence(notes: StructuredNotes, evidence: str) -> int:
    """Choose the least-surprising section for a source-only addition."""
    words = content_words(evidence)
    if not words or not notes.sections:
        return -1
    scores = [len(words & content_words(section_plain_text(section))) for section in notes.sections]
    best = max(scores, default=0)
    return scores.index(best) if best else -1


def build_repair_issues(
    notes: StructuredNotes,
    report: NoteQualityReport,
    source: str,
    *,
    limit: int = MAX_REPAIR_SIGNALS,
) -> tuple[RepairIssue, ...]:
    """Normalize evidence findings into minimal, issue-specific repair commands.

    The returned data intentionally includes the offending span and its source
    window. It is used for provider input only; logs report codes and counts,
    never source or artifact text.
    """
    issues: list[RepairIssue] = []
    audit = report.audit
    evidence_by_signal = {
        (signal.kind, signal.value, signal.unit): window
        for signal, window in evidence_windows(
            source, [*audit.missing, *audit.fabricated], radius=REPAIR_WINDOW_CHARS
        )
    }
    for signal in audit.fabricated:
        section_index, field, current = _signal_occurrence(notes, signal)
        code = REPAIR_WRONG_NUMBER if signal.kind == "number" else REPAIR_WRONG_TERM
        risk = classify_claim_risk(current or signal.label)
        issues.append(
            RepairIssue(
                code=code,
                severity="critical",
                section_id=f"s{section_index + 1}" if section_index >= 0 else "",
                field=field,
                current_text=current or signal.label,
                source_evidence=evidence_by_signal.get((signal.kind, signal.value, signal.unit), ""),
                action="REMOVE_OR_REWRITE_FROM_SOURCE",
                source_signal_metadata=(
                    ("kind", signal.kind), ("label", signal.label),
                    ("value", signal.value), ("unit", signal.unit), ("risk", risk),
                ),
            )
        )
    for claim in sorted(report.unsupported_claims, key=lambda item: item.risk != "high"):
        source_evidence = source[claim.span[0]:claim.span[1]].strip() if claim.span[1] else ""
        issues.append(
            RepairIssue(
                code=REPAIR_UNSUPPORTED_CLAIM,
                severity="critical",
                section_id=f"s{claim.section_index + 1}" if claim.section_index >= 0 else "",
                field=claim.field,
                current_text=claim.claim[:1_000],
                source_evidence=source_evidence[:1_000],
                action="REMOVE_OR_REWRITE_FROM_SOURCE",
                source_signal_metadata=(
                    ("shared_ratio", f"{claim.shared_ratio:.3f}"), ("risk", claim.risk)
                ),
            )
        )
    for signal in audit.missing:
        code = REPAIR_MISSING_NUMBER if signal.kind == "number" else REPAIR_MISSING_TERM
        evidence = evidence_by_signal.get((signal.kind, signal.value, signal.unit), "")
        section_index = _section_for_evidence(notes, evidence)
        issues.append(
            RepairIssue(
                code=code,
                severity="high",
                section_id=f"s{section_index + 1}" if section_index >= 0 else "",
                field="",
                current_text="",
                source_evidence=evidence,
                action="ADD_FROM_SOURCE",
                source_signal_metadata=(
                    ("kind", signal.kind), ("label", signal.label),
                    ("value", signal.value), ("unit", signal.unit),
                ),
            )
        )
    # Signal coverage has priority. Sentence gaps are supplemental and are
    # capped so repair never becomes an unbounded source resend.
    if report.coverage.ratio < FINAL_SENTENCE_COVERAGE_FLOOR:
        for gap in find_coverage_gaps(source, notes, max_gaps=3):
            section_index = _section_for_evidence(notes, gap)
            issues.append(
                RepairIssue(
                    code=REPAIR_MISSING_CONTENT,
                    severity="medium",
                    section_id=f"s{section_index + 1}" if section_index >= 0 else "",
                    field="",
                    source_evidence=gap[:COVERAGE_GAP_CHARS],
                    action="ADD_FROM_SOURCE",
                )
            )
    if report.tables_rejected:
        issues.append(
            RepairIssue(
                code=REPAIR_TABLE,
                severity="medium",
                current_text="; ".join(report.dropped_cells[:4]),
                action="KEEP_REMOVED_UNLESS_SOURCE_SUPPORTS_A_VALID_TABLE",
            )
        )
    if report.locators_rejected:
        issues.append(
            RepairIssue(
                code=REPAIR_LOCATOR,
                severity="low",
                action="REMOVE_UNSUPPORTED_LOCATORS",
                source_signal_metadata=(("rejected", str(report.locators_rejected)),),
            )
        )
    # Preserve priority order while collapsing duplicate commands for the same
    # field/signal. A single command may carry several equivalent detector
    # observations but should never cause duplicate provider edits.
    unique: list[RepairIssue] = []
    seen: set[tuple[str, str, str, str]] = set()
    for issue in issues:
        key = (issue.code, issue.section_id, issue.field, issue.current_text)
        if key not in seen:
            seen.add(key)
            unique.append(issue)
    # High-risk medical assertions lead the bounded request, irrespective of
    # how many lower-risk term/coverage findings appeared before them.
    unique.sort(
        key=lambda issue: dict(issue.source_signal_metadata).get("risk") != "high"
    )
    return tuple(unique[:max(1, limit)])


def _subset_notes(notes: StructuredNotes, sections: Sequence[NoteSection]) -> StructuredNotes:
    """The notes limited to ``sections`` (global fields kept: they are cheap)."""
    return replace(notes, sections=tuple(sections))


def build_repair_document(
    notes: StructuredNotes,
    report: NoteQualityReport,
    source: str,
    *,
    mode: str = "full",
    sections: Sequence[NoteSection] | None = None,
    issues: Sequence[RepairIssue] | None = None,
    pass_name: str = "claim_repair",
) -> str:
    """Build a bounded, command-driven edit request, never a generic rewrite.

    The provider receives only the affected section JSON, normalized issue
    records, and the sentence/window that supports each requested change. Valid
    sections and valid spans are explicitly immutable. When no correct source
    replacement is visible, the command requires removal rather than a guess.
    """
    selected_issues = tuple(issues or build_repair_issues(notes, report, source))
    selected_issues = selected_issues[:MAX_REPAIR_SIGNALS]
    targeted = sections is not None
    booklet = _subset_notes(notes, sections) if sections is not None else notes
    draft = DRAFT_HEADING + "\n" + json.dumps(compact_notes_payload(booklet), ensure_ascii=False)
    issue_json = json.dumps(
        [issue.to_payload() for issue in selected_issues], ensure_ascii=False, separators=(",", ":")
    )
    scope = (
        "فقط همین بخش‌ها را، به همان ترتیب و با همان عنوان، برگردانید؛ بخش‌های دیگر "
        "در این درخواست وجود ندارند و نباید ساخته شوند.\n"
        if targeted
        else ""
    )
    number_floor, term_floor = coverage_thresholds(resolve_note_mode(mode))
    issue_labels: list[str] = []
    if any(issue.code in REPAIR_COVERAGE_CODES for issue in selected_issues):
        issue_labels.append("### موارد جامانده از جزوه: فقط با شاهد منبعِ همان مسئله برگردانید.")
    if any(issue.code in REPAIR_CRITICAL_CODES for issue in selected_issues):
        issue_labels.append("### مواردی که در متن منبع نیست: حذف کنید یا فقط با شاهد درست بازنویسی کنید.")
    if any(dict(issue.source_signal_metadata).get("risk") == "high" for issue in selected_issues):
        issue_labels.append(
            "### اولویت ایمنی پزشکی: برای دوز، درمان، تشخیص یا آستانهٔ بالینی "
            "بدون شاهد دقیق فقط حذف کنید؛ مقدار یا توصیهٔ جایگزین نسازید."
        )
    return "\n\n".join(
        tuple(issue_labels) + (
            "### فرمان تعمیر\n"
            f"مرحله: {pass_name}\n"
            + scope
            + "شما جزوهٔ تازه تولید نمی‌کنید؛ فقط همین پیش‌نویس را ویرایش می‌کنید. "
            "کمترین بازهٔ لازم را تغییر دهید، همهٔ بخش‌ها و جمله‌های معتبر را حفظ کنید، "
            "ترتیب منبع را تغییر ندهید و فقط از شواهد زیر استفاده کنید. اگر جایگزین درست "
            "از شواهد پیدا نیست، ادعای بی‌پشتوانه را حذف کنید؛ هرگز حدس نزنید.\n"
            f"پوشش اعداد/اصطلاح‌ها فقط در صورت داشتن شاهد منبع می‌تواند به {number_floor:.0%}/"
            f"{term_floor:.0%} برسد.",
            "### مسئله‌های دقیق تعمیر (JSON)\n" + issue_json,
            "### قرارداد خروجی\n"
            "فقط یک شیء JSON معتبر با همان schema پیش‌نویس برگردانید. هیچ بخش، عدد، اصطلاح، "
            "مرجع، دوز، تاریخ یا جملهٔ تازه‌ای که در شواهد نیست اضافه نکنید.",
            draft,
        )
    )


_SCRUB_SENTENCE = re.compile(r"(?<=[.!?؟…])\s+")
_SCRUB_LOCAL_CLAUSE = re.compile(
    r"(?<=[،,؛;:])\s+|\s+(?=(?:و|اما|ولی|بلکه|سپس|همچنین|and|but|then)\s+)",
    re.IGNORECASE,
)
_SCRUB_LEADING_CONNECTOR = re.compile(
    r"^(?:و|اما|ولی|بلکه|سپس|همچنین|and|but|then)\s+", re.IGNORECASE
)


def _scrub_occurrence_matches(
    occurrence: Signal,
    rejected: frozenset[Signal | str],
) -> bool:
    for item in rejected:
        if isinstance(item, Signal):
            if (
                item.kind == occurrence.kind
                and item.value == occurrence.value
                and (item.kind != "number" or item.unit == occurrence.unit)
            ):
                return True
        elif item == occurrence.value:
            # Compatibility for older callers that supplied a value-only set.
            return True
    return False


def _clause_has_source_support(
    clause: str, source_sentence_words: Sequence[frozenset[str]]
) -> bool:
    words = content_words(clause)
    if not words:
        return True
    if not source_sentence_words:
        return False
    return max(
        (len(words & source_words) / len(words) for source_words in source_sentence_words),
        default=0.0,
    ) >= MIN_CLAIM_SUPPORT


def _remove_local_spans(text: str, spans: Sequence[tuple[int, int]]) -> str:
    if not spans:
        return text
    chars = list(text)
    for start, end in sorted(set(spans), reverse=True):
        for index in range(max(0, start), min(len(chars), end)):
            if chars[index] not in "\r\n":
                chars[index] = " "
    cleaned = "".join(chars)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\(\s*\)|\[\s*\]", "", cleaned)
    cleaned = re.sub(r"\s+([،,؛;:])", r"\1", cleaned)
    cleaned = re.sub(r"([،,؛;:])\s*([،,؛;:])", r"\1", cleaned)
    return cleaned.strip()


def _scrub_text(
    text: str,
    *,
    fabricated_numbers: frozenset[Signal | str] = frozenset(),
    fabricated_terms: frozenset[Signal | str] = frozenset(),
    unsupported_claims: frozenset[str] = frozenset(),
    source: str = "",
) -> tuple[str, int]:
    """Remove only the unsupported local fact/claim; retain adjacent content.

    Numeric and term matchers now target exact occurrence spans (including
    Persian number words and units). Independent clauses are salvaged locally;
    only a high-risk medical clause is removed as a unit when it contains an
    unsupported assertion. Claim-level removal is separately checked against
    source clauses so one unsupported clause cannot erase a supported neighbor.
    """
    if not text or not (fabricated_numbers or fabricated_terms or unsupported_claims):
        return text, 0
    source_sentence_words = [
        content_words(sentence) for sentence in split_sentences(source)
    ]
    if not source_sentence_words and source:
        source_sentence_words = [content_words(source)]
    normalized_claims = {
        " ".join(normalize_for_compare(claim).split())
        for claim in unsupported_claims
        if claim.strip()
    }
    kept_sentences: list[str] = []
    removed = 0
    for sentence in _SCRUB_SENTENCE.split(text):
        stripped = sentence.strip()
        if not stripped:
            continue
        normalized_sentence = " ".join(normalize_for_compare(stripped).split())
        sentence_is_unsupported = any(
            claim and (normalized_sentence == claim or claim in normalized_sentence)
            for claim in normalized_claims
        )
        clauses = [part.strip() for part in _SCRUB_LOCAL_CLAUSE.split(stripped) if part.strip()]
        if not clauses:
            continue
        kept_clauses: list[str] = []
        prior_clause_removed = False
        for clause in clauses:
            if sentence_is_unsupported and source:
                if not _clause_has_source_support(clause, source_sentence_words):
                    removed += 1
                    prior_clause_removed = True
                    continue
            elif sentence_is_unsupported:
                removed += 1
                prior_clause_removed = True
                continue

            number_hits = [
                occurrence
                for occurrence in extract_number_occurrences(clause, mask=False)
                if _scrub_occurrence_matches(occurrence.signal, fabricated_numbers)
            ]
            term_hits = [
                occurrence
                for occurrence in extract_term_occurrences(clause)
                if _scrub_occurrence_matches(occurrence.signal, fabricated_terms)
            ]
            if (number_hits or term_hits) and classify_claim_risk(clause) == "high":
                # For dose/treatment/diagnosis/threshold assertions, keeping the
                # surrounding imperative or condition without its value can
                # itself be unsafe. The clause split protects neighboring facts.
                removed += 1
                prior_clause_removed = True
                continue
            spans = [
                (occurrence.start, occurrence.end)
                for occurrence in (*number_hits, *term_hits)
            ]
            cleaned = _remove_local_spans(clause, spans)
            removed += len(set(spans))
            if not cleaned:
                prior_clause_removed = True
                continue
            if prior_clause_removed:
                cleaned = _SCRUB_LEADING_CONNECTOR.sub("", cleaned).strip()
            kept_clauses.append(cleaned)
            prior_clause_removed = False
        if kept_clauses:
            # A removed clause can leave a separator hanging at the join point;
            # trim only that punctuation and preserve the remaining words.
            kept_clauses[-1] = kept_clauses[-1].rstrip(" ،,؛;:")
            sentence_result = " ".join(part for part in kept_clauses if part).strip()
            if sentence_result:
                kept_sentences.append(sentence_result)
    if removed == 0:
        return text, 0
    return " ".join(kept_sentences), removed


def scrub_unsupported_content(
    notes: StructuredNotes, report: NoteQualityReport, *, source: str = ""
) -> tuple[StructuredNotes, int]:
    """Deterministically remove source-disproved claims without gutting a draft.

    This is the final safe recovery after a targeted repair fails or cannot
    establish a replacement. It handles fabricated numbers, invented terms and
    prose claims, unlike the former number-only scrub.
    """
    fabricated_numbers = frozenset(
        signal for signal in report.audit.fabricated if signal.kind == "number"
    )
    fabricated_terms = frozenset(
        signal for signal in report.audit.fabricated if signal.kind in ("term", "url")
    )
    unsupported_claims = frozenset(
        normalize_for_compare(claim.claim)
        for claim in report.unsupported_claims
        if claim.claim.strip()
    )
    if not (fabricated_numbers or fabricated_terms or unsupported_claims):
        return notes, 0
    removed = 0

    def scrub(value: str) -> str:
        nonlocal removed
        cleaned, count = _scrub_text(
            value,
            fabricated_numbers=fabricated_numbers,
            fabricated_terms=fabricated_terms,
            unsupported_claims=unsupported_claims,
            source=source,
        )
        removed += count
        return cleaned

    def scrub_tuple(values_in: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(value for value in (scrub(item) for item in values_in) if value.strip())

    sections: list[NoteSection] = []
    for section_index, section in enumerate(notes.sections, start=1):
        definitions_list: list[NoteDefinition] = []
        for entry in section.definitions:
            cleaned_term = scrub(entry.term)
            cleaned_definition = scrub(entry.definition)
            if cleaned_term.strip() and cleaned_definition.strip():
                definitions_list.append(
                    replace(entry, term=cleaned_term, definition=cleaned_definition)
                )
        definitions = tuple(definitions_list)
        callouts_list: list[NoteCallout] = []
        for callout in section.callouts:
            cleaned_callout = scrub(callout.text)
            if cleaned_callout.strip():
                callouts_list.append(replace(callout, text=cleaned_callout))
        callouts = tuple(callouts_list)
        tables: list[NoteTable] = []
        for table in section.all_tables:
            headers = [scrub(header) for header in table.headers]
            if not all(header.strip() for header in headers):
                continue
            rows = [
                [scrub(cell) for cell in row]
                for row in table.rows
            ]
            rows = [row for row in rows if any(cell.strip() for cell in row)]
            if rows:
                tables.append(
                    replace(table, caption=scrub(table.caption), headers=headers, rows=rows)
                )
        cleaned = replace(
            section,
            heading=scrub(section.heading) or f"بخش {to_persian_digits(section_index)}",
            paragraphs=scrub_tuple(section.paragraphs),
            bullets=scrub_tuple(section.bullets),
            definitions=definitions,
            examples=scrub_tuple(section.examples),
            steps=scrub_tuple(section.steps),
            formulas=scrub_tuple(section.formulas),
            key_points=scrub_tuple(section.key_points),
            callouts=callouts,
            table=tables[0] if tables else None,
            tables=tuple(tables[1:]),
        )
        if cleaned.has_content:
            sections.append(cleaned)
    tips_list: list[PracticalTip] = []
    for tip in notes.practical_tips:
        cleaned_tip = scrub(tip.text)
        cleaned_basis = scrub(tip.basis)
        if cleaned_tip.strip() and cleaned_basis.strip():
            tips_list.append(replace(tip, text=cleaned_tip, basis=cleaned_basis))
    tips = tuple(tips_list)
    glossary_list: list[GlossaryEntry] = []
    for glossary_entry in notes.glossary:
        cleaned_glossary_term = scrub(glossary_entry.term)
        cleaned_glossary = scrub(glossary_entry.definition)
        if cleaned_glossary_term.strip() and cleaned_glossary.strip():
            glossary_list.append(
                replace(
                    glossary_entry,
                    term=cleaned_glossary_term,
                    definition=cleaned_glossary,
                )
            )
    glossary = tuple(glossary_list)
    practice_list: list[PracticeQuestion] = []
    for qa in notes.practice_questions:
        cleaned_q = scrub(qa.question)
        cleaned_a = scrub(qa.answer)
        if cleaned_q.strip():
            practice_list.append(replace(qa, question=cleaned_q, answer=cleaned_a))
    scrubbed = replace(
        notes,
        title=scrub(notes.title),
        subtitle=scrub(notes.subtitle),
        summary=scrub(notes.summary),
        sections=tuple(sections),
        key_points=scrub_tuple(notes.key_points),
        learning_objectives=scrub_tuple(notes.learning_objectives),
        review_questions=scrub_tuple(notes.review_questions),
        practice_questions=tuple(practice_list),
        common_mistakes=scrub_tuple(notes.common_mistakes),
        final_review=scrub_tuple(notes.final_review),
        practical_tips=tips,
        glossary=glossary,
        quality_state=QUALITY_DEGRADED,
    )
    if removed:
        logger.warning("note deterministic scrub removed=%d source-disproved span(s)", removed)
    return scrubbed, removed


def scrub_fabricated_numbers(
    notes: StructuredNotes, audit: SignalAudit
) -> tuple[StructuredNotes, int]:
    """Backward-compatible number-only scrub used by older call sites/tests."""
    report = NoteQualityReport(audit=audit, coverage=sentence_coverage("", notes))
    return scrub_unsupported_content(notes, report)

def _critical_issue_count(report: NoteQualityReport) -> int:
    return len(report.audit.fabricated) + len(report.unsupported_claims)


def _repair_priority(report: NoteQualityReport) -> tuple[int, int, int, int, int, int]:
    """Lexicographic quality: faithfulness dominates recall and presentation."""
    return (
        -_critical_issue_count(report),
        -len(report.audit.fabricated),
        -len(report.unsupported_claims),
        -len(report.audit.missing),
        int(round(report.audit.number_coverage * 10_000)),
        int(round(report.audit.term_coverage * 10_000)),
    )


def repair_improves(candidate: NoteQualityReport, current: NoteQualityReport) -> bool:
    """Legacy quality comparison retained for API compatibility.

    The live booklet repair loop does not call this helper; candidate acceptance
    is determined by targeted local validation followed by full re-verification.
    """
    current_critical = _critical_issue_count(current)
    candidate_critical = _critical_issue_count(candidate)
    if candidate_critical > current_critical:
        return False
    if candidate_critical < current_critical:
        return True
    if candidate.audit.fabricated or candidate.unsupported_claims:
        # No priority win, and a hard failure remains: do not swap a known bad
        # artifact for a differently bad one.
        return False
    if candidate.audit.number_coverage + 1e-9 < current.audit.number_coverage:
        return False
    if candidate.audit.term_coverage + 1e-9 < current.audit.term_coverage - 0.05:
        return False
    if candidate.coverage.ratio + 0.05 < current.coverage.ratio:
        return False
    return _repair_priority(candidate) > _repair_priority(current) or (
        candidate.coverage.ratio > current.coverage.ratio + 1e-9
    )







