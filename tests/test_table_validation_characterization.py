"""Characterization matrix for table evidence validation.

A proposed table is accepted only when every number traces to the source and
at most a quarter of its text cells do not. This matrix pins the verdict
(acceptance, numeric/text totals, failed cells, rejection reason) for 20
tables -- valid, oversized, invented numbers, unit conversions, glosses and
all-Latin prose -- before Phase 6 decomposed ``validate_table``.
"""
from __future__ import annotations

import json

import pytest

from gamas import notes as n
from gamas.booklet.evidence.quality import validate_table

SOURCE = ("جدول نتایج: طول نمونه 75 mm و عرض 40 mm است. نمونه شاهد 80 mm است. "
          "دما 25 °C اندازه‌گیری شد. مقاومت کششی برابر 420 MPa گزارش شده است.")


def table(headers, rows, caption=""):
    return n.NoteTable(headers=tuple(headers), rows=tuple(tuple(r) for r in rows), caption=caption)


def snapshot(verdict) -> list:
    return [verdict.accepted, verdict.numeric_total, list(verdict.numeric_failed),
            verdict.text_total, list(verdict.text_failed), verdict.reason]


CASES = {
 "valid": table(("کمیت", "مقدار"), (("طول نمونه", "75 mm"), ("عرض", "40 mm"))),
 "valid_with_header_number": table(("25 °C", "مقدار"), (("طول نمونه", "75 mm"), ("عرض", "40 mm"))),
 "empty_headers": table((), (("a", "b"),)),
 "empty_rows": table(("a", "b"), ()),
 "too_many_headers": table(tuple(str(i) for i in range(9)), (("a",) * 9, ("b",) * 9)),
 "too_many_rows": table(("a", "b"), tuple(("1", "2") for _ in range(41))),
 "one_header": table(("a",), (("1",), ("2",))),
 "one_row": table(("a", "b"), (("1", "2"),)),
 "not_a_table": object(),
 "numeric_invented": table(("کمیت", "مقدار"), (("طول نمونه", "75 mm"), ("عرض", "99 mm"))),
 "numeric_header_invented": table(("99 mm", "مقدار"), (("طول نمونه", "75 mm"), ("عرض", "40 mm"))),
 "numeric_unit_conversion": table(("کمیت", "مقدار"), (("طول نمونه", "7.5 cm"), ("عرض", "40 mm"))),
 "text_grounded_reordered": table(("کمیت", "مقدار"), (("عرض نمونه", "40 mm"), ("طول", "75 mm"))),
 "text_invented_half": table(("کمیت", "مقدار"), (("مقاومت خمشی", "420 MPa"), ("چگالی ظاهری ویژه", "420 MPa"))),
 "text_gloss_row_anchored": table(("عملگر", "معنا"), (("INSERT", "درج"), ("DELETE", "حذف"))),
 "text_gloss_long": table(("عملگر", "معنا"), (("INSERT", "یک عملگر کاملا نامربوط دیگر"), ("DELETE", "حذف"))),
 "text_all_invented": table(("کلمه", "واژه"), (("فوتون", "کوانتا"), ("بوزون", "ذره"))),
 "short_latin_cell": table(("عملگر", "English"), (("درج", "INSERT"), ("حذف", "DELETE"))),
 "long_latin_cell": table(("عملگر", "English"), (("درج", "INSERT INTO THE TABLE"), ("حذف", "DELETE FROM THE TABLE"))),
 "date_cell": table(("تاریخ", "رویداد"), (("2024-05-17", "اندازه‌گیری"), ("2024-05-18", "تکرار"))),
}

EXPECTED = json.loads(r"""{
 "date_cell": [
  false,
  2,
  [
   "2024-05-17",
   "2024-05-18"
  ],
  2,
  [
   "تکرار"
  ],
  "number"
 ],
 "empty_headers": [
  false,
  0,
  [],
  0,
  [],
  "empty"
 ],
 "empty_rows": [
  false,
  0,
  [],
  0,
  [],
  "empty"
 ],
 "long_latin_cell": [
  true,
  0,
  [],
  4,
  [],
  ""
 ],
 "not_a_table": [
  false,
  0,
  [],
  0,
  [],
  "empty"
 ],
 "numeric_header_invented": [
  false,
  3,
  [
   "99 mm"
  ],
  2,
  [],
  "number"
 ],
 "numeric_invented": [
  false,
  2,
  [
   "99 mm"
  ],
  2,
  [],
  "number"
 ],
 "numeric_unit_conversion": [
  false,
  2,
  [
   "7.5 cm"
  ],
  2,
  [],
  "number"
 ],
 "one_header": [
  false,
  0,
  [],
  0,
  [],
  "size"
 ],
 "one_row": [
  false,
  0,
  [],
  0,
  [],
  "size"
 ],
 "short_latin_cell": [
  true,
  0,
  [],
  4,
  [],
  ""
 ],
 "text_all_invented": [
  false,
  0,
  [],
  4,
  [
   "فوتون",
   "کوانتا",
   "بوزون",
   "ذره"
  ],
  "text"
 ],
 "text_gloss_long": [
  true,
  0,
  [],
  4,
  [],
  ""
 ],
 "text_gloss_row_anchored": [
  true,
  0,
  [],
  4,
  [],
  ""
 ],
 "text_grounded_reordered": [
  true,
  2,
  [],
  2,
  [],
  ""
 ],
 "text_invented_half": [
  true,
  2,
  [],
  2,
  [],
  ""
 ],
 "too_many_headers": [
  false,
  0,
  [],
  0,
  [],
  "size"
 ],
 "too_many_rows": [
  false,
  0,
  [],
  0,
  [],
  "size"
 ],
 "valid": [
  true,
  2,
  [],
  2,
  [],
  ""
 ],
 "valid_with_header_number": [
  true,
  3,
  [],
  2,
  [],
  ""
 ]
}""")


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_table_validation_is_unchanged(name):
    assert snapshot(validate_table(CASES[name], SOURCE)) == EXPECTED[name]
