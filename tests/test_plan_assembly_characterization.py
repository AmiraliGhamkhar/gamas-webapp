"""Characterization matrix for deterministic plan assembly.

``build_deterministic_plan`` (foundation of every booklet plan) is pinned here in
full: every topic field, chapter/parent nesting, provenance and coverage, for
headings, nested headings, unheaded paragraphs, slide labels, duplicate titles
and number-bearing sources at two depths. The same file pins the local planner
window parser and the opt-in refinement paths.
"""
from __future__ import annotations

import asyncio
import json

import pytest
from unittest.mock import patch


from gamas.booklet.planning import (
    _boundaries, _parse_window, build_deterministic_plan, maybe_refine_plan,
)
from gamas.document_model import NormalizedDocument
from tests.support import make_settings


def _valid_title(block_text: str) -> str:
    """An exact >=3-char, single-line excerpt of a block."""
    line = block_text.strip().splitlines()[0].strip()
    for size in range(len(line), 2, -1):
        candidate = line[:size].strip()
        if len(candidate) >= 3 and any(ch.isalnum() for ch in candidate) and candidate in block_text:
            return candidate
    return line


class _PlannerSettings:
    """Settings proxy that exposes the opt-in local-planner flag."""

    def __init__(self, base, enabled: bool) -> None:
        self._base = base
        self.note_llm_planner = enabled

    def __getattr__(self, name):
        return getattr(self._base, name)


def _planner_settings(enabled: bool):
    return _PlannerSettings(make_settings(), enabled)


def snapshot(plan):
    return {
        "topics": [[t.id, t.title, t.description, t.parent_id, t.chapter_id, t.chapter_title,
                    list(t.unit_ids), list(t.locators), list(t.concepts), t.depth,
                    list(t.depends_on), list(t.important_facts), list(t.critical_terms),
                    list(t.important_numbers), list(t.required_dimensions),
                    t.duplicate_of, t.repeated_title_of] for t in plan.topics],
        "title": plan.title, "summary": plan.document_summary, "terms": list(plan.global_terminology),
        "coverage": list(plan.coverage_requirements), "planner": plan.planner,
        "metadata": dict(plan.metadata) if plan.metadata else None, "schema": plan.schema_version,
    }

SOURCES = {
 "single": "یک پاراگراف ساده.",
 "four_headings": "\n\n".join(f"# موضوع {i}\n\nمتن منبع دربارهٔ موضوع {i}." for i in range(1,5)),
 "nested": "# فصل\nمقدمه.\n## زیربخش\nمتن زیر.\n### زیرتر\nمتن سوم.\n# فصل دوم\nمتن.",
 "unheaded_long": "\n\n".join([f"پاراگراف شمارهٔ {i} با متن کافی برای جدا شدن." * 3 for i in range(6)]),
 "unheaded_short": "\n\n".join(["جملهٔ کوتاه.", "جملهٔ دوم.", "جملهٔ سوم."]),
 "titles_dup": "\n\n".join(["# عنوان یکسان\nمتن یک.", "# عنوان یکسان\nمتن دو."]),
 "slide_labels": "# Slide 1\nمتن اسلاید.\n\n# Slide 2\nمتن دوم.",
 "numbers": "# داده\nطول 75 mm و دما 12 C و تاریخ 2024-05-17.",
}



EXPECTED = json.loads(r"""{
 "_parse_window": {
  "bad_fields": "ValueError: unexpected local topic fields",
  "bad_item": "ValueError: unexpected local topic fields",
  "bad_start": "ValueError: invalid local block partition",
  "bad_title": "ValueError: local title is not an exact source excerpt",
  "bool_int": "ValueError: invalid local block partition",
  "empty": "ValueError: invalid local topic list",
  "no_partition": "ValueError: incomplete local coverage",
  "not_dict": "ValueError: invalid local topic list",
  "not_excerpt": "ValueError: local title is not an exact source excerpt",
  "short_title": "ValueError: local title is not an exact source excerpt",
  "too_many": "ValueError: invalid local topic list",
  "valid": [
   [
    0,
    4,
    "پاراگراف"
   ]
  ],
  "wrong_keys": "ValueError: invalid local topic list"
 },
 "four_headings:overview": {
  "coverage": [
   "u1f4871790a89f069:0-11",
   "u1f4871790a89f069:11-38",
   "u1f4871790a89f069:38-49",
   "u1f4871790a89f069:49-76",
   "u1f4871790a89f069:76-87",
   "u1f4871790a89f069:87-114",
   "u1f4871790a89f069:114-125",
   "u1f4871790a89f069:125-150"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "متن منبع دربارهٔ موضوع 1. / متن منبع دربارهٔ موضوع 2. / متن منبع دربارهٔ موضوع 3.",
  "terms": [],
  "title": "موضوع 1",
  "topics": [
   [
    "t001",
    "موضوع 1",
    "متن منبع دربارهٔ موضوع 1.",
    null,
    "t001",
    "موضوع 1",
    [
     "u1f4871790a89f069:0-11",
     "u1f4871790a89f069:11-38"
    ],
    [],
    [],
    "overview",
    [],
    [
     "# موضوع 1",
     "متن منبع دربارهٔ موضوع 1."
    ],
    [],
    [
     "1"
    ],
    [
     "numbers"
    ],
    null,
    null
   ],
   [
    "t002",
    "موضوع 2",
    "متن منبع دربارهٔ موضوع 2.",
    null,
    "t002",
    "موضوع 2",
    [
     "u1f4871790a89f069:38-49",
     "u1f4871790a89f069:49-76"
    ],
    [],
    [],
    "overview",
    [
     "t001"
    ],
    [
     "# موضوع 2",
     "متن منبع دربارهٔ موضوع 2."
    ],
    [],
    [
     "2"
    ],
    [
     "numbers"
    ],
    null,
    null
   ],
   [
    "t003",
    "موضوع 3",
    "متن منبع دربارهٔ موضوع 3.",
    null,
    "t003",
    "موضوع 3",
    [
     "u1f4871790a89f069:76-87",
     "u1f4871790a89f069:87-114"
    ],
    [],
    [],
    "overview",
    [
     "t002"
    ],
    [
     "# موضوع 3",
     "متن منبع دربارهٔ موضوع 3."
    ],
    [],
    [
     "3"
    ],
    [
     "numbers"
    ],
    null,
    null
   ],
   [
    "t004",
    "موضوع 4",
    "متن منبع دربارهٔ موضوع 4.",
    null,
    "t004",
    "موضوع 4",
    [
     "u1f4871790a89f069:114-125",
     "u1f4871790a89f069:125-150"
    ],
    [],
    [],
    "overview",
    [
     "t003"
    ],
    [
     "# موضوع 4",
     "متن منبع دربارهٔ موضوع 4."
    ],
    [],
    [
     "4"
    ],
    [
     "numbers"
    ],
    null,
    null
   ]
  ]
 },
 "four_headings:standard": {
  "coverage": [
   "u1f4871790a89f069:0-11",
   "u1f4871790a89f069:11-38",
   "u1f4871790a89f069:38-49",
   "u1f4871790a89f069:49-76",
   "u1f4871790a89f069:76-87",
   "u1f4871790a89f069:87-114",
   "u1f4871790a89f069:114-125",
   "u1f4871790a89f069:125-150"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "متن منبع دربارهٔ موضوع 1. / متن منبع دربارهٔ موضوع 2. / متن منبع دربارهٔ موضوع 3.",
  "terms": [],
  "title": "موضوع 1",
  "topics": [
   [
    "t001",
    "موضوع 1",
    "متن منبع دربارهٔ موضوع 1.",
    null,
    "t001",
    "موضوع 1",
    [
     "u1f4871790a89f069:0-11",
     "u1f4871790a89f069:11-38"
    ],
    [],
    [],
    "standard",
    [],
    [
     "# موضوع 1",
     "متن منبع دربارهٔ موضوع 1."
    ],
    [],
    [
     "1"
    ],
    [
     "numbers"
    ],
    null,
    null
   ],
   [
    "t002",
    "موضوع 2",
    "متن منبع دربارهٔ موضوع 2.",
    null,
    "t002",
    "موضوع 2",
    [
     "u1f4871790a89f069:38-49",
     "u1f4871790a89f069:49-76"
    ],
    [],
    [],
    "standard",
    [
     "t001"
    ],
    [
     "# موضوع 2",
     "متن منبع دربارهٔ موضوع 2."
    ],
    [],
    [
     "2"
    ],
    [
     "numbers"
    ],
    null,
    null
   ],
   [
    "t003",
    "موضوع 3",
    "متن منبع دربارهٔ موضوع 3.",
    null,
    "t003",
    "موضوع 3",
    [
     "u1f4871790a89f069:76-87",
     "u1f4871790a89f069:87-114"
    ],
    [],
    [],
    "standard",
    [
     "t002"
    ],
    [
     "# موضوع 3",
     "متن منبع دربارهٔ موضوع 3."
    ],
    [],
    [
     "3"
    ],
    [
     "numbers"
    ],
    null,
    null
   ],
   [
    "t004",
    "موضوع 4",
    "متن منبع دربارهٔ موضوع 4.",
    null,
    "t004",
    "موضوع 4",
    [
     "u1f4871790a89f069:114-125",
     "u1f4871790a89f069:125-150"
    ],
    [],
    [],
    "standard",
    [
     "t003"
    ],
    [
     "# موضوع 4",
     "متن منبع دربارهٔ موضوع 4."
    ],
    [],
    [
     "4"
    ],
    [
     "numbers"
    ],
    null,
    null
   ]
  ]
 },
 "nested:overview": {
  "coverage": [
   "u5f702fc70eef72ab:0-13",
   "u5f702fc70eef72ab:13-32",
   "u5f702fc70eef72ab:32-51",
   "u5f702fc70eef72ab:51-65"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "مقدمه. / متن زیر. / متن سوم.",
  "terms": [],
  "title": "فصل",
  "topics": [
   [
    "t001",
    "فصل",
    "مقدمه.",
    null,
    "t001",
    "فصل",
    [
     "u5f702fc70eef72ab:0-13"
    ],
    [],
    [],
    "overview",
    [],
    [],
    [],
    [],
    [],
    null,
    null
   ],
   [
    "t002",
    "زیربخش",
    "متن زیر.",
    "t001",
    "t001",
    "فصل",
    [
     "u5f702fc70eef72ab:13-32"
    ],
    [],
    [],
    "overview",
    [
     "t001"
    ],
    [],
    [],
    [],
    [],
    null,
    null
   ],
   [
    "t003",
    "زیرتر",
    "متن سوم.",
    "t002",
    "t001",
    "فصل",
    [
     "u5f702fc70eef72ab:32-51"
    ],
    [],
    [],
    "overview",
    [
     "t002"
    ],
    [],
    [],
    [],
    [],
    null,
    null
   ],
   [
    "t004",
    "فصل دوم",
    "متن.",
    null,
    "t004",
    "فصل دوم",
    [
     "u5f702fc70eef72ab:51-65"
    ],
    [],
    [],
    "overview",
    [
     "t003"
    ],
    [],
    [],
    [],
    [],
    null,
    null
   ]
  ]
 },
 "nested:standard": {
  "coverage": [
   "u5f702fc70eef72ab:0-13",
   "u5f702fc70eef72ab:13-32",
   "u5f702fc70eef72ab:32-51",
   "u5f702fc70eef72ab:51-65"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "مقدمه. / متن زیر. / متن سوم.",
  "terms": [],
  "title": "فصل",
  "topics": [
   [
    "t001",
    "فصل",
    "مقدمه.",
    null,
    "t001",
    "فصل",
    [
     "u5f702fc70eef72ab:0-13"
    ],
    [],
    [],
    "standard",
    [],
    [],
    [],
    [],
    [],
    null,
    null
   ],
   [
    "t002",
    "زیربخش",
    "متن زیر.",
    "t001",
    "t001",
    "فصل",
    [
     "u5f702fc70eef72ab:13-32"
    ],
    [],
    [],
    "standard",
    [
     "t001"
    ],
    [],
    [],
    [],
    [],
    null,
    null
   ],
   [
    "t003",
    "زیرتر",
    "متن سوم.",
    "t002",
    "t001",
    "فصل",
    [
     "u5f702fc70eef72ab:32-51"
    ],
    [],
    [],
    "standard",
    [
     "t002"
    ],
    [],
    [],
    [],
    [],
    null,
    null
   ],
   [
    "t004",
    "فصل دوم",
    "متن.",
    null,
    "t004",
    "فصل دوم",
    [
     "u5f702fc70eef72ab:51-65"
    ],
    [],
    [],
    "standard",
    [
     "t003"
    ],
    [],
    [],
    [],
    [],
    null,
    null
   ]
  ]
 },
 "numbers:overview": {
  "coverage": [
   "ubf9596959bfeb9b4:0-47"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "طول 75 mm و دما 12 C و تاریخ 2024-05-17.",
  "terms": [],
  "title": "داده",
  "topics": [
   [
    "t001",
    "داده",
    "طول 75 mm و دما 12 C و تاریخ 2024-05-17.",
    null,
    "t001",
    "داده",
    [
     "ubf9596959bfeb9b4:0-47"
    ],
    [],
    [],
    "overview",
    [],
    [
     "طول 75 mm و دما 12 C و تاریخ 2024-05-17."
    ],
    [],
    [
     "75 mm",
     "12",
     "2024-05-17"
    ],
    [
     "dates",
     "numbers",
     "units"
    ],
    null,
    null
   ]
  ]
 },
 "numbers:standard": {
  "coverage": [
   "ubf9596959bfeb9b4:0-47"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "طول 75 mm و دما 12 C و تاریخ 2024-05-17.",
  "terms": [],
  "title": "داده",
  "topics": [
   [
    "t001",
    "داده",
    "طول 75 mm و دما 12 C و تاریخ 2024-05-17.",
    null,
    "t001",
    "داده",
    [
     "ubf9596959bfeb9b4:0-47"
    ],
    [],
    [],
    "standard",
    [],
    [
     "طول 75 mm و دما 12 C و تاریخ 2024-05-17."
    ],
    [],
    [
     "75 mm",
     "12",
     "2024-05-17"
    ],
    [
     "dates",
     "numbers",
     "units"
    ],
    null,
    null
   ]
  ]
 },
 "refine_disabled": {
  "coverage": [
   "uaa91651ceccd526c:0-71",
   "uaa91651ceccd526c:71-142",
   "uaa91651ceccd526c:142-213",
   "uaa91651ceccd526c:213-284",
   "uaa91651ceccd526c:284-355",
   "uaa91651ceccd526c:355-426",
   "uaa91651ceccd526c:426-497",
   "uaa91651ceccd526c:497-566"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
  "terms": [],
  "title": "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
  "topics": [
   [
    "t001",
    "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
    "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
    null,
    "document",
    "Document",
    [
     "uaa91651ceccd526c:0-71",
     "uaa91651ceccd526c:71-142",
     "uaa91651ceccd526c:142-213",
     "uaa91651ceccd526c:213-284",
     "uaa91651ceccd526c:284-355",
     "uaa91651ceccd526c:355-426",
     "uaa91651ceccd526c:426-497",
     "uaa91651ceccd526c:497-566"
    ],
    [],
    [],
    "standard",
    [],
    [
     "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 1 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 2 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 3 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 4 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 5 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 6 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 7 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن."
    ],
    [],
    [
     "0",
     "1",
     "2",
     "3",
     "4",
     "5",
     "6",
     "7"
    ],
    [
     "numbers"
    ],
    null,
    null
   ]
  ]
 },
 "refine_invalid": {
  "coverage": [
   "uaa91651ceccd526c:0-71",
   "uaa91651ceccd526c:71-142",
   "uaa91651ceccd526c:142-213",
   "uaa91651ceccd526c:213-284",
   "uaa91651ceccd526c:284-355",
   "uaa91651ceccd526c:355-426",
   "uaa91651ceccd526c:426-497",
   "uaa91651ceccd526c:497-566"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
  "terms": [],
  "title": "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
  "topics": [
   [
    "t001",
    "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
    "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
    null,
    "document",
    "Document",
    [
     "uaa91651ceccd526c:0-71",
     "uaa91651ceccd526c:71-142",
     "uaa91651ceccd526c:142-213",
     "uaa91651ceccd526c:213-284",
     "uaa91651ceccd526c:284-355",
     "uaa91651ceccd526c:355-426",
     "uaa91651ceccd526c:426-497",
     "uaa91651ceccd526c:497-566"
    ],
    [],
    [],
    "standard",
    [],
    [
     "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 1 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 2 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 3 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 4 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 5 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 6 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 7 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن."
    ],
    [],
    [
     "0",
     "1",
     "2",
     "3",
     "4",
     "5",
     "6",
     "7"
    ],
    [
     "numbers"
    ],
    null,
    null
   ]
  ]
 },
 "refine_same_title": {
  "coverage": [
   "uaa91651ceccd526c:0-71",
   "uaa91651ceccd526c:71-142",
   "uaa91651ceccd526c:142-213",
   "uaa91651ceccd526c:213-284",
   "uaa91651ceccd526c:284-355",
   "uaa91651ceccd526c:355-426",
   "uaa91651ceccd526c:426-497",
   "uaa91651ceccd526c:497-566"
  ],
  "metadata": {
   "refined_windows": "1"
  },
  "planner": "llm",
  "schema": 2,
  "summary": "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
  "terms": [],
  "title": "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
  "topics": [
   [
    "t001",
    "پاراگراف ش",
    "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
    null,
    "document",
    "Document",
    [
     "uaa91651ceccd526c:0-71",
     "uaa91651ceccd526c:71-142",
     "uaa91651ceccd526c:142-213",
     "uaa91651ceccd526c:213-284",
     "uaa91651ceccd526c:284-355",
     "uaa91651ceccd526c:355-426",
     "uaa91651ceccd526c:426-497",
     "uaa91651ceccd526c:497-566"
    ],
    [],
    [],
    "standard",
    [],
    [
     "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 1 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 2 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 3 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 4 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 5 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 6 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 7 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن."
    ],
    [],
    [
     "0",
     "1",
     "2",
     "3",
     "4",
     "5",
     "6",
     "7"
    ],
    [
     "numbers"
    ],
    null,
    null
   ]
  ]
 },
 "refine_split": {
  "coverage": [
   "uaa91651ceccd526c:0-71",
   "uaa91651ceccd526c:71-142",
   "uaa91651ceccd526c:142-213",
   "uaa91651ceccd526c:213-284",
   "uaa91651ceccd526c:284-355",
   "uaa91651ceccd526c:355-426",
   "uaa91651ceccd526c:426-497",
   "uaa91651ceccd526c:497-566"
  ],
  "metadata": {
   "refined_windows": "1"
  },
  "planner": "llm",
  "schema": 2,
  "summary": "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن. / پاراگراف شمارهٔ 1 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
  "terms": [],
  "title": "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
  "topics": [
   [
    "t001",
    "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
    "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
    null,
    "document",
    "Document",
    [
     "uaa91651ceccd526c:0-71"
    ],
    [],
    [],
    "standard",
    [],
    [
     "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن."
    ],
    [],
    [
     "0"
    ],
    [
     "numbers"
    ],
    null,
    null
   ],
   [
    "t002",
    "پاراگراف شمارهٔ 1 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
    "پاراگراف شمارهٔ 1 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
    null,
    "document",
    "Document",
    [
     "uaa91651ceccd526c:71-142",
     "uaa91651ceccd526c:142-213",
     "uaa91651ceccd526c:213-284",
     "uaa91651ceccd526c:284-355",
     "uaa91651ceccd526c:355-426",
     "uaa91651ceccd526c:426-497",
     "uaa91651ceccd526c:497-566"
    ],
    [],
    [],
    "standard",
    [
     "t001"
    ],
    [
     "پاراگراف شمارهٔ 1 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 2 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 3 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 4 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 5 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 6 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن.",
     "پاراگراف شمارهٔ 7 با متن کافی برای جدا شدن و جزئیات بیشتر در این متن."
    ],
    [],
    [
     "1",
     "2",
     "3",
     "4",
     "5",
     "6",
     "7"
    ],
    [
     "numbers"
    ],
    null,
    null
   ]
  ]
 },
 "single:overview": {
  "coverage": [
   "uf6efab070db1e9ce:0-17"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "یک پاراگراف ساده.",
  "terms": [],
  "title": "یک پاراگراف ساده.",
  "topics": [
   [
    "t001",
    "یک پاراگراف ساده.",
    "یک پاراگراف ساده.",
    null,
    "document",
    "Document",
    [
     "uf6efab070db1e9ce:0-17"
    ],
    [],
    [],
    "overview",
    [],
    [],
    [],
    [],
    [],
    null,
    null
   ]
  ]
 },
 "single:standard": {
  "coverage": [
   "uf6efab070db1e9ce:0-17"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "یک پاراگراف ساده.",
  "terms": [],
  "title": "یک پاراگراف ساده.",
  "topics": [
   [
    "t001",
    "یک پاراگراف ساده.",
    "یک پاراگراف ساده.",
    null,
    "document",
    "Document",
    [
     "uf6efab070db1e9ce:0-17"
    ],
    [],
    [],
    "standard",
    [],
    [],
    [],
    [],
    [],
    null,
    null
   ]
  ]
 },
 "slide_labels:overview": {
  "coverage": [
   "u648233195844b0cd:0-23",
   "u648233195844b0cd:23-41"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "متن اسلاید. / متن دوم.",
  "terms": [
   "Slide"
  ],
  "title": "Slide 1",
  "topics": [
   [
    "t001",
    "Slide 1",
    "متن اسلاید.",
    null,
    "t001",
    "Slide 1",
    [
     "u648233195844b0cd:0-23"
    ],
    [],
    [
     "Slide"
    ],
    "overview",
    [],
    [],
    [
     "Slide"
    ],
    [],
    [
     "terminology"
    ],
    null,
    null
   ],
   [
    "t002",
    "Slide 2",
    "متن دوم.",
    null,
    "t002",
    "Slide 2",
    [
     "u648233195844b0cd:23-41"
    ],
    [],
    [
     "Slide"
    ],
    "overview",
    [
     "t001"
    ],
    [],
    [
     "Slide"
    ],
    [],
    [
     "terminology"
    ],
    null,
    null
   ]
  ]
 },
 "slide_labels:standard": {
  "coverage": [
   "u648233195844b0cd:0-23",
   "u648233195844b0cd:23-41"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "متن اسلاید. / متن دوم.",
  "terms": [
   "Slide"
  ],
  "title": "Slide 1",
  "topics": [
   [
    "t001",
    "Slide 1",
    "متن اسلاید.",
    null,
    "t001",
    "Slide 1",
    [
     "u648233195844b0cd:0-23"
    ],
    [],
    [
     "Slide"
    ],
    "standard",
    [],
    [],
    [
     "Slide"
    ],
    [],
    [
     "terminology"
    ],
    null,
    null
   ],
   [
    "t002",
    "Slide 2",
    "متن دوم.",
    null,
    "t002",
    "Slide 2",
    [
     "u648233195844b0cd:23-41"
    ],
    [],
    [
     "Slide"
    ],
    "standard",
    [
     "t001"
    ],
    [],
    [
     "Slide"
    ],
    [],
    [
     "terminology"
    ],
    null,
    null
   ]
  ]
 },
 "titles_dup:overview": {
  "coverage": [
   "ufd9edc41cc0f3dc3:0-23",
   "ufd9edc41cc0f3dc3:23-44"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "متن یک. / متن دو.",
  "terms": [],
  "title": "عنوان یکسان",
  "topics": [
   [
    "t001",
    "عنوان یکسان",
    "متن یک.",
    null,
    "t001",
    "عنوان یکسان",
    [
     "ufd9edc41cc0f3dc3:0-23"
    ],
    [],
    [],
    "overview",
    [],
    [],
    [],
    [],
    [],
    null,
    null
   ],
   [
    "t002",
    "عنوان یکسان",
    "متن دو.",
    null,
    "t002",
    "عنوان یکسان",
    [
     "ufd9edc41cc0f3dc3:23-44"
    ],
    [],
    [],
    "overview",
    [
     "t001"
    ],
    [],
    [],
    [],
    [],
    null,
    "t001"
   ]
  ]
 },
 "titles_dup:standard": {
  "coverage": [
   "ufd9edc41cc0f3dc3:0-23",
   "ufd9edc41cc0f3dc3:23-44"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "متن یک. / متن دو.",
  "terms": [],
  "title": "عنوان یکسان",
  "topics": [
   [
    "t001",
    "عنوان یکسان",
    "متن یک.",
    null,
    "t001",
    "عنوان یکسان",
    [
     "ufd9edc41cc0f3dc3:0-23"
    ],
    [],
    [],
    "standard",
    [],
    [],
    [],
    [],
    [],
    null,
    null
   ],
   [
    "t002",
    "عنوان یکسان",
    "متن دو.",
    null,
    "t002",
    "عنوان یکسان",
    [
     "ufd9edc41cc0f3dc3:23-44"
    ],
    [],
    [],
    "standard",
    [
     "t001"
    ],
    [],
    [],
    [],
    [],
    null,
    "t001"
   ]
  ]
 },
 "unheaded_long:overview": {
  "coverage": [
   "ufb7666cbe7588e69:0-131",
   "ufb7666cbe7588e69:131-262",
   "ufb7666cbe7588e69:262-393",
   "ufb7666cbe7588e69:393-524",
   "ufb7666cbe7588e69:524-655",
   "ufb7666cbe7588e69:655-784"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن.",
  "terms": [],
  "title": "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن.",
  "topics": [
   [
    "t001",
    "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن.",
    "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن.",
    null,
    "document",
    "Document",
    [
     "ufb7666cbe7588e69:0-131",
     "ufb7666cbe7588e69:131-262",
     "ufb7666cbe7588e69:262-393",
     "ufb7666cbe7588e69:393-524",
     "ufb7666cbe7588e69:524-655",
     "ufb7666cbe7588e69:655-784"
    ],
    [],
    [],
    "overview",
    [],
    [
     "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن.",
     "پاراگراف شمارهٔ 1 با متن کافی برای جدا شدن.",
     "پاراگراف شمارهٔ 2 با متن کافی برای جدا شدن.",
     "پاراگراف شمارهٔ 3 با متن کافی برای جدا شدن.",
     "پاراگراف شمارهٔ 4 با متن کافی برای جدا شدن.",
     "پاراگراف شمارهٔ 5 با متن کافی برای جدا شدن."
    ],
    [],
    [
     "0",
     "1",
     "2",
     "3",
     "4",
     "5"
    ],
    [
     "numbers"
    ],
    null,
    null
   ]
  ]
 },
 "unheaded_long:standard": {
  "coverage": [
   "ufb7666cbe7588e69:0-131",
   "ufb7666cbe7588e69:131-262",
   "ufb7666cbe7588e69:262-393",
   "ufb7666cbe7588e69:393-524",
   "ufb7666cbe7588e69:524-655",
   "ufb7666cbe7588e69:655-784"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن.",
  "terms": [],
  "title": "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن.",
  "topics": [
   [
    "t001",
    "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن.",
    "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن.",
    null,
    "document",
    "Document",
    [
     "ufb7666cbe7588e69:0-131",
     "ufb7666cbe7588e69:131-262",
     "ufb7666cbe7588e69:262-393",
     "ufb7666cbe7588e69:393-524",
     "ufb7666cbe7588e69:524-655",
     "ufb7666cbe7588e69:655-784"
    ],
    [],
    [],
    "standard",
    [],
    [
     "پاراگراف شمارهٔ 0 با متن کافی برای جدا شدن.",
     "پاراگراف شمارهٔ 1 با متن کافی برای جدا شدن.",
     "پاراگراف شمارهٔ 2 با متن کافی برای جدا شدن.",
     "پاراگراف شمارهٔ 3 با متن کافی برای جدا شدن.",
     "پاراگراف شمارهٔ 4 با متن کافی برای جدا شدن.",
     "پاراگراف شمارهٔ 5 با متن کافی برای جدا شدن."
    ],
    [],
    [
     "0",
     "1",
     "2",
     "3",
     "4",
     "5"
    ],
    [
     "numbers"
    ],
    null,
    null
   ]
  ]
 },
 "unheaded_short:overview": {
  "coverage": [
   "uda5be98141132be2:0-14",
   "uda5be98141132be2:14-26",
   "uda5be98141132be2:26-36"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "جملهٔ کوتاه.",
  "terms": [],
  "title": "جملهٔ کوتاه.",
  "topics": [
   [
    "t001",
    "جملهٔ کوتاه.",
    "جملهٔ کوتاه.",
    null,
    "document",
    "Document",
    [
     "uda5be98141132be2:0-14",
     "uda5be98141132be2:14-26",
     "uda5be98141132be2:26-36"
    ],
    [],
    [],
    "overview",
    [],
    [],
    [],
    [],
    [],
    null,
    null
   ]
  ]
 },
 "unheaded_short:standard": {
  "coverage": [
   "uda5be98141132be2:0-14",
   "uda5be98141132be2:14-26",
   "uda5be98141132be2:26-36"
  ],
  "metadata": null,
  "planner": "deterministic",
  "schema": 2,
  "summary": "جملهٔ کوتاه.",
  "terms": [],
  "title": "جملهٔ کوتاه.",
  "topics": [
   [
    "t001",
    "جملهٔ کوتاه.",
    "جملهٔ کوتاه.",
    null,
    "document",
    "Document",
    [
     "uda5be98141132be2:0-14",
     "uda5be98141132be2:14-26",
     "uda5be98141132be2:26-36"
    ],
    [],
    [],
    "standard",
    [],
    [],
    [],
    [],
    [],
    null,
    null
   ]
  ]
 }
}""")


@pytest.mark.parametrize("key", sorted(k for k in EXPECTED if not k.startswith(("refine", "_parse"))))
def test_deterministic_plan_is_unchanged(key):
    name, depth = key.split(":")
    assert snapshot(build_deterministic_plan(NormalizedDocument.from_source_text(SOURCES[name]),
                                             depth=depth)) == EXPECTED[key]


def test_parse_window_matrix_is_unchanged():
    text = "\n\n".join(f"پاراگراف شمارهٔ {i} با متن کافی برای جدا شدن." for i in range(4))
    document = NormalizedDocument.from_source_text(text)
    blocks = document.source_blocks
    boundary = _boundaries(document, blocks)[0]
    valid = {"topics": [{"start_block": 1, "end_block": len(blocks), "title": "پاراگراف"}]}
    observed = {"valid": [[b.start, b.end, b.title] for b in _parse_window(valid, boundary, blocks)]}
    invalid = {
        "not_dict": ["x"], "wrong_keys": {"topics": [], "extra": 1}, "empty": {"topics": []},
        "too_many": {"topics": [{"start_block": 1, "end_block": 1, "title": "پاراگراف"}] * 40},
        "bad_item": {"topics": ["x"]},
        "bad_fields": {"topics": [{"start_block": 1, "end_block": 1, "title": "پاراگراف", "x": 1}]},
        "bad_start": {"topics": [{"start_block": 2, "end_block": 2, "title": "پاراگراف"}]},
        "bool_int": {"topics": [{"start_block": True, "end_block": 1, "title": "پاراگراف"}]},
        "bad_title": {"topics": [{"start_block": 1, "end_block": 1, "title": "  پاراگراف"}]},
        "short_title": {"topics": [{"start_block": 1, "end_block": 1, "title": "ا"}]},
        "not_excerpt": {"topics": [{"start_block": 1, "end_block": 1, "title": "متن ناموجود"}]},
        "no_partition": {"topics": [{"start_block": 1, "end_block": 1, "title": "پاراگراف"}]},
    }
    for name, payload in invalid.items():
        try:
            _parse_window(payload, boundary, blocks)
        except Exception as exc:  # noqa: BLE001 - failure mode is part of the contract
            observed[name] = f"{type(exc).__name__}: {exc}"
        else:
            observed[name] = "no error"
    assert observed == EXPECTED["_parse_window"]


def _refine(reply, settings=None) -> dict:
    text = LONG_TEXT
    document = NormalizedDocument.from_source_text(text)
    plan = build_deterministic_plan(document)

    async def complete(*_args, **kwargs):
        return reply(json.loads(kwargs["user"]))

    with patch("gamas.booklet.planning.LLM_PLANNER_MIN_CHARS", 0), \
            patch("gamas.llm.complete_json", side_effect=complete):
        result = asyncio.run(maybe_refine_plan(plan, document, settings or _planner_settings(True), object()))
    return snapshot(result)


LONG_TEXT = "\n\n".join(f"پاراگراف شمارهٔ {i} با متن کافی برای جدا شدن و جزئیات بیشتر در این متن." for i in range(8))
REPLIES = {
    "refine_disabled": (_planner_settings(False), lambda data: {"topics": []}),
    "refine_invalid": (_planner_settings(True), lambda data: {"topics": ["bad"]}),
    "refine_same_title": (_planner_settings(True), lambda data: {"topics": [
        {"start_block": 1, "end_block": len(data["blocks"]),
         "title": data["blocks"][0].strip()[:10].strip() or "پاراگراف"}]}),
    "refine_split": (_planner_settings(True), lambda data: {"topics": [
        {"start_block": 1, "end_block": 1, "title": _valid_title(data["blocks"][0])},
        {"start_block": 2, "end_block": len(data["blocks"]), "title": _valid_title(data["blocks"][1])}]}),
}


@pytest.mark.parametrize("name", sorted(REPLIES))
def test_refinement_paths_are_unchanged(name):
    settings, reply = REPLIES[name]
    assert _refine(reply, settings) == EXPECTED[name]
