"""Characterization matrix for claim-sentence enumeration.

``_claim_sentences`` enumerates every prose-bearing field of a booklet payload,
including hostile or malformed payloads, and is the input of the final
acceptance scan. This matrix pins the exact (sentence, section index, field
path) stream plus the two tolerated outcomes (silently empty, or the current
``TypeError`` for a non-iterable list field).
"""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from gamas import notes as n
from gamas.booklet.evidence.semantic import _claim_sentences


def snapshot(notes: object):
    try:
        return [[sentence, index, field] for sentence, index, field in _claim_sentences(notes)]
    except Exception as exc:  # noqa: BLE001 - the failure mode is part of the contract
        return {"error": f"{type(exc).__name__}: {exc}"}


class _Wrapper:
    def __init__(self, payload: object) -> None:
        self._payload = payload

    def to_payload(self) -> object:
        return self._payload


SECTION = n.NoteSection(
    "سر فصل. جملهٔ دوم",
    paragraphs=("پاراگراف یک. پاراگراف دو.",),
    bullets=("بولت یک.",),
    examples=("مثال یک.",),
    steps=("گام یک.",),
    formulas=("E = mc^2",),
    key_points=("نکتهٔ فصل.",),
    definitions=(n.NoteDefinition("واژه", "تعریف واژه. جملهٔ دوم.", "term"),),
    callouts=(n.NoteCallout("هشدار", "متن هشدار. جملهٔ دوم."),),
    table=n.NoteTable(["ستون یک"], [["سلول یک. جمله"]], "عنوان جدول. دوم"),
    tables=(n.NoteTable(["ستون دو"], [["سلول دو"]], "عنوان دوم"),),
)
GLOBALS = n.StructuredNotes(
    title="عنوان جزوه. جملهٔ دوم عنوان.",
    summary="خلاصهٔ کلی. جملهٔ دوم.",
    key_points=("نکتهٔ کلیدی یک.",),
    learning_objectives=("هدف نخست.",),
    review_questions=("پرسش مرور?",),
    glossary=(n.GlossaryEntry("اصطلاح", "تعریف کامل. جملهٔ دوم."),),
    practical_tips=(n.PracticalTip("نکته", "متن نکته. جملهٔ دوم.",),),
    sections=(SECTION,),
)

CASES = {
    "globals_only": lambda: GLOBALS,
    "with_metadata_keys": lambda: replace(GLOBALS, note_mode="x"),
    "bare_section": lambda: SECTION,
    "empty_notes": n.StructuredNotes,
    "not_dict_payload": lambda: _Wrapper(["not", "a", "dict"]),
    "bad_sections": lambda: _Wrapper({"sections": ["not-a-dict", {"heading": "سلام. دنیا."}]}),
    "bad_glossary": lambda: _Wrapper({"glossary": ["x", {"definition": "تعریف. یک"}]}),
    "bad_tips": lambda: _Wrapper({"practical_tips": [None, {"text": "متن. دو"}]}),
    "bad_defs": lambda: _Wrapper({"sections": [{"definitions": [
        "x", {"term": "واژه. یک", "definition": "تعریف. دو"}]}]}),
    "bad_callouts": lambda: _Wrapper({"sections": [{"callouts": ["x", {"text": "متن. سه"}]}]}),
    "bad_tables": lambda: _Wrapper({"sections": [{"tables": ["x", {
        "caption": "عنوان. یک", "headers": ["سر. دو", None],
        "rows": [("a", "b.c"), "not-a-row"]}]}]}),
    "items_not_lists": lambda: _Wrapper({"key_points": "یک جمله", "learning_objectives": 5,
                                         "review_questions": {"a": 1}, "sections": {"x": 1}}),
}


EXPECTED = json.loads(r"""{
 "bad_callouts": [],
 "bad_defs": [],
 "bad_glossary": [],
 "bad_sections": [],
 "bad_tables": [],
 "bad_tips": [],
 "bare_section": [
  [
   "پاراگراف یک.",
   0,
   "sections[0].paragraphs[0]"
  ],
  [
   "پاراگراف دو.",
   0,
   "sections[0].paragraphs[0]"
  ]
 ],
 "empty_notes": [],
 "globals_only": [
  [
   "جملهٔ دوم عنوان.",
   -1,
   "title"
  ],
  [
   "نکتهٔ کلیدی یک.",
   -1,
   "key_points[0]"
  ],
  [
   "پاراگراف یک.",
   0,
   "sections[0].paragraphs[0]"
  ],
  [
   "پاراگراف دو.",
   0,
   "sections[0].paragraphs[0]"
  ]
 ],
 "items_not_lists": {
  "error": "TypeError: 'int' object is not iterable"
 },
 "not_dict_payload": [],
 "with_metadata_keys": [
  [
   "جملهٔ دوم عنوان.",
   -1,
   "title"
  ],
  [
   "نکتهٔ کلیدی یک.",
   -1,
   "key_points[0]"
  ],
  [
   "پاراگراف یک.",
   0,
   "sections[0].paragraphs[0]"
  ],
  [
   "پاراگراف دو.",
   0,
   "sections[0].paragraphs[0]"
  ]
 ]
}""")


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_claim_sentence_stream_is_unchanged(name):
    assert snapshot(CASES[name]()) == EXPECTED[name]
