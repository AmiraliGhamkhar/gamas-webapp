"""Semantic verification: is every prose claim supported by the source?

:func:`prose_claim_evidence` verifies individual prose claims against source
sentences and reports the unsupported ones with their best source span.
:func:`classify_claim_risk` scores a claim so risky wording can be routed to
the (paid) semantic verification route first.
"""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Collection
from typing import Iterator, Sequence

from ...textnorm import normalize_for_compare, polarity_contradicts
from .signals import (
    Signal,
    _comparison_phrase,
    _payload_of,
    _phrase_contains,
    content_words,
    extract_number_occurrences,
    split_sentences,
    units_compatible,
)
from .source_evidence import SourceEvidenceIndex, build_source_index

def evidence_windows(
    source: str,
    signals: Sequence[Signal],
    *,
    radius: int = 160,
    source_index: SourceEvidenceIndex | None = None,
) -> tuple[tuple[Signal, str], ...]:
    """The source window in which each signal occurs.

    Used by the repair pass: the model receives the fact it lost and the exact
    text it came from, so restoring it is copying, not inventing.
    """
    if not signals or not source:
        return ()
    idx = source_index if source_index is not None else build_source_index(source)
    source_numbers = extract_number_occurrences(source)
    source_lower = source.casefold()
    windows: list[tuple[Signal, str]] = []
    for signal in signals:
        if signal.kind == "number":
            occurrence = next(
                (
                    item for item in source_numbers
                    if item.signal.value == signal.value
                    and units_compatible(item.signal.unit, signal.unit)
                ),
                None,
            )
            if occurrence is None:
                continue
            index, end_index = occurrence.start, occurrence.end
        else:
            index = source_lower.find(signal.value.casefold())
            if index < 0:
                # Persian aliases are not signal terms themselves, but keep the
                # cached normalized text as a fallback for legacy callers.
                index = idx.masked_folded_lower.find(signal.value.casefold())
                if index < 0:
                    continue
                end_index = index + len(signal.value)
            else:
                end_index = index + len(signal.value)
        start = max(0, index - radius)
        end = min(len(source), end_index + radius)
        windows.append((signal, " ".join(source[start:end].split()).strip()))
    return tuple(windows)

MIN_CLAIM_WORDS = 6

MIN_CLAIM_SUPPORT = 0.2

_HIGH_RISK_MEDICAL_MARKERS = (
    "دوز", "میلی گرم", "میلیگرم", "میکروگرم", "mg", "mcg", "mg dl", "mmhg",
    "آستانه", "حد تشخیص", "حد طبیعی", "قند خون", "فشار خون", "مقدار مجاز",
    "تجویز", "مصرف", "باید مصرف", "نباید مصرف", "درمان", "تشخیص", "تزریق",
    "قطع دارو", "شروع دارو", "افزایش دوز", "کاهش دوز", "منع مصرف", "عوارض جانبی",
    "dose", "dosage", "prescribe", "prescription", "diagnos", "treat",
    "administer", "inject", "take", "should take", "must take", "medication",
    "drug", "contraindication", "side effect", "normal range", "target range",
    "threshold", "cutoff", "increase the dose", "decrease the dose",
    "start the medication", "stop the medication",
)

def classify_claim_risk(text: str) -> str:
    """Conservative deterministic risk label for an unsupported prose claim."""
    folded = _comparison_phrase(text)
    if any(_phrase_contains(folded, _comparison_phrase(marker)) for marker in _HIGH_RISK_MEDICAL_MARKERS):
        return "high"
    return "medium"

_META_SENTENCE_MARKERS = (
    "در ادامه",
    "در این بخش",
    "این بخش",
    "به بررسی",
    "بررسی می‌کنیم",
    "بررسی میکنیم",
    "خواهیم دید",
    "مشاهده می‌کنیم",
    "مشاهده میکنیم",
    "در این درس",
    "در این جلسه",
    "خلاصهٔ",
    "خلاصه ی",
    "فهرست",
    "این مطلب",
    "همان‌طور که",
)

@dataclass(frozen=True, slots=True)
class ClaimEvidence:
    """One prose claim with no supporting source sentence.

    Only offsets and a ratio are kept: the report is logged, and a log line must
    never quote the lecture or the booklet. ``span`` points at the sentence in
    the source that came closest, so an operator can inspect it against the
    stored transcript.
    """

    span: tuple[int, int]
    shared_ratio: float
    #: The exact asserted sentence and artifact path are retained for a
    #: targeted repair request. They are never written to logs.
    claim: str = ""
    section_index: int = -1
    field: str = ""
    risk: str = "medium"

def _split_sentences_field(value: object, section_index: int, field: str) -> Iterator[tuple[str, int, str]]:
    """Yield each sentence of one payload field with its origin path."""
    for sentence in split_sentences(str(value or "")):
        yield sentence, section_index, field


def _section_list_claims(section: dict, section_index: int) -> Iterator[tuple[str, int, str]]:
    """Yield the claims of a section's prose-list fields."""
    for field_name in ("paragraphs", "bullets", "examples", "steps", "formulas", "key_points"):
        for item_index, item in enumerate(section.get(field_name) or ()):
            yield from _split_sentences_field(
                item, section_index, f"sections[{section_index}].{field_name}[{item_index}]"
            )


def _section_definition_claims(section: dict, section_index: int) -> Iterator[tuple[str, int, str]]:
    """Yield the claims of a section's definitions."""
    for item_index, item in enumerate(section.get("definitions") or ()):
        if not isinstance(item, dict):
            continue
        yield from _split_sentences_field(
            item.get("term"), section_index,
            f"sections[{section_index}].definitions[{item_index}].term",
        )
        yield from _split_sentences_field(
            item.get("definition"), section_index,
            f"sections[{section_index}].definitions[{item_index}].definition",
        )


def _section_callout_claims(section: dict, section_index: int) -> Iterator[tuple[str, int, str]]:
    """Yield the claims of a section's callouts."""
    for item_index, item in enumerate(section.get("callouts") or ()):
        if isinstance(item, dict):
            yield from _split_sentences_field(
                item.get("text"), section_index,
                f"sections[{section_index}].callouts[{item_index}].text",
            )


def _table_claims(table: dict, section_index: int, table_index: int) -> Iterator[tuple[str, int, str]]:
    """Yield the claims of one table: caption, headers and every cell."""
    prefix = f"sections[{section_index}].tables[{table_index}]"
    yield from _split_sentences_field(table.get("caption"), section_index, f"{prefix}.caption")
    for header_index, header in enumerate(table.get("headers") or ()):
        yield from _split_sentences_field(
            header, section_index, f"{prefix}.headers[{header_index}]"
        )
    for row_index, row in enumerate(table.get("rows") or ()):
        if not isinstance(row, (list, tuple)):
            continue
        for cell_index, cell in enumerate(row):
            yield from _split_sentences_field(
                cell, section_index, f"{prefix}.rows[{row_index}][{cell_index}]"
            )


def _section_table_claims(section: dict, section_index: int) -> Iterator[tuple[str, int, str]]:
    """Yield the claims of every table of one section."""
    for table_index, table in enumerate(section.get("tables") or ()):
        if isinstance(table, dict):
            yield from _table_claims(table, section_index, table_index)


def _section_claims(section: dict, section_index: int) -> Iterator[tuple[str, int, str]]:
    """Yield every claim of one section payload."""
    yield from _split_sentences_field(
        section.get("heading"), section_index, f"sections[{section_index}].heading"
    )
    yield from _section_list_claims(section, section_index)
    yield from _section_definition_claims(section, section_index)
    yield from _section_callout_claims(section, section_index)
    yield from _section_table_claims(section, section_index)


def _global_claims(payload: dict) -> Iterator[tuple[str, int, str]]:
    """Yield the claims of the booklet-level fields."""
    for field_name in ("title", "summary"):
        yield from _split_sentences_field(payload.get(field_name), -1, field_name)
    for field_name in ("key_points", "learning_objectives", "review_questions"):
        for item_index, item in enumerate(payload.get(field_name) or ()):
            yield from _split_sentences_field(item, -1, f"{field_name}[{item_index}]")
    for item_index, item in enumerate(payload.get("glossary") or ()):
        if isinstance(item, dict):
            yield from _split_sentences_field(
                item.get("definition"), -1, f"glossary[{item_index}].definition"
            )
    for item_index, item in enumerate(payload.get("practical_tips") or ()):
        if isinstance(item, dict):
            yield from _split_sentences_field(
                item.get("text"), -1, f"practical_tips[{item_index}].text"
            )


def _claim_sentences(notes: object) -> Iterator[tuple[str, int, str]]:
    """Assertive prose plus exact artifact paths for claim-level repair.

    Short headings and locator labels remain labels, not factual claims. Long
    prose-bearing labels are still inspected along with their displayed fields:
    an invented warning, definition, table caption/cell, tip or global summary
    must not evade the final acceptance gate merely by living outside
    ``paragraphs``.
    """
    payload = _payload_of(notes)
    if not isinstance(payload, dict):
        return
    yield from _global_claims(payload)
    for section_index, section in enumerate(payload.get("sections") or ()):
        if isinstance(section, dict):
            yield from _section_claims(section, section_index)


def _is_meta_sentence(sentence: str) -> bool:
    folded = normalize_for_compare(sentence)
    return any(
        marker and marker in folded
        for marker in (normalize_for_compare(item) for item in _META_SENTENCE_MARKERS)
    )

def _source_sentence_spans(source: str) -> tuple[tuple[str, tuple[int, int]], ...]:
    """Each source sentence with its character span, in document order."""
    spans: list[tuple[str, tuple[int, int]]] = []
    cursor = 0
    for sentence in split_sentences(source):
        position = source.find(sentence, cursor)
        if position < 0:
            continue
        spans.append((sentence, (position, position + len(sentence))))
        cursor = position + len(sentence)
    return tuple(spans)

class _SourceSentences:
    """Source sentences prepared for lexical overlap scoring."""

    def __init__(self, source: str) -> None:
        prepared = [
            (content_words(sentence), span, sentence)
            for sentence, span in _source_sentence_spans(source)
        ]
        self.prepared = [(words, span, sentence) for words, span, sentence in prepared if words]
        self.postings: dict[str, list[int]] = {}
        for index, (words, _span, _sentence) in enumerate(self.prepared):
            for word in words:
                self.postings.setdefault(word, []).append(index)

    def best_match(self, words: Collection[str]) -> tuple[float, tuple[int, int]]:
        """Return the best shared-word ratio and the span that produced it."""
        ratio, span, _sentence = self.best_match_with_sentence(words)
        return ratio, span

    def best_match_with_sentence(
        self, words: Collection[str]
    ) -> tuple[float, tuple[int, int], str]:
        """Return the best shared-word ratio, span, and raw source sentence."""
        counts: dict[int, int] = {}
        for word in words:
            for index in self.postings.get(word, ()):
                counts[index] = counts.get(index, 0) + 1
        if not counts:
            return 0.0, (0, 0), ""
        best_index, count = min(counts.items(), key=lambda item: (-item[1], item[0]))
        return count / len(words), self.prepared[best_index][1], self.prepared[best_index][2]


POLARITY_CHECK_MIN_RATIO = 0.45


def _unsupported_claim(
    claim: str,
    section_index: int,
    field_path: str,
    prepared: _SourceSentences,
    minimum_ratio: float,
) -> ClaimEvidence | None:
    """Return the claim record when its vocabulary is absent or polarity flips."""
    words = content_words(claim)
    if len(words) < MIN_CLAIM_WORDS or _is_meta_sentence(claim):
        return None
    best_ratio, best_span, best_sentence = prepared.best_match_with_sentence(words)
    if best_ratio >= minimum_ratio:
        if best_ratio >= POLARITY_CHECK_MIN_RATIO and polarity_contradicts(claim, best_sentence):
            return ClaimEvidence(
                span=best_span,
                shared_ratio=best_ratio,
                claim=claim,
                section_index=section_index,
                field=field_path,
                risk="high",
            )
        return None
    return ClaimEvidence(
        span=best_span,
        shared_ratio=best_ratio,
        claim=claim,
        section_index=section_index,
        field=field_path,
        risk=classify_claim_risk(claim),
    )


def prose_claim_evidence(
    source: str,
    notes: object,
    *,
    minimum_ratio: float = MIN_CLAIM_SUPPORT,
    source_index: SourceEvidenceIndex | None = None,
) -> tuple[ClaimEvidence, ...]:
    """Prose claims the source does not support, with their closest span.

    This is the prose counterpart of :func:`audit_notes`: the signal audit can
    only see numbers, dates, Latin terms and URLs, so an invented Persian-only
    statement used to pass it untouched. Every assertive sentence is compared
    with the source sentences and must share at least ``minimum_ratio`` of its
    content words with one of them. The rule is lexical on purpose — it never
    claims semantic entailment, it only refuses a sentence that has *no*
    vocabulary in common with the lecture it is supposed to summarise.

    Returns only unsupported claims; an empty tuple means every checked
    sentence found source vocabulary.
    """
    if not source:
        return ()
    _ = source_index  # the span needs the raw text, not the folded index
    claims = tuple(_claim_sentences(notes))
    if not claims:
        return ()
    prepared = _SourceSentences(source)
    if not prepared.prepared:
        return ()
    unsupported: list[ClaimEvidence] = []
    for claim, section_index, field_path in claims:
        finding = _unsupported_claim(claim, section_index, field_path, prepared, minimum_ratio)
        if finding is not None:
            unsupported.append(finding)
    return tuple(unsupported)
