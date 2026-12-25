"""Evidence matching: signals, literals, sentence index, scope facts, claim scans and per-section evidence.

Part of :mod:`gamas.booklet.verification`; import public names from there.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from ... import notes as n
from ...document_model import PLAN_SCHEMA_VERSION, ContentPlan, NormalizedDocument, PlannedTopic
from ...semantic_segments import build_semantic_topics
from ...textnorm import normalize_for_compare
from ...transcript import sentence_spans
from ..evidence import (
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
from .. import verification as _facade
from ._model import (
    VerificationIssue,
    _CLINICAL_ACTION,
    _DATE,
    _Evidence,
    _Finding,
    _GENERATED_RANGE,
    _SEMANTIC_RELATION,
    _TEXT_FIELDS,
)

if TYPE_CHECKING:
    from ...document_model import ContentPlan, NormalizedDocument


class _Source:
    def __init__(self, document: NormalizedDocument, plan: ContentPlan) -> None:
        self.text = document.text
        self.topics = {topic.id: topic for topic in plan.topics}
        if document.source_type == "pptx" and plan.schema_version == PLAN_SCHEMA_VERSION:
            # Match the mapper's removal of a presentation-only wrapper.
            self.topics = {unit.topic_id: replace(self.topics[unit.topic_id], parent_id=unit.parent_id,
                                                 unit_ids=unit.source_range.block_ids)
                           for unit in build_semantic_topics(document, plan)}
        self.blocks = {block.id: block for block in document.source_blocks}
        self.ordered_refs = tuple(self.blocks)
        self.starts = tuple(block.start_offset for block in self.blocks.values())
        self.ends = tuple(block.end_offset for block in self.blocks.values())
        self.locators = {unit.unit_id: normalize_for_compare(unit.locator.strip("[]"))
                         for unit in document.units if unit.locator}
        for block in self.blocks.values():
            if block.id not in self.locators:
                for label in n._SECTION_LOCATOR_LINE.findall(block.text):
                    self.locators[block.id] = normalize_for_compare(label)
        self.all_locators = set(self.locators.values())
        self.by_topic = {topic.id: self.evidence(topic.unit_ids) for topic in self.topics.values()}

    def evidence(self, refs: Sequence[str]) -> _Evidence:
        selected = sorted({ref for ref in refs if ref in self.blocks}, key=lambda ref: self.blocks[ref].start_offset)
        return _Evidence(tuple(selected), "\n".join(self.blocks[ref].text for ref in selected))

    def valid_locator(self, label: str, scope: _Evidence) -> bool:
        name = normalize_for_compare(label.strip("[]"))
        if scope.refs and name in {self.locators.get(ref) for ref in scope.refs}:
            return True
        if not scope.refs and name in self.all_locators:
            return True
        return _has_literal(_literal(scope.text), _literal(label.strip("[]")))

    def scope(self, section: n.NoteSection) -> _Evidence:
        refs = self.evidence(section.source_block_ids)
        if refs.refs:
            # The writer ID identifies its exact owned interval even when
            # subdivision leaves share the same physical source block. A
            # synthesis comparison may legitimately union disjoint refs, in
            # which case the section is checked against their combined scope.
            match = _GENERATED_RANGE.fullmatch(section.section_id)
            if match and match[1] == section.topic_id:
                start, end = int(match[2]), int(match[3])
                if 0 <= start < end <= len(self.text):
                    owned = self.ordered_refs[bisect_right(self.ends, start):bisect_left(self.starts, end)]
                    if owned == refs.refs:
                        return _Evidence(refs.refs, self.text[start:end])
            return refs
        if section.topic_id in self.by_topic:
            return self.by_topic[section.topic_id]
        return _Evidence((), self.text)


def _section_id(section: n.NoteSection, index: int) -> str:
    return section.section_id or f"section:{index + 1}"


def _issue(code: str, severity: str, description: str, *, section: n.NoteSection | None = None,
           index: int | None = None, topic: PlannedTopic | None = None, evidence: _Evidence | None = None,
           field: str = "", assertion: str = "", excerpt: str = "") -> _Finding:
    refs = list(evidence.refs) if evidence else []
    return _Finding(VerificationIssue(code, severity, topic.id if topic else section.topic_id or None if section else None,
                                     _section_id(section, index) if section is not None and index is not None else None,
                                     description, refs), index, field, assertion, excerpt)


def _occurrences(text: str) -> tuple[SignalOccurrence, ...]:
    """Reuse the evidence parser and retain a signed measurement's polarity."""
    occurrences = []
    for item in extract_number_occurrences(text):
        start = item.start
        if (start and text[start - 1] in "+-−" and not _DATE.fullmatch(item.signal.value)
                and (start < 2 or not text[start - 2].isalnum())):
            sign = "-" if text[start - 1] in "-−" and item.signal.value != "0" else ""
            item = replace(item, start=start - 1, signal=replace(item.signal, value=sign + item.signal.value))
        occurrences.append(item)
    return tuple(occurrences)


def _signals(text: str) -> set[Signal]:
    return {occurrence.signal for occurrence in _occurrences(text)}


def _is_measurement(signal: Signal) -> bool:
    return signal.kind == "number" and (bool(signal.unit) or _DATE.fullmatch(signal.value) is not None)


def _matches(signal: Signal, candidate: Signal) -> bool:
    if signal.value != candidate.value:
        return False
    if signal.unit == candidate.unit:
        return True
    if signal.unit and candidate.unit:
        return units_compatible(signal.unit, candidate.unit)
    return False


def _literal(text: str) -> str:
    # Trim sentence punctuation only; do not drop minus signs or negations.
    return " ".join(normalize_for_compare(text).strip(" .،؛,:!؟?").split())


def _has_literal(haystack: str, needle: str) -> bool:
    return bool(needle) and re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", haystack) is not None


def _sentences(text: str) -> tuple[str, ...]:
    # No minimum prose length: even a short unit, date or table cell counts.
    return tuple(line[start:end].strip() for line in text.splitlines()
                 for start, end in sentence_spans(line) if line[start:end].strip())


def _number_template(text: str) -> tuple[str, tuple[Signal, ...]]:
    spans = _occurrences(text)
    parts: list[str] = []
    start = 0
    for span in spans:
        parts.extend((text[start:span.start], " # "))
        start = span.end
    parts.append(text[start:])
    return _literal("".join(parts)), tuple(span.signal for span in spans)


def _text_items(section: n.NoteSection):
    for field in _TEXT_FIELDS:
        for i, value in enumerate(getattr(section, field)):
            yield f"{field}[{i}]", value
    for i, definition in enumerate(section.definitions):
        yield f"definitions[{i}]", f"{definition.term}: {definition.definition}"
    for i, callout in enumerate(section.callouts):
        yield f"callouts[{i}]", callout.text
    for i, table in enumerate(section.all_tables):
        yield f"tables[{i}].caption", table.caption
        for j, row in enumerate(table.rows):
            yield f"tables[{i}].rows[{j}]", " | ".join(row)


class _SentenceIndex:
    """Source sentences with their content words folded once.

    ``_section_evidence`` asked ``_closest`` for every claim against the same
    sentence list, so an 80-section booklet re-tokenized the whole evidence
    scope hundreds of times (O(claims × sentences) tokenization). Folding each
    sentence once keeps every candidate word set, and the ordering is fixed at
    construction, so the chosen sentence is bit-identical.
    """

    __slots__ = ("sentences", "words")

    def __init__(self, sentences: Sequence[str]) -> None:
        self.sentences = tuple(sentences)
        self.words = tuple(content_words(text) for text in self.sentences)

    def closest(self, assertion: str) -> str:
        words = content_words(assertion)
        if not words:
            return ""
        # The original scan scored candidates by the *same* folded word sets and
        # kept the first best one; only the fold count changes here.
        best = ""
        best_shared = 0
        for sentence, sentence_words in zip(self.sentences, self.words, strict=True):
            shared = len(words & sentence_words)
            if shared > best_shared:
                best, best_shared = sentence, shared
        return best


def _closest(assertion: str, sentences: Sequence[str]) -> str:
    return _SentenceIndex(sentences).closest(assertion)


_MARKDOWN_TABLE_ALIGNMENT = re.compile(r":?-{3,}:?")


def _verbatim_table_fields(tables: Sequence[n.NoteTable], text: str) -> set[str]:
    """Resolve exact cell/column matches without mistaking Markdown pipes for prose.

    Require a header and alignment row, and keep cell order and header identity.
    If the owned range lacks that context, leave the row to the ordinary checks.
    """
    if not tables or "|" not in text:
        return set()

    def cells(line: str) -> tuple[str, ...]:
        trimmed = line.strip()
        if not (trimmed.startswith("|") and trimmed.endswith("|")) or r"\|" in trimmed:
            return ()
        return tuple(_literal(cell) for cell in trimmed[1:-1].split("|"))

    source_rows: dict[tuple[str, ...], set[tuple[str, ...]]] = defaultdict(set)
    headers: tuple[str, ...] = ()
    previous: tuple[str, ...] = ()
    for line in text.splitlines():
        row = cells(line)
        if len(row) >= 2 and len(previous) == len(row) and all(_MARKDOWN_TABLE_ALIGNMENT.fullmatch(cell) for cell in row):
            headers = previous
        elif headers and len(row) == len(headers):
            source_rows[headers].add(row)
        else:
            headers = ()
        previous = row
    return {
        f"tables[{i}].rows[{j}]"
        for i, table in enumerate(tables)
        for j, row in enumerate(table.rows)
        if tuple(_literal(cell) for cell in row) in source_rows.get(tuple(_literal(cell) for cell in table.headers), ())
    }


@dataclass(frozen=True, slots=True)
class _ScopeFacts:
    """One evidence scope, analysed once.

    A cited section and its neighbours can share the same source span, and the
    analysis below (signals, sentences, templates, literal sentences) depends
    only on that text, so the per-section analysis was repeated for every
    neighbour of the same span. The memo in ``_inspect`` hands one analysis to
    every section that owns the identical scope text.
    """

    source_signals: set[Signal]
    source_word_values: frozenset[str]
    sentences: tuple[str, ...]
    sentence_index: _SentenceIndex
    literal_sentences: set[str]
    templates: dict[str, list[tuple[Signal, ...]]]


def _scope_facts(text: str) -> _ScopeFacts:
    sentences = tuple(_sentences(text))
    templates: dict[str, list[tuple[Signal, ...]]] = defaultdict(list)
    for source_sentence in sentences:
        template, signals = _number_template(source_sentence)
        if signals:
            templates[template].append(signals)
    return _ScopeFacts(
        source_signals=_signals(text),
        source_word_values=extract_number_word_values(text),
        sentences=sentences,
        sentence_index=_SentenceIndex(sentences),
        literal_sentences={_literal(sentence) for sentence in sentences},
        templates=templates,
    )


@dataclass(slots=True)
class _EvidenceScan:
    """Shared facts and running tally for one section's evidence scan."""

    section: n.NoteSection
    index: int
    scope: _Evidence
    facts: _ScopeFacts
    exact_table_fields: set[str]
    strict: bool
    result: list[_Finding]
    checked: int = 0
    passed: int = 0


def _claim_is_direct(claim: str, field: str, scan: _EvidenceScan) -> bool:
    """True when the claim is a verbatim quote of its own source evidence."""
    return field in scan.exact_table_fields or _literal(claim) in scan.facts.literal_sentences


def _signal_candidates(signal, claim: str, scan: _EvidenceScan) -> list:
    """Source signals comparable to ``signal``: same template slot, else all."""
    template, in_order = _number_template(claim)
    in_order = tuple(in_order)
    matches = scan.facts.templates.get(template, [])
    parallel = [
        sequence[position]
        for sequence in matches
        if len(sequence) == len(in_order)
        for position, ordered in enumerate(in_order)
        if ordered == signal and position < len(sequence)
    ]
    return parallel or sorted(scan.facts.source_signals, key=lambda sig: sig.label)


def _has_contextual_support(claim: str, scan: _EvidenceScan) -> bool:
    """True when some source sequence repeats the claim's value order exactly."""
    template, in_order = _number_template(claim)
    in_order = tuple(in_order)
    return any(
        len(sequence) == len(in_order)
        and all(_matches(left, right) for left, right in zip(in_order, sequence, strict=True))
        for sequence in scan.facts.templates.get(template, [])
    )


def _signal_supported(signal, relevant: list, scan: _EvidenceScan, *, high_risk: bool) -> bool:
    """True when the evidence backs ``signal`` under strict or direct rules."""
    if any(_matches(signal, source_signal) for source_signal in relevant):
        return True
    # Direct mode tolerates a bare word value that the source spells out.
    return (
        not scan.strict
        and not signal.unit
        and not _DATE.fullmatch(signal.value)
        and not high_risk
        and signal.value in scan.facts.source_word_values
    )


def _mismatch_code(signal, relevant: list) -> str:
    """Classify an unsupported signal as unit, date or number mismatch."""
    same_value = [sig for sig in relevant if sig.value == signal.value]
    if same_value and any(sig.unit != signal.unit for sig in same_value):
        return "unit_mismatch"
    if _DATE.fullmatch(signal.value):
        return "date_mismatch"
    return "number_mismatch"


def _signal_mismatch_finding(
    signal, claim: str, field: str, scan: _EvidenceScan, relevant: list, *, high_risk: bool
) -> _Finding:
    """Build the finding for a stated value that the evidence does not back."""
    code = _mismatch_code(signal, relevant)
    is_hard = scan.strict or code == "unit_mismatch" or _is_measurement(signal) or high_risk
    return _issue(
        code, "critical" if is_hard else "medium",
        "A stated measurement or date does not match the local source evidence.",
        section=scan.section, index=scan.index, evidence=scan.scope, field=field,
        assertion=claim, excerpt=scan.facts.sentence_index.closest(claim),
    )


def _semantic_finding(
    claim: str, field: str, scan: _EvidenceScan, *, clinical: bool, numbers: bool
) -> _Finding | None:
    """Build the finding for an ambiguous claim that needs interpretation."""
    closest = scan.facts.sentence_index.closest(claim)
    if not closest or len(content_words(claim)) < 2:
        return None
    return _issue(
        "semantic_unverified", "high" if clinical or numbers else "medium",
        "A claim-to-source relationship requires interpretation (not verified by matching words).",
        section=scan.section, index=scan.index, evidence=scan.scope, field=field,
        assertion=claim, excerpt=closest,
    )


def _table_findings(scan: _EvidenceScan, text: str) -> list[_Finding]:
    """Flag tables whose cells the section evidence cannot support."""
    findings: list[_Finding] = []
    for position, table in enumerate(scan.section.all_tables):
        field = f"tables[{position}]"
        verdict = validate_table(table, text)
        if verdict.accepted or any(item.field.startswith(field) for item in scan.result):
            continue
        findings.append(_issue(
            "unsupported_table", "critical" if verdict.numeric_failed else "medium",
            "A table contains values or cells without sufficient source evidence.",
            section=scan.section, index=scan.index, evidence=scan.scope, field=field,
        ))
    return findings


def _scan_signals(claim: str, field: str, scan: _EvidenceScan) -> None:
    """Check every stated number/date in a claim against the evidence."""
    for signal in sorted(_signals(claim), key=lambda sig: sig.label):
        high_risk = classify_claim_risk(claim) == "high"
        scan.checked += 1
        relevant = _signal_candidates(signal, claim, scan)
        if _signal_supported(signal, relevant, scan, high_risk=high_risk):
            scan.passed += 1
            continue
        scan.result.append(_signal_mismatch_finding(
            signal, claim, field, scan, relevant, high_risk=high_risk
        ))


def _needs_semantic(claim: str, field: str) -> tuple[bool, bool]:
    """Return (clinical, technical) risk flags that route a claim to the model."""
    numbers = bool(_signals(claim))
    clinical = classify_claim_risk(claim) == "high" and bool(numbers or _CLINICAL_ACTION.search(claim))
    technical = (
        bool(numbers or _SEMANTIC_RELATION.search(claim))
        or field.startswith(("definitions[", "steps["))
    )
    return clinical, technical


def _already_flagged(claim: str, field: str, scan: _EvidenceScan) -> bool:
    """True when this exact claim already produced a finding in this field."""
    return any(issue.field == field and issue.assertion == claim for issue in scan.result)


def _scan_claim(claim: str, field: str, scan: _EvidenceScan, *, semantic: bool) -> None:
    """Check one claim against the evidence, recording findings and tallies."""
    numbers = _signals(claim)
    direct = _claim_is_direct(claim, field, scan)
    if numbers and not direct:
        _scan_signals(claim, field, scan)
    elif direct:
        scan.checked += 1
        scan.passed += 1
        return
    contextual_support = _has_contextual_support(claim, scan) if numbers else False
    # Exact text and deterministic failures do not need a provider.
    clinical, technical = _needs_semantic(claim, field)
    if not (semantic and not contextual_support and (clinical or technical)):
        return
    if _already_flagged(claim, field, scan):
        return
    finding = _semantic_finding(claim, field, scan, clinical=clinical, numbers=bool(numbers))
    if finding is not None:
        scan.checked += 1
        scan.result.append(finding)


def _section_evidence(section: n.NoteSection, index: int, scope: _Evidence, *, semantic: bool, deep_tables: bool,
                      strict: bool = True, memo: dict[str, _ScopeFacts] | None = None) -> tuple[list[_Finding], int, int]:
    """Hard signal checks are local; only ambiguous claims need reasoning."""
    text = n.instructional_source_text(scope.text)
    facts = memo.get(scope.text) if memo is not None else None
    if facts is None:
        facts = _facade._scope_facts(text)
        if memo is not None:
            memo[scope.text] = facts
    scan = _EvidenceScan(
        section=section, index=index, scope=scope, facts=facts,
        exact_table_fields=_verbatim_table_fields(section.all_tables, text),
        strict=strict, result=[],
    )
    for field, item in _text_items(section):
        for claim in _sentences(item):
            _scan_claim(claim, field, scan, semantic=semantic)
    if deep_tables:
        table_findings = _table_findings(scan, text)
        scan.checked += len(table_findings)
        scan.result.extend(table_findings)
    return scan.result, scan.checked, scan.passed



def _present_dimensions(sections: Sequence[n.NoteSection]) -> tuple[set[str], str]:
    text = "\n".join(n.section_plain_text(section) for section in sections)
    # Use the same detectors as the plan, plus explicit structured fields.
    from ...document_model import SourceBlock
    _, _, _, dimensions = planning_signals((SourceBlock("verification", "text", text, 0, len(text)),))
    present = set(dimensions)
    if any(s.definitions for s in sections):
        present.update(("definitions", "terminology"))
    if any(s.formulas for s in sections):
        present.add("formulas")
    if any(c.kind in ("هشدار", "نکته") for s in sections for c in s.callouts):
        present.add("exam_pitfalls")
    if any(s.examples for s in sections) or any(s.all_tables for s in sections):
        present.add("examples_comparisons")
    return present, text


@dataclass(slots=True)
class _AuditState:
    """Accumulator shared by the verification passes."""

    findings: list[_Finding]
    structural_total: int = 0
    structural_good: int = 0
    evidence_total: int = 0
    evidence_good: int = 0
    coverage_total: int = 0
    coverage_good: int = 0

    def structural(self, ok: bool, finding: _Finding) -> None:
        self.structural_total += 1
        self.structural_good += ok
        if not ok:
            self.findings.append(finding)


@dataclass(slots=True)
class _SectionAudit:
    """Booklet-wide facts collected while auditing individual sections."""

    state: _AuditState
    topics: dict[str, list[tuple[int, n.NoteSection]]]
    scope_facts: dict[str, _ScopeFacts]
    seen_content: set[tuple]
    section_ids: set[str]
    aliases: dict[tuple[str, str], str]


