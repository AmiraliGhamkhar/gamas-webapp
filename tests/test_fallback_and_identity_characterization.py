"""Characterization matrix for the deterministic fallback and section identity.

Two Phase 6 targets in one matrix: ``deterministic_fallback_notes`` (11 source
shapes; headings, locators, overflow splitting, explicit title/offset and the
empty-input errors) and ``_same_logical_section`` (20 identity decisions:
topics, parents, split-ID contiguity, step conflicts, locator limits and
literal continuation headings).
"""
from __future__ import annotations

import json

import pytest

from gamas import notes as n
from gamas.booklet.fallback import deterministic_fallback_notes
from gamas.booklet.merge import _same_logical_section


def snapshot_fallback(result) -> dict:
    return {
        "title": result.title,
        "state": result.quality_state,
        "final_review": list(result.final_review),
        "sections": [[s.heading, list(s.paragraphs), list(s.source_locators)] for s in result.sections],
    }


FALLBACK_CASES = {
 "plain": "این یک متن ساده دربارهٔ اندازه‌گیری طول نمونه در آزمایشگاه است.\n\nپاراگراف دوم دربارهٔ عرض نمونه و شرایط محیطی است.",
 "headings": "# عنوان درس\nمتن زیر عنوان دربارهٔ آزمایش کشش.\n\n# عنوان دوم\nمتن دوم دربارهٔ نتایج.",
 "heading_only_then_body": "# عنوان درس\n\nمتن بعد از عنوان خالی.\n\n# عنوان دوم\nمتن دوم.",
 "inline_heading": "# عنوان درس: متن پس از دونقطه\n\nادامه.",
 "short": "کوتاه",
 "empty": "",
 "whitespace": "   \n\n  \n",
 "locators": "صفحهٔ ۱۲: متن با ارجاع.\n\n[اسلاید ۳] متن دوم با ارجاع دیگر.",
 "long": "\n\n".join("پاراگراف شمارهٔ %d دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است." % i for i in range(80)),
 "digits_only": "12345\n\n67890",
}

def node(**kw):
    base = {"heading": "عنوان", "paragraphs": ("متن.",), "section_id": "s1", "topic_id": "t1"}
    base.update(kw)
    return n.NoteSection(**base)



SAME_CASES = {
    "identical": (node(), node()),
 "different_topic": (node(), node(topic_id="t2")),
 "different_parent": (node(parent_topic_id="p1"), node(parent_topic_id="p2")),
 "different_section_id": (node(), node(section_id="s2")),
 "split_ids_contiguous": (node(section_id="t1:0:2:x"), node(section_id="t1:2:4:x")),
 "split_ids_gap": (node(section_id="t1:0:1:x"), node(section_id="t1:2:3:x")),
 "split_ids_other_topic": (node(section_id="t9:0:2:x"), node(section_id="t9:2:4:x")),
 "split_id_no_topic": (node(topic_id="", section_id="t1:0:2:x"), node(topic_id="", section_id="t1:2:4:x")),
 "conflicting_steps": (node(steps=("a", "b")), node(steps=("b", "a"))),
 "same_steps": (node(steps=("a", "b")), node(steps=("a", "b"))),
 "many_locators_under_limit": (node(source_locators=tuple(str(i) for i in range(10))),
                                node(source_locators=tuple(str(i) for i in range(10, 20)))),
 "too_many_locators": (node(source_locators=tuple(str(i) for i in range(60))),
                       node(source_locators=tuple(str(i) for i in range(60, 120)))),
 "same_heading_case": (node(heading="عنوان"), node(heading=" عناوین ")),
 "continuation_prefix": (node(heading="ادامهٔ عنوان"), node(heading="عنوان")),
 "continuation_suffix": (node(heading="عنوان"), node(heading="عنوان (ادامه)")),
 "continuation_both": (node(heading="ادامهٔ عنوان"), node(heading="عنوان (ادامه)")),
 "similar_but_distinct": (node(heading="اندازه‌گیری طول"), node(heading="اندازه‌گیری عرض")),
 "untopiced_empty_second": (node(topic_id=""), node(topic_id="", heading="")),
 "untopiced_named_second": (node(topic_id=""), node(topic_id="", heading="دیگر")),
}

EXPECTED = json.loads(r"""{
 "fallback": {
  "digits_only": {
   "final_review": [
    "67890"
   ],
   "sections": [
    [
     "بخش ۱",
     [
      "12345",
      "67890"
     ],
     []
    ]
   ],
   "state": "RECOVERED",
   "title": "جزوهٔ 12345"
  },
  "empty": "StructuringError: متن پیاده‌سازی‌شده برای ساخت جزوه محتوای قابل‌استفاده‌ای نداشت.",
  "heading_only_then_body": {
   "final_review": [
    "متن دوم."
   ],
   "sections": [
    [
     "عنوان درس",
     [
      "متن بعد از عنوان خالی."
     ],
     []
    ],
    [
     "عنوان دوم",
     [
      "متن دوم."
     ],
     []
    ]
   ],
   "state": "RECOVERED",
   "title": "جزوهٔ عنوان درس"
  },
  "headings": {
   "final_review": [
    "متن دوم دربارهٔ نتایج."
   ],
   "sections": [
    [
     "عنوان درس",
     [
      "متن زیر عنوان دربارهٔ آزمایش کشش."
     ],
     []
    ],
    [
     "عنوان دوم",
     [
      "متن دوم دربارهٔ نتایج."
     ],
     []
    ]
   ],
   "state": "RECOVERED",
   "title": "جزوهٔ عنوان درس"
  },
  "inline_heading": {
   "final_review": [
    "ادامه."
   ],
   "sections": [
    [
     "عنوان درس: متن پس از دونقطه",
     [
      "ادامه."
     ],
     []
    ]
   ],
   "state": "RECOVERED",
   "title": "جزوهٔ عنوان درس: متن پس از دونقطه"
  },
  "locators": {
   "final_review": [
    "[اسلاید ۳] متن دوم با ارجاع دیگر."
   ],
   "sections": [
    [
     "بخش ۱",
     [
      "صفحهٔ ۱۲: متن با ارجاع.",
      "[اسلاید ۳] متن دوم با ارجاع دیگر."
     ],
     [
      "اسلاید ۳"
     ]
    ]
   ],
   "state": "RECOVERED",
   "title": "جزوهٔ صفحهٔ ۱۲: متن با ارجاع"
  },
  "long": {
   "final_review": [
    "پاراگراف شمارهٔ 79 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است."
   ],
   "sections": [
    [
     "بخش ۱",
     [
      "پاراگراف شمارهٔ 0 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 1 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 2 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 3 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 4 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 5 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 6 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 7 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 8 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 9 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 10 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 11 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 12 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 13 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 14 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 15 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 16 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 17 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 18 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 19 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 20 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 21 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 22 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 23 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 24 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 25 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 26 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 27 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 28 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 29 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 30 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 31 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 32 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 33 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 34 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 35 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 36 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 37 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 38 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 39 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 40 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 41 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 42 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 43 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 44 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 45 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 46 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 47 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 48 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 49 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 50 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 51 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 52 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 53 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 54 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 55 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 56 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 57 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 58 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 59 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 60 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 61 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 62 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 63 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 64 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 65 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 66 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 67 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 68 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 69 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 70 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 71 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 72 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 73 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 74 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 75 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 76 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 77 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 78 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است.",
      "پاراگراف شمارهٔ 79 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه است."
     ],
     []
    ]
   ],
   "state": "RECOVERED",
   "title": "جزوهٔ پاراگراف شمارهٔ 0 دربارهٔ موضوع آزمایش و اندازه‌گیری نمونه"
  },
  "plain": {
   "final_review": [
    "پاراگراف دوم دربارهٔ عرض نمونه و شرایط محیطی است."
   ],
   "sections": [
    [
     "بخش ۱",
     [
      "این یک متن ساده دربارهٔ اندازه‌گیری طول نمونه در آزمایشگاه است.",
      "پاراگراف دوم دربارهٔ عرض نمونه و شرایط محیطی است."
     ],
     []
    ]
   ],
   "state": "RECOVERED",
   "title": "جزوهٔ این یک متن ساده دربارهٔ اندازه‌گیری طول نمونه در"
  },
  "short": {
   "final_review": [
    "کوتاه"
   ],
   "sections": [
    [
     "بخش ۱",
     [
      "کوتاه"
     ],
     []
    ]
   ],
   "state": "RECOVERED",
   "title": "جزوهٔ کوتاه"
  },
  "whitespace": "StructuringError: متن پیاده‌سازی‌شده برای ساخت جزوه محتوای قابل‌استفاده‌ای نداشت.",
  "with_options": {
   "final_review": [
    "متن دوم دربارهٔ نتایج."
   ],
   "sections": [
    [
     "عنوان درس",
     [
      "متن زیر عنوان دربارهٔ آزمایش کشش."
     ],
     []
    ],
    [
     "عنوان دوم",
     [
      "متن دوم دربارهٔ نتایج."
     ],
     []
    ]
   ],
   "state": "RECOVERED",
   "title": "عنوان دلخواه"
  }
 },
 "same": {
  "conflicting_steps": false,
  "continuation_both": true,
  "continuation_prefix": true,
  "continuation_suffix": true,
  "different_parent": false,
  "different_section_id": false,
  "different_topic": false,
  "identical": true,
  "many_locators_under_limit": true,
  "same_heading_case": false,
  "same_steps": true,
  "similar_but_distinct": false,
  "split_id_no_topic": false,
  "split_ids_contiguous": false,
  "split_ids_gap": false,
  "split_ids_other_topic": false,
  "too_many_locators": false,
  "untopiced_empty_second": true,
  "untopiced_named_second": false
 }
}""")

OPTIONAL = ("with_options",)


ERRORS = {"empty", "whitespace"}


@pytest.mark.parametrize("name", sorted(EXPECTED["fallback"]))
def test_fallback_is_unchanged(name):
    if name in ERRORS:
        pytest.skip("pinned by test_fallback_rejects_unusable_source")
    if name == "with_options":
        result = deterministic_fallback_notes(
            FALLBACK_CASES["headings"], title="عنوان دلخواه", section_offset=4)
    else:
        result = deterministic_fallback_notes(FALLBACK_CASES[name])
    assert snapshot_fallback(result) == EXPECTED["fallback"][name]


@pytest.mark.parametrize("name", sorted(ERRORS))
def test_fallback_rejects_unusable_source(name):
    with pytest.raises(n.StructuringError) as error:
        deterministic_fallback_notes(FALLBACK_CASES[name])
    assert f"StructuringError: {error.value}" == EXPECTED["fallback"][name]


@pytest.mark.parametrize("name", sorted(EXPECTED["same"]))
def test_section_identity_is_unchanged(name):
    first, second = SAME_CASES[name]
    assert _same_logical_section(first, second) == EXPECTED["same"][name]
