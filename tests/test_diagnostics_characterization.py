"""Characterization matrix for the seven verification questions.

``diagnose`` answers coverage, generation, repair and acceptance questions for
one booklet. This matrix pins every answer field (plus the serialized
dimensions) for valid, broken, gapped, failed, repaired and re-measured
artifacts before Phase 6 decomposed the function.
"""
from __future__ import annotations

import json

import pytest

from dataclasses import replace

from gamas import notes as n
from gamas.booklet.verification import diagnose, verify_booklet
from gamas.document_model import NormalizedDocument, plan_from_document

FIRST = "طول نمونه در آزمایش برابر 75 mm است."
SECOND = "جهت تابش از سطح بیرونی نمونه تغییر می‌کند."
DATE = "تاریخ ثبت نتیجه 2024-05-17 است."

def artifact(*facts):
    document = NormalizedDocument.from_source_text(
        "\n\n".join(f"# عنوان درس {chr(97 + i)}\n{fact}" for i, fact in enumerate(facts))
    )
    plan = plan_from_document(document)
    sections = tuple(
        n.NoteSection(topic.title, paragraphs=(fact,), topic_id=topic.id,
                      parent_topic_id=topic.parent_id, section_id=f"node-{i + 1}",
                      source_block_ids=topic.unit_ids)
        for i, (fact, topic) in enumerate(zip(facts, plan.topics, strict=True))
    )
    notes = n.StructuredNotes(title="آزمایش ویژگی نمونه", sections=sections, final_review=(facts[-1],))
    return document, plan, notes

document, plan, notes = artifact(FIRST, SECOND, DATE)
report = verify_booklet(notes, document, plan, strict=True)
def snapshot(answer) -> dict:
    return {
        "source_processed": answer.source_processed,
        "all_planned_sections_generated": answer.all_planned_sections_generated,
        "sections_cover_assigned_ranges": answer.sections_cover_assigned_ranges,
        "uncovered_ranges": answer.uncovered_ranges,
        "failed_sections": json.loads(json.dumps(answer.failed_sections, default=list)),
        "repaired_sections": answer.repaired_sections,
        "passed": answer.passed,
        "summary": answer.summary,
        "coverage": [answer.coverage.source_length, answer.coverage.covered_length,
                     answer.coverage.missing_length, answer.coverage.complete],
        "semantic": None if answer.completeness is None else [
            answer.completeness.semantic.complete,
            [d.as_dict() for d in answer.completeness.semantic.defects],
            answer.completeness.detail.complete,
            [d.as_dict() for d in answer.completeness.detail.defects],
        ],
        "as_dict_keys": sorted(answer.as_dict()),
        "dimensions": answer.as_dict()["verification_dimensions"],
    }


CASES: dict = {}
CASES["valid"] = lambda: diagnose(notes, document, plan, source_text=document.text, report=report)
CASES["valid_no_completeness"] = lambda: diagnose(
    notes, document, plan, source_text=document.text, report=report, measure_completeness=False)
CASES["valid_no_report"] = lambda: diagnose(notes, document, plan, source_text=document.text)
CASES["valid_no_source_text"] = lambda: diagnose(notes, document, plan, report=report)
broken = replace(notes, title="")
broken_report = verify_booklet(broken, document, plan, strict=True)
CASES["title_broken"] = lambda: diagnose(broken, document, plan, source_text=document.text, report=broken_report)
CASES["strict_false"] = lambda: diagnose(broken, document, plan, source_text=document.text, strict=False)
dropped = replace(notes, sections=notes.sections[:2])
CASES["missing_topic"] = lambda: diagnose(dropped, document, plan, source_text=document.text)
no_provenance = replace(notes, sections=tuple(replace(s, source_block_ids=()) for s in notes.sections))
CASES["no_provenance"] = lambda: diagnose(no_provenance, document, plan, source_text=document.text)
failed = replace(notes, failed_sections=(n.FailedSection("t003", plan.topics[2].source_ranges[0], "LLMError"),))
CASES["failed_section"] = lambda: diagnose(failed, document, plan, source_text=document.text)
repaired = replace(notes, quality_state=n.QUALITY_REPAIRED)
CASES["booklet_repaired"] = lambda: diagnose(repaired, document, plan, source_text=document.text)


EXPECTED = json.loads(r"""{
 "booklet_repaired": {
  "all_planned_sections_generated": true,
  "as_dict_keys": [
   "all_planned_sections_generated",
   "completeness",
   "coverage",
   "failed_sections",
   "passed",
   "repair_budget",
   "repair_budget_exhausted",
   "repair_calls",
   "repaired_sections",
   "sections_cover_assigned_ranges",
   "source_processed",
   "summary",
   "uncovered_ranges",
   "verification_calls",
   "verification_dimensions"
  ],
  "coverage": [
   155,
   0,
   155,
   false
  ],
  "dimensions": {
   "content_correctness": {
    "score": 1.0
   },
   "semantic_completeness": {
    "detail": {
     "checks": 4,
     "complete": true,
     "covered_checks": 4,
     "defects": [],
     "facts": [
      2,
      2
     ],
     "numbers": [
      2,
      2
     ],
     "structures": [
      0,
      0
     ],
     "terms": [
      0,
      0
     ]
    },
    "semantic": {
     "checks": 7,
     "complete": true,
     "covered_checks": 7,
     "defects": [],
     "topics": 3,
     "topics_present": 3
    }
   },
   "source_coverage": {
    "complete": false,
    "missing_length": 155,
    "provenance": {
     "blocks": 3,
     "complete": false,
     "covered_length": 0,
     "gaps": [
      [
       0,
       155
      ]
     ],
     "invalid_references": [
      "u3565619389ccf89c:0-52",
      "u3565619389ccf89c:52-110",
      "u3565619389ccf89c:110-155"
     ],
     "missing_length": 155,
     "processing_complete": false,
     "provenance_available": false,
     "referenced_blocks": 3,
     "source_length": 155,
     "unreferenced_blocks": []
    },
    "uncovered_ranges": []
   },
   "structural_validity": {
    "score": 1.0
   }
  },
  "failed_sections": [],
  "passed": true,
  "repaired_sections": [
   "<booklet>"
  ],
  "sections_cover_assigned_ranges": true,
  "semantic": [
   true,
   [],
   true,
   []
  ],
  "source_processed": true,
  "summary": "PASS coverage=incomplete missing=155 failed_sections=0 repaired_sections=1 semantic=complete missing_topics=0 detail=complete missing_details=0",
  "uncovered_ranges": []
 },
 "failed_section": {
  "all_planned_sections_generated": true,
  "as_dict_keys": [
   "all_planned_sections_generated",
   "completeness",
   "coverage",
   "failed_sections",
   "passed",
   "repair_budget",
   "repair_budget_exhausted",
   "repair_calls",
   "repaired_sections",
   "sections_cover_assigned_ranges",
   "source_processed",
   "summary",
   "uncovered_ranges",
   "verification_calls",
   "verification_dimensions"
  ],
  "coverage": [
   155,
   0,
   155,
   false
  ],
  "dimensions": {
   "content_correctness": {
    "score": 1.0
   },
   "semantic_completeness": {
    "detail": {
     "checks": 4,
     "complete": true,
     "covered_checks": 4,
     "defects": [],
     "facts": [
      2,
      2
     ],
     "numbers": [
      2,
      2
     ],
     "structures": [
      0,
      0
     ],
     "terms": [
      0,
      0
     ]
    },
    "semantic": {
     "checks": 7,
     "complete": true,
     "covered_checks": 7,
     "defects": [],
     "topics": 3,
     "topics_present": 3
    }
   },
   "source_coverage": {
    "complete": false,
    "missing_length": 155,
    "provenance": {
     "blocks": 3,
     "complete": false,
     "covered_length": 0,
     "gaps": [
      [
       0,
       155
      ]
     ],
     "invalid_references": [
      "u3565619389ccf89c:0-52",
      "u3565619389ccf89c:52-110",
      "u3565619389ccf89c:110-155"
     ],
     "missing_length": 155,
     "processing_complete": false,
     "provenance_available": false,
     "referenced_blocks": 3,
     "source_length": 155,
     "unreferenced_blocks": []
    },
    "uncovered_ranges": []
   },
   "structural_validity": {
    "score": 1.0
   }
  },
  "failed_sections": [
   {
    "error_type": "LLMError",
    "recovered": false,
    "source_range": [
     110,
     155
    ],
    "topic_id": "t003"
   }
  ],
  "passed": true,
  "repaired_sections": [],
  "sections_cover_assigned_ranges": true,
  "semantic": [
   true,
   [],
   true,
   []
  ],
  "source_processed": true,
  "summary": "PASS coverage=incomplete missing=155 failed_sections=1 repaired_sections=0 semantic=complete missing_topics=0 detail=complete missing_details=0",
  "uncovered_ranges": []
 },
 "missing_topic": {
  "all_planned_sections_generated": false,
  "as_dict_keys": [
   "all_planned_sections_generated",
   "completeness",
   "coverage",
   "failed_sections",
   "passed",
   "repair_budget",
   "repair_budget_exhausted",
   "repair_calls",
   "repaired_sections",
   "sections_cover_assigned_ranges",
   "source_processed",
   "summary",
   "uncovered_ranges",
   "verification_calls",
   "verification_dimensions"
  ],
  "coverage": [
   155,
   0,
   155,
   false
  ],
  "dimensions": {
   "content_correctness": {
    "score": 1.0
   },
   "semantic_completeness": {
    "detail": {
     "checks": 2,
     "complete": true,
     "covered_checks": 2,
     "defects": [],
     "facts": [
      1,
      1
     ],
     "numbers": [
      1,
      1
     ],
     "structures": [
      0,
      0
     ],
     "terms": [
      0,
      0
     ]
    },
    "semantic": {
     "checks": 6,
     "complete": false,
     "covered_checks": 5,
     "defects": [
      {
       "code": "missing_topic",
       "detail": "the planned topic has no content-bearing section",
       "item": "عنوان درس c",
       "section_id": "",
       "section_index": -1,
       "source_blocks": [
        "u3565619389ccf89c:110-155"
       ],
       "source_ranges": [
        [
         110,
         155
        ]
       ],
       "topic_id": "t003"
      }
     ],
     "topics": 3,
     "topics_present": 2
    }
   },
   "source_coverage": {
    "complete": false,
    "missing_length": 155,
    "provenance": {
     "blocks": 3,
     "complete": false,
     "covered_length": 0,
     "gaps": [
      [
       0,
       155
      ]
     ],
     "invalid_references": [
      "u3565619389ccf89c:0-52",
      "u3565619389ccf89c:52-110"
     ],
     "missing_length": 155,
     "processing_complete": false,
     "provenance_available": false,
     "referenced_blocks": 2,
     "source_length": 155,
     "unreferenced_blocks": [
      "u3565619389ccf89c:110-155"
     ]
    },
    "uncovered_ranges": []
   },
   "structural_validity": {
    "score": 1.0
   }
  },
  "failed_sections": [],
  "passed": false,
  "repaired_sections": [],
  "sections_cover_assigned_ranges": true,
  "semantic": [
   false,
   [
    {
     "code": "missing_topic",
     "detail": "the planned topic has no content-bearing section",
     "item": "عنوان درس c",
     "section_id": "",
     "section_index": -1,
     "source_blocks": [
      "u3565619389ccf89c:110-155"
     ],
     "source_ranges": [
      [
       110,
       155
      ]
     ],
     "topic_id": "t003"
    }
   ],
   true,
   []
  ],
  "source_processed": true,
  "summary": "FAIL coverage=incomplete missing=155 failed_sections=0 repaired_sections=0 semantic=incomplete missing_topics=1 detail=complete missing_details=0",
  "uncovered_ranges": []
 },
 "no_provenance": {
  "all_planned_sections_generated": true,
  "as_dict_keys": [
   "all_planned_sections_generated",
   "completeness",
   "coverage",
   "failed_sections",
   "passed",
   "repair_budget",
   "repair_budget_exhausted",
   "repair_calls",
   "repaired_sections",
   "sections_cover_assigned_ranges",
   "source_processed",
   "summary",
   "uncovered_ranges",
   "verification_calls",
   "verification_dimensions"
  ],
  "coverage": [
   155,
   0,
   155,
   false
  ],
  "dimensions": {
   "content_correctness": {
    "score": 1.0
   },
   "semantic_completeness": {
    "detail": {
     "checks": 4,
     "complete": true,
     "covered_checks": 4,
     "defects": [],
     "facts": [
      2,
      2
     ],
     "numbers": [
      2,
      2
     ],
     "structures": [
      0,
      0
     ],
     "terms": [
      0,
      0
     ]
    },
    "semantic": {
     "checks": 7,
     "complete": true,
     "covered_checks": 7,
     "defects": [],
     "topics": 3,
     "topics_present": 3
    }
   },
   "source_coverage": {
    "complete": false,
    "missing_length": 155,
    "provenance": {
     "blocks": 3,
     "complete": false,
     "covered_length": 0,
     "gaps": [
      [
       0,
       155
      ]
     ],
     "invalid_references": [],
     "missing_length": 155,
     "processing_complete": false,
     "provenance_available": false,
     "referenced_blocks": 0,
     "source_length": 155,
     "unreferenced_blocks": [
      "u3565619389ccf89c:0-52",
      "u3565619389ccf89c:52-110",
      "u3565619389ccf89c:110-155"
     ]
    },
    "uncovered_ranges": []
   },
   "structural_validity": {
    "score": 0.8888888888888888
   }
  },
  "failed_sections": [],
  "passed": false,
  "repaired_sections": [],
  "sections_cover_assigned_ranges": true,
  "semantic": [
   true,
   [],
   true,
   []
  ],
  "source_processed": true,
  "summary": "FAIL coverage=incomplete missing=155 failed_sections=0 repaired_sections=0 semantic=complete missing_topics=0 detail=complete missing_details=0",
  "uncovered_ranges": []
 },
 "strict_false": {
  "all_planned_sections_generated": true,
  "as_dict_keys": [
   "all_planned_sections_generated",
   "completeness",
   "coverage",
   "failed_sections",
   "passed",
   "repair_budget",
   "repair_budget_exhausted",
   "repair_calls",
   "repaired_sections",
   "sections_cover_assigned_ranges",
   "source_processed",
   "summary",
   "uncovered_ranges",
   "verification_calls",
   "verification_dimensions"
  ],
  "coverage": [
   155,
   0,
   155,
   false
  ],
  "dimensions": {
   "content_correctness": {
    "score": 1.0
   },
   "semantic_completeness": {
    "detail": {
     "checks": 4,
     "complete": true,
     "covered_checks": 4,
     "defects": [],
     "facts": [
      2,
      2
     ],
     "numbers": [
      2,
      2
     ],
     "structures": [
      0,
      0
     ],
     "terms": [
      0,
      0
     ]
    },
    "semantic": {
     "checks": 7,
     "complete": true,
     "covered_checks": 7,
     "defects": [],
     "topics": 3,
     "topics_present": 3
    }
   },
   "source_coverage": {
    "complete": false,
    "missing_length": 155,
    "provenance": {
     "blocks": 3,
     "complete": false,
     "covered_length": 0,
     "gaps": [
      [
       0,
       155
      ]
     ],
     "invalid_references": [
      "u3565619389ccf89c:0-52",
      "u3565619389ccf89c:52-110",
      "u3565619389ccf89c:110-155"
     ],
     "missing_length": 155,
     "processing_complete": false,
     "provenance_available": false,
     "referenced_blocks": 3,
     "source_length": 155,
     "unreferenced_blocks": []
    },
    "uncovered_ranges": []
   },
   "structural_validity": {
    "score": 0.9629629629629629
   }
  },
  "failed_sections": [],
  "passed": false,
  "repaired_sections": [],
  "sections_cover_assigned_ranges": true,
  "semantic": [
   true,
   [],
   true,
   []
  ],
  "source_processed": true,
  "summary": "FAIL coverage=incomplete missing=155 failed_sections=0 repaired_sections=0 semantic=complete missing_topics=0 detail=complete missing_details=0",
  "uncovered_ranges": []
 },
 "title_broken": {
  "all_planned_sections_generated": true,
  "as_dict_keys": [
   "all_planned_sections_generated",
   "completeness",
   "coverage",
   "failed_sections",
   "passed",
   "repair_budget",
   "repair_budget_exhausted",
   "repair_calls",
   "repaired_sections",
   "sections_cover_assigned_ranges",
   "source_processed",
   "summary",
   "uncovered_ranges",
   "verification_calls",
   "verification_dimensions"
  ],
  "coverage": [
   155,
   0,
   155,
   false
  ],
  "dimensions": {
   "content_correctness": {
    "score": 1.0
   },
   "semantic_completeness": {
    "detail": {
     "checks": 4,
     "complete": true,
     "covered_checks": 4,
     "defects": [],
     "facts": [
      2,
      2
     ],
     "numbers": [
      2,
      2
     ],
     "structures": [
      0,
      0
     ],
     "terms": [
      0,
      0
     ]
    },
    "semantic": {
     "checks": 7,
     "complete": true,
     "covered_checks": 7,
     "defects": [],
     "topics": 3,
     "topics_present": 3
    }
   },
   "source_coverage": {
    "complete": false,
    "missing_length": 155,
    "provenance": {
     "blocks": 3,
     "complete": false,
     "covered_length": 0,
     "gaps": [
      [
       0,
       155
      ]
     ],
     "invalid_references": [
      "u3565619389ccf89c:0-52",
      "u3565619389ccf89c:52-110",
      "u3565619389ccf89c:110-155"
     ],
     "missing_length": 155,
     "processing_complete": false,
     "provenance_available": false,
     "referenced_blocks": 3,
     "source_length": 155,
     "unreferenced_blocks": []
    },
    "uncovered_ranges": []
   },
   "structural_validity": {
    "score": 0.9629629629629629
   }
  },
  "failed_sections": [],
  "passed": false,
  "repaired_sections": [],
  "sections_cover_assigned_ranges": true,
  "semantic": [
   true,
   [],
   true,
   []
  ],
  "source_processed": true,
  "summary": "FAIL coverage=incomplete missing=155 failed_sections=0 repaired_sections=0 semantic=complete missing_topics=0 detail=complete missing_details=0",
  "uncovered_ranges": []
 },
 "valid": {
  "all_planned_sections_generated": true,
  "as_dict_keys": [
   "all_planned_sections_generated",
   "completeness",
   "coverage",
   "failed_sections",
   "passed",
   "repair_budget",
   "repair_budget_exhausted",
   "repair_calls",
   "repaired_sections",
   "sections_cover_assigned_ranges",
   "source_processed",
   "summary",
   "uncovered_ranges",
   "verification_calls",
   "verification_dimensions"
  ],
  "coverage": [
   155,
   0,
   155,
   false
  ],
  "dimensions": {
   "content_correctness": {
    "score": 1.0
   },
   "semantic_completeness": {
    "detail": {
     "checks": 4,
     "complete": true,
     "covered_checks": 4,
     "defects": [],
     "facts": [
      2,
      2
     ],
     "numbers": [
      2,
      2
     ],
     "structures": [
      0,
      0
     ],
     "terms": [
      0,
      0
     ]
    },
    "semantic": {
     "checks": 7,
     "complete": true,
     "covered_checks": 7,
     "defects": [],
     "topics": 3,
     "topics_present": 3
    }
   },
   "source_coverage": {
    "complete": false,
    "missing_length": 155,
    "provenance": {
     "blocks": 3,
     "complete": false,
     "covered_length": 0,
     "gaps": [
      [
       0,
       155
      ]
     ],
     "invalid_references": [
      "u3565619389ccf89c:0-52",
      "u3565619389ccf89c:52-110",
      "u3565619389ccf89c:110-155"
     ],
     "missing_length": 155,
     "processing_complete": false,
     "provenance_available": false,
     "referenced_blocks": 3,
     "source_length": 155,
     "unreferenced_blocks": []
    },
    "uncovered_ranges": []
   },
   "structural_validity": {
    "score": 1.0
   }
  },
  "failed_sections": [],
  "passed": true,
  "repaired_sections": [],
  "sections_cover_assigned_ranges": true,
  "semantic": [
   true,
   [],
   true,
   []
  ],
  "source_processed": true,
  "summary": "PASS coverage=incomplete missing=155 failed_sections=0 repaired_sections=0 semantic=complete missing_topics=0 detail=complete missing_details=0",
  "uncovered_ranges": []
 },
 "valid_no_completeness": {
  "all_planned_sections_generated": true,
  "as_dict_keys": [
   "all_planned_sections_generated",
   "completeness",
   "coverage",
   "failed_sections",
   "passed",
   "repair_budget",
   "repair_budget_exhausted",
   "repair_calls",
   "repaired_sections",
   "sections_cover_assigned_ranges",
   "source_processed",
   "summary",
   "uncovered_ranges",
   "verification_calls",
   "verification_dimensions"
  ],
  "coverage": [
   155,
   0,
   155,
   false
  ],
  "dimensions": {
   "content_correctness": {
    "score": 1.0
   },
   "semantic_completeness": {
    "detail": null,
    "semantic": null
   },
   "source_coverage": {
    "complete": false,
    "missing_length": 155,
    "provenance": null,
    "uncovered_ranges": []
   },
   "structural_validity": {
    "score": 1.0
   }
  },
  "failed_sections": [],
  "passed": true,
  "repaired_sections": [],
  "sections_cover_assigned_ranges": true,
  "semantic": null,
  "source_processed": true,
  "summary": "PASS coverage=incomplete missing=155 failed_sections=0 repaired_sections=0",
  "uncovered_ranges": []
 },
 "valid_no_report": {
  "all_planned_sections_generated": true,
  "as_dict_keys": [
   "all_planned_sections_generated",
   "completeness",
   "coverage",
   "failed_sections",
   "passed",
   "repair_budget",
   "repair_budget_exhausted",
   "repair_calls",
   "repaired_sections",
   "sections_cover_assigned_ranges",
   "source_processed",
   "summary",
   "uncovered_ranges",
   "verification_calls",
   "verification_dimensions"
  ],
  "coverage": [
   155,
   0,
   155,
   false
  ],
  "dimensions": {
   "content_correctness": {
    "score": 1.0
   },
   "semantic_completeness": {
    "detail": {
     "checks": 4,
     "complete": true,
     "covered_checks": 4,
     "defects": [],
     "facts": [
      2,
      2
     ],
     "numbers": [
      2,
      2
     ],
     "structures": [
      0,
      0
     ],
     "terms": [
      0,
      0
     ]
    },
    "semantic": {
     "checks": 7,
     "complete": true,
     "covered_checks": 7,
     "defects": [],
     "topics": 3,
     "topics_present": 3
    }
   },
   "source_coverage": {
    "complete": false,
    "missing_length": 155,
    "provenance": {
     "blocks": 3,
     "complete": false,
     "covered_length": 0,
     "gaps": [
      [
       0,
       155
      ]
     ],
     "invalid_references": [
      "u3565619389ccf89c:0-52",
      "u3565619389ccf89c:52-110",
      "u3565619389ccf89c:110-155"
     ],
     "missing_length": 155,
     "processing_complete": false,
     "provenance_available": false,
     "referenced_blocks": 3,
     "source_length": 155,
     "unreferenced_blocks": []
    },
    "uncovered_ranges": []
   },
   "structural_validity": {
    "score": 1.0
   }
  },
  "failed_sections": [],
  "passed": true,
  "repaired_sections": [],
  "sections_cover_assigned_ranges": true,
  "semantic": [
   true,
   [],
   true,
   []
  ],
  "source_processed": true,
  "summary": "PASS coverage=incomplete missing=155 failed_sections=0 repaired_sections=0 semantic=complete missing_topics=0 detail=complete missing_details=0",
  "uncovered_ranges": []
 },
 "valid_no_source_text": {
  "all_planned_sections_generated": true,
  "as_dict_keys": [
   "all_planned_sections_generated",
   "completeness",
   "coverage",
   "failed_sections",
   "passed",
   "repair_budget",
   "repair_budget_exhausted",
   "repair_calls",
   "repaired_sections",
   "sections_cover_assigned_ranges",
   "source_processed",
   "summary",
   "uncovered_ranges",
   "verification_calls",
   "verification_dimensions"
  ],
  "coverage": [
   155,
   0,
   155,
   false
  ],
  "dimensions": {
   "content_correctness": {
    "score": 1.0
   },
   "semantic_completeness": {
    "detail": {
     "checks": 4,
     "complete": true,
     "covered_checks": 4,
     "defects": [],
     "facts": [
      2,
      2
     ],
     "numbers": [
      2,
      2
     ],
     "structures": [
      0,
      0
     ],
     "terms": [
      0,
      0
     ]
    },
    "semantic": {
     "checks": 7,
     "complete": true,
     "covered_checks": 7,
     "defects": [],
     "topics": 3,
     "topics_present": 3
    }
   },
   "source_coverage": {
    "complete": false,
    "missing_length": 155,
    "provenance": {
     "blocks": 3,
     "complete": false,
     "covered_length": 0,
     "gaps": [
      [
       0,
       155
      ]
     ],
     "invalid_references": [
      "u3565619389ccf89c:0-52",
      "u3565619389ccf89c:52-110",
      "u3565619389ccf89c:110-155"
     ],
     "missing_length": 155,
     "processing_complete": false,
     "provenance_available": false,
     "referenced_blocks": 3,
     "source_length": 155,
     "unreferenced_blocks": []
    },
    "uncovered_ranges": []
   },
   "structural_validity": {
    "score": 1.0
   }
  },
  "failed_sections": [],
  "passed": true,
  "repaired_sections": [],
  "sections_cover_assigned_ranges": true,
  "semantic": [
   true,
   [],
   true,
   []
  ],
  "source_processed": true,
  "summary": "PASS coverage=incomplete missing=155 failed_sections=0 repaired_sections=0 semantic=complete missing_topics=0 detail=complete missing_details=0",
  "uncovered_ranges": []
 }
}""")


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_diagnostics_are_unchanged(name):
    assert snapshot(CASES[name]()) == EXPECTED[name]
