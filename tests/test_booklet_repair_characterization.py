"""Characterization matrix for the bounded repair loop.

``verify_and_repair`` may publish at most one repair pass per booklet, and the
attempt ledger (``repair_attempts``) is user-visible: it records, in order, the
target, the issue codes, the outcome and the exact rejection reason. This
matrix pins that ledger plus call/budget counters for every rejection path of
the repair loop, captured before Phase 6 decomposed ``_VerificationRun.repair``.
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
DATE = "تاریخ ثبت نتیجه 2024-05-17 است."
PRESERVE = "خط‌کش آزمایش روی میز قرار دارد."
WRONG = "طول نمونه در آزمایش برابر 99 mm است."


def artifact(*facts: str):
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


def run_reply(reply, *, settings=None) -> dict:
    """Run the repair loop against a scripted model and snapshot the ledger."""
    async def complete(_session, _settings, *, task, user, **kwargs):
        return reply(task, json.loads(user))

    document, plan, notes = artifact(FIRST + " " + PRESERVE, SECOND, DATE)
    first, second, third = notes.sections
    draft = replace(notes, sections=(
        replace(first, paragraphs=(WRONG, PRESERVE)), second,
        replace(third, paragraphs=(DATE.replace("17", "19"),)),
    ))
    writer = n.SectionWriter(
        settings or make_settings(note_compile=False, note_strict_grounding=True), object()
    )
    with patch.object(n, "complete_json", side_effect=complete):
        result = asyncio.run(verify_and_repair(draft, document, plan, writer))
    report = result.verification_report
    return {
        "attempts": [[a.target_kind, a.target_id, list(a.issue_codes), a.status, a.reason]
                     for a in (report.repair_attempts if report else ())],
        "calls": report.repair_calls if report else None,
        "budget": report.repair_budget if report else None,
        "exhausted": report.repair_budget_exhausted if report else None,
        "passed": report.passed if report else None,
        "codes": sorted({i.code for i in report.issues}) if report else None,
        "state": result.quality_state,
    }


def _good(task, request):
    return {"sections": [{"heading": "h", "paragraphs": [FIRST, PRESERVE]}]}


def _empty(task, request):
    return {}


def _two(task, request):
    return {"sections": [{"heading": "h", "paragraphs": [FIRST]}, {"heading": "h2"}]}


def _no_heading(task, request):
    return {"sections": [{"paragraphs": [FIRST]}]}


def _forbidden(task, request):
    return {"sections": [{"heading": "h", "paragraphs": [FIRST], "raw_transcript": "x"}]}


def _unchanged(task, request):
    return {"sections": [request["section"]]}


def _lossy(task, request):
    return {"sections": [{"heading": request["section"]["heading"], "paragraphs": ["متن کوتاه"]}]}


def _bad_shape(task, request):
    return {"sections": "not-a-list"}


def _raises(task, request):
    raise TimeoutError("provider down")


REPLIES = {
    "accept_clean": _good,
    "empty_payload": _empty,
    "two_sections": _two,
    "no_heading": _no_heading,
    "forbidden_metadata": _forbidden,
    "unchanged_section": _unchanged,
    "lossy_replacement": _lossy,
    "bad_shape": _bad_shape,
    "provider_timeout": _raises,
}
BUDGETS = {"budget_one": 1, "budget_zero": 0}


EXPECTED = {'accept_clean': {'attempts': [['section',
                                'node-1',
                                ['missing_number', 'number_mismatch'],
                                'failed',
                                'preservation_failed'],
                               ['section',
                                'node-3',
                                ['date_mismatch', 'missing_date'],
                                'failed',
                                'preservation_failed']],
                  'budget': 2,
                  'calls': 2,
                  'codes': ['missing_dimension',
                            'missing_number',
                            'removed_unverified_content',
                            'source_node_fallback'],
                  'exhausted': True,
                  'passed': False,
                  'state': 'RECOVERED'},
 'bad_shape': {'attempts': [['section', 'node-1', ['missing_number', 'number_mismatch'], 'failed', 'invalid_payload'],
                            ['section', 'node-3', ['date_mismatch', 'missing_date'], 'failed', 'invalid_payload']],
               'budget': 2,
               'calls': 2,
               'codes': ['missing_dimension', 'missing_number', 'removed_unverified_content', 'source_node_fallback'],
               'exhausted': True,
               'passed': False,
               'state': 'RECOVERED'},
 'budget_one': {'attempts': [['section',
                              'node-1',
                              ['missing_number', 'number_mismatch'],
                              'failed',
                              'preservation_failed']],
                'budget': 1,
                'calls': 1,
                'codes': ['missing_dimension',
                          'missing_number',
                          'removed_unverified_content',
                          'source_node_fallback'],
                'exhausted': True,
                'passed': False,
                'state': 'RECOVERED'},
 'budget_zero': {'attempts': [],
                 'budget': 0,
                 'calls': 0,
                 'codes': ['missing_dimension',
                           'missing_number',
                           'removed_unverified_content',
                           'source_node_fallback'],
                 'exhausted': True,
                 'passed': False,
                 'state': 'RECOVERED'},
 'empty_payload': {'attempts': [['section',
                                 'node-1',
                                 ['missing_number', 'number_mismatch'],
                                 'failed',
                                 'invalid_payload'],
                                ['section',
                                 'node-3',
                                 ['date_mismatch', 'missing_date'],
                                 'failed',
                                 'invalid_payload']],
                   'budget': 2,
                   'calls': 2,
                   'codes': ['missing_dimension',
                             'missing_number',
                             'removed_unverified_content',
                             'source_node_fallback'],
                   'exhausted': True,
                   'passed': False,
                   'state': 'RECOVERED'},
 'forbidden_metadata': {'attempts': [['section',
                                      'node-1',
                                      ['missing_number', 'number_mismatch'],
                                      'failed',
                                      'preservation_failed'],
                                     ['section',
                                      'node-3',
                                      ['date_mismatch', 'missing_date'],
                                      'failed',
                                      'preservation_failed']],
                        'budget': 2,
                        'calls': 2,
                        'codes': ['missing_dimension',
                                  'missing_number',
                                  'removed_unverified_content',
                                  'source_node_fallback'],
                        'exhausted': True,
                        'passed': False,
                        'state': 'RECOVERED'},
 'lossy_replacement': {'attempts': [['section',
                                     'node-1',
                                     ['missing_number', 'number_mismatch'],
                                     'failed',
                                     'preservation_failed'],
                                    ['section', 'node-3', ['date_mismatch', 'missing_date'], 'succeeded', '']],
                       'budget': 2,
                       'calls': 2,
                       'codes': ['missing_date', 'missing_dimension', 'missing_number', 'removed_unverified_content'],
                       'exhausted': True,
                       'passed': False,
                       'state': 'DEGRADED'},
 'no_heading': {'attempts': [['section',
                              'node-1',
                              ['missing_number', 'number_mismatch'],
                              'failed',
                              'forbidden_or_invalid_section'],
                             ['section',
                              'node-3',
                              ['date_mismatch', 'missing_date'],
                              'failed',
                              'forbidden_or_invalid_section']],
                'budget': 2,
                'calls': 2,
                'codes': ['missing_dimension',
                          'missing_number',
                          'removed_unverified_content',
                          'source_node_fallback'],
                'exhausted': True,
                'passed': False,
                'state': 'RECOVERED'},
 'provider_timeout': {'attempts': [['section',
                                    'node-1',
                                    ['missing_number', 'number_mismatch'],
                                    'failed',
                                    'invalid_payload'],
                                   ['section',
                                    'node-3',
                                    ['date_mismatch', 'missing_date'],
                                    'failed',
                                    'invalid_payload']],
                      'budget': 2,
                      'calls': 2,
                      'codes': ['missing_dimension',
                                'missing_number',
                                'removed_unverified_content',
                                'source_node_fallback'],
                      'exhausted': True,
                      'passed': False,
                      'state': 'RECOVERED'},
 'two_sections': {'attempts': [['section',
                                'node-1',
                                ['missing_number', 'number_mismatch'],
                                'failed',
                                'invalid_payload'],
                               ['section', 'node-3', ['date_mismatch', 'missing_date'], 'failed', 'invalid_payload']],
                  'budget': 2,
                  'calls': 2,
                  'codes': ['missing_dimension',
                            'missing_number',
                            'removed_unverified_content',
                            'source_node_fallback'],
                  'exhausted': True,
                  'passed': False,
                  'state': 'RECOVERED'},
 'unchanged_section': {'attempts': [['section',
                                     'node-1',
                                     ['missing_number', 'number_mismatch'],
                                     'failed',
                                     'no_improvement'],
                                    ['section',
                                     'node-3',
                                     ['date_mismatch', 'missing_date'],
                                     'failed',
                                     'no_improvement']],
                       'budget': 2,
                       'calls': 2,
                       'codes': ['missing_dimension',
                                 'missing_number',
                                 'removed_unverified_content',
                                 'source_node_fallback'],
                       'exhausted': True,
                       'passed': False,
                       'state': 'RECOVERED'}}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_repair_ledger_is_unchanged(name):
    if name in BUDGETS:
        options = make_settings(note_compile=False, note_strict_grounding=True,
                                note_repair_budget=BUDGETS[name])
        observed = run_reply(_good, settings=options)
    else:
        observed = run_reply(REPLIES[name])
    assert observed == EXPECTED[name]
