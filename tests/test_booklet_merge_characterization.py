"""Characterization matrix for deterministic booklet merging.

``merge_structured_notes`` combines the validated pieces of one booklet without
paraphrasing: equivalent adjacent sections are combined, identifier collisions
and parent conflicts are reported, provenance is unioned, and global learning
materials are deduplicated. This matrix pins the merged artifact and its
conflict report for every branch of the merge.
"""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from gamas import notes as n
from gamas.booklet.merge import merge_structured_notes


def snapshot(pieces):
    try:
        merged = merge_structured_notes(pieces)
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    return {
        "sections": [[s.section_id, s.heading, s.topic_id, s.parent_topic_id,
                      list(s.paragraphs), list(s.source_block_ids), list(s.source_locators),
                      s.table.caption if s.table else None, [t.caption for t in s.tables]] for s in merged.sections],
        "conflicts": [[c.kind, list(c.identifiers)] for c in merged.merge_conflicts],
        "glossary": [[g.term, g.definition] for g in merged.glossary],
        "title": merged.title, "subtitle": merged.subtitle, "summary": merged.summary,
        "quality": merged.quality_state, "mode": merged.note_mode,
        "ranges": [list(r) if not isinstance(r, tuple) else [getattr(x, 'start_offset', x) for x in r] for r in merged.input_ranges] if merged.input_ranges else [],
        "key_points": list(merged.key_points), "objectives": list(merged.learning_objectives),
        "review": list(merged.review_questions), "tips": [[t.kind, t.text] for t in merged.practical_tips],
        "mistakes": list(merged.common_mistakes), "final": list(merged.final_review),
        "practice": [[p.question, p.kind, p.answer] for p in merged.practice_questions],
        "recoveries": list(merged.semantic_recoveries),
        "failed": [[getattr(f, 'section_id', None), getattr(f, 'reason', None)] for f in merged.failed_sections],
    }

A = n.NoteSection("انتقال", paragraphs=("واحدها بررسی شدند.", "طول نمونه 5 cm است."),
                  definitions=(n.NoteDefinition("طول", "فاصلهٔ دو نقطه"),),
                  source_locators=("صفحهٔ نخست",), source_block_ids=("block-a",))
B = n.NoteSection("ادامهٔ انتقال", paragraphs=("واحدها بررسی شدند.", "طول نمونه 7 cm است.", "طول نمونه 5 mm است."),
                  definitions=(n.NoteDefinition("طول", "فاصله در راستای نمونه"),),
                  source_locators=("صفحهٔ دوم",), source_block_ids=("block-b",))
same_id = replace(A, paragraphs=("متن دیگری",), section_id="same")
other = replace(A, paragraphs=("گفتار متفاوت",), section_id="same")
no_content = n.NoteSection("خالی")
split_first = replace(A, section_id="t001:100-200:0-100", topic_id="t001", paragraphs=("بخش یک",))
split_second = replace(B, section_id="t001:0-100:200-300", topic_id="t001", paragraphs=("بخش دو",))
steps_a = replace(A, section_id="s1", steps=("گام یک",), topic_id="t1")
steps_b = replace(B, section_id="s2", steps=("گام دو",), topic_id="t1")
locator_overflow_a = replace(A, section_id="l1", source_locators=tuple(f"loc{i}" for i in range(12)))
locator_overflow_b = replace(B, section_id="l2", source_locators=tuple(f"loc{i}" for i in range(12, 24)))
parent_mismatch_a = replace(A, section_id="p1", topic_id="t9", parent_topic_id="root")
parent_mismatch_b = replace(B, section_id="p2", topic_id="t9", parent_topic_id="other")
table_a = replace(A, section_id="tb1", table=n.NoteTable(["h"], [["v"]], "گروه نخست"))
table_b = replace(B, section_id="tb2", table=n.NoteTable(["h"], [["w"]], "گروه دوم"))
repeated = replace(A, section_id="dup", paragraphs=("تکرار دقیق", "تکرار دقیق"))



CASES = {
    "empty": lambda: [],
    "single": lambda: [n.StructuredNotes(sections=(A,))],
    "single_empty": lambda: [n.StructuredNotes()],
    "merge_pair": lambda: [n.StructuredNotes(sections=(A,)), n.StructuredNotes(sections=(B,))],
    "duplicate_id_conflict": lambda: [n.StructuredNotes(sections=(same_id, other))],
    "duplicate_id_identical": lambda: [n.StructuredNotes(sections=(same_id, replace(same_id)))],
    "no_content_skipped": lambda: [n.StructuredNotes(sections=(no_content, A))],
    "split_continuation": lambda: [n.StructuredNotes(sections=(split_first, split_second))],
    "different_steps": lambda: [n.StructuredNotes(sections=(steps_a, steps_b))],
    "locator_overflow": lambda: [n.StructuredNotes(sections=(locator_overflow_a, locator_overflow_b))],
    "parent_mismatch": lambda: [n.StructuredNotes(sections=(parent_mismatch_a, parent_mismatch_b))],
    "distinct_tables": lambda: [n.StructuredNotes(sections=(table_a,)), n.StructuredNotes(sections=(table_b,))],
    "repeated_content": lambda: [n.StructuredNotes(sections=(repeated,))],
    "multi_piece_globals": lambda: [
        n.StructuredNotes(title="الف", subtitle="زیر", summary="خلاصه الف", sections=(A,),
                          key_points=("kp1",), learning_objectives=("lo1",), review_questions=("rq1",),
                          practical_tips=(n.PracticalTip("نکته", "tip1"),), common_mistakes=("cm1",),
                          final_review=("fr1",), quality_state=n.QUALITY_DEGRADED),
        n.StructuredNotes(title="", subtitle="", summary="خلاصه ب", sections=(B,),
                          key_points=("kp1", "kp2"), learning_objectives=("lo1", "lo2"),
                          review_questions=("rq2",),
                          practical_tips=(n.PracticalTip("نکته", "tip1"), n.PracticalTip("آزمونی", "tip2")),
                          common_mistakes=("cm2",), final_review=("fr2",), quality_state=n.QUALITY_VERIFIED),
    ],
}

EXPECTED = json.loads(r"""{
 "different_steps": {
  "conflicts": [
   [
    "potential_value_conflict",
    [
     "s1",
     "s2"
    ]
   ]
  ],
  "failed": [],
  "final": [],
  "glossary": [],
  "key_points": [],
  "mistakes": [],
  "mode": "full",
  "objectives": [],
  "practice": [],
  "quality": "VERIFIED",
  "ranges": [],
  "recoveries": [],
  "review": [],
  "sections": [
   [
    "s1",
    "انتقال",
    "t1",
    null,
    [
     "واحدها بررسی شدند.",
     "طول نمونه 5 cm است."
    ],
    [
     "block-a"
    ],
    [
     "صفحهٔ نخست"
    ],
    null,
    []
   ],
   [
    "s2",
    "ادامهٔ انتقال",
    "t1",
    null,
    [
     "واحدها بررسی شدند.",
     "طول نمونه 7 cm است.",
     "طول نمونه 5 mm است."
    ],
    [
     "block-b"
    ],
    [
     "صفحهٔ دوم"
    ],
    null,
    []
   ]
  ],
  "subtitle": "",
  "summary": "",
  "tips": [],
  "title": ""
 },
 "distinct_tables": {
  "conflicts": [
   [
    "potential_value_conflict",
    [
     "tb1",
     "tb2"
    ]
   ]
  ],
  "failed": [],
  "final": [],
  "glossary": [],
  "key_points": [],
  "mistakes": [],
  "mode": "full",
  "objectives": [],
  "practice": [],
  "quality": "VERIFIED",
  "ranges": [],
  "recoveries": [],
  "review": [],
  "sections": [
   [
    "tb1",
    "انتقال",
    "",
    null,
    [
     "واحدها بررسی شدند.",
     "طول نمونه 5 cm است."
    ],
    [
     "block-a"
    ],
    [
     "صفحهٔ نخست"
    ],
    "گروه نخست",
    []
   ],
   [
    "tb2",
    "ادامهٔ انتقال",
    "",
    null,
    [
     "واحدها بررسی شدند.",
     "طول نمونه 7 cm است.",
     "طول نمونه 5 mm است."
    ],
    [
     "block-b"
    ],
    [
     "صفحهٔ دوم"
    ],
    "گروه دوم",
    []
   ]
  ],
  "subtitle": "",
  "summary": "",
  "tips": [],
  "title": ""
 },
 "duplicate_id_conflict": {
  "conflicts": [
   [
    "section_id",
    [
     "same",
     "same~2"
    ]
   ]
  ],
  "failed": [],
  "final": [],
  "glossary": [],
  "key_points": [],
  "mistakes": [],
  "mode": "full",
  "objectives": [],
  "practice": [],
  "quality": "VERIFIED",
  "ranges": [],
  "recoveries": [],
  "review": [],
  "sections": [
   [
    "same",
    "انتقال",
    "",
    null,
    [
     "متن دیگری"
    ],
    [
     "block-a"
    ],
    [
     "صفحهٔ نخست"
    ],
    null,
    []
   ],
   [
    "same~2",
    "انتقال",
    "",
    null,
    [
     "گفتار متفاوت"
    ],
    [
     "block-a"
    ],
    [
     "صفحهٔ نخست"
    ],
    null,
    []
   ]
  ],
  "subtitle": "",
  "summary": "",
  "tips": [],
  "title": ""
 },
 "duplicate_id_identical": {
  "conflicts": [],
  "failed": [],
  "final": [],
  "glossary": [],
  "key_points": [],
  "mistakes": [],
  "mode": "full",
  "objectives": [],
  "practice": [],
  "quality": "VERIFIED",
  "ranges": [],
  "recoveries": [],
  "review": [],
  "sections": [
   [
    "same",
    "انتقال",
    "",
    null,
    [
     "متن دیگری"
    ],
    [
     "block-a"
    ],
    [
     "صفحهٔ نخست"
    ],
    null,
    []
   ]
  ],
  "subtitle": "",
  "summary": "",
  "tips": [],
  "title": ""
 },
 "empty": {
  "error": "StructuringError: پاسخ سرویس تولید جزوه خالی بود."
 },
 "locator_overflow": {
  "conflicts": [
   [
    "potential_value_conflict",
    [
     "l1",
     "l2"
    ]
   ]
  ],
  "failed": [],
  "final": [],
  "glossary": [],
  "key_points": [],
  "mistakes": [],
  "mode": "full",
  "objectives": [],
  "practice": [],
  "quality": "VERIFIED",
  "ranges": [],
  "recoveries": [],
  "review": [],
  "sections": [
   [
    "l1",
    "انتقال",
    "",
    null,
    [
     "واحدها بررسی شدند.",
     "طول نمونه 5 cm است."
    ],
    [
     "block-a"
    ],
    [
     "loc0",
     "loc1",
     "loc2",
     "loc3",
     "loc4",
     "loc5",
     "loc6",
     "loc7",
     "loc8",
     "loc9",
     "loc10",
     "loc11"
    ],
    null,
    []
   ],
   [
    "l2",
    "ادامهٔ انتقال",
    "",
    null,
    [
     "واحدها بررسی شدند.",
     "طول نمونه 7 cm است.",
     "طول نمونه 5 mm است."
    ],
    [
     "block-b"
    ],
    [
     "loc12",
     "loc13",
     "loc14",
     "loc15",
     "loc16",
     "loc17",
     "loc18",
     "loc19",
     "loc20",
     "loc21",
     "loc22",
     "loc23"
    ],
    null,
    []
   ]
  ],
  "subtitle": "",
  "summary": "",
  "tips": [],
  "title": ""
 },
 "merge_pair": {
  "conflicts": [
   [
    "potential_value_conflict",
    [
     "@position:1",
     "@position:1"
    ]
   ]
  ],
  "failed": [],
  "final": [],
  "glossary": [],
  "key_points": [],
  "mistakes": [],
  "mode": "full",
  "objectives": [],
  "practice": [],
  "quality": "VERIFIED",
  "ranges": [],
  "recoveries": [],
  "review": [],
  "sections": [
   [
    "",
    "انتقال",
    "",
    null,
    [
     "واحدها بررسی شدند.",
     "طول نمونه 5 cm است.",
     "طول نمونه 7 cm است.",
     "طول نمونه 5 mm است."
    ],
    [
     "block-a",
     "block-b"
    ],
    [
     "صفحهٔ نخست",
     "صفحهٔ دوم"
    ],
    null,
    []
   ]
  ],
  "subtitle": "",
  "summary": "",
  "tips": [],
  "title": ""
 },
 "multi_piece_globals": {
  "conflicts": [
   [
    "potential_value_conflict",
    [
     "@position:1",
     "@position:1"
    ]
   ]
  ],
  "failed": [],
  "final": [
   "fr1",
   "fr2"
  ],
  "glossary": [],
  "key_points": [
   "kp1",
   "kp2"
  ],
  "mistakes": [
   "cm1",
   "cm2"
  ],
  "mode": "full",
  "objectives": [
   "lo1",
   "lo2"
  ],
  "practice": [],
  "quality": "DEGRADED",
  "ranges": [],
  "recoveries": [],
  "review": [
   "rq1",
   "rq2"
  ],
  "sections": [
   [
    "",
    "انتقال",
    "",
    null,
    [
     "واحدها بررسی شدند.",
     "طول نمونه 5 cm است.",
     "طول نمونه 7 cm است.",
     "طول نمونه 5 mm است."
    ],
    [
     "block-a",
     "block-b"
    ],
    [
     "صفحهٔ نخست",
     "صفحهٔ دوم"
    ],
    null,
    []
   ]
  ],
  "subtitle": "زیر",
  "summary": "خلاصه الف خلاصه ب",
  "tips": [
   [
    "کاربردی",
    "نکته"
   ],
   [
    "کاربردی",
    "آزمونی"
   ]
  ],
  "title": "الف"
 },
 "no_content_skipped": {
  "conflicts": [],
  "failed": [],
  "final": [],
  "glossary": [],
  "key_points": [],
  "mistakes": [],
  "mode": "full",
  "objectives": [],
  "practice": [],
  "quality": "VERIFIED",
  "ranges": [],
  "recoveries": [],
  "review": [],
  "sections": [
   [
    "",
    "انتقال",
    "",
    null,
    [
     "واحدها بررسی شدند.",
     "طول نمونه 5 cm است."
    ],
    [
     "block-a"
    ],
    [
     "صفحهٔ نخست"
    ],
    null,
    []
   ]
  ],
  "subtitle": "",
  "summary": "",
  "tips": [],
  "title": ""
 },
 "parent_mismatch": {
  "conflicts": [
   [
    "topic_parent",
    [
     "t9"
    ]
   ],
   [
    "potential_value_conflict",
    [
     "p1",
     "p2"
    ]
   ]
  ],
  "failed": [],
  "final": [],
  "glossary": [],
  "key_points": [],
  "mistakes": [],
  "mode": "full",
  "objectives": [],
  "practice": [],
  "quality": "VERIFIED",
  "ranges": [],
  "recoveries": [],
  "review": [],
  "sections": [
   [
    "p1",
    "انتقال",
    "t9",
    "root",
    [
     "واحدها بررسی شدند.",
     "طول نمونه 5 cm است."
    ],
    [
     "block-a"
    ],
    [
     "صفحهٔ نخست"
    ],
    null,
    []
   ],
   [
    "p2",
    "ادامهٔ انتقال",
    "t9",
    "other",
    [
     "واحدها بررسی شدند.",
     "طول نمونه 7 cm است.",
     "طول نمونه 5 mm است."
    ],
    [
     "block-b"
    ],
    [
     "صفحهٔ دوم"
    ],
    null,
    []
   ]
  ],
  "subtitle": "",
  "summary": "",
  "tips": [],
  "title": ""
 },
 "repeated_content": {
  "conflicts": [],
  "failed": [],
  "final": [],
  "glossary": [],
  "key_points": [],
  "mistakes": [],
  "mode": "full",
  "objectives": [],
  "practice": [],
  "quality": "VERIFIED",
  "ranges": [],
  "recoveries": [],
  "review": [],
  "sections": [
   [
    "dup",
    "انتقال",
    "",
    null,
    [
     "تکرار دقیق",
     "تکرار دقیق"
    ],
    [
     "block-a"
    ],
    [
     "صفحهٔ نخست"
    ],
    null,
    []
   ]
  ],
  "subtitle": "",
  "summary": "",
  "tips": [],
  "title": ""
 },
 "single": {
  "conflicts": [],
  "failed": [],
  "final": [],
  "glossary": [],
  "key_points": [],
  "mistakes": [],
  "mode": "full",
  "objectives": [],
  "practice": [],
  "quality": "VERIFIED",
  "ranges": [],
  "recoveries": [],
  "review": [],
  "sections": [
   [
    "",
    "انتقال",
    "",
    null,
    [
     "واحدها بررسی شدند.",
     "طول نمونه 5 cm است."
    ],
    [
     "block-a"
    ],
    [
     "صفحهٔ نخست"
    ],
    null,
    []
   ]
  ],
  "subtitle": "",
  "summary": "",
  "tips": [],
  "title": ""
 },
 "single_empty": {
  "error": "StructuringError: ساختار جزوهٔ دریافتی خالی بود."
 },
 "split_continuation": {
  "conflicts": [],
  "failed": [],
  "final": [],
  "glossary": [],
  "key_points": [],
  "mistakes": [],
  "mode": "full",
  "objectives": [],
  "practice": [],
  "quality": "VERIFIED",
  "ranges": [],
  "recoveries": [],
  "review": [],
  "sections": [
   [
    "t001:100-200:0-100",
    "انتقال",
    "t001",
    null,
    [
     "بخش یک"
    ],
    [
     "block-a"
    ],
    [
     "صفحهٔ نخست"
    ],
    null,
    []
   ],
   [
    "t001:0-100:200-300",
    "ادامهٔ انتقال",
    "t001",
    null,
    [
     "بخش دو"
    ],
    [
     "block-b"
    ],
    [
     "صفحهٔ دوم"
    ],
    null,
    []
   ]
  ],
  "subtitle": "",
  "summary": "",
  "tips": [],
  "title": ""
 }
}""")


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_merged_booklet_is_unchanged(name):
    assert snapshot(CASES[name]()) == EXPECTED[name]
