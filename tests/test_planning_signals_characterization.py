"""Characterization matrix for planning signal extraction.

``planning._signals`` derives the source-grounded facts, terms, numbers and
dimensions a ``PlanTopic`` is built from; every downstream required-dimension
check depends on it. This matrix pins its exact output for number/date/unit/
formula/definition/abbreviation/emphasis shapes and for multi-block inputs.
"""
from __future__ import annotations

import json

import pytest

from gamas.booklet.planning import _signals
from gamas.document_model import SourceBlock

TEXTS = [
    "",
    "   ",
    "طول نمونه برابر 75 mm است و دقت 0.5 mm دارد.",
    "تاریخ ثبت 2024-05-17 و تاریخ دیگر 1403/05/17 است.",
    "دما +۱۲ درجه و -۵ درجه اندازه‌گیری شد.",
    "مقدار 3.5mm و 4 mm و 7 kg ثبت شد.",
    "نور با سرعت ۳۰۰۰۰۰ کیلومتر بر ثانیه حرکت می‌کند.",
    "فرمول E = mc^2 رابطهٔ جرم و انرژی است.\nتعریف: جرم مقدار مادهٔ یک جسم است.",
    "DNA و RNA مولکول‌های وراثتی هستند.",
    "«اصطلاح مهم» در متن برجسته شده است.",
    "**واژهٔ کلیدی** و __واژهٔ دیگر__ تعریف شده‌اند.",
    "short sentence. another one 42.",
]


def signals_for(text: str) -> dict:
    block = SourceBlock("b1", "text", text, 0, len(text))
    facts, terms, numbers, dimensions = _signals((block,))
    return {"facts": list(facts), "terms": list(terms), "numbers": list(numbers),
            "dims": list(dimensions)}


EXPECTED = json.loads(r"""{
 "   ": {
  "dims": [],
  "facts": [],
  "numbers": [],
  "terms": []
 },
 "**واژهٔ کلیدی** و __واژهٔ دیگر__ تعریف ش": {
  "dims": [
   "terminology"
  ],
  "facts": [],
  "numbers": [],
  "terms": [
   "واژهٔ کلیدی"
  ]
 },
 "<empty>": {
  "dims": [],
  "facts": [],
  "numbers": [],
  "terms": []
 },
 "DNA و RNA مولکول‌های وراثتی هستند.": {
  "dims": [
   "abbreviations",
   "terminology"
  ],
  "facts": [],
  "numbers": [],
  "terms": [
   "DNA",
   "RNA"
  ]
 },
 "multi-block": {
  "dims": [
   "formulas",
   "numbers",
   "terminology",
   "units"
  ],
  "facts": [
   "بلوک نخست 12 mm.",
   "بلوک سوم فرمول E = mc^2 و 5 kg."
  ],
  "numbers": [
   "12 mm",
   "2",
   "5 kg"
  ],
  "terms": [
   "mc"
  ]
 },
 "short sentence. another one 42.": {
  "dims": [
   "numbers",
   "terminology"
  ],
  "facts": [
   "another one 42."
  ],
  "numbers": [
   "42"
  ],
  "terms": [
   "short",
   "sentence",
   "another",
   "one"
  ]
 },
 "«اصطلاح مهم» در متن برجسته شده است.": {
  "dims": [],
  "facts": [],
  "numbers": [],
  "terms": []
 },
 "تاریخ ثبت 2024-05-17 و تاریخ دیگر 1403/0": {
  "dims": [
   "dates",
   "numbers"
  ],
  "facts": [
   "تاریخ ثبت 2024-05-17 و تاریخ دیگر 1403/05/17 است."
  ],
  "numbers": [
   "2024-05-17",
   "1403/05/17"
  ],
  "terms": []
 },
 "دما +۱۲ درجه و -۵ درجه اندازه‌گیری شد.": {
  "dims": [
   "numbers",
   "units"
  ],
  "facts": [
   "دما +۱۲ درجه و -۵ درجه اندازه‌گیری شد."
  ],
  "numbers": [
   "+۱۲ درجه",
   "-۵ درجه"
  ],
  "terms": []
 },
 "طول نمونه برابر 75 mm است و دقت 0.5 mm د": {
  "dims": [
   "examples_comparisons",
   "numbers",
   "units"
  ],
  "facts": [
   "طول نمونه برابر 75 mm است و دقت 0.5 mm دارد."
  ],
  "numbers": [
   "75 mm",
   "0.5 mm"
  ],
  "terms": []
 },
 "فرمول E = mc^2 رابطهٔ جرم و انرژی است.\nت": {
  "dims": [
   "formulas",
   "numbers",
   "terminology"
  ],
  "facts": [
   "فرمول E = mc^2 رابطهٔ جرم و انرژی است."
  ],
  "numbers": [
   "2"
  ],
  "terms": [
   "mc"
  ]
 },
 "مقدار 3.5mm و 4 mm و 7 kg ثبت شد.": {
  "dims": [
   "numbers",
   "units"
  ],
  "facts": [
   "مقدار 3.5mm و 4 mm و 7 kg ثبت شد."
  ],
  "numbers": [
   "3.5mm",
   "4 mm",
   "7 kg"
  ],
  "terms": []
 },
 "نور با سرعت ۳۰۰۰۰۰ کیلومتر بر ثانیه حرکت": {
  "dims": [
   "numbers"
  ],
  "facts": [
   "نور با سرعت ۳۰۰۰۰۰ کیلومتر بر ثانیه حرکت می‌کند."
  ],
  "numbers": [
   "۳۰۰۰۰۰"
  ],
  "terms": []
 }
}""")


@pytest.mark.parametrize("text", TEXTS, ids=lambda text: repr(text)[:40])
def test_signals_are_unchanged(text):
    assert signals_for(text) == EXPECTED[text[:40] or "<empty>"]


def test_multi_block_signals_are_unchanged():
    blocks = (SourceBlock("b1", "text", "بلوک نخست 12 mm.", 0, 17),
              SourceBlock("b2", "text", "", 17, 17),
              SourceBlock("b3", "text", "بلوک سوم فرمول E = mc^2 و 5 kg.", 17, 50))
    facts, terms, numbers, dimensions = _signals(blocks)
    assert {"facts": list(facts), "terms": list(terms), "numbers": list(numbers),
            "dims": list(dimensions)} == EXPECTED["multi-block"]
