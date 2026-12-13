"""Characterization matrix for the semantic verification pass.

``_VerificationRun.check`` routes only *ambiguous* claims to the model and then
merges the verdicts back into the deterministic findings. This matrix pins the
mapping of model replies (valid, ill-formed, timed out) to the final report:
verdict codes/severities, the evidence score, provider call counts and the
resulting quality state.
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

SECOND = "جهت تابش از سطح بیرونی نمونه تغییر می‌کند."
DRUG = "دارو فقط همراه غذا مصرف شود تا از عارضه گوارشی جلوگیری شود."
ASSERTION = "برای جلوگیری از عارضه گوارشی دارو باید فقط با غذا مصرف شود."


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
    return document, plan, n.StructuredNotes(title="آزمایش ویژگی نمونه", sections=sections,
                                             final_review=(facts[-1],))


def run_reply(reply) -> dict:
    document, plan, notes = artifact(DRUG, SECOND)
    draft = replace(notes, sections=(replace(notes.sections[0], paragraphs=(ASSERTION,)), notes.sections[1]))

    async def complete(_session, _settings, *, task, user, **_kwargs):
        return reply(task, json.loads(user))

    settings = make_settings(note_compile=False, note_strict_grounding=True,
                            note_compile_provider="openai")
    with patch.object(n, "complete_json", side_effect=complete):
        result = asyncio.run(verify_and_repair(draft, document, plan, n.SectionWriter(settings, object())))
    report = result.verification_report
    return {
        "passed": report.passed,
        "codes": [[issue.code, issue.severity] for issue in report.issues],
        "v_calls": report.verification_calls,
        "r_calls": report.repair_calls,
        "ev": round(report.evidence_score, 6),
        "attempts": [[a.target_id, a.status, a.reason] for a in report.repair_attempts],
        "state": result.quality_state,
    }


def verdict_reply(value: str):
    def reply(_task, request):
        claims = request.get("claims") or []
        return {"verdicts": [{"id": claim["id"], "verdict": value} for claim in claims]}
    return reply


def malformed_reply(shape: str):
    def reply(_task, request):
        claims = request.get("claims") or []
        if shape == "wrong_count":
            return {"verdicts": [{"id": claims[0]["id"], "verdict": "supported"}] * (len(claims) + 1)}
        if shape == "bad_verdict":
            return {"verdicts": [{"id": claims[0]["id"], "verdict": "maybe"}]}
        if shape == "dup_id":
            return {"verdicts": [{"id": claims[0]["id"], "verdict": "supported"}] * 2}
        if shape == "not_dict":
            return ["nope"]
        if shape == "missing":
            return {"claims": []}
        if shape == "none":
            return None
        raise TimeoutError("synthetic verifier timeout")
    return reply


EXPECTED = {'bad_verdict': {'attempts': [],
                 'codes': [['semantic_unverified', 'high']],
                 'ev': 0.5,
                 'passed': False,
                 'r_calls': 0,
                 'state': 'DEGRADED',
                 'v_calls': 1},
 'dup_id': {'attempts': [],
            'codes': [['semantic_unverified', 'high']],
            'ev': 0.5,
            'passed': False,
            'r_calls': 0,
            'state': 'DEGRADED',
            'v_calls': 1},
 'missing': {'attempts': [],
             'codes': [['semantic_unverified', 'high']],
             'ev': 0.5,
             'passed': False,
             'r_calls': 0,
             'state': 'DEGRADED',
             'v_calls': 1},
 'none': {'attempts': [],
          'codes': [['semantic_unverified', 'high']],
          'ev': 0.5,
          'passed': False,
          'r_calls': 0,
          'state': 'DEGRADED',
          'v_calls': 1},
 'not_dict': {'attempts': [],
              'codes': [['semantic_unverified', 'high']],
              'ev': 0.5,
              'passed': False,
              'r_calls': 0,
              'state': 'DEGRADED',
              'v_calls': 1},
 'raise': {'attempts': [],
           'codes': [['semantic_unverified', 'high']],
           'ev': 0.5,
           'passed': False,
           'r_calls': 0,
           'state': 'DEGRADED',
           'v_calls': 1},
 'supported': {'attempts': [],
               'codes': [],
               'ev': 1.0,
               'passed': True,
               'r_calls': 0,
               'state': 'VERIFIED',
               'v_calls': 1},
 'unclear': {'attempts': [],
             'codes': [['semantic_unverified', 'high']],
             'ev': 0.5,
             'passed': False,
             'r_calls': 0,
             'state': 'DEGRADED',
             'v_calls': 1},
 'unsupported': {'attempts': [['node-1', 'failed', 'invalid_payload']],
                 'codes': [['removed_unverified_content', 'high'], ['source_node_fallback', 'high']],
                 'ev': 1.0,
                 'passed': False,
                 'r_calls': 1,
                 'state': 'RECOVERED',
                 'v_calls': 1},
 'wrong_count': {'attempts': [],
                 'codes': [['semantic_unverified', 'high']],
                 'ev': 0.5,
                 'passed': False,
                 'r_calls': 0,
                 'state': 'DEGRADED',
                 'v_calls': 1}}


@pytest.mark.parametrize("value", ["supported", "unsupported", "unclear"])
def test_valid_verdicts_are_unchanged(value):
    assert run_reply(verdict_reply(value)) == EXPECTED[value]


@pytest.mark.parametrize("shape", ["wrong_count", "bad_verdict", "dup_id", "not_dict", "missing", "none", "raise"])
def test_malformed_verdicts_are_unclear(shape):
    assert run_reply(malformed_reply(shape)) == EXPECTED[shape]
