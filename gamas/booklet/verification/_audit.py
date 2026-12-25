"""Deterministic booklet audit: section audits, booklet-level findings, ``_inspect`` and ``verify_booklet``.

Part of :mod:`gamas.booklet.verification`; import public names from there.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from ... import notes as n
from ...document_model import ContentPlan, NormalizedDocument, PlannedTopic
from ...textnorm import normalize_for_compare
from ..evidence import NoteQualityReport
from ._model import (
    VerificationReport,
    _CLINICAL_ACTION,
    _Check,
    _DATE,
    _Evidence,
    _Finding,
    _SEVERITY,
    _TEXT_FIELDS,
)
from ._evidence import (
    _AuditState,
    _SectionAudit,
    _Source,
    _has_literal,
    _is_measurement,
    _issue,
    _literal,
    _matches,
    _present_dimensions,
    _section_evidence,
    _signals,
)

if TYPE_CHECKING:
    from ...document_model import ContentPlan, NormalizedDocument


def _booklet_structure_findings(notes: n.StructuredNotes, state: _AuditState) -> None:
    """Check booklet-level structural invariants."""
    state.structural(
        bool(notes.title.strip()) and normalize_for_compare(notes.title) not in n._GENERIC_BOOKLET_TITLES,
        _issue("missing_title", "high", "Booklet title is empty or a placeholder."),
    )
    state.structural(bool(notes.sections), _issue("empty_booklet", "critical", "Booklet has no sections."))
    state.structural(any(item.strip() for item in notes.final_review),
                     _issue("missing_final_review", "medium", "Final review is empty."))
    for violation in n.booklet_output_violations(notes):
        state.structural(
            False,
            _issue(violation, "high", "Booklet contains source metadata instead of instructional structure."),
        )


def _section_shape_ok(section: n.NoteSection) -> bool:
    """True when every table row has exactly one value per header."""
    return all(
        all(len(row) == len(table.headers) for row in table.rows) and table.headers and table.rows
        for table in section.all_tables
    )


def _has_bad_references(
    section: n.NoteSection,
    *,
    topic: PlannedTopic | None,
    source: _Source,
    scope: _Evidence,
) -> bool:
    """True when a source/hierarchy reference cannot be resolved."""
    return (
        any(ref not in source.blocks for ref in section.source_block_ids)
        or bool(section.topic_id and (topic is None or not section.source_block_ids))
        or bool(topic and section.parent_topic_id != topic.parent_id)
        or bool(topic and section.source_block_ids and not (set(section.source_block_ids) & set(topic.unit_ids)))
        or any(not source.valid_locator(locator, scope) for locator in section.source_locators)
    )


def _record_terminology_aliases(
    section: n.NoteSection, aliases: dict[tuple[str, str], str], here: Callable[..., _Finding]
) -> list[_Finding]:
    """Flag a term that carries different English equivalents in one topic."""
    findings: list[_Finding] = []
    for definition in section.definitions:
        if not definition.term_en:
            continue
        key_term = (section.topic_id, _literal(definition.term))
        spelling = _literal(definition.term_en)
        other = aliases.setdefault(key_term, spelling)
        if other != spelling:
            findings.append(here(
                "terminology_inconsistency", "medium",
                "The same term has different English equivalents in the same topic.",
            ))
    return findings


def _section_content_key(section: n.NoteSection, scope: _Evidence) -> tuple:
    """Identity of a section's evidence-bound payload, ignoring locators."""
    payload = n.section_payload(section)
    payload.pop("source_locators", None)
    return (section.topic_id, scope.refs, json.dumps(payload, sort_keys=True, ensure_ascii=False))


def _audit_section(
    index: int,
    section: n.NoteSection,
    *,
    source: _Source,
    audit: _SectionAudit,
    semantic: bool,
    strict: bool,
) -> None:
    """Run every per-section structural and evidence check."""
    state, topics = audit.state, audit.topics
    scope = source.scope(section)

    def here(code: str, severity: str, desc: str, field: str = "") -> _Finding:
        return _issue(code, severity, desc, section=section, index=index, field=field, evidence=scope)

    has_content = bool(n.section_plain_text(replace(section, heading="")).strip())
    state.structural(bool(section.heading.strip()),
                     here("empty_heading", "medium", "Section heading is empty.", "heading"))
    state.structural(has_content, here("empty_section", "high", "Section has no educational content."))
    state.structural(not any(not value.strip() for field in _TEXT_FIELDS for value in getattr(section, field)),
                     here("empty_field", "low", "A supplied content item is blank."))
    state.structural(
        all(len(set(getattr(section, field))) == len(getattr(section, field))
            for field in ("paragraphs", "bullets")),
        here("duplicate_content", "low", "An educational item is repeated verbatim within a section."),
    )
    state.structural(_section_shape_ok(section),
                     here("invalid_table_shape", "medium", "Table rows do not match their columns."))
    topic = source.topics.get(section.topic_id)
    if has_content:
        if topic:
            topics[topic.id].append((index, section))
        if section.source_block_ids:
            sec_blocks = set(section.source_block_ids)
            for candidate_topic in source.topics.values():
                if candidate_topic.id != section.topic_id and (sec_blocks & set(candidate_topic.unit_ids)):
                    topics[candidate_topic.id].append((index, section))
    state.structural(
        not _has_bad_references(section, topic=topic, source=source, scope=scope),
        here("broken_reference", "high", "A source or hierarchy reference cannot be resolved."),
    )
    state.structural(not section.section_id or section.section_id not in audit.section_ids,
                     here("duplicate_identifier", "high", "Section identifier is already in use."))
    if section.section_id:
        audit.section_ids.add(section.section_id)
    if has_content:
        key = _section_content_key(section, scope)
        state.structural(key not in audit.seen_content,
                         here("duplicate_section", "medium",
                              "An identical section with the same evidence already exists."))
        audit.seen_content.add(key)
    state.findings.extend(_record_terminology_aliases(section, audit.aliases, here))
    local, total, good = _section_evidence(
        section, index, scope, semantic=semantic, deep_tables=strict, strict=strict, memo=audit.scope_facts
    )
    state.findings.extend(local)
    state.evidence_total += total
    state.evidence_good += good


def _topic_order_findings(
    topics: dict[str, list[tuple[int, n.NoteSection]]], source: _Source, state: _AuditState
) -> None:
    """Flag a topic that precedes one of its planned prerequisites."""
    for topic_id, entries in topics.items():
        topic = source.topics[topic_id]
        index, section = entries[0]
        entry_indices = {idx for idx, _ in entries}
        dependencies = (*topic.depends_on, topic.parent_id)
        if any(
            dep
            and dep in topics
            and topics[dep][-1][0] > index
            and {idx for idx, _ in topics[dep]} != entry_indices
            for dep in dependencies
        ):
            state.structural(
                False,
                _issue("topic_order", "medium", "A topic precedes its planned prerequisite.",
                       section=section, index=index, evidence=source.scope(section)),
            )


def _merge_conflict_findings(notes: n.StructuredNotes, state: _AuditState) -> None:
    """Flag structurally conflicting merge identifiers."""
    for conflict in notes.merge_conflicts:
        if conflict.kind in ("section_id", "topic_parent"):
            state.structural(
                False,
                _issue("identifier_conflict", "high", "The merge detected conflicting structure identifiers."),
            )


def _missing_dimension_findings(
    topic: PlannedTopic,
    present: list[tuple[int, n.NoteSection]],
    source: _Source,
    state: _AuditState,
) -> None:
    """Flag planned dimensions that the topic's sections do not present."""
    dimensions, text = _present_dimensions([section for _, section in present])
    # Topic-level omissions belong to the node with the closest evidence;
    # choose by block ownership when locating an individual missing fact.
    for dimension in topic.required_dimensions:
        state.coverage_total += 1
        if dimension in dimensions:
            state.coverage_good += 1
        else:
            index, section = present[0]
            state.findings.append(_issue(
                "missing_dimension", "medium", f"The planned {dimension} dimension is not present.",
                topic=topic, section=section, index=index, evidence=source.by_topic[topic.id], field=dimension,
            ))


def _missing_number_findings(
    topic: PlannedTopic,
    present: list[tuple[int, n.NoteSection]],
    text: str,
    source: _Source,
    state: _AuditState,
) -> None:
    """Flag explicitly planned values that are absent from their topic."""
    scope = source.by_topic[topic.id]
    note_signals = _signals(text)
    for label in topic.important_numbers:
        signals = _signals(label)
        if not signals:
            continue  # a planner-only literal the evidence parser cannot classify
        state.coverage_total += 1
        if all(any(_matches(check, candidate) for candidate in note_signals) for check in signals):
            state.coverage_good += 1
            continue
        relevant = [ref for ref in scope.refs if signals & _signals(source.blocks[ref].text)]
        index, section = next(
            ((idx, sec) for idx, sec in present if signals & _signals(source.scope(sec).text)), present[0]
        )
        state.findings.append(_issue(
            "missing_date" if any(_DATE.fullmatch(s.value) for s in signals) else "missing_number",
            "high", "An explicitly planned value is absent from its topic.", topic=topic,
            section=section, index=index,
            evidence=source.evidence(relevant) if relevant else scope, excerpt=label,
        ))


def _missing_term_findings(
    topic: PlannedTopic,
    present: list[tuple[int, n.NoteSection]],
    text: str,
    source: _Source,
    state: _AuditState,
) -> None:
    """Flag planned terms that are absent by their source spelling."""
    folded = _literal(text)
    scope = source.by_topic[topic.id]
    for term in topic.critical_terms:
        state.coverage_total += 1
        if _has_literal(folded, _literal(term)):
            state.coverage_good += 1
            continue
        index, section = present[0]
        state.findings.append(_issue(
            "missing_term", "medium", "A planned term is not present by its source spelling.",
            topic=topic, section=section, index=index, evidence=scope, excerpt=term,
        ))


def _topic_coverage_findings(
    topics: dict[str, list[tuple[int, n.NoteSection]]], source: _Source, state: _AuditState
) -> None:
    """Check every planned topic for presence, dimensions, values and terms."""
    for topic in source.topics.values():
        scope = source.by_topic[topic.id]
        present = topics.get(topic.id, [])
        state.coverage_total += 1
        if not present:
            state.findings.append(_issue(
                "missing_topic", "high", "A planned topic has no educational section.",
                topic=topic, evidence=scope,
            ))
            continue
        state.coverage_good += 1
        _missing_dimension_findings(topic, present, source, state)
        _, text = _present_dimensions([section for _, section in present])
        _missing_number_findings(topic, present, text, source, state)
        _missing_term_findings(topic, present, text, source, state)


def _source_block_findings(notes: n.StructuredNotes, source: _Source, state: _AuditState) -> None:
    """Flag source blocks that no section references."""
    # A topic can span several source blocks. Merely finding a section with
    # its topic ID does not establish that every block is even referenced.
    # This is a provenance check, not proof that every fact was retained.
    referenced = {
        ref for section in notes.sections
        if n.section_plain_text(replace(section, heading="")).strip()
        for ref in section.source_block_ids if ref in source.blocks
    }
    owners = {ref: topic for topic in reversed(tuple(source.topics.values())) for ref in topic.unit_ids}
    for ref, block in source.blocks.items():
        if not block.text.strip():
            continue
        state.coverage_total += 1
        if ref in referenced:
            state.coverage_good += 1
            continue
        state.findings.append(_issue(
            "missing_source_block", "high", "A source block has no educational section reference.",
            topic=owners.get(ref), evidence=source.evidence((ref,)),
        ))


def _fabrication_findings(
    notes: n.StructuredNotes, audit: NoteQualityReport, source: _Source, state: _AuditState, *, strict: bool
) -> None:
    """Surface global non-lexical facts that no section supports."""
    # Keep global non-lexical facts outside sections visible too; do not use
    # lexical-recall percentages as pass/fail cutoffs.
    for signal in audit.audit.fabricated:
        if not strict and not _is_measurement(signal):
            continue
        section_index, field, current = n._signal_occurrence(notes, signal)
        if signal.kind == "number" and section_index >= 0 and any(
            f.index == section_index
            and f.issue.code in ("number_mismatch", "unit_mismatch", "date_mismatch")
            for f in state.findings
        ):
            continue
        located = notes.sections[section_index] if section_index >= 0 else None
        state.findings.append(_issue(
            "unsupported_term" if signal.kind != "number" else
            "date_mismatch" if _DATE.fullmatch(signal.value) else "number_mismatch",
            "critical", "A stated fact does not occur in the source.", section=located,
            index=section_index if located is not None else None,
            evidence=source.scope(located) if located is not None else None, field=field,
            assertion=current or signal.label,
        ))
        state.evidence_total += 1


def _claim_findings(
    notes: n.StructuredNotes, audit: NoteQualityReport, source: _Source, state: _AuditState, *, strict: bool
) -> None:
    """Surface asserted statements without a sufficient source anchor."""
    for claim in audit.unsupported_claims:
        located = notes.sections[claim.section_index] if claim.section_index >= 0 else None
        high_risk = claim.risk == "high" and bool(_CLINICAL_ACTION.search(claim.claim))
        severity = "critical" if strict or high_risk else "medium"
        state.findings.append(_issue(
            "unsupported_claim", severity, "An asserted statement has no sufficient source anchor.",
            section=located, index=claim.section_index if located is not None else None,
            evidence=source.scope(located) if located is not None else None,
            field=re.sub(r"^sections\[\d+\]\.", "", claim.field), assertion=claim.claim,
        ))
        state.evidence_total += 1


def _inspect(notes: n.StructuredNotes, source: _Source, *, strict: bool = True,
             semantic: bool = True, measure: bool = True) -> _Check:
    _, audit = n.gate_notes(notes, source.text, strict=False)
    state = _AuditState(findings=[])
    _booklet_structure_findings(notes, state)

    shared = _SectionAudit(
        state=state,
        topics=defaultdict(list),
        scope_facts={},
        seen_content=set(),
        section_ids=set(),
        aliases={},
    )
    for index, section in enumerate(notes.sections):
        _audit_section(index, section, source=source, audit=shared, semantic=semantic, strict=strict)

    _topic_order_findings(shared.topics, source, state)
    _merge_conflict_findings(notes, state)
    _topic_coverage_findings(shared.topics, source, state)
    _source_block_findings(notes, source, state)
    _fabrication_findings(notes, audit, source, state, strict=strict)
    _claim_findings(notes, audit, source, state, strict=strict)
    state.findings.sort(key=lambda finding: _SEVERITY[finding.issue.severity])

    # Scores are ratios of explicit checks. With no plan, the existing
    # sentence-coverage estimate remains diagnostic only (not a cutoff).
    def ratio(good: int, total: int) -> float:
        return good / total if total else 1.0

    coverage = ratio(state.coverage_good, state.coverage_total)
    if measure and not state.coverage_total:
        coverage = n.assess_completeness(source.text, notes).coverage
    issues = [finding.issue for finding in state.findings]
    return _Check(
        VerificationReport(
            not issues, issues, coverage,
            ratio(state.structural_good, state.structural_total),
            ratio(state.evidence_good, state.evidence_total),
        ),
        state.findings, audit, state.evidence_total, state.evidence_good,
    )



def verify_booklet(notes: n.StructuredNotes, document: NormalizedDocument, plan: ContentPlan,
                   *, strict: bool = True) -> VerificationReport:
    """Inspect an artifact without editing it or contacting any provider."""
    plan.validate(document)
    return _inspect(notes, _Source(document, plan), strict=strict).report


