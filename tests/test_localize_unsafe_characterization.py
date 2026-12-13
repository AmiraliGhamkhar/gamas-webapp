"""Characterization matrix for unsafe-content localization.

``_localize_unsafe`` is the last line of defence before delivery: it removes
uncorrected findings per section, repairs broken references, optionally rebuilds
an emptied section from its own source, and scrubs unsupported global metadata.
This matrix pins the surviving sections (content, provenance, locators), the
removed-content issues and the resulting quality state for each path.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from unittest.mock import patch

import pytest

from gamas import notes as n
from gamas.booklet.verification import verify_and_repair
from gamas.document_model import NormalizedDocument, plan_from_document
from tests.support import make_settings

FIRST = "طول نمونه در آزمایش برابر 75 mm است."
SECOND = "جهت تابش از سطح بیرونی نمونه تغییر می‌کند."
PRESERVE = "خط‌کش آزمایش روی میز قرار دارد."
WRONG = "طول نمونه در آزمایش برابر 99 mm است."
BIRD = "پرندگان مهاجر مسیر طولانی زمستان را طی کردند."


def artifact(*facts: str):
    document = NormalizedDocument.from_source_text(
        "\n\n".join(f"# عنوان درس {chr(97 + i)}\n{fact}" for i, fact in enumerate(facts)))
    plan = plan_from_document(document)
    sections = tuple(
        n.NoteSection(topic.title, paragraphs=(fact,), topic_id=topic.id,
                      parent_topic_id=topic.parent_id, section_id=f"node-{i + 1}",
                      source_block_ids=topic.unit_ids)
        for i, (fact, topic) in enumerate(zip(facts, plan.topics, strict=True)))
    return document, plan, n.StructuredNotes(title="آزمایش ویژگی نمونه", sections=sections,
                                             final_review=(facts[-1],))


def run(draft_fn, *, settings=None) -> dict:
    document, plan, notes = artifact(FIRST + " " + PRESERVE, SECOND)
    draft = draft_fn(notes, plan, document)

    async def complete(*_args, **_kwargs):
        return {}

    writer = n.SectionWriter(
        settings or make_settings(note_compile=False, note_strict_grounding=True), object())
    with patch.object(n, "complete_json", side_effect=complete):
        try:
            result = asyncio.run(verify_and_repair(draft, document, plan, writer))
        except Exception as exc:  # noqa: BLE001 - failure mode is part of the contract
            return {"error": f"{type(exc).__name__}: {exc}"}
    report = result.verification_report
    return {
        "sections": [[s.section_id, s.heading, list(s.paragraphs), list(s.bullets),
                      list(s.source_block_ids), list(s.source_locators)] for s in result.sections],
        "state": result.quality_state,
        "codes": [[i.code, i.severity] for i in (report.issues if report else [])],
        "attempts": [[a.target_id, a.status, a.reason] for a in (report.repair_attempts if report else [])],
    }


def _wrong_measurement(notes, plan, document):
    first, second = notes.sections
    return replace(notes, sections=(replace(first, paragraphs=(WRONG, PRESERVE)), second))


def _broken_ref(notes, plan, document):
    first, second = notes.sections
    return replace(notes, sections=(replace(first, source_block_ids=("missing",),
                                            source_locators=("بدون",), paragraphs=(FIRST,)), second))


def _empty_section(notes, plan, document):
    first, second = notes.sections
    return replace(notes, sections=(replace(first, paragraphs=(), bullets=(), heading="درس"), second))


def _invented_metadata(notes, plan, document):
    return replace(notes, summary=BIRD)


def _invented_measurement(notes, plan, document):
    return replace(notes, summary="طول نمونه برابر 999 mm است.")


def _fallback_recover(notes, plan, document):
    first, second = notes.sections
    return replace(notes, sections=(replace(first, paragraphs=(BIRD,)), second))


DIRECT = {"note_compile": False, "note_strict_grounding": True, "note_quality_gate": "direct"}
NO_FALLBACK = {"note_compile": False, "note_strict_grounding": True,
               "note_enable_deterministic_fallback": False}

CASES = {
    "wrong_measurement": lambda: run(_wrong_measurement),
    "broken_ref": lambda: run(_broken_ref),
    "empty_section": lambda: run(_empty_section),
    "invented_metadata_strict": lambda: run(_invented_metadata),
    "invented_metadata_direct": lambda: run(_invented_metadata,
                                            settings=make_settings(**DIRECT)),
    "invented_measurement_direct": lambda: run(_invented_measurement,
                                               settings=make_settings(**DIRECT)),
    "fallback_recover": lambda: run(_fallback_recover),
    "no_fallback": lambda: run(_fallback_recover, settings=make_settings(**NO_FALLBACK)),
}


EXPECTED = json.loads(r"""{
 "broken_ref": {
  "attempts": [
   [
    "t001",
    "failed",
    "invalid_payload"
   ]
  ],
  "codes": [
   [
    "broken_reference",
    "high"
   ],
   [
    "missing_source_block",
    "high"
   ],
   [
    "removed_broken_reference",
    "high"
   ]
  ],
  "sections": [
   [
    "node-1",
    "عنوان درس a",
    [
     "طول نمونه در آزمایش برابر 75 mm است."
    ],
    [],
    [],
    []
   ],
   [
    "node-2",
    "عنوان درس b",
    [
     "جهت تابش از سطح بیرونی نمونه تغییر می‌کند."
    ],
    [],
    [
     "u7dc29171c7430a08:84-140"
    ],
    []
   ]
  ],
  "state": "DEGRADED"
 },
 "empty_section": {
  "attempts": [
   [
    "t001",
    "failed",
    "invalid_payload"
   ]
  ],
  "codes": [
   [
    "missing_topic",
    "high"
   ],
   [
    "missing_source_block",
    "high"
   ]
  ],
  "sections": [
   [
    "node-2",
    "عنوان درس b",
    [
     "جهت تابش از سطح بیرونی نمونه تغییر می‌کند."
    ],
    [],
    [
     "u7dc29171c7430a08:84-140"
    ],
    []
   ]
  ],
  "state": "DEGRADED"
 },
 "fallback_recover": {
  "attempts": [
   [
    "node-1",
    "failed",
    "invalid_payload"
   ]
  ],
  "codes": [
   [
    "removed_unverified_content",
    "high"
   ],
   [
    "source_node_fallback",
    "high"
   ]
  ],
  "sections": [
   [
    "node-1",
    "عنوان درس a",
    [
     "طول نمونه در آزمایش برابر 75 mm است. خط‌کش آزمایش روی میز قرار دارد."
    ],
    [],
    [
     "u7dc29171c7430a08:0-84"
    ],
    []
   ],
   [
    "node-2",
    "عنوان درس b",
    [
     "جهت تابش از سطح بیرونی نمونه تغییر می‌کند."
    ],
    [],
    [
     "u7dc29171c7430a08:84-140"
    ],
    []
   ]
  ],
  "state": "RECOVERED"
 },
 "invented_measurement_direct": {
  "attempts": [],
  "codes": [
   [
    "removed_unverified_content",
    "high"
   ]
  ],
  "sections": [
   [
    "node-1",
    "عنوان درس a",
    [
     "طول نمونه در آزمایش برابر 75 mm است. خط‌کش آزمایش روی میز قرار دارد."
    ],
    [],
    [
     "u7dc29171c7430a08:0-84"
    ],
    []
   ],
   [
    "node-2",
    "عنوان درس b",
    [
     "جهت تابش از سطح بیرونی نمونه تغییر می‌کند."
    ],
    [],
    [
     "u7dc29171c7430a08:84-140"
    ],
    []
   ]
  ],
  "state": "DEGRADED"
 },
 "invented_metadata_direct": {
  "attempts": [],
  "codes": [
   [
    "removed_unverified_content",
    "high"
   ]
  ],
  "sections": [
   [
    "node-1",
    "عنوان درس a",
    [
     "طول نمونه در آزمایش برابر 75 mm است. خط‌کش آزمایش روی میز قرار دارد."
    ],
    [],
    [
     "u7dc29171c7430a08:0-84"
    ],
    []
   ],
   [
    "node-2",
    "عنوان درس b",
    [
     "جهت تابش از سطح بیرونی نمونه تغییر می‌کند."
    ],
    [],
    [
     "u7dc29171c7430a08:84-140"
    ],
    []
   ]
  ],
  "state": "DEGRADED"
 },
 "invented_metadata_strict": {
  "attempts": [],
  "codes": [
   [
    "removed_unverified_content",
    "high"
   ]
  ],
  "sections": [
   [
    "node-1",
    "عنوان درس a",
    [
     "طول نمونه در آزمایش برابر 75 mm است. خط‌کش آزمایش روی میز قرار دارد."
    ],
    [],
    [
     "u7dc29171c7430a08:0-84"
    ],
    []
   ],
   [
    "node-2",
    "عنوان درس b",
    [
     "جهت تابش از سطح بیرونی نمونه تغییر می‌کند."
    ],
    [],
    [
     "u7dc29171c7430a08:84-140"
    ],
    []
   ]
  ],
  "state": "DEGRADED"
 },
 "no_fallback": {
  "attempts": [
   [
    "node-1",
    "failed",
    "invalid_payload"
   ]
  ],
  "codes": [
   [
    "missing_topic",
    "high"
   ],
   [
    "missing_source_block",
    "high"
   ],
   [
    "removed_unverified_content",
    "high"
   ]
  ],
  "sections": [
   [
    "node-2",
    "عنوان درس b",
    [
     "جهت تابش از سطح بیرونی نمونه تغییر می‌کند."
    ],
    [],
    [
     "u7dc29171c7430a08:84-140"
    ],
    []
   ]
  ],
  "state": "DEGRADED"
 },
 "wrong_measurement": {
  "attempts": [
   [
    "node-1",
    "failed",
    "invalid_payload"
   ]
  ],
  "codes": [
   [
    "missing_number",
    "high"
   ],
   [
    "missing_dimension",
    "medium"
   ],
   [
    "missing_dimension",
    "medium"
   ],
   [
    "missing_dimension",
    "medium"
   ],
   [
    "removed_unverified_content",
    "high"
   ]
  ],
  "sections": [
   [
    "node-1",
    "عنوان درس a",
    [
     "خط‌کش آزمایش روی میز قرار دارد."
    ],
    [],
    [
     "u7dc29171c7430a08:0-84"
    ],
    []
   ],
   [
    "node-2",
    "عنوان درس b",
    [
     "جهت تابش از سطح بیرونی نمونه تغییر می‌کند."
    ],
    [],
    [
     "u7dc29171c7430a08:84-140"
    ],
    []
   ]
  ],
  "state": "DEGRADED"
 }
}""")


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_localized_delivery_is_unchanged(name):
    assert CASES[name]() == EXPECTED[name]
