"""Characterization matrix for the Global Outline generator.

``generate_global_outline`` owns the request/split/merge protocol for the
authoritative structural plan. This matrix pins, for the success and failure
paths, the resulting plan topics, the lineage event stream (stage/event/status/
reason) and which request envelopes the provider saw, captured before Phase 6
decomposed the function.
"""
from __future__ import annotations

import json

import pytest

from gamas.booklet.outline import generate_global_outline
from gamas.document_model import NormalizedDocument
from gamas.llm import LLMContextOverflowError, LLMOutputBudgetError
from tests.support import make_settings

import asyncio
from unittest.mock import patch

def response(ids):
    return {"title": "Lesson", "chapters": [{"id": "c1", "title": "Chapter", "topics": [
        {"id": f"t{i}", "title": "Topic", "description": "Source-backed detail",
         "source_unit_ids": [ref], "required_dimensions": [], "key_terms": [],
         "important_numbers": [], "dependencies": []} for i, ref in enumerate(ids)]}]}

def snapshot(plan, events, seen):
    return {
        "topics": [[t.id, t.title, list(t.unit_ids)] for t in plan.topics],
        "planner": plan.planner, "title": plan.title,
        "events": [[e.get("stage"), e.get("event"), e.get("status"), e.get("reason")] for e in events],
        "requests": seen,
    }

def run(text, provider_fn, *, settings=None):
    document = NormalizedDocument.from_source_text(text)
    events = []
    seen = []
    async def provider(_s, _t, *, task, user, **kw):
        data = json.loads(user)
        seen.append(sorted(data))
        return provider_fn(data, len(seen))
    with patch("gamas.booklet.outline.complete_json", side_effect=provider):
        try:
            plan = asyncio.run(generate_global_outline(document, settings or make_settings(), object(),
                                                      lineage_events=events))
        except Exception as exc:
            return {"error": f"{type(exc).__name__}: {exc}", "requests": seen,
                    "events": [[e.get("stage"), e.get("event"), e.get("status"), e.get("reason")] for e in events]}
    return snapshot(plan, events, seen)

TEXT2 = "# First\nThe first source.\n\n# Second\nThe second source."
BIG = "A synthetic source paragraph. " * 120

def easy(data, n):
    if "source_units" in data:
        return response([u["id"] for u in data["source_units"]])
    return response([ref for o in data["local_outlines"] for c in o["chapters"] for t in c["topics"] for ref in t["source_unit_ids"]])

def one_split(data, n):
    if "source_units" in data:
        if n == 1:
            raise LLMContextOverflowError("boom")
        return response([u["id"] for u in data["source_units"]])
    return easy(data, n)

def budget_error(data, n):
    if "source_units" in data:
        raise LLMOutputBudgetError("budget")
    return easy(data, n)

def always_overflow(data, n):
    raise LLMContextOverflowError("always")

def invalid(data, n):
    return {"title": "x", "chapters": []}

def merge_overflow_once(data, n):
    if "local_outlines" in data and n == 2:
        raise LLMContextOverflowError("merge too big")
    return easy(data, n)

out = {
 "simple": run(TEXT2, easy),
 "split_once": run(BIG, one_split),
 "budget_error_split": run(BIG, budget_error),
 "always_overflow": run(BIG, always_overflow),
 "invalid_payload": run(TEXT2, invalid),
 "merge_overflow": run("\n\n".join(f"# H{i}\nBody {i}." for i in range(4)), merge_overflow_once),
 "empty_source": run("", easy),
}
EXPECTED = {'always_overflow': {'error': 'LLMContextOverflowError: always', 'events': [['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError']], 'requests': [['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units']]}, 'budget_error_split': {'error': 'LLMOutputBudgetError: budget', 'events': [['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMOutputBudgetError'], ['global_outline', 'outline_split', 'retried', 'LLMOutputBudgetError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMOutputBudgetError'], ['global_outline', 'outline_split', 'retried', 'LLMOutputBudgetError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMOutputBudgetError'], ['global_outline', 'outline_split', 'retried', 'LLMOutputBudgetError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMOutputBudgetError'], ['global_outline', 'outline_split', 'retried', 'LLMOutputBudgetError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMOutputBudgetError'], ['global_outline', 'outline_split', 'retried', 'LLMOutputBudgetError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMOutputBudgetError'], ['global_outline', 'outline_split', 'retried', 'LLMOutputBudgetError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMOutputBudgetError'], ['global_outline', 'outline_split', 'retried', 'LLMOutputBudgetError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMOutputBudgetError'], ['global_outline', 'outline_split', 'retried', 'LLMOutputBudgetError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMOutputBudgetError'], ['global_outline', 'outline_split', 'retried', 'LLMOutputBudgetError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMOutputBudgetError'], ['global_outline', 'outline_split', 'retried', 'LLMOutputBudgetError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMOutputBudgetError'], ['global_outline', 'outline_split', 'retried', 'LLMOutputBudgetError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMOutputBudgetError'], ['global_outline', 'outline_split', 'retried', 'LLMOutputBudgetError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMOutputBudgetError'], ['global_outline', 'outline_split', 'retried', 'LLMOutputBudgetError']], 'requests': [['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units'], ['source_units']]}, 'empty_source': {'error': 'ValueError: cannot outline empty source', 'events': [], 'requests': []}, 'invalid_payload': {'error': 'ValueError: outline has no chapters', 'events': [['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'ValueError']], 'requests': [['source_units']]}, 'merge_overflow': {'events': [['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'validated', ''], ['global_outline', 'outline_result', 'validated', ''], ['content_plan', 'outline_topic_mapping', 'mapped', ''], ['content_plan', 'outline_topic_mapping', 'mapped', ''], ['content_plan', 'outline_topic_mapping', 'mapped', ''], ['content_plan', 'outline_topic_mapping', 'mapped', '']], 'planner': 'llm', 'requests': [['source_units']], 'title': 'Lesson', 'topics': [['t0', 'Topic', ['u277bbd4ac8c6c70b:0-14']], ['t1', 'Topic', ['u277bbd4ac8c6c70b:14-28']], ['t2', 'Topic', ['u277bbd4ac8c6c70b:28-42']], ['t3', 'Topic', ['u277bbd4ac8c6c70b:42-54']]]}, 'simple': {'events': [['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'validated', ''], ['global_outline', 'outline_result', 'validated', ''], ['content_plan', 'outline_topic_mapping', 'mapped', ''], ['content_plan', 'outline_topic_mapping', 'mapped', '']], 'planner': 'llm', 'requests': [['source_units']], 'title': 'Lesson', 'topics': [['t0', 'Topic', ['uf3e89f3409742a1d:0-27']], ['t1', 'Topic', ['uf3e89f3409742a1d:27-54']]]}, 'split_once': {'events': [['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'failed', 'LLMContextOverflowError'], ['global_outline', 'outline_split', 'retried', 'LLMContextOverflowError'], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'validated', ''], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'validated', ''], ['model_request', 'outline_request', 'started', ''], ['model_response', 'outline_response', 'validated', ''], ['global_outline', 'outline_result', 'validated', ''], ['content_plan', 'outline_topic_mapping', 'mapped', '']], 'planner': 'llm', 'requests': [['source_units'], ['source_units'], ['source_units'], ['local_outlines']], 'title': 'Lesson', 'topics': [['t0', 'Topic', ['uf2ad9aa6eff4a263:0-3600']]]}}


EXPECTED = {
 "always_overflow": {
  "error": "LLMContextOverflowError: always",
  "events": [
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ]
  ],
  "requests": [
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ]
  ]
 },
 "budget_error_split": {
  "error": "LLMOutputBudgetError: budget",
  "events": [
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMOutputBudgetError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMOutputBudgetError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMOutputBudgetError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMOutputBudgetError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMOutputBudgetError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMOutputBudgetError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMOutputBudgetError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMOutputBudgetError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMOutputBudgetError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMOutputBudgetError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMOutputBudgetError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMOutputBudgetError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMOutputBudgetError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMOutputBudgetError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMOutputBudgetError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMOutputBudgetError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMOutputBudgetError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMOutputBudgetError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMOutputBudgetError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMOutputBudgetError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMOutputBudgetError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMOutputBudgetError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMOutputBudgetError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMOutputBudgetError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMOutputBudgetError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMOutputBudgetError"
   ]
  ],
  "requests": [
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ]
  ]
 },
 "empty_source": {
  "error": "ValueError: cannot outline empty source",
  "events": [],
  "requests": []
 },
 "invalid_payload": {
  "error": "ValueError: outline has no chapters",
  "events": [
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "ValueError"
   ]
  ],
  "requests": [
   [
    "source_units"
   ]
  ]
 },
 "merge_overflow": {
  "events": [
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "validated",
    ""
   ],
   [
    "global_outline",
    "outline_result",
    "validated",
    ""
   ],
   [
    "content_plan",
    "outline_topic_mapping",
    "mapped",
    ""
   ],
   [
    "content_plan",
    "outline_topic_mapping",
    "mapped",
    ""
   ],
   [
    "content_plan",
    "outline_topic_mapping",
    "mapped",
    ""
   ],
   [
    "content_plan",
    "outline_topic_mapping",
    "mapped",
    ""
   ]
  ],
  "planner": "llm",
  "requests": [
   [
    "source_units"
   ]
  ],
  "title": "Lesson",
  "topics": [
   [
    "t0",
    "Topic",
    [
     "u277bbd4ac8c6c70b:0-14"
    ]
   ],
   [
    "t1",
    "Topic",
    [
     "u277bbd4ac8c6c70b:14-28"
    ]
   ],
   [
    "t2",
    "Topic",
    [
     "u277bbd4ac8c6c70b:28-42"
    ]
   ],
   [
    "t3",
    "Topic",
    [
     "u277bbd4ac8c6c70b:42-54"
    ]
   ]
  ]
 },
 "simple": {
  "events": [
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "validated",
    ""
   ],
   [
    "global_outline",
    "outline_result",
    "validated",
    ""
   ],
   [
    "content_plan",
    "outline_topic_mapping",
    "mapped",
    ""
   ],
   [
    "content_plan",
    "outline_topic_mapping",
    "mapped",
    ""
   ]
  ],
  "planner": "llm",
  "requests": [
   [
    "source_units"
   ]
  ],
  "title": "Lesson",
  "topics": [
   [
    "t0",
    "Topic",
    [
     "uf3e89f3409742a1d:0-27"
    ]
   ],
   [
    "t1",
    "Topic",
    [
     "uf3e89f3409742a1d:27-54"
    ]
   ]
  ]
 },
 "split_once": {
  "events": [
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "failed",
    "LLMContextOverflowError"
   ],
   [
    "global_outline",
    "outline_split",
    "retried",
    "LLMContextOverflowError"
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "validated",
    ""
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "validated",
    ""
   ],
   [
    "model_request",
    "outline_request",
    "started",
    ""
   ],
   [
    "model_response",
    "outline_response",
    "validated",
    ""
   ],
   [
    "global_outline",
    "outline_result",
    "validated",
    ""
   ],
   [
    "content_plan",
    "outline_topic_mapping",
    "mapped",
    ""
   ]
  ],
  "planner": "llm",
  "requests": [
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "source_units"
   ],
   [
    "local_outlines"
   ]
  ],
  "title": "Lesson",
  "topics": [
   [
    "t0",
    "Topic",
    [
     "uf2ad9aa6eff4a263:0-3600"
    ]
   ]
  ]
 }
}



CASES = {
    "simple": (TEXT2, easy, True),
    "split_once": (BIG, one_split, True),
    "budget_error_split": (BIG, budget_error, True),
    "always_overflow": (BIG, always_overflow, True),
    "invalid_payload": (TEXT2, invalid, True),
    "merge_overflow": ("\n\n".join(f"# H{i}\nBody {i}." for i in range(4)), merge_overflow_once, True),
    "empty_source": ("", easy, True),
}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_outline_protocol_is_unchanged(name):
    assert name in CASES, f"case {name!r} is missing"
    text, provider, _ = CASES[name]
    assert run(text, provider) == EXPECTED[name]
