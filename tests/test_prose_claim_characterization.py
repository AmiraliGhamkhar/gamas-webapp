"""Characterization matrix for prose claim support.

``prose_claim_evidence`` is the lexical backstop that refuses booklet prose
sharing no vocabulary with its lecture source. This matrix pins the returned
claims (span, shared ratio, field path, risk) for supported, unsupported,
partial, short, meta, clinical, threshold, pre-indexed and empty inputs.
"""
from __future__ import annotations

import json

import pytest

from gamas import notes as n
from gamas.booklet.evidence.semantic import prose_claim_evidence

SOURCE = ("نور در خط مستقیم منتشر می‌شود. طول نمونه در آزمایش برابر 75 mm بود. "
          "دما در پایان آزمایش افزایش یافت. اندازه‌گیری با خط‌کش فلزی انجام شد.")


def snapshot(source: str, notes: object, **options):
    try:
        claims = prose_claim_evidence(source, notes, **options)
    except Exception as exc:  # noqa: BLE001 - failure mode is part of the contract
        return {"error": f"{type(exc).__name__}: {exc}"}
    return [[list(c.span), round(c.shared_ratio, 6), c.claim, c.section_index, c.field, c.risk]
            for c in claims]


def notes_with(*paragraphs: str, title: str = "عنوان درس") -> n.StructuredNotes:
    return n.StructuredNotes(title=title, sections=(
        n.NoteSection("فصل نخست", paragraphs=paragraphs),))


EXPECTED = json.loads(r"""{
 "clinical": [
  [
   [
    0,
    0
   ],
   0.0,
   "دارو فقط همراه غذا مصرف شود تا از عارضه گوارشی جلوگیری شود.",
   0,
   "sections[0].paragraphs[0]",
   "high"
  ]
 ],
 "empty_source": [],
 "meta_sentence": [],
 "no_claims": [],
 "partial": [],
 "ratio_threshold": [],
 "short_claim": [],
 "source_index_passed": [
  [
   [
    0,
    0
   ],
   0.0,
   "پرندگان مهاجر مسیر طولانی زمستان را طی کردند.",
   0,
   "sections[0].paragraphs[0]",
   "medium"
  ]
 ],
 "source_no_spans": [],
 "supported": [],
 "unsupported": [
  [
   [
    0,
    0
   ],
   0.0,
   "پرندگان مهاجر مسیر طولانی زمستان را طی کردند.",
   0,
   "sections[0].paragraphs[0]",
   "medium"
  ]
 ]
}""")

CASES = {
    "empty_source": lambda: ("", notes_with("نور در خط مستقیم منتشر می‌شود."), {}),
    "no_claims": lambda: (SOURCE, n.StructuredNotes(), {}),
    "supported": lambda: (SOURCE, notes_with("نور در خط مستقیم منتشر می‌شود."), {}),
    "unsupported": lambda: (SOURCE, notes_with("پرندگان مهاجر مسیر طولانی زمستان را طی کردند."), {}),
    "partial": lambda: (SOURCE, notes_with("نور در خط مستقیم منتشر می‌شود و شکسته می‌شود."), {}),
    "short_claim": lambda: (SOURCE, notes_with("نور خوب است."), {}),
    "meta_sentence": lambda: (SOURCE, notes_with("در این جزوه نور بررسی می‌شود."), {}),
    "clinical": lambda: (SOURCE, notes_with(
        "دارو فقط همراه غذا مصرف شود تا از عارضه گوارشی جلوگیری شود."), {}),
    "ratio_threshold": lambda: (SOURCE, notes_with(
        "نور در خط مستقیم منتشر می‌شود و شکسته می‌شود."), {"minimum_ratio": 0.9}),
    "source_index_passed": lambda: (SOURCE, notes_with(
        "پرندگان مهاجر مسیر طولانی زمستان را طی کردند."), {"source_index": object()}),
    "source_no_spans": lambda: ("؟؟؟", notes_with(
        "پرندگان مهاجر مسیر طولانی زمستان را طی کردند."), {}),
}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_prose_claim_evidence_is_unchanged(name):
    source, notes, options = CASES[name]()
    assert snapshot(source, notes, **options) == EXPECTED[name]
