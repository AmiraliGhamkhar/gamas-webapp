"""Characterization matrix for the source-fidelity gate.

``gate_notes`` drops what the source cannot support (tables, tips, objectives,
review questions, locators) and audits what remains. This matrix pins the gated
artifact, the drop counters and the quality report for 19 inputs in strict and
warn mode before Phase 6 decomposed the function.
"""
from __future__ import annotations

import json

import pytest

from dataclasses import replace

from gamas import notes as n
from gamas.booklet.gate import gate_notes

SOURCE = ("طول نمونه در آزمایش برابر 75 mm است. عرض نمونه 40 mm اندازه‌گیری شد. "
          "مقاومت کششی 420 MPa گزارش شده است. دما 25 °C بود. "
          "همیشه پیش از آزمون، دستگاه را کالیبره کنید. نکته ایمنی: نمونه را محکم ببندید.")

def node(**kw):
    base = {"heading": "اندازه‌گیری", "paragraphs": ("طول نمونه در آزمایش برابر 75 mm است.",),
            "section_id": "node-1", "topic_id": "t001"}
    base.update(kw)
    return n.NoteSection(**base)

def notes(**kw):
    base = {"title": "مرور آزمون نمونه", "sections": (node(),), "final_review": ("طول 75 mm بود.",)}
    base.update(kw)
    return n.StructuredNotes(**base)

def snapshot(result) -> dict:
    gated, report = result
    return {
        "sections": [[s.section_id, s.heading, list(s.paragraphs), len(s.all_tables), list(s.source_locators)]
                     for s in gated.sections],
        "tables": [report.tables_seen, report.tables_accepted, report.tables_rejected],
        "tips": [report.tips_seen, report.tips_accepted, report.tips_rejected, [t.text for t in gated.practical_tips]],
        "objectives": [list(gated.learning_objectives), report.objectives_dropped],
        "questions": [len(gated.review_questions), report.review_questions_dropped],
        "locators_rejected": report.locators_rejected,
        "dropped_cells": list(report.dropped_cells),
        "unsupported": [[c.section_index, c.field, c.claim, round(c.shared_ratio, 6), list(c.span)]
                        for c in report.unsupported_claims],
        "audit": [round(report.audit.number_coverage, 6), round(report.audit.term_coverage, 6),
                  len(report.audit.fabricated)],
        "coverage": round(report.coverage.ratio, 6),
        "summary": report.summary(),
    }


good_table = n.NoteTable(("کمیت", "مقدار"), (("طول نمونه", "75 mm"), ("عرض", "40 mm")))
bad_table = n.NoteTable(("کمیت", "مقدار"), (("طول نمونه", "99 mm"), ("عرض", "40 mm")))
tip = n.PracticalTip("همیشه پیش از آزمون دستگاه را کالیبره کنید.", "همیشه پیش از آزمون، دستگاه را کالیبره کنید.")
bad_tip = n.PracticalTip("همیشه نمونه را دو بار بشویید.", "مطلبی که در منبع نیست")


CASES = {
 "clean": (notes(), True),
 "clean_warn": (notes(), False),
 "good_table": (notes(sections=(node(table=good_table),)), True),
 "bad_table_strict": (notes(sections=(node(table=bad_table),)), True),
 "bad_table_warn": (notes(sections=(node(table=bad_table),)), False),
 "tips_grounded": (notes(practical_tips=(tip,)), True),
 "tips_invented": (notes(practical_tips=(bad_tip,)), True),
 "tips_cap": (notes(practical_tips=tuple(replace(tip, text=f"{tip.text} {i}") for i in range(8))), True),
 "locators": (notes(sections=(node(source_locators=("صفحهٔ نخست", "صفحهٔ گم‌شده")),)), True),
 "locators_warn": (notes(sections=(node(source_locators=("صفحهٔ نخست", "صفحهٔ گم‌شده")),)), False),
 "objectives": (notes(learning_objectives=("طول نمونه را اندازه بگیرید.", "فوتون‌ها کوانتای نورند.")), True),
 "questions": (notes(review_questions=("طول نمونه چند میلی‌متر بود؟", "نظریه ریسمان چیست")), True),
 "empty_section_strict": (notes(sections=(node(paragraphs=()),)), True),
 "empty_section_warn": (notes(sections=(node(paragraphs=()),)), False),
 "invented_claim": (notes(sections=(node(paragraphs=("فوتون‌ها کوانتای نورند.",)),)), True),
 "mode_basic": (notes(), True),
 "tips_cap_strict_five": (notes(practical_tips=tuple(replace(tip, text=f"{tip.text} {i}") for i in range(8))), True),
 "invented_claim_unsupported": (notes(
     sections=(node(paragraphs=("فوتون‌ها کوانتای نورند و جرم سکون دارند.",), heading="فیزیک"),),
     final_review=("جرم سکون فوتون صفر است.",)), True),
 "invented_claim_warn": (notes(
     sections=(node(paragraphs=("فوتون‌ها کوانتای نورند و جرم سکون دارند.",), heading="فیزیک"),),
     final_review=("جرم سکون فوتون صفر است.",)), False),
}

EXPECTED = json.loads(r"""{
 "bad_table_strict": {
  "audit": [
   0.25,
   0.0,
   0
  ],
  "coverage": 0.333333,
  "dropped_cells": [
   "99 mm"
  ],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=0 equivalents=0 sentence_coverage=0.33 tables=0/1 tips=0/0 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   1,
   0,
   1
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": []
 },
 "bad_table_warn": {
  "audit": [
   0.5,
   0.0,
   1
  ],
  "coverage": 0.333333,
  "dropped_cells": [
   "99 mm"
  ],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    1,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.40 number_coverage=0.50 term_coverage=0.00 missing=3 fabricated=1 equivalents=1 sentence_coverage=0.33 tables=0/1 tips=0/0 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   1,
   0,
   1
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": []
 },
 "clean": {
  "audit": [
   0.25,
   0.0,
   0
  ],
  "coverage": 0.333333,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=0 equivalents=0 sentence_coverage=0.33 tables=0/0 tips=0/0 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": []
 },
 "clean_warn": {
  "audit": [
   0.25,
   0.0,
   0
  ],
  "coverage": 0.333333,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=0 equivalents=0 sentence_coverage=0.33 tables=0/0 tips=0/0 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": []
 },
 "empty_section_strict": {
  "audit": [
   0.25,
   0.0,
   0
  ],
  "coverage": 0.166667,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=0 equivalents=0 sentence_coverage=0.17 tables=0/0 tips=0/0 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": []
 },
 "empty_section_warn": {
  "audit": [
   0.25,
   0.0,
   0
  ],
  "coverage": 0.333333,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=0 equivalents=0 sentence_coverage=0.33 tables=0/0 tips=0/0 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": []
 },
 "good_table": {
  "audit": [
   0.5,
   0.0,
   0
  ],
  "coverage": 0.333333,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    1,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.40 number_coverage=0.50 term_coverage=0.00 missing=3 fabricated=0 equivalents=1 sentence_coverage=0.33 tables=1/1 tips=0/0 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   1,
   1,
   0
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": []
 },
 "invented_claim": {
  "audit": [
   0.25,
   0.0,
   0
  ],
  "coverage": 0.333333,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "فوتون‌ها کوانتای نورند."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=0 equivalents=0 sentence_coverage=0.33 tables=0/0 tips=0/0 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": []
 },
 "invented_claim_unsupported": {
  "audit": [
   0.0,
   0.0,
   0
  ],
  "coverage": 0.0,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "فیزیک",
    [
     "فوتون‌ها کوانتای نورند و جرم سکون دارند."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.00 number_coverage=0.00 term_coverage=0.00 missing=5 fabricated=0 equivalents=0 sentence_coverage=0.00 tables=0/0 tips=0/0 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=1",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": [
   [
    0,
    "sections[0].paragraphs[0]",
    "فوتون‌ها کوانتای نورند و جرم سکون دارند.",
    0.0,
    [
     0,
     0
    ]
   ]
  ]
 },
 "invented_claim_warn": {
  "audit": [
   0.0,
   0.0,
   0
  ],
  "coverage": 0.0,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "فیزیک",
    [
     "فوتون‌ها کوانتای نورند و جرم سکون دارند."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.00 number_coverage=0.00 term_coverage=0.00 missing=5 fabricated=0 equivalents=0 sentence_coverage=0.00 tables=0/0 tips=0/0 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=1",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": [
   [
    0,
    "sections[0].paragraphs[0]",
    "فوتون‌ها کوانتای نورند و جرم سکون دارند.",
    0.0,
    [
     0,
     0
    ]
   ]
  ]
 },
 "locators": {
  "audit": [
   0.25,
   0.0,
   0
  ],
  "coverage": 0.333333,
  "dropped_cells": [],
  "locators_rejected": 2,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=0 equivalents=0 sentence_coverage=0.33 tables=0/0 tips=0/0 objectives_dropped=0 review_questions_dropped=0 locators_rejected=2 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": []
 },
 "locators_warn": {
  "audit": [
   0.25,
   0.0,
   0
  ],
  "coverage": 0.333333,
  "dropped_cells": [],
  "locators_rejected": 2,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    0,
    [
     "صفحهٔ نخست",
     "صفحهٔ گم‌شده"
    ]
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=0 equivalents=0 sentence_coverage=0.33 tables=0/0 tips=0/0 objectives_dropped=0 review_questions_dropped=0 locators_rejected=2 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": []
 },
 "mode_basic": {
  "audit": [
   0.25,
   0.0,
   0
  ],
  "coverage": 0.333333,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=0 equivalents=0 sentence_coverage=0.33 tables=0/0 tips=0/0 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": []
 },
 "objectives": {
  "audit": [
   0.25,
   0.0,
   0
  ],
  "coverage": 0.333333,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   2
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=0 equivalents=0 sentence_coverage=0.33 tables=0/0 tips=0/0 objectives_dropped=2 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": []
 },
 "questions": {
  "audit": [
   0.25,
   0.0,
   0
  ],
  "coverage": 0.333333,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   2
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=0 equivalents=0 sentence_coverage=0.33 tables=0/0 tips=0/0 objectives_dropped=0 review_questions_dropped=2 locators_rejected=0 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   0,
   0,
   0,
   []
  ],
  "unsupported": []
 },
 "tips_cap": {
  "audit": [
   0.25,
   0.0,
   8
  ],
  "coverage": 0.5,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=8 equivalents=0 sentence_coverage=0.50 tables=0/0 tips=8/8 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   8,
   8,
   0,
   [
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 0",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 1",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 2",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 3",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 4",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 5",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 6",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 7"
   ]
  ],
  "unsupported": []
 },
 "tips_cap_strict_five": {
  "audit": [
   0.25,
   0.0,
   8
  ],
  "coverage": 0.5,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=8 equivalents=0 sentence_coverage=0.50 tables=0/0 tips=8/8 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   8,
   8,
   0,
   [
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 0",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 1",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 2",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 3",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 4",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 5",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 6",
    "همیشه پیش از آزمون دستگاه را کالیبره کنید. 7"
   ]
  ],
  "unsupported": []
 },
 "tips_grounded": {
  "audit": [
   0.25,
   0.0,
   0
  ],
  "coverage": 0.5,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=0 equivalents=0 sentence_coverage=0.50 tables=0/0 tips=1/1 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   1,
   1,
   0,
   [
    "همیشه پیش از آزمون دستگاه را کالیبره کنید."
   ]
  ],
  "unsupported": []
 },
 "tips_invented": {
  "audit": [
   0.25,
   0.0,
   0
  ],
  "coverage": 0.333333,
  "dropped_cells": [],
  "locators_rejected": 0,
  "objectives": [
   [],
   0
  ],
  "questions": [
   0,
   0
  ],
  "sections": [
   [
    "node-1",
    "اندازه‌گیری",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    0,
    []
   ]
  ],
  "summary": "signals=5 numbers=4 terms=1 coverage=0.20 number_coverage=0.25 term_coverage=0.00 missing=4 fabricated=0 equivalents=0 sentence_coverage=0.33 tables=0/0 tips=0/1 objectives_dropped=0 review_questions_dropped=0 locators_rejected=0 unsupported_claims=0",
  "tables": [
   0,
   0,
   0
  ],
  "tips": [
   1,
   0,
   1,
   []
  ],
  "unsupported": []
 }
}""")


STRICT_OFF = {"bad_table_warn", "empty_section_warn", "locators_warn", "invented_claim_warn"}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_gate_is_unchanged(name):
    value, _strict = CASES[name]
    mode = "basic" if name == "mode_basic" else "full"
    assert snapshot(gate_notes(value, SOURCE, strict=name not in STRICT_OFF, mode=mode)) == EXPECTED[name]
