"""``with_report`` and the public ``verify_and_repair`` workflow.

Part of :mod:`gamas.booklet.verification`; import public names from there.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from ... import notes as n
from ...document_model import ContentPlan, NormalizedDocument
from ..telemetry import current_telemetry
from ._model import VerificationIssue, VerificationReport, _Check, _deterministic_pre_gate
from ._evidence import _Source, _issue
from ._audit import _inspect
from ._repair import _finding_key, _localize_unsafe, _repair_needed
from ._run import _VerificationRun

if TYPE_CHECKING:
    from ...document_model import ContentPlan, NormalizedDocument

logger = logging.getLogger("gamas.booklet_verification")


def with_report(notes: n.StructuredNotes, report: VerificationReport, *, strict: bool,
                extra: Sequence[VerificationIssue] = ()) -> n.StructuredNotes:
    if extra:
        report = replace(report, passed=False, issues=[*report.issues, *extra])
    state = notes.quality_state
    if not report.passed and (strict or any(issue.severity in ("critical", "high") or issue.code in (
        "missing_topic", "broken_reference", "removed_broken_reference", "removed_unverified_content",
    ) for issue in report.issues)) and state in (n.QUALITY_VERIFIED, n.QUALITY_REPAIRED):
        state = n.QUALITY_DEGRADED
    return replace(notes, verification_report=report, quality_state=state)


async def _apply_editorial_proposal(
    notes: n.StructuredNotes, run: "_VerificationRun", before_verify: Callable[[n.StructuredNotes], Awaitable[n.StructuredNotes]],
) -> n.StructuredNotes:
    """Offer the deterministic preflight report to an editorial callback.

    Progressive delivery and editorial input get a deterministic preflight.
    Paid semantic verification and the single repair pass only run on the
    chosen artifact, not on both the draft and the editorial proposal.
    """
    baseline = await asyncio.to_thread(_inspect, notes, run.source, strict=run.strict, semantic=False)
    if not any(f.issue.severity == "critical" for f in baseline.findings):
        proposal = await before_verify(with_report(notes, baseline.report, strict=run.strict))
        if proposal != notes:
            proposed = await asyncio.to_thread(_inspect, proposal, run.source, strict=run.strict, semantic=False)
            known = {(f.issue.code, f.issue.section_id, _finding_key(f)) for f in baseline.findings}
            if any(f.issue.severity in ("critical", "high") and
                   (f.issue.code, f.issue.section_id, _finding_key(f)) not in known for f in proposed.findings):
                return replace(notes, quality_state=n.QUALITY_RECOVERED)
            # The draft's preflight report is not the final verdict.
            return replace(proposal, verification_report=None)
    return notes


async def _apply_repair(
    run: "_VerificationRun", draft: n.StructuredNotes, current: "_Check", *, allow_semantic: bool,
) -> tuple[n.StructuredNotes, "_Check"]:
    """Run the single bounded repair pass, then re-verify any accepted edit."""
    edited = draft
    if not _repair_needed(current.report):
        return edited, current
    candidate, changed = await run.repair(edited, current)
    if not changed:
        return edited, current
    edited = replace(
        candidate,
        quality_state=n.QUALITY_REPAIRED if candidate.quality_state == n.QUALITY_VERIFIED else candidate.quality_state,
    )
    # Accept no edit before a full local and semantic re-verification.
    return edited, await run.check(edited, reason=allow_semantic)


def _whole_source_fallback(run: "_VerificationRun", router: n.SectionWriter) -> n.StructuredNotes:
    """Last-resort whole-source fallback for an unrenderable or unsafe artifact.

    Whole-source fallback is a reaction to an unrenderable or still unsafe
    artifact, not to a local omission or low score.
    """
    fallback = n.deterministic_fallback_notes(run.source.text)
    fallback, audit = n.gate_notes(fallback, run.source.text, strict=run.strict)
    n.enforce_final_acceptance(fallback, audit, mode=router.mode, stage="verification_fallback",
                               allow_incomplete=True, check_grounding=run.strict)
    return replace(fallback, quality_state=n.QUALITY_RECOVERED)


def _record_repair_exhaustion(run: "_VerificationRun", router: n.SectionWriter, final: "_Check") -> None:
    """Mark the repair budget exhausted when it blocked or depleted repairs."""
    repair_enabled = router.settings.note_quality_gate == "repair" and (
        run.strict or router.settings.note_completeness_fill
    )
    if repair_enabled and (
        (run.repair_calls > 0 and run.repair_calls >= run.repair_call_budget)
        or (run.repair_call_budget == 0 and _repair_needed(final.report))
    ):
        # Exhaustion means the call allowance is depleted, or a zero budget
        # blocked an actionable repair. This remains true if local safety
        # cleanup subsequently removes the problematic assertion.
        run.repair_budget_exhausted = True


async def verify_and_repair(notes: n.StructuredNotes, document: NormalizedDocument, plan: ContentPlan,
                            router: n.SectionWriter, *, allow_repair: bool = True,
                            before_verify: Callable[[n.StructuredNotes], Awaitable[n.StructuredNotes]] | None = None
                            ) -> n.StructuredNotes:
    """Verify once, repair eligible targets within one bounded call budget, re-verify.

    Each target is considered at most once per booklet. A repair batch never
    repeats even if its post-edit verification finds residual defects; those
    remain explicit findings for fallback/reporting rather than starting another
    potentially escalating LLM loop.
    """
    run = _VerificationRun(_Source(document, plan), router, notes)
    if before_verify is not None:
        notes = await _apply_editorial_proposal(notes, run, before_verify)
    pre_gate = _deterministic_pre_gate(notes)
    allow_semantic = allow_repair and not pre_gate
    if pre_gate:
        logger.info("booklet verification semantic route skipped reason=%s", pre_gate)
        telemetry = current_telemetry()
        if telemetry is not None:
            telemetry.note("verification_pre_gate", pre_gate)
    draft = notes
    current = await run.check(draft, reason=allow_semantic)
    edited = draft
    if allow_repair:
        edited, current = await _apply_repair(run, draft, current, allow_semantic=allow_semantic)
    safe, withheld = _localize_unsafe(edited, current, run.source, strict=run.strict,
                                      fallback=router.settings.note_enable_deterministic_fallback)
    finalized = n.ensure_structured_booklet(safe, run.source.text)
    if not safe.sections:
        if not router.settings.note_enable_deterministic_fallback:
            raise n.StructuringError("ساختار جزوه برای رندر معتبر نبود.")
        withheld.append(_issue("source_only_fallback", "high", "No safe renderable draft remained; source text was retained.").issue)
    final = await run.check(finalized, reason=allow_semantic) if finalized != edited or finalized != safe else current
    try:
        n.enforce_final_acceptance(finalized, final.audit, mode=router.mode, stage="verification",
                                   allow_incomplete=True, check_grounding=run.strict)
    except n.NoteQualityError:
        if not router.settings.note_enable_deterministic_fallback:
            raise
        finalized = _whole_source_fallback(run, router)
        final = await run.check(finalized, reason=False)
        withheld.append(_issue("source_only_fallback", "high", "No safe renderable draft remained; source text was retained.").issue)
    if allow_repair:
        _record_repair_exhaustion(run, router, final)
    final_report = replace(
        final.report,
        repair_attempts=tuple(run.repair_history),
        verification_calls=run.verification_calls,
        repair_calls=run.repair_calls,
        repair_budget=run.repair_call_budget,
        repair_budget_exhausted=run.repair_budget_exhausted,
    )
    logger.info(
        "booklet verification issues=%d withheld=%d verification_calls=%d repair_calls=%d",
        len(final.findings), len(withheld), run.verification_calls, run.repair_calls,
    )
    result = with_report(finalized, final_report, strict=run.strict, extra=withheld)
    if getattr(router, "checkpoint", None) is not None:
        await router.save_checkpoint()
    return result
