"""Durable processors for review-question generation and edited-booklet export.

Both run in the separate job worker, never in a web request:

* ``question_generation`` sends the selected booklet sections to the LLM router
  (``LLM_PROVIDER`` policy, provider failover in :mod:`gamas.llm`), accepts
  only items that pass :func:`gamas.question_gen.validate_items`, re-requests
  missing items a bounded number of times and stores the accepted ones in one
  transaction. Accepted/rejected counts per rejection reason are logged and
  returned in the job result as ``quality`` (with a short Persian summary);
  a job that accepts nothing stores the same object with its failure. The server tariff is reserved at admission and only accepted
  questions are settled; a job that yields nothing fails and is released.
* ``booklet_export`` re-renders the edited booklet (sections and questions)
  through the existing PDF/DOCX pipeline into the pack's downloads.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import logging
from typing import TYPE_CHECKING, Any

from .db_editor import QuestionLimitError
from .job_worker import JobContext, PermanentJobError
from .question_grounding import GroundingThresholds, merge_reasons, quality_report
from .question_gen import (
    MAX_GENERATION_ROUNDS,
    GeneratedQuestion,
    GenerationRequest,
    QuestionInputError,
    SourceSection,
    build_prompt,
    check_source_size,
    price_seconds,
    response_schema,
    stem_key,
    validate_items,
)

if TYPE_CHECKING:
    from aiohttp import ClientSession

    from .config import Settings

logger = logging.getLogger("gamas.question_jobs")

#: Default output-token budget for one generation round
#: (``QUESTION_MAX_OUTPUT_TOKENS`` overrides it).
QUESTION_MAX_OUTPUT_TOKENS = 8_192

CompleteJson = Callable[..., Awaitable[dict[str, Any]]]


def _request_from_payload(payload: dict[str, Any]) -> GenerationRequest:
    replace_id = payload.get("replace_question_id")
    return GenerationRequest(
        pack_id=int(payload["pack_id"]),
        section_ids=tuple(int(item) for item in payload.get("section_ids") or ()),
        counts={str(k): int(v) for k, v in dict(payload["counts"]).items()},
        difficulty=str(payload["difficulty"]),
        explanations=bool(payload["explanations"]),
        replace_question_id=int(replace_id) if replace_id is not None else None,
    )


def select_sources(rows: list[dict[str, Any]], section_ids: tuple[int, ...]) -> list[SourceSection]:
    """Source sections for a request; an unknown selected id is refused."""
    from .booklet_editor import source_section

    by_id = {int(row["section_id"]): row for row in rows}
    if section_ids and any(item not in by_id for item in section_ids):
        raise QuestionInputError("unknown_section")
    chosen = [by_id[item] for item in section_ids] if section_ids else rows
    return [source_section(row) for row in chosen]


def _reason_counts(reasons: dict[str, int]) -> str:
    """``reason:count`` pairs for a log line (codes and counts only)."""
    return ",".join(f"{reason}:{count}" for reason, count in sorted(reasons.items())) or "-"


def _permanent(code: str, message: str) -> PermanentJobError:
    return PermanentJobError(code, error_code=code, safe_message=message)


class QuestionGenerationProcessor:
    """Handler for ``question_generation`` jobs."""

    def __init__(
        self,
        settings: Settings,
        http_session: ClientSession,
        *,
        complete_json_fn: CompleteJson | None = None,
    ) -> None:
        self._settings = settings
        self._http_session = http_session
        self._complete_json = complete_json_fn
        self._thresholds = GroundingThresholds.from_settings(settings)
        self._max_output_tokens = int(
            getattr(settings, "question_max_output_tokens", 0) or QUESTION_MAX_OUTPUT_TOKENS
        )

    async def _call_model(
        self, system: str, user: str, *, explanations: bool = False,
    ) -> dict[str, Any]:
        schema = response_schema(explanations=explanations)
        if self._complete_json is not None:
            return await self._complete_json(system=system, user=user, schema=schema)
        from .llm import complete_json

        return await complete_json(
            self._http_session, self._settings, system=system, user=user,
            schema=schema, max_output_tokens=self._max_output_tokens,
            task="QUESTION_GENERATION",
        )

    async def _load_sources(
        self, ctx: JobContext, request: GenerationRequest
    ) -> tuple[list[SourceSection], set[str]]:
        editor = ctx.db.editor
        rows = await editor.list_sections(ctx.user_id, request.pack_id)
        if not rows:
            raise _permanent("booklet_not_found", "جزوه یافت نشد یا قابل ویرایش نیست.")
        try:
            sources = select_sources(rows, request.section_ids)
            check_source_size(sources)
        except QuestionInputError as exc:
            raise _permanent(exc.code, "بخش‌های انتخاب‌شده برای تولید سؤال معتبر نیستند.") from exc
        existing = await editor.list_questions(ctx.user_id, request.pack_id)
        replaced = request.replace_question_id
        if replaced is not None and not any(q["question_id"] == replaced for q in existing):
            raise _permanent("question_not_found", "سؤال موردنظر یافت نشد.")
        stems = {stem_key(q["stem"]) for q in existing}
        return sources, stems

    async def _generate(
        self, ctx: JobContext, request: GenerationRequest,
        sources: list[SourceSection], stems: set[str], reasons: dict[str, int],
    ) -> list[GeneratedQuestion]:
        """Accepted questions; ``reasons`` accumulates rejections per reason."""
        by_id = {item.section_id: item for item in sources}
        remaining = dict(request.counts)
        accepted: list[GeneratedQuestion] = []
        for round_index in range(MAX_GENERATION_ROUNDS):
            ctx.ensure_active()
            wanted = {key: value for key, value in remaining.items() if value > 0}
            if not wanted:
                break
            system, user = build_prompt(
                sources, wanted, difficulty=request.difficulty,
                explanations=request.explanations,
                avoid_stems=[*sorted(stems), *(q.stem for q in accepted)],
            )
            payload = await self._call_model(system, user, explanations=request.explanations)
            outcome = validate_items(
                payload, sections=by_id, wanted=wanted, difficulty=request.difficulty,
                explanations=request.explanations, existing_stems=stems,
                thresholds=self._thresholds,
            )
            merge_reasons(reasons, outcome.reasons)
            for item in outcome.accepted:
                remaining[item.qtype] -= 1
            accepted.extend(outcome.accepted)
            logger.info(
                "question round job_id=%s round=%d accepted=%d rejected=%d reasons=%s",
                ctx.job_id, round_index + 1, len(outcome.accepted), outcome.rejected,
                _reason_counts(outcome.reasons),
            )
            await ctx.report_progress(30 + 20 * (round_index + 1), stage="generating_questions")
        return accepted

    async def _store(
        self, ctx: JobContext, request: GenerationRequest, accepted: list[GeneratedQuestion]
    ) -> list[int]:
        editor = ctx.db.editor
        await ctx.db.jobs.assert_lease_active(
            ctx.job.job_id, worker_id=ctx.worker_id, lease_token=ctx.lease_token
        )
        if request.replace_question_id is not None:
            ok = await editor.replace_generated(
                ctx.user_id, request.pack_id, request.replace_question_id, accepted[0], job_id=ctx.job_id
            )
            if not ok:
                raise _permanent("question_not_found", "سؤال موردنظر یافت نشد.")
            return [request.replace_question_id]
        try:
            return await editor.insert_generated(ctx.user_id, request.pack_id, accepted, job_id=ctx.job_id)
        except QuestionLimitError as exc:
            raise _permanent("question_limit", "تعداد سؤال‌های این جزوه به سقف مجاز رسیده است.") from exc
        except LookupError as exc:
            raise _permanent("booklet_not_found", "جزوه یافت نشد.") from exc

    async def __call__(self, ctx: JobContext) -> dict[str, Any]:
        request = _request_from_payload(ctx.payload)
        submission_id = ctx.submission_id
        if submission_id is None:
            raise _permanent("missing_submission", "درخواست تولید سؤال معتبر نیست.")
        owner = await ctx.db.submission(submission_id)
        if owner is None or owner.user_id != ctx.user_id:
            raise _permanent("ownership_mismatch", "درخواست تولید سؤال معتبر نیست.")
        reserved = price_seconds(request.total)
        hold_state = await ctx.db.ensure_reservation(ctx.user_id, submission_id, reserved)
        await ctx.db.set_submission_status(submission_id, "processing")
        await ctx.report_progress(10, stage="loading_booklet")

        stored = await ctx.db.editor.question_ids_for_job(ctx.user_id, request.pack_id, ctx.job_id)
        quality: dict[str, Any] | None = None
        if not stored:
            sources, stems = await self._load_sources(ctx, request)
            reasons: dict[str, int] = {}
            accepted = await self._generate(ctx, request, sources, stems, reasons)
            quality = quality_report(len(accepted), reasons)
            logger.info(
                "question quality job_id=%s accepted=%d rejected=%d reasons=%s",
                ctx.job_id, quality["accepted"], quality["rejected"], _reason_counts(reasons),
            )
            if not accepted:
                raise PermanentJobError(
                    "question_quality", error_code="question_quality",
                    safe_message="هیچ سؤال معتبری از متن جزوه ساخته نشد؛ هزینه‌ای کسر نشد.",
                    result_reference={"pack_id": request.pack_id, "quality": quality},
                )
            stored = await self._store(ctx, request, accepted)
        billed = min(reserved, price_seconds(len(stored)))
        if hold_state in {"reserved", "held"}:
            await ctx.db.settle_hold_for_job(
                submission_id, billed, job_id=ctx.job.job_id,
                worker_id=ctx.worker_id, lease_token=ctx.lease_token,
            )
        await ctx.db.set_submission_status(submission_id, "done")
        result: dict[str, Any] = {
            "pack_id": request.pack_id,
            "question_ids": stored,
            "requested": request.total,
            "generated": len(stored),
            "billed_seconds": billed,
        }
        if quality is not None:
            result["quality"] = quality
        return result


class BookletExportProcessor:
    """Handler for ``booklet_export`` jobs (no charge).

    Each export is stored as a new versioned entry in ``booklet_exports``; the
    pack's own booklet files and status are never touched, so an export (or a
    failed one) can never replace what the user already had. The newest
    ``BOOKLET_EXPORT_KEEP`` exports of the pack are kept.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def __call__(self, ctx: JobContext) -> dict[str, Any]:
        from .booklet_editor import export_notes
        from .booklet_output import render_booklet_file
        from .db_editor_exports import ExportFile
        from .docx_export import DocumentMeta

        pack_id = int(ctx.payload["pack_id"])
        formats = tuple(str(item) for item in ctx.payload["output_formats"])
        editor = ctx.db.editor
        pack = await editor.owned_pack(ctx.user_id, pack_id)
        notes_json = await editor.booklet_notes_json(ctx.user_id, pack_id) if pack else None
        if pack is None or notes_json is None or pack["submission_id"] is None:
            raise _permanent("booklet_not_found", "جزوه یافت نشد یا قابل خروجی‌گرفتن نیست.")
        await ctx.report_progress(20, stage="assembling")
        sections = await editor.list_sections(ctx.user_id, pack_id)
        questions = await editor.list_questions(ctx.user_id, pack_id)
        try:
            notes = export_notes(notes_json, sections, questions)
        except ValueError as exc:
            raise _permanent("note_structure", "ساختار جزوهٔ ویرایش‌شده معتبر نیست.") from exc
        variant = str(ctx.payload.get("variant") or "full")
        if variant == "summary":
            from .notes_summary import build_summary_notes
            notes = build_summary_notes(notes)
        await ctx.report_progress(50, stage="rendering")
        meta = DocumentMeta(reference=f"GMS-{int(pack['submission_id'])}", source_name=str(pack["title"]))
        engine = getattr(self._settings, "note_pdf_engine", "typst")
        files: list[ExportFile] = []
        for fmt in formats:
            ctx.ensure_active()
            _kind, mime, filename, content = await render_booklet_file(notes, fmt, meta=meta, pdf_engine=engine)
            if variant == "summary" and not filename.startswith("خلاصه_"):
                filename = f"خلاصه_{filename}"
            files.append(ExportFile(format=fmt, filename=filename, content_type=mime, content=content))
        ctx.ensure_active()
        keep = int(getattr(self._settings, "booklet_export_keep", 5))
        try:
            number, pruned = await ctx.db.booklet_exports.add_export(
                ctx.user_id, pack_id, job_id=ctx.job_id, files=files, keep=keep,
            )
        except LookupError as exc:
            raise _permanent("booklet_not_found", "جزوه یافت نشد یا قابل خروجی‌گرفتن نیست.") from exc
        return {"pack_id": pack_id, "export_no": number, "formats": list(formats),
                "pruned_exports": pruned, "title": str(pack["title"])}
