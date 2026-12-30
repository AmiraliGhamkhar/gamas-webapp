"""Map/compile orchestration: per-piece structuring, compile decisions and ``structure_document``.

Part of :mod:`gamas.notes`; import public names from there.
"""

from __future__ import annotations

import asyncio
import json
import logging
import aiohttp
from collections.abc import Awaitable, Callable, Sequence
from typing import Any
from dataclasses import replace

from ..document_model import ContentPlan, NormalizedDocument, PlannedTopic
from .._prompt_block import (
    PRESENTATION_PROMPT,
    SINGLE_CHUNK_HEADER,
    build_chunk_message,
    section_writer_system_prompt,
)
from ..booklet.telemetry import (
    BookletTelemetry,
    current_job_id,
    current_telemetry,
    enter_scope,
    exit_scope,
    record_call,
)
from ..config import Settings, resolve_note_mode
from ..llm import LLMContextOverflowError, LLMError, LLMOutputBudgetError, build_chunk_budget
from ..notes_evidence import audit_notes, classify_claim_risk, prose_claim_evidence
from ..semantic_segments import (
    SemanticRecovery,
    SemanticSource,
    SemanticUnit,
    chapter_map_for_plan,
    pack_semantic_units,
)
from ..textnorm import normalize_for_compare
from ..booklet.failure_policy import is_recoverable_provider_failure
from ..booklet.fallback import is_usable_transcript
from ..booklet.gate import safety_failure, structurally_valid_booklet
from ..booklet.merge import merge_structured_notes
from ..booklet.models import (
    _GENERIC_BOOKLET_TITLES,
    instructional_source_text,
    QUALITY_RECOVERED,
    FailedSection,
    NoteQualityError,
    NoteSection,
    StructuredNotes,
    StructuringError,
)
from .. import notes as _facade
from ._base import MAX_CONTEXT_SPLITS, _load_json_payload, _response_schema
from ._coverage import compact_notes_payload
from ._sections import (
    CheckpointCallback,
    SectionCheckpoint,
    SectionGenerationError,
    _note_semaphore,
    _section_key,
    _section_prompt_metadata,
    _section_provenance,
    effective_compile_max_chars,
    ensure_structured_booklet,
)

logger = logging.getLogger("gamas.notes")


async def _structure_piece(
    session: aiohttp.ClientSession,
    settings: Settings,
    source: SemanticSource,
    unit: SemanticUnit,
    *,
    system_prompt: str,
    mode: str,
    semaphore: asyncio.Semaphore,
    render: Callable[[SemanticUnit], str],
    recovery_events: list[SemanticRecovery],
    overlap_chars: int = 0,
    depth: int = 0,
    writer: _facade.SectionWriter | None = None,
    standalone: bool = False,
) -> StructuredNotes:
    """Generate one unit; overflow replaces just its exact owned interval.

    A truncated response cannot prove which claims or sections finished. Never
    stitch JSON fragments: request smaller independent source sections and
    validate every response through the same StructuredNotes loader.
    """
    key = _section_key(unit)
    checkpoint = writer.checkpoint if writer is not None else None
    if checkpoint is not None and key in checkpoint.completed:
        checkpoint.record_event(
            stage="section_generation", event="checkpoint_reuse", status="reused",
            unit_id=unit.unit_id, topic_ids=unit.covered_topic_ids,
            source_range=(unit.source_range.start_offset, unit.source_range.end_offset),
            source_block_ids=unit.source_range.block_ids,
        )
        return _section_provenance(
            checkpoint.completed[key], source, unit,
            plan=writer._binding[1] if writer is not None and writer._binding is not None else None,
        )
    reason = checkpoint.split_reasons.get(key) if checkpoint is not None else None
    if reason is None:
        request_id = ""

        def record_failed_response(exc: Exception) -> None:
            if checkpoint is not None and request_id:
                checkpoint.record_event(
                    stage="model_response", event="generation_response", status="failed",
                    unit_id=unit.unit_id, request_id=request_id, topic_ids=unit.covered_topic_ids,
                    source_range=(unit.source_range.start_offset, unit.source_range.end_offset),
                    source_block_ids=unit.source_range.block_ids, reason=type(exc).__name__,
                )

        try:
            validated_notes: StructuredNotes | None = None

            def validate_booklet_payload(candidate: dict) -> None:
                nonlocal validated_notes
                validated_notes = _load_json_payload(candidate, mode=mode)

            async with semaphore:
                message = render(unit)
                request_budget = build_chunk_budget(
                    settings, system=system_prompt, user_metadata="",
                    schema=_response_schema(settings), task="BOOKLET_GENERATION",
                )
                if not request_budget.fits_user_message(message):
                    raise LLMContextOverflowError(
                        "rendered booklet request exceeds the shared provider input budget"
                    )
                request_id = f"generation:{unit.unit_id}:{len(checkpoint.lineage_events) + 1}" if checkpoint is not None else ""
                if checkpoint is not None:
                    checkpoint.record_event(
                        stage="chunks", event="generation_chunk", status="ready",
                        unit_id=unit.unit_id, topic_ids=unit.covered_topic_ids,
                        source_range=(unit.source_range.start_offset, unit.source_range.end_offset),
                        source_block_ids=unit.source_range.block_ids,
                    )
                    checkpoint.record_event(
                        stage="model_request", event="generation_request", status="started",
                        unit_id=unit.unit_id, request_id=request_id, topic_ids=unit.covered_topic_ids,
                        source_range=(unit.source_range.start_offset, unit.source_range.end_offset),
                        source_block_ids=unit.source_range.block_ids,
                    )
                source_chars = len(source.body(unit))
                chunk_output_cap = min(
                    settings.note_max_output_tokens,
                    max(4096, int(source_chars * 1.25)),
                )
                record_call("BOOKLET_GENERATION", system=system_prompt, user=message,
                            chars_per_token=settings.llm_token_estimation_chars_per_token)
                payload = await _facade.complete_json(
                    session, settings, system=system_prompt, user=message,
                    schema=_response_schema(settings), task="BOOKLET_GENERATION", adaptive_capacity=True,
                    max_output_tokens=chunk_output_cap,
                    validate_payload=validate_booklet_payload,
                )
            notes = validated_notes if validated_notes is not None else _load_json_payload(payload, mode=mode)
            if standalone and settings.note_strict_grounding:
                notes, report = _facade.gate_notes(notes, source.body(unit), strict=True, mode=mode)
                if (issue := safety_failure(report)) or not notes.sections:
                    raise NoteQualityError("بخش مستقل شاهد کافی ندارد.", reason=issue or "invalid_structure")
            elif standalone and not settings.note_strict_grounding:
                # Direct mode retains lexical enrichment, but cannot establish
                # unsupported measurements or high-risk clinical instructions.
                audit = audit_notes(source.body(unit), notes)
                clinical = classify_claim_risk(notes.to_json()) == "high"
                if any(signal.kind == "number" and (signal.unit or clinical) for signal in audit.fabricated):
                    raise NoteQualityError("اندازه‌گیری بدون شاهد در بخش.", reason="unsupported_facts")
                if (clinical and any(
                        claim.risk == "high" for claim in prose_claim_evidence(source.body(unit), notes))):
                    raise NoteQualityError("دستور بالینی بدون شاهد در بخش.", reason="unsupported_claims")
            provenanced_notes = _section_provenance(
                notes, source, unit,
                plan=writer._binding[1] if writer is not None and writer._binding is not None else None,
            )
            if checkpoint is not None:
                section_ids = tuple(section.section_id for section in provenanced_notes.sections)
                checkpoint.record_event(
                    stage="model_response", event="generation_response", status="validated",
                    unit_id=unit.unit_id, request_id=request_id, topic_ids=unit.covered_topic_ids,
                    source_range=(unit.source_range.start_offset, unit.source_range.end_offset),
                    source_block_ids=unit.source_range.block_ids, section_ids=section_ids,
                )
                checkpoint.record_event(
                    stage="generated_sections", event="section_generated", status="generated",
                    unit_id=unit.unit_id, request_id=request_id, topic_ids=unit.covered_topic_ids,
                    source_range=(unit.source_range.start_offset, unit.source_range.end_offset),
                    source_block_ids=unit.source_range.block_ids, section_ids=section_ids,
                )
                checkpoint.completed[key] = notes
                assert writer is not None
                await writer.save_checkpoint()
            return provenanced_notes
        except (LLMContextOverflowError, LLMOutputBudgetError) as exc:
            record_failed_response(exc)
            tentative = source.bisect(unit, overlap_chars=overlap_chars) if depth < MAX_CONTEXT_SPLITS else ()
            can_split = bool(tentative) and all(
                is_usable_transcript(instructional_source_text(source.body(child)))
                for child in tentative
            )
            if not can_split:
                if checkpoint is not None:
                    checkpoint.record_event(
                        stage="section_generation", event="generation_failed", status="failed",
                        unit_id=unit.unit_id, topic_ids=unit.covered_topic_ids,
                        source_range=(unit.source_range.start_offset, unit.source_range.end_offset),
                        source_block_ids=unit.source_range.block_ids, reason=type(exc).__name__,
                    )
                if writer is not None:
                    if checkpoint is not None:
                        await writer.save_checkpoint()
                    return writer.failure(source, unit, exc)
                raise
            reason = "context_overflow" if isinstance(exc, LLMContextOverflowError) else "output_truncation"
            if checkpoint is not None:
                checkpoint.record_event(
                    stage="section_generation", event="generation_split", status="retried",
                    unit_id=unit.unit_id, topic_ids=unit.covered_topic_ids,
                    source_range=(unit.source_range.start_offset, unit.source_range.end_offset),
                    source_block_ids=unit.source_range.block_ids, reason=reason,
                )
                checkpoint.split_reasons[key] = reason
                assert writer is not None
                await writer.save_checkpoint()
        except (LLMError, StructuringError) as exc:
            record_failed_response(exc)
            if checkpoint is not None:
                checkpoint.record_event(
                    stage="section_generation", event="generation_failed", status="failed",
                    unit_id=unit.unit_id, topic_ids=unit.covered_topic_ids,
                    source_range=(unit.source_range.start_offset, unit.source_range.end_offset),
                    source_block_ids=unit.source_range.block_ids, reason=type(exc).__name__,
                )
            if writer is not None:
                if checkpoint is not None:
                    await writer.save_checkpoint()
                return writer.failure(source, unit, exc)
            raise
    children = source.bisect(unit, overlap_chars=overlap_chars)
    if writer is not None and writer._binding is not None:
        children = tuple(writer.rebind_split_unit(child, writer._binding[1]) for child in children)
    if not children or depth >= MAX_CONTEXT_SPLITS:
        raise StructuringError("بازهٔ نامعتبر در بازیابی بخش.")
    event = SemanticRecovery(unit.topic_id, reason, unit.source_range, tuple(child.source_range for child in children))
    recovery_events.append(event)
    logger.info("section writer split reason=%s topic=%s range=%d:%d depth=%d", reason, unit.topic_id,
                unit.source_range.start_offset, unit.source_range.end_offset, depth + 1)
    outcomes = await asyncio.gather(*(_facade._structure_piece(
        session, settings, source, child, system_prompt=system_prompt, mode=mode, semaphore=semaphore,
        render=render, recovery_events=recovery_events, overlap_chars=overlap_chars, depth=depth + 1, writer=writer, standalone=standalone,
    ) for child in children), return_exceptions=True)
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            raise outcome
    parts = [item for item in outcomes if isinstance(item, StructuredNotes)]
    return replace(merge_structured_notes(parts), input_ranges=tuple(span for part in parts for span in part.input_ranges),
                   quality_state=QUALITY_RECOVERED if any(part.quality_state == QUALITY_RECOVERED for part in parts)
                   else parts[0].quality_state)


def _merged_chars(notes: StructuredNotes) -> int:
    """Serialized size of the merged booklet, the compile budget's unit."""
    return len(json.dumps(compact_notes_payload(notes), ensure_ascii=False))


def compile_skip_reason(
    notes: StructuredNotes,
    settings: Settings,
    *,
    mode: str,
    presentation: bool,
) -> str | None:
    """Why the editorial pass will not run, or ``None`` when it will.

    One predicate for two callers that must never disagree: ``synthesize_booklet``
    decides whether to send the request, and the progressive-booklet callback
    decides whether a *draft* is worth delivering. When the compile is skipped
    the pass returns the merge unchanged, so a draft would be byte-identical to
    the booklet the user is about to receive — a second file that says nothing
    new.
    """
    if not settings.note_compile:
        return "disabled"
    if _merged_chars(notes) < _facade.COMPILE_MIN_NOTES_CHARS:
        return "small"
    if effective_compile_max_chars(settings, mode=mode, presentation=presentation) <= 0:
        return "no-budget"
    return None


def compile_will_run(
    notes: StructuredNotes,
    settings: Settings,
    *,
    mode: str,
    presentation: bool,
) -> bool:
    """Whether the booklet is eligible for the optional editorial pass."""
    return compile_skip_reason(notes, settings, mode=mode, presentation=presentation) is None


#: Deterministic verification codes that the bounded editorial pass can act
#: on (coverage omissions and structural/edit defects). Unsupported claims and
#: measurement mismatches belong to the separate targeted repair pass.
_COMPILE_EDIT_CODES = frozenset({
    "missing_number", "missing_date", "missing_term", "missing_topic", "missing_dimension",
    "duplicate_content", "duplicate_section", "duplicate_identifier", "identifier_conflict",
    "topic_order", "empty_section", "empty_heading", "missing_title", "missing_final_review",
})


def booklet_needs_compile(notes: StructuredNotes, plan: ContentPlan) -> bool:
    """Cheap deterministic signals that the editorial pass can act on.

    The compile stage only edits existing references, duplicates, titles and
    order. When the deterministic merge shows none of those signals, sending
    the whole booklet to a model buys no coverage and no factual content.
    """
    if notes.merge_conflicts:
        return True
    if not notes.title.strip() or normalize_for_compare(notes.title) in _GENERIC_BOOKLET_TITLES:
        return True
    seen: set[tuple] = set()
    for section in notes.sections:
        for field in ("paragraphs", "bullets"):
            values = getattr(section, field)
            if len(set(values)) != len(values):
                return True
        if section.has_content:
            key = (section.topic_id, section.source_block_ids, section.heading,
                   section.paragraphs, section.bullets, section.key_points)
            if key in seen:
                return True
            seen.add(key)
    positions: dict[str, int] = {}
    for index, section in enumerate(notes.sections):
        if section.topic_id and section.topic_id not in positions:
            positions[section.topic_id] = index
    for topic in plan.topics:
        position = positions.get(topic.id)
        if position is None:
            continue
        for dependency in (*topic.depends_on, topic.parent_id):
            if dependency in positions and positions[dependency] > position:
                return True
    return False


async def synthesize_booklet(
    sections: StructuredNotes | Sequence[NoteSection], plan: ContentPlan,
    document: NormalizedDocument, router: _facade.SectionWriter,
) -> StructuredNotes:
    """Apply opt-in editorial edits to a deterministic booklet, not a rewrite."""
    from ..booklet.synthesis import synthesize_booklet as edit_booklet

    return await edit_booklet(sections, plan, document, router)


#: Called with the deterministic merge before the editorial compile runs, so
#: the caller can deliver it while the compile is still in flight.
MergedCallback = Callable[["StructuredNotes"], Awaitable[None]]

#: Called with ``"validating"`` and ``"compiling"`` when the pipeline enters the
#: evidence gate and the editorial pass. It lets the job layer report a real
#: stage instead of one opaque "generating notes" window; a failure inside the
#: callback is logged and never fails the booklet.
StageCallback = Callable[[str], Awaitable[None]]

#: Called with ``"missing_numbers"`` or ``"missing_terms"`` when a booklet is
#: accepted but still omits source facts, so the job reports a partial result
#: instead of claiming a complete, verified booklet.
IncompleteCallback = Callable[[str], Awaitable[None]]


async def _structure_booklet(
    normalized: NormalizedDocument,
    settings: Settings,
    session: aiohttp.ClientSession,
    *,
    mode: str = "full",
    presentation: bool = False,
    on_merged: MergedCallback | None = None,
    source_locators: bool = False,
    on_stage: StageCallback | None = None,
    section_checkpoint: SectionCheckpoint | None = None,
    on_section_checkpoint: CheckpointCallback | None = None,
) -> StructuredNotes:
    """Map-reduce a prepared LLM document into one structured booklet.

    * the normalized plan owns topic/page/slide boundaries; only oversized
      topics are subdivided to fit the configured route budgets;
    * one map request per fitted unit (bounded concurrency), followed by the
      existing deterministic merge and optional editorial pass;
    * typed context/output exhaustion replaces only the affected range after
      provider failover, with bounded source-preserving recovery;
    * failed coverage recovers locally or fails the booklet instead of
      delivering only the successful subset;
    * a failed compile falls back to the deterministic merge;
    * ``on_merged`` receives that merge before the compile starts, which is what
      lets the caller deliver a booklet while the editorial pass still runs.
    """
    document = normalized.text
    if not document:
        raise StructuringError("متن ورودی خالی بود.")
    resolved_mode = resolve_note_mode(mode)
    async def notify(stage: str) -> None:
        """Report a pipeline stage without ever failing the booklet."""
        if on_stage is None:
            return
        try:
            await on_stage(stage)
        except Exception:  # noqa: BLE001 - reporting is never a note failure
            logger.warning("note stage callback failed stage=%s", stage, exc_info=True)

    # One static prompt for every source kind: the source kind and the source
    # locators are carried by the user message, never by this string. A prompt
    # that changed with the source kind could not be prefix-cached, and a job
    # that mixes audio and slides would pay for two different prefixes.
    base_system = section_writer_system_prompt()
    source_header = PRESENTATION_PROMPT.rstrip("\n") if presentation else ""
    source = SemanticSource(normalized)
    plan = section_checkpoint.plan if section_checkpoint is not None else None
    if plan is None:
        from ..booklet.planning import build_content_plan

        plan = await build_content_plan(normalized, settings, session)
    else:
        # Resume data is a trust boundary: reject stale, conflicting or
        # source-mismatched plans before any provider generation starts.
        plan.validate(normalized)
    if section_checkpoint is not None:
        section_checkpoint.plan = plan
    schema = _response_schema(settings)

    def fit_plan(active_plan: ContentPlan) -> list[SemanticUnit]:
        topics = _facade.build_semantic_topics(normalized, active_plan)
        budget = build_chunk_budget(
            settings, system=base_system, user_metadata="", schema=schema,
            task="BOOKLET_GENERATION",
        )
        if budget.input_tokens <= 0 or budget.chunk_char_ceiling <= 0:
            raise StructuringError(
                "پنجرهٔ زمینهٔ مدل پس از کسر دستور، قالب، سقف پاسخ و حاشیهٔ ایمنی، فضایی برای متن ورودی ندارد."
            )
        max_chars = budget.chunk_char_ceiling
        pack_target = budget.pack_target_chars
        logger.info("booklet chunk budget %s", budget.diagnostics())

        def topics_for_range(start: int, end: int) -> tuple[PlannedTopic, ...]:
            return tuple(topic for topic in active_plan.topics if any(
                span.start_offset < end and start < span.end_offset
                for span in topic.source_ranges
            ))

        def rendered_requests(text: str, topic_rows: Sequence[PlannedTopic]) -> tuple[str, ...]:
            if not topic_rows:
                return ()
            part_topic = topic_rows[0]
            position = active_plan.topics.index(part_topic) + 1
            packed = topic_rows if len(topic_rows) > 1 else ()
            metadata = _section_prompt_metadata(
                part_topic, active_plan, position, strict=settings.note_strict_grounding,
                packed_topics=packed, source_body=text,
            )
            covered_titles = tuple(topic.title for topic in topic_rows) if len(topic_rows) > 1 else ()
            max_index = max(1, len(normalized.text))
            multiple = build_chunk_message(
                text, index=max_index, total=max_index, topic=part_topic.title,
                topics=covered_titles, context_block=metadata, header=source_header,
            )
            single = build_chunk_message(
                text, index=1, total=1, topics=covered_titles,
                header=(source_header or SINGLE_CHUNK_HEADER) + "\n" + metadata,
            )
            # The final number of chunks is not known until every range is fit.
            # Validate both framing forms; the multi-part form reserves the
            # largest possible index/total based on this source's character count.
            return multiple, single

        def fits_request(text: str, topic_rows: Sequence[PlannedTopic], char_limit: int) -> bool:
            return len(text) <= char_limit and all(
                budget.fits_user_message(message) for message in rendered_requests(text, topic_rows)
            )

        def fits_unit(unit: SemanticUnit, text: str) -> bool:
            rows = topics_for_range(unit.source_range.start_offset, unit.source_range.end_offset)
            return fits_request(text, rows, max_chars)

        fitted = source.fit(
            topics, lambda text: len(text) <= max_chars, fits_unit=fits_unit,
            max_probe_chars=max_chars,
        )
        chapter_map = chapter_map_for_plan(active_plan)

        def fits_packed(group: Sequence[SemanticUnit], text: str) -> bool:
            start = group[0].source_range.start_offset
            end = group[-1].source_range.end_offset
            return fits_request(text, topics_for_range(start, end), pack_target)

        # Keep the fine-grained educational structure in the plan while
        # combining consecutive topics into provider-sized requests. The
        # writer is told every topic it owns and emits one section per topic.
        units = (
            pack_semantic_units(
                source,
                fitted,
                target_chars=pack_target,
                fits_group=fits_packed,
                chapter_by_topic=chapter_map,
            )
            if pack_target > 0 and len(fitted) > 1
            else fitted
        )
        telemetry = current_telemetry()
        if telemetry is not None:
            telemetry.record_units(len(topics), len(units))
        return units

    units = await asyncio.to_thread(fit_plan, plan)
    if not units:
        raise StructuringError("متن ورودی خالی بود.")
    if 1 < len(units) and (section_checkpoint is None or not section_checkpoint.fingerprint):
        from ..booklet.planning import maybe_refine_plan

        refined = await maybe_refine_plan(plan, normalized, settings, session)
        if refined is not plan:
            plan = refined
            units = await asyncio.to_thread(fit_plan, plan)
    input_ranges = tuple(unit.source_range for unit in units)
    semaphore = _note_semaphore(settings, len(units))
    writer = _facade.SectionWriter(settings, session, mode=resolved_mode, semaphore=semaphore, checkpoint=section_checkpoint,
                           on_checkpoint=on_section_checkpoint)
    await asyncio.to_thread(writer.bind, normalized, plan, units)
    by_topic = {topic.id: (position, topic) for position, topic in enumerate(plan.topics, 1)}

    def sorted_failures() -> tuple[FailedSection, ...]:
        return tuple(sorted(writer.failures, key=lambda failure: failure.source_range.start_offset))

    def with_provenance(notes: StructuredNotes) -> StructuredNotes:
        # Input ranges are an exact partition, not merely a count of calls.
        # Reject gaps, overlaps, reordering and forged block identities before
        # an apparently complete artifact can reach verification or rendering.
        cursor = 0
        for span in input_ranges:
            if (span.start_offset != cursor or span.end_offset <= cursor or span.end_offset > len(source.text)
                    or source.span(span.start_offset, span.end_offset).block_ids != span.block_ids):
                raise StructuringError("پوشش محدوده‌های متن منبع معتبر نیست؛ جزوه تحویل داده نشد.")
            cursor = span.end_offset
        if cursor != len(source.text):
            raise StructuringError("همهٔ محدوده‌های متن منبع پردازش نشد؛ جزوه تحویل داده نشد.")
        return replace(notes, input_ranges=input_ranges, failed_sections=sorted_failures(), semantic_recoveries=tuple(sorted(
            writer.recoveries, key=lambda event: (event.original.start_offset, -event.original.end_offset, event.reason),
        )))

    async def write(index: int, unit: SemanticUnit) -> StructuredNotes:
        position, topic = by_topic[unit.topic_id]
        try:
            result = await writer.write_unit(topic, source, unit, plan, position=position, index=index,
                                             total=len(units), header=source_header)
            logger.info("section writer topic=%s outcome=%s", unit.topic_id, result.quality_state)
            return result
        except SectionGenerationError:
            raise
        except Exception as exc:
            if not is_recoverable_provider_failure(exc):
                # Unknown bugs and cancellation must not be disguised as a
                # source-only success. Successful siblings remain in the
                # checkpoint for diagnosis/resume.
                raise
            logger.warning("section writer provider failure topic=%s type=%s", unit.topic_id, type(exc).__name__)
            return writer.failure(source, unit, exc)

    from ..booklet.verification import verify_and_repair

    async def finish_and_synthesize(
        draft: StructuredNotes, *, allow_repair: bool = True
    ) -> StructuredNotes:
        await notify("validating")

        async def edit(baseline: StructuredNotes) -> StructuredNotes:
            if on_merged is not None:
                try:
                    await on_merged(with_provenance(baseline))
                except Exception:  # noqa: BLE001 - delivery is never a note failure
                    logger.warning("progressive booklet delivery failed", exc_info=True)
            await notify("compiling")
            return await _facade.synthesize_booklet(with_provenance(baseline), plan, normalized, writer)

        has_healthy = len(writer.failures) < len(units)

        async def needs_editorial_pass() -> bool:
            """Only ask for an editorial pass when a deterministic signal exists."""
            if _facade.booklet_needs_compile(draft, plan):
                return True
            # A full but still provider-free scan catches omitted planned facts
            # that the compile can restore from its quoted source items.
            from ..booklet.verification import verify_booklet

            report = await asyncio.to_thread(
                verify_booklet, draft, normalized, plan, strict=settings.note_strict_grounding,
            )
            return any(issue.code in _COMPILE_EDIT_CODES for issue in report.issues)

        # Keep the deterministic merge as the baseline unless the compile is
        # enabled *and* a cheap deterministic signal says an edit can help.
        compile_enabled = _facade.compile_will_run(draft, settings, mode=resolved_mode, presentation=presentation)
        can_edit = (allow_repair and not writer.failures and draft.quality_state != QUALITY_RECOVERED
                    and any(section.section_id for section in draft.sections)
                    and compile_enabled and await needs_editorial_pass())
        verified = await verify_and_repair(with_provenance(draft), normalized, plan, writer,
                                           allow_repair=allow_repair and has_healthy,
                                           before_verify=edit if can_edit else None)
        return with_provenance(verified)

    if len(units) == 1:
        single = merge_structured_notes([await write(1, units[0])])
        input_ranges = single.input_ranges
        return await finish_and_synthesize(single)

    # Warm-first dispatch: complete the first chunk before launching remaining
    # chunks in parallel so provider prompt-prefix caches warm up once instead
    # of cold-missing across every concurrent request in the first batch.
    # Bound scheduled tasks without imposing a cap on the number of source
    # units. Each batch is gathered in source order and failed units do not
    # cancel their siblings; completed leaves remain available in the checkpoint.
    outcomes = await _dispatch_warm_first(write, units, _facade.MAX_NOTE_CHUNKS)
    for outcome in outcomes:
        if isinstance(outcome, asyncio.CancelledError):
            raise outcome
        if isinstance(outcome, BaseException) and not isinstance(outcome, SectionGenerationError):
            raise outcome
    if any(isinstance(outcome, SectionGenerationError) for outcome in outcomes):
        raise SectionGenerationError(sorted_failures(), writer.checkpoint)
    pieces = [outcome for outcome in outcomes if isinstance(outcome, StructuredNotes)]
    input_ranges = tuple(span for piece in pieces for span in piece.input_ranges)
    merged = merge_structured_notes(pieces)
    return await finish_and_synthesize(merged)


async def _dispatch_warm_first(
    write: Any, units: Sequence[Any], batch_size: int,
) -> list[Any]:
    """Run unit 1 alone, then the rest in source-ordered batches of ``batch_size``.

    Every outcome is collected like ``gather(return_exceptions=True)``: a failed
    unit never cancels its siblings, and the caller decides what to re-raise.
    """
    outcomes: list[Any] = list(await asyncio.gather(write(1, units[0]), return_exceptions=True))
    for start in range(1, len(units), batch_size):
        batch = await asyncio.gather(*(
            write(index, unit) for index, unit in enumerate(units[start:start + batch_size], start + 1)
        ), return_exceptions=True)
        outcomes.extend(batch)
    return outcomes


async def structure_document(
    document: str | NormalizedDocument,
    settings: Settings,
    session: aiohttp.ClientSession,
    *,
    mode: str = "full",
    presentation: bool = False,
    on_merged: MergedCallback | None = None,
    source_locators: bool = False,
    on_stage: StageCallback | None = None,
    on_incomplete: IncompleteCallback | None = None,
    section_checkpoint: SectionCheckpoint | None = None,
    on_section_checkpoint: CheckpointCallback | None = None,
) -> StructuredNotes:
    """Produce a booklet, then report whether it is complete.

    The retained artifact carries its verification report. A safe but
    incomplete or recovered booklet can be delivered; callers receive a short
    ``on_incomplete`` reason without any source text in either grounding mode.
    """
    normalized = document if isinstance(document, NormalizedDocument) else (
        _facade.normalize_presentation_document(document) if presentation
        else NormalizedDocument.from_source_text(document, source_type="txt")
    )
    telemetry = current_telemetry()
    own_scope = telemetry is None
    if telemetry is None:
        telemetry = BookletTelemetry(job_id=current_job_id())
    token = enter_scope(telemetry) if own_scope else None
    notes: StructuredNotes | None = None
    try:
        telemetry.record_source(normalized.text,
                                chars_per_token=settings.llm_token_estimation_chars_per_token)
        notes = await _structure_booklet(
            normalized, settings, session,
            mode=mode, presentation=presentation, on_merged=on_merged,
            source_locators=source_locators, on_stage=on_stage, section_checkpoint=section_checkpoint,
            on_section_checkpoint=on_section_checkpoint,
        )
        notes = ensure_structured_booklet(notes, normalized.text)
        telemetry.record_result(notes)
        if not structurally_valid_booklet(notes):
            raise StructuringError("جزوهٔ تولیدشده ساختار لازم برای رندر نداشت.")
        report = notes.verification_report
        if on_incomplete is None:
            return notes
        codes = {issue.code for issue in report.issues} if report is not None else set()
        if notes.quality_state == QUALITY_RECOVERED:
            reason = "source_recovery"
        elif report is None or report.passed:
            return notes
        elif codes & {"missing_number", "missing_date"}:
            reason = "missing_numbers"
        elif "missing_term" in codes:
            reason = "missing_terms"
        elif "missing_topic" in codes:
            reason = "missing_topic"
        else:
            reason = "verification_incomplete"
        telemetry.note("incomplete", reason)
        logger.warning("note delivered incomplete reason=%s issue_count=%d", reason,
                       len(report.issues) if report is not None else 0)
        try:
            await on_incomplete(reason)
        except Exception:  # noqa: BLE001 - reporting is never a note failure
            logger.warning("note incomplete callback failed reason=%s", reason, exc_info=True)
        return notes
    except Exception as exc:
        telemetry.fail(f"{type(exc).__name__}:{getattr(exc, 'reason', '') or ''}")
        raise
    finally:
        telemetry.record_result(notes)
        if own_scope:
            telemetry.log_summary()
            exit_scope(token)

