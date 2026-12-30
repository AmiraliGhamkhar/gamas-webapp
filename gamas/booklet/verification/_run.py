"""The bounded verification run (``_VerificationRun``): semantic checks, repair loop and budget accounting.

Part of :mod:`gamas.booklet.verification`; import public names from there.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from dataclasses import replace

from ... import notes as n
from ...llm import booklet_input_budget
from ..telemetry import record_call
from ..failure_policy import RECOVERABLE_PROVIDER_ERRORS
from ._model import (
    RepairAttempt,
    _Check,
    _Finding,
    _MAX_CLAIMS_PER_CHECK,
    _MAX_EVIDENCE_CHARS,
    _MAX_SEMANTIC_CALLS,
    _SEVERITY,
    repair_budget_for_booklet,
)
from ._evidence import _Source
from ._audit import _inspect
from ._repair import (
    _REPAIRABLE,
    _REPAIR_PROMPT,
    _SEMANTIC_PROMPT,
    _accepted_verdicts,
    _eligible_targets,
    _insert_restored,
    _merge_verdicts,
    _repair_one,
    _semantic_key,
)

logger = logging.getLogger("gamas.booklet_verification")


class _VerificationRun:
    def __init__(self, source: _Source, router: n.SectionWriter, notes: n.StructuredNotes) -> None:
        self.source = source
        self.router = router
        self.settings = router.settings
        self.strict = self.settings.note_strict_grounding
        self.allow_reasoning = self.strict and self.settings.note_quality_gate == "repair"
        previous = getattr(notes, "verification_report", None)
        self.verification_calls = getattr(previous, "verification_calls", 0)
        self.repair_calls = getattr(previous, "repair_calls", 0)
        prior_budget = getattr(previous, "repair_budget", None)
        self.repair_call_budget = (
            prior_budget
            if prior_budget is not None
            else repair_budget_for_booklet(
                self.settings.note_repair_budget, len(notes.sections), len(source.topics)
            )
        )
        self.repair_budget_exhausted = bool(getattr(previous, "repair_budget_exhausted", False))
        self.semantic_cache: dict[tuple, str] = {}
        self.repair_history: list[RepairAttempt] = list(getattr(previous, "repair_attempts", ()))
        self.attempted_targets: set[tuple[str, str]] = {
            (attempt.target_kind, attempt.target_id) for attempt in self.repair_history
        }
        self.schema = n._response_schema(self.settings)
        self.repair_request_budget_chars = self.capacity(_REPAIR_PROMPT, self.schema, "BOOKLET_REPAIR")
        self.semantic_budget = self.capacity(_SEMANTIC_PROMPT, None, "BOOKLET_VERIFY") if self.allow_reasoning else 0

    def capacity(self, system: str, schema: dict | None, task: str) -> int:
        settings = self.settings
        tokens = booklet_input_budget(settings, system=system, user_metadata="", schema=schema, task=task)
        capacity = min(n.COMPILE_HARD_MAX_CHARS, int(tokens * settings.llm_token_estimation_chars_per_token))
        return min(capacity, settings.note_compile_max_chars) if settings.note_compile_max_chars > 0 else capacity

    async def request(
        self, system: str, request: str, *, task: str, schema: dict | None,
        unit_id: str = "", topic_ids: tuple[str, ...] | None = None,
        source_range: tuple[int, int] | None = None,
        source_block_ids: tuple[str, ...] = (), section_ids: tuple[str, ...] = (),
    ) -> dict | None:
        checkpoint = getattr(self.router, "checkpoint", None)
        request_id = f"{task.lower()}:{len(checkpoint.lineage_events) + 1}" if checkpoint is not None else ""
        linked_topics = topic_ids if topic_ids is not None else tuple(self.source.topics)
        if checkpoint is not None:
            checkpoint.record_event(
                stage="model_request", event=f"{task.lower()}_request", status="started",
                request_id=request_id, unit_id=unit_id, topic_ids=linked_topics,
                source_range=source_range, source_block_ids=source_block_ids,
                section_ids=section_ids,
            )
        try:
            async with self.router.semaphore:
                record_call(task, system=system, user=request,
                            chars_per_token=self.settings.llm_token_estimation_chars_per_token)
                if task == "BOOKLET_VERIFY":
                    self.verification_calls += 1
                elif task == "BOOKLET_REPAIR":
                    self.repair_calls += 1
                response = await n.complete_json(self.router.session, self.settings, system=system, user=request,
                                                 task=task, schema=schema, adaptive_capacity=True, strict_json=True,
                                                 sampling_temperature=0.0)
            if checkpoint is not None:
                checkpoint.record_event(
                    stage="model_response", event=f"{task.lower()}_response", status="received",
                    request_id=request_id, unit_id=unit_id, topic_ids=linked_topics,
                    source_range=source_range, source_block_ids=source_block_ids,
                    section_ids=section_ids,
                )
            return response
        except (*RECOVERABLE_PROVIDER_ERRORS, n.StructuringError, ValueError) as exc:
            if checkpoint is not None:
                checkpoint.record_event(
                    stage="model_response", event=f"{task.lower()}_response", status="failed",
                    request_id=request_id, unit_id=unit_id, topic_ids=linked_topics,
                    source_range=source_range, source_block_ids=source_block_ids,
                    section_ids=section_ids, reason=type(exc).__name__,
                )
            logger.info("booklet verification request retained baseline task=%s reason=%s", task, type(exc).__name__)
            return None

    async def _semantic_batch(self, ids: dict[str, _Finding]) -> dict[str, str] | None:
        """Ask the model about one batch of claims; None when it is skipped."""
        if any(len(f.assertion) + len(f.evidence) > _MAX_EVIDENCE_CHARS for f in ids.values()):
            return None
        message = json.dumps(
            {"claims": [{"id": key, "assertion": f.assertion, "evidence": f.evidence}
                        for key, f in ids.items()]},
            ensure_ascii=False,
        )
        if len(message) > self.semantic_budget:
            return None
        payload = await self.request(
            _SEMANTIC_PROMPT, message, task="BOOKLET_VERIFY", schema=None
        )
        return _accepted_verdicts(payload, ids)

    async def _reason_semantics(self, check: _Check) -> None:
        """Resolve uncached semantic findings in cross-section batches within the budget."""
        pending: dict[tuple, _Finding] = {}
        for finding in check.findings:
            if finding.issue.code == "semantic_unverified" and _semantic_key(finding) not in self.semantic_cache:
                pending.setdefault(_semantic_key(finding), finding)
        if not pending:
            return
        ordered = sorted(
            pending.values(),
            key=lambda f: (_SEVERITY[f.issue.severity], f.index if f.index is not None else -1),
        )
        eligible: list[_Finding] = []
        for finding in ordered:
            if len(finding.assertion) + len(finding.evidence) > _MAX_EVIDENCE_CHARS:
                self.semantic_cache[_semantic_key(finding)] = "unclear"
                continue
            eligible.append(finding)
        cursor = 0
        while cursor < len(eligible) and self.verification_calls < _MAX_SEMANTIC_CALLS:
            batch_items: list[_Finding] = []
            while cursor < len(eligible) and len(batch_items) < _MAX_CLAIMS_PER_CHECK:
                candidate = eligible[cursor]
                tentative = batch_items + [candidate]
                probe = json.dumps(
                    {"claims": [{"id": f"q{i}", "assertion": f.assertion, "evidence": f.evidence}
                                for i, f in enumerate(tentative, 1)]},
                    ensure_ascii=False,
                )
                if len(probe) > self.semantic_budget:
                    if not batch_items:
                        self.semantic_cache[_semantic_key(candidate)] = "unclear"
                        cursor += 1
                    break
                batch_items.append(candidate)
                cursor += 1
            if not batch_items:
                continue
            ids = {f"q{i}": finding for i, finding in enumerate(batch_items, 1)}
            accepted = await self._semantic_batch(ids)
            for key, finding in ids.items():
                self.semantic_cache[_semantic_key(finding)] = (
                    accepted.get(key, "unclear") if accepted is not None and set(accepted) == set(ids) else "unclear"
                )

    async def check(self, notes: n.StructuredNotes, *, reason: bool = True) -> _Check:
        check = await asyncio.to_thread(_inspect, notes, self.source, strict=self.strict, semantic=True)
        candidates = [f for f in check.findings if f.issue.code == "semantic_unverified"]
        if not candidates:
            return check
        if self.allow_reasoning and reason:
            await self._reason_semantics(check)
        return _merge_verdicts(check, self.semantic_cache)

    def repair_targets(self, check: _Check) -> list[list[_Finding]]:
        nodes: dict[tuple[str, int | str], list[_Finding]] = defaultdict(list)
        for finding in check.findings:
            issue = finding.issue
            if issue.code not in _REPAIRABLE:
                continue
            if finding.index is not None:
                nodes[("section", finding.index)].append(finding)
            elif issue.code in ("missing_topic", "missing_source_block") and issue.topic_id:
                nodes[("topic", issue.topic_id)].append(finding)
        return sorted(nodes.values(), key=lambda node: min(_SEVERITY[f.issue.severity] for f in node))

    def _record_repair(self, *, target_kind: str, target_id: str,
                       issue_codes: tuple[str, ...], status: str, reason: str = "") -> None:
        attempt = RepairAttempt(
            target_kind=target_kind,
            target_id=target_id,
            issue_codes=issue_codes,
            status=status,
            reason=reason,
        )
        self.repair_history.append(attempt)
        logger.info(
            "booklet repair attempt target=%s:%s status=%s reason=%s issues=%s",
            target_kind, target_id, status, reason or "ok", ",".join(issue_codes),
        )

    async def repair(self, draft: n.StructuredNotes, check: _Check) -> tuple[n.StructuredNotes, bool]:
        if self.settings.note_quality_gate != "repair" or not (self.strict or self.settings.note_completeness_fill):
            return draft, False
        initial_sections = list(draft.sections)
        pending = _eligible_targets(
            self.repair_targets(check), initial_sections, strict=self.strict,
            attempted=self.attempted_targets,
        )
        max_attempts = max(0, self.repair_call_budget - self.repair_calls)
        if not pending:
            return draft, False
        if max_attempts == 0:
            self.repair_budget_exhausted = True
            return draft, False
        attempts = 0
        result = list(draft.sections)
        changed = False
        for target in pending:
            if attempts >= max_attempts:
                self.repair_budget_exhausted = True
                break
            self.attempted_targets.add((target.target_kind, target.target_id))
            attempts += 1
            candidate, reason = await _repair_one(self, target)
            if candidate is None:
                self._record_repair(
                    target_kind=target.target_kind, target_id=target.target_id,
                    issue_codes=target.issue_codes, status="failed", reason=reason,
                )
                continue
            if target.original is not None:
                assert target.index is not None
                result[target.index] = candidate
            else:
                result.append(candidate)
            changed = True
            self._record_repair(
                target_kind=target.target_kind, target_id=target.target_id,
                issue_codes=target.issue_codes, status="succeeded",
            )
        logger.info("booklet node repair calls=%d budget=%d changed=%s", attempts, max_attempts, changed)
        if not changed:
            return draft, False
        # Missing nodes are inserted into plan order without moving baseline
        # sections relative to each other. A repair can never reschedule a node.
        result = _insert_restored(result, len(initial_sections), self.source)
        return replace(draft, sections=tuple(result)), True


