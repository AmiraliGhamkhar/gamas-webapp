"""Characterization tests for ``gamas.booklet.pipeline.generate`` — Phase 6.

These tests pin the *side effects* of ``generate`` with fakes/spies (no
provider, no DB, no files): the order of collaborator calls, trace fields,
lineage-event order, error handling, and the checkpoint-plan contract.
They were written against the unmodified ``generate`` and must pass
unchanged after the Phase 6 refactor into an explicit step pipeline with
a context object. Step order, error types/messages, and trace semantics
must be preserved exactly.
"""

from __future__ import annotations

import asyncio
import hashlib
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from gamas.booklet.coverage import SourceCoverageError
from gamas.booklet.pipeline import PipelineStage, PipelineTrace, generate
from gamas.document_model import NormalizedDocument, SourceRange
from gamas.notes import NoteSection, SectionCheckpoint, StructuredNotes


SOURCE = "Alpha bravo charlie delta echo foxtrot golf hotel india juliet."


def _range(start: int, end: int, block_ids: tuple[str, ...] = ()) -> SourceRange:
    return SourceRange(start_offset=start, end_offset=end, block_ids=block_ids)


def _fake_topic(topic_id: str, start: int, end: int) -> Any:
    return SimpleNamespace(
        id=topic_id,
        source_ranges=(_range(start, end, ("b1",)),),
        unit_ids=("u1",),
    )


class _FakePlan:
    def __init__(self, topics: list[Any], *, validate_calls: list[Any] | None = None) -> None:
        self.topics = topics
        self.validate_calls = validate_calls if validate_calls is not None else []

    def validate(self, document: Any) -> "_FakePlan":
        self.validate_calls.append(document)
        return self

    def to_json(self) -> str:
        return '{"topics": []}'

    def to_payload(self) -> dict[str, Any]:
        return {"topics": [{"id": t.id} for t in self.topics]}


def _fake_answer(*, passed: bool = True) -> Any:
    report = SimpleNamespace(issues=(), repair_attempts=())
    return SimpleNamespace(
        passed=passed,
        repaired_sections=[],
        completeness=SimpleNamespace(as_dict=lambda: {"semantic": {}}),
        report=report,
    )


def _notes_covering(length: int, *, quality_state: str = "VERIFIED") -> StructuredNotes:
    section = NoteSection(
        heading="فصل",
        paragraphs=("متن.",),
        section_id="s:0:10:1",
        topic_id="t1",
        source_block_ids=("b1",),
    )
    return StructuredNotes(
        title="عنوان",
        sections=(section,),
        input_ranges=(_range(0, length),),
        quality_state=quality_state,
    )


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _harness(*, plan: Any, notes: Any, order: list[str], **overrides: Any):
    """Build patched collaborators recording call order in ``order``."""
    async def fake_build_content_plan(normalized: Any, settings: Any, session: Any, **kwargs: Any) -> Any:
        order.append("build_content_plan")
        assert kwargs.get("lineage_events") is not None
        return plan

    async def fake_structure_transcript(normalized: Any, settings: Any, session: Any, **kwargs: Any) -> Any:
        order.append("structure_transcript")
        assert "section_checkpoint" in kwargs
        return notes

    async def fake_structure_presentation(outline_text: Any, transcript_text: Any, settings: Any, session: Any, **kwargs: Any) -> Any:
        order.append("structure_presentation")
        assert "section_checkpoint" in kwargs
        return notes

    def fake_semantic(document: Any, plan_arg: Any) -> list[Any]:
        order.append("build_semantic_topics")
        return [SimpleNamespace(unit_id="u1", covered_topic_ids=("t1",), source_range=_range(0, len(SOURCE)))]

    def fake_diagnose(notes_arg: Any, document: Any, plan_arg: Any, **kwargs: Any) -> Any:
        order.append("diagnose")
        return _fake_answer()

    patches = [
        patch("gamas.booklet.planning.build_content_plan", side_effect=fake_build_content_plan),
        patch("gamas.semantic_segments.build_semantic_topics", side_effect=fake_semantic),
        patch("gamas.booklet.pipeline.diagnose", side_effect=fake_diagnose),
    ]
    kwargs: dict[str, Any] = {
        "structure_transcript_fn": fake_structure_transcript,
        "structure_presentation_fn": fake_structure_presentation,
    }
    kwargs.update(overrides)
    return patches, kwargs


def test_transcript_path_call_order_and_trace() -> None:
    order: list[str] = []
    plan = _FakePlan([_fake_topic("t1", 0, len(SOURCE))])
    notes = _notes_covering(len(SOURCE))
    patches, kwargs = _harness(plan=plan, notes=notes, order=order)
    trace = PipelineTrace()
    settings = SimpleNamespace(note_global_outline=False)
    with patches[0], patches[1], patches[2]:
        result = _run(generate(SOURCE, settings, object(), trace=trace, **kwargs))
    assert result is notes
    assert order == ["build_content_plan", "structure_transcript", "build_semantic_topics", "diagnose"]
    assert trace.mode == "full"
    assert trace.presentation is False
    assert trace.source_length == len(SOURCE)
    assert trace.plan_topics == 1
    assert trace.semantic_units == 1
    assert trace.global_outline_generated is True
    assert trace.canonical_plan_id == hashlib.sha256(b'{"topics": []}').hexdigest()
    assert trace.canonical_plan == {"topics": [{"id": "t1"}]}
    assert trace.coverage_map_entries == 1
    assert trace.outline_coverage_complete is True
    assert trace.coverage is not None and trace.coverage.complete is True
    assert trace.coverage_unverifiable is False
    assert trace.verification is not None and trace.verification.passed is True
    assert trace.final_stage == PipelineStage.FINAL_VERIFICATION.value
    assert trace.failure is None
    assert trace.final_coverage_report is not None
    assert trace.final_coverage_report["source_range_complete"] is True
    assert trace.final_coverage_report["verified"] is True


def test_lineage_event_order() -> None:
    order: list[str] = []
    plan = _FakePlan([_fake_topic("t1", 0, len(SOURCE))])
    notes = _notes_covering(len(SOURCE))
    patches, kwargs = _harness(plan=plan, notes=notes, order=order)
    checkpoint = SectionCheckpoint()
    settings = SimpleNamespace(note_global_outline=False)
    with patches[0], patches[1], patches[2]:
        _run(generate(SOURCE, settings, object(), section_checkpoint=checkpoint, **kwargs))
    sequence = [(e["stage"], e["event"]) for e in checkpoint.lineage_events]
    assert sequence[0] == ("source", "canonical_source")
    assert ("normalized_source", "source_unit") in sequence
    assert ("content_plan", "plan_topic") in sequence
    assert ("semantic_units", "semantic_unit") in sequence
    assert ("merged_booklet", "final_section") in sequence
    assert ("verification", "final_verification") in sequence
    assert sequence[-1] == ("final_output", "booklet_ready")
    # Order: plan topics before semantic units before final sections.
    assert sequence.index(("content_plan", "plan_topic")) < sequence.index(("semantic_units", "semantic_unit"))
    assert sequence.index(("semantic_units", "semantic_unit")) < sequence.index(("merged_booklet", "final_section"))


def test_resumed_plan_skips_build_content_plan() -> None:
    order: list[str] = []
    validate_calls: list[Any] = []
    plan = _FakePlan([_fake_topic("t1", 0, len(SOURCE))], validate_calls=validate_calls)
    notes = _notes_covering(len(SOURCE))
    patches, kwargs = _harness(plan=plan, notes=notes, order=order)
    checkpoint = SectionCheckpoint(plan=plan)  # type: ignore[arg-type]
    settings = SimpleNamespace(note_global_outline=False)
    with patches[0], patches[1], patches[2]:
        _run(generate(SOURCE, settings, object(), section_checkpoint=checkpoint, **kwargs))
    assert "build_content_plan" not in order
    assert validate_calls, "resumed plan must be validated"


def test_coverage_gap_raises_and_records_failure() -> None:
    order: list[str] = []
    plan = _FakePlan([_fake_topic("t1", 0, len(SOURCE))])
    notes = _notes_covering(5)  # only covers [0,5) of a longer source
    patches, kwargs = _harness(plan=plan, notes=notes, order=order)
    trace = PipelineTrace()
    settings = SimpleNamespace(note_global_outline=False)
    with patches[0], patches[1], patches[2], pytest.raises(SourceCoverageError):
        _run(generate(SOURCE, settings, object(), trace=trace, **kwargs))
    assert trace.failure == "coverage:SourceCoverageError"
    assert trace.final_stage == PipelineStage.FINAL_VERIFICATION.value


def test_empty_provenance_is_unverifiable_not_an_error() -> None:
    order: list[str] = []
    plan = _FakePlan([_fake_topic("t1", 0, len(SOURCE))])
    notes = StructuredNotes(title="عنوان", sections=(NoteSection(heading="فصل", paragraphs=("متن.",)),))
    patches, kwargs = _harness(plan=plan, notes=notes, order=order)
    trace = PipelineTrace()
    settings = SimpleNamespace(note_global_outline=False)
    with patches[0], patches[1], patches[2]:
        result = _run(generate(SOURCE, settings, object(), trace=trace, **kwargs))
    assert result is notes
    assert trace.coverage_unverifiable is True
    assert trace.coverage is not None and trace.coverage.complete is False


def test_plan_replaced_by_structure_raises() -> None:
    order: list[str] = []
    plan = _FakePlan([_fake_topic("t1", 0, len(SOURCE))])
    notes = _notes_covering(len(SOURCE))

    async def replacing_structure(normalized: Any, settings: Any, session: Any, **kwargs: Any) -> Any:
        kwargs["section_checkpoint"].plan = _FakePlan([_fake_topic("tX", 0, len(SOURCE))])
        return notes

    patches, kwargs = _harness(plan=plan, notes=notes, order=order)
    kwargs["structure_transcript_fn"] = replacing_structure
    settings = SimpleNamespace(note_global_outline=False)
    with patches[0], patches[1], patches[2], pytest.raises(RuntimeError, match="replaced the canonical ContentPlan"):
        _run(generate(SOURCE, settings, object(), **kwargs))


def test_structure_collaborator_without_checkpoint_param_raises_type_error() -> None:
    order: list[str] = []
    plan = _FakePlan([_fake_topic("t1", 0, len(SOURCE))])
    notes = _notes_covering(len(SOURCE))

    async def no_checkpoint(normalized: Any, settings: Any, session: Any, **kwargs: Any) -> Any:
        return notes

    # A callable with an explicit signature lacking section_checkpoint and
    # lacking **kwargs must be rejected by _extra.
    async def strict(normalized: Any, settings: Any, session: Any, *, mode: str = "full") -> Any:
        return notes

    patches, kwargs = _harness(plan=plan, notes=notes, order=order)
    kwargs["structure_transcript_fn"] = strict
    settings = SimpleNamespace(note_global_outline=False)
    with patches[0], patches[1], patches[2], pytest.raises(TypeError, match="must accept the canonical plan checkpoint"):
        _run(generate(SOURCE, settings, object(), **kwargs))


def test_presentation_path_routes_to_presentation_structure() -> None:
    order: list[str] = []
    plan = _FakePlan([_fake_topic("t1", 0, len(SOURCE))])
    notes = _notes_covering(len(SOURCE))
    patches, kwargs = _harness(plan=plan, notes=notes, order=order)
    trace = PipelineTrace()
    settings = SimpleNamespace(note_global_outline=False)
    with patches[0], patches[1], patches[2]:
        result = _run(generate(
            "narration text here", settings, object(),
            presentation=True, outline="slide outline", document=SOURCE,
            trace=trace, **kwargs,
        ))
    assert result is notes
    assert order == ["build_content_plan", "structure_presentation", "build_semantic_topics", "diagnose"]
    assert trace.presentation is True


def test_normalized_document_source_passthrough() -> None:
    order: list[str] = []
    document = NormalizedDocument.from_source_text(SOURCE)
    plan = _FakePlan([_fake_topic("t1", 0, len(SOURCE))])
    notes = _notes_covering(len(SOURCE))
    patches, kwargs = _harness(plan=plan, notes=notes, order=order)
    trace = PipelineTrace()
    settings = SimpleNamespace(note_global_outline=False)
    with patches[0], patches[1], patches[2]:
        _run(generate(document, settings, object(), trace=trace, **kwargs))
    assert trace.source_length == len(SOURCE)


def test_build_content_plan_error_propagates_with_stage() -> None:
    order: list[str] = []
    plan = _FakePlan([_fake_topic("t1", 0, len(SOURCE))])
    notes = _notes_covering(len(SOURCE))
    patches, kwargs = _harness(plan=plan, notes=notes, order=order)
    patches[0] = patch("gamas.booklet.planning.build_content_plan", side_effect=ValueError("plan boom"))
    trace = PipelineTrace()
    settings = SimpleNamespace(note_global_outline=False)
    with patches[0], patches[1], patches[2], pytest.raises(ValueError, match="plan boom"):
        _run(generate(SOURCE, settings, object(), trace=trace, **kwargs))
    assert trace.final_stage == PipelineStage.GLOBAL_OUTLINE.value


def test_callbacks_passed_through_to_structure() -> None:
    order: list[str] = []
    seen: dict[str, Any] = {}
    plan = _FakePlan([_fake_topic("t1", 0, len(SOURCE))])
    notes = _notes_covering(len(SOURCE))

    async def recording_structure(normalized: Any, settings: Any, session: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return notes

    patches, kwargs = _harness(plan=plan, notes=notes, order=order)
    kwargs["structure_transcript_fn"] = recording_structure
    settings = SimpleNamespace(note_global_outline=False)
    on_stage = object()
    on_merged = object()
    on_incomplete = object()
    with patches[0], patches[1], patches[2]:
        _run(generate(SOURCE, settings, object(), mode="fast", on_stage=on_stage, on_merged=on_merged, on_incomplete=on_incomplete, **kwargs))
    assert seen["mode"] == "fast"
    assert seen["on_stage"] is on_stage
    assert seen["on_merged"] is on_merged
    assert seen["on_incomplete"] is on_incomplete
