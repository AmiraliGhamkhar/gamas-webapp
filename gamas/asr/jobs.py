"""The durable ``media_transcription`` job handler.

Responsibilities (no transcript-approval gate: the transcript flows straight into
the booklet pipeline per the product requirement):

1. Resolve the owner-scoped committed media (never trust a path from the client).
2. Prepare a 16 kHz mono WAV for transcription.
3. Select a whole-job provider by configured weights + eligibility, then attempt
   it; on failure, fall back to the next eligible provider. Ambiguous outcomes
   (unknown terminal state) are never silently resubmitted to the same provider,
   and a different provider is only used when that is safe (no duplicate charge).
4. Persist the retained audio first, then feed the transcript to the existing
   booklet pipeline exactly like :class:`gamas.job_service.TextBookletProcessor`.
5. Respect billing invariants: idempotent reservation/settlement, owner checks.

The handler is transport-neutral: it receives the shared :class:`JobContext`.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any, Callable

from ..config import Settings
from ..document_model import NormalizedDocument
from ..job_service import booklet_price_seconds
from ..job_worker import JobContext, PermanentJobError
from .adapters import BaseProviderAdapter, build_adapter
from .db import AsrRepository
from .errors import (
    AmbiguousOutcomeError,
    AsrError,
    ConsentRequiredError,
    ProviderNotConfiguredError,
    TranscriptionFailedError,
)
from .health import ProviderHealthStore
from .models import Transcript, normalize_language
from .prep import prepare_audio
from .routing import eligible_providers, choose_provider
from .storage import MediaStorage, MediaStorageError, _require_inside


class MediaTranscriptionProcessor:
    """Durable handler that turns uploaded media into a booklet."""

    def __init__(
        self,
        settings: Settings,
        http_session: Any,
        *,
        storage_root: Path | None = None,
        storage: MediaStorage | None = None,
        repo: AsrRepository | None = None,
        health: ProviderHealthStore | None = None,
        tinyasr_inference_fn: Callable[..., Any] | None = None,
        adapters: dict[str, BaseProviderAdapter] | None = None,
        generate_fn: Callable[..., Any] | None = None,
        structure_transcript_fn: Any = None,
    ) -> None:
        self._settings = settings
        self._http_session = http_session
        self._storage = storage
        self._repo = repo
        self._health = health
        self._tinyasr_inference_fn = tinyasr_inference_fn
        self._adapters = adapters or {}
        self._generate_fn = generate_fn
        self._structure_transcript_fn = structure_transcript_fn

    # -- provider selection + fallback ------------------------------------
    async def _select_and_transcribe(
        self,
        ctx: JobContext,
        *,
        repo: AsrRepository,
        health: ProviderHealthStore,
        storage: MediaStorage,
        upload_id: str,
        language: str,
        media_type: str,
        file_size: int,
        duration_seconds: float | None,
        external_transfer_authorized: bool,
        prepared_path: Path,
    ) -> tuple[Any, str, str | None]:
        settings = self._settings
        eligibility = dict(
            language=language,
            media_type=media_type,
            file_size=file_size,
            duration_seconds=duration_seconds,
            external_transfer_authorized=external_transfer_authorized,
        )
        # Exclude providers currently in local cooldown (shared across processes).
        unavailable = set()
        for p in settings.asr_providers:
            if not await health.is_available(p):
                unavailable.add(p)
        candidates = eligible_providers(settings, **eligibility, unavailable=unavailable)
        if not candidates:
            if external_transfer_authorized:
                raise ProviderNotConfiguredError(
                    "no eligible provider for this request"
                )
            raise ConsentRequiredError()
        rng = random.Random(ctx.job.job_id)
        attempted: list[str] = []
        last_error: AsrError | None = None
        saw_ambiguous_or_transient = False
        attempt_index = 0
        while candidates:
            provider = choose_provider(candidates, rng=rng)
            if provider in attempted:
                candidates = [c for c in candidates if c.name != provider]
                continue
            attempted.append(provider)
            request_id = f"{ctx.job.job_id}:{attempt_index}"
            attempt_id = await repo.create_attempt(
                submission_id=ctx.submission_id,
                user_id=ctx.user_id,
                upload_id=upload_id,
                provider=provider,
                model=None,
                language=language,
                request_id=request_id,
                attempt_index=attempt_index,
            )
            adapter = self._adapters.get(provider) or build_adapter(
                provider, settings, tinyasr_inference_fn=self._tinyasr_inference_fn
            )
            ctx.ensure_active()
            try:
                result = await adapter.transcribe(
                    prepared_path,
                    language=language,
                    model=None,
                    request_id=request_id,
                    timeout=settings.asr_external_request_timeout,
                    session=self._http_session,
                    settings=settings,
                )
            except ConsentRequiredError:
                # Stop entirely; this is a configuration/consent problem.
                raise
            except AsrError as exc:
                await repo.update_attempt(
                    attempt_id,
                    status="failed",
                    error_code=exc.error_code,
                    safe_error=exc.safe_message,
                    finished=True,
                )
                await health.note_failure(provider, error_code=exc.error_code)
                last_error = exc
                if isinstance(exc, (TranscriptionFailedError, ProviderNotConfiguredError)):
                    pass  # exclude, try next provider
                elif isinstance(exc, AmbiguousOutcomeError):
                    saw_ambiguous_or_transient = True  # safe to try a *different* provider
                else:
                    saw_ambiguous_or_transient = True
                candidates = [c for c in candidates if c.name != provider]
                attempt_index += 1
                continue

            await repo.update_attempt(
                attempt_id,
                status="succeeded",
                external_job_id=result.external_job_id,
                final_cost_cents=result.final_cost_cents,
                finished=True,
            )
            await health.note_success(provider)
            return result.transcript, provider, result.external_job_id

        if last_error is not None and isinstance(last_error, ConsentRequiredError):
            raise last_error
        code = last_error.error_code if last_error else "transcription_failed"
        safe = last_error.safe_message if last_error else "تشخیص گفتار ناموفق بود."
        raise AsrError(
            f"all providers failed: {code}",
            error_code=code,
            transient=saw_ambiguous_or_transient,
            safe_message=safe,
        )

    # -- entry point ------------------------------------------------------
    async def __call__(self, ctx: JobContext) -> dict[str, Any]:
        from ..booklet_service import generate_transcript_booklet
        from ..booklet_output import persist_booklet_outputs

        settings = self._settings
        payload = ctx.payload
        user_id = ctx.user_id
        submission_id = ctx.submission_id
        if submission_id is None:
            raise PermanentJobError(
                "media_transcription requires a submission",
                error_code="missing_submission",
                safe_message="ثبت درخواست یافت نشد.",
            )
        storage = self._storage or MediaStorage(settings.asr_media_dir)
        repo = self._repo or AsrRepository(ctx.db)
        health = self._health or ProviderHealthStore(repo)

        upload_id = str(payload.get("upload_id") or "")
        if not upload_id:
            raise PermanentJobError(
                "missing upload_id", error_code="missing_input",
                safe_message="شناسهٔ بارگذاری یافت نشد.",
            )
        media_type = str(payload.get("media_type") or "audio")
        language = normalize_language(payload.get("language"))
        title = str(payload.get("title") or "جزوهٔ صوتی")
        file_name = str(payload.get("file_name") or f"{upload_id}.txt")
        output_formats = tuple(payload.get("output_formats") or ["pdf"])
        delete_original = bool(payload.get("delete_original"))

        record = await repo.get_upload(upload_id, user_id)
        if record is None or record["status"] != "committed":
            raise PermanentJobError(
                "upload missing or not committed",
                error_code="missing_input_file",
                safe_message="فایل بارگذاری‌شده یافت نشد یا حذف شده است.",
            )
        input_path = _require_inside(storage.root, Path(record["storage_path"]))
        if not input_path.is_file():
            raise PermanentJobError(
                "uploaded media missing on disk",
                error_code="missing_input_file",
                safe_message="فایل بارگذاری‌شده روی دisk یافت نشد.",
            )
        # Authorization: only the owner may use their own media.
        owner = await ctx.db.submission(submission_id)
        if owner is None or owner.user_id != user_id:
            raise PermanentJobError(
                "submission ownership mismatch",
                error_code="ownership_mismatch",
                safe_message="مالکیت درخواست نامعتبر است.",
            )

        # Idempotency: if a transcript was already produced (e.g. a prior run
        # succeeded at transcription but failed later), reuse it and skip the
        # provider round-trip entirely — no duplicate charge, no re-transfer.
        prior = await ctx.db.transcription(submission_id)
        if prior and (prior.get("text") or "").strip():
            attempts = await repo.attempts_for_submission(submission_id)
            succeeded = next(
                (a for a in attempts if a.get("status") == "succeeded"), None
            )
            transcript = Transcript(
                text=prior["text"],
                language=language,
                provider=(succeeded or {}).get("provider") or prior.get("engine") or "",
            )
            chosen = (succeeded or {}).get("provider") or prior.get("engine") or ""
            external_job_id = (succeeded or {}).get("external_job_id")
            return await self._finalize_booklet(
                ctx,
                repo,
                transcript,
                chosen,
                external_job_id,
                submission_id=submission_id,
                user_id=user_id,
                title=title,
                file_name=file_name,
                output_formats=output_formats,
                upload_id=upload_id,
                duration=None,
            )

        consent = await repo.get_consent(submission_id)
        external_transfer = bool(consent and consent.get("external_transfer"))
        authorized_providers = set((consent or {}).get("providers") or [])
        external_transfer_authorized = external_transfer and bool(
            authorized_providers & set(settings.asr_providers)
        )

        await ctx.report_progress(10, stage="preparing_audio", message="آماده‌سازی صوت")
        prepared_path, duration = await prepare_audio(
            input_path,
            settings=settings,
            work_dir=storage.root / "prep",
            media_type=media_type,
        )
        ctx.ensure_active()

        transcript, chosen, external_job_id = await self._select_and_transcribe(
            ctx,
            repo=repo,
            health=health,
            storage=storage,
            upload_id=upload_id,
            language=language,
            media_type=media_type,
            file_size=int(record["total_bytes"]),
            duration_seconds=duration,
            external_transfer_authorized=external_transfer_authorized,
            prepared_path=prepared_path,
        )

        # Persist the retained audio BEFORE touching the original (req. 6).
        asset_id = await repo.create_audio_asset(
            user_id=user_id,
            submission_id=submission_id,
            storage_path="",  # filled after placement
            byte_size=0,
            sha256="",
            media_type="audio",
            duration_seconds=duration,
            retention_days=settings.asr_retained_audio_days,
        )
        asset_path, sha, byte_size = storage.place_audio_asset_from_file(
            user_id, asset_id, prepared_path, ext="wav"
        )
        asset_rel = str(asset_path.relative_to(storage.root))
        # Verify the retained copy is intact before trusting it.
        verified = storage.read_audio_asset(asset_path)
        if len(verified) != byte_size or hashlib.sha256(verified).hexdigest() != sha:
            await repo.mark_audio_deleted(asset_id, reason="retention verification failed")
            storage.delete_audio_asset(asset_path)
            raise AsrError(
                "retained audio failed verification",
                error_code="audio_retention_failed",
                transient=False,
                safe_message="ذخیرهٔ ایمن صوت ناموفق بود.",
            )
        await repo._core._write(
            "UPDATE audio_assets SET storage_path=?, byte_size=?, sha256=? WHERE asset_id=?",
            (asset_rel, byte_size, sha, asset_id),
        )
        prepared_path.unlink(missing_ok=True)

        # For video, the original may be deleted only now that audio is retained.
        if media_type == "video" and delete_original:
            try:
                storage.delete_committed_original(input_path)
            except MediaStorageError:
                # Retention safety: keep the original rather than risk data loss.
                pass

        await repo.set_submission_provider(
            submission_id,
            provider=chosen,
            language=language,
            media_upload_id=upload_id,
            audio_storage_path=asset_rel,
            audio_duration_seconds=duration,
        )

        return await self._finalize_booklet(
            ctx,
            repo,
            transcript,
            chosen,
            external_job_id,
            submission_id=submission_id,
            user_id=user_id,
            title=title,
            file_name=file_name,
            output_formats=output_formats,
            upload_id=upload_id,
            duration=duration,
        )

    async def _finalize_booklet(
        self,
        ctx: JobContext,
        repo: AsrRepository,
        transcript: Transcript,
        chosen: str,
        external_job_id: str | None,
        *,
        submission_id: int,
        user_id: int,
        title: str,
        file_name: str,
        output_formats: tuple[str, ...],
        upload_id: str,
        duration: float | None,
    ) -> dict[str, Any]:
        """Persist the transcript to the booklet pipeline and finalize (idempotent)."""
        from ..booklet_service import generate_transcript_booklet
        from ..booklet_output import persist_booklet_outputs

        settings = self._settings
        payload = ctx.payload

        # Save the transcript (no approval gate) and generate the booklet.
        await ctx.db.set_submission_status(submission_id, "processing")
        await ctx.db.save_transcription(
            submission_id,
            engine=chosen,
            text=transcript.to_text(),
            notes_json="",
            speaker_turns_json=transcript.to_speaker_turns_json(),
            diarization_attempted=transcript.diarization_attempted,
            overlap_count=transcript.overlap_estimate(),
        )

        billed_seconds = booklet_price_seconds(payload)
        hold_state = "none"
        if billed_seconds > 0:
            hold_state = await ctx.db.ensure_reservation(
                user_id, submission_id, billed_seconds
            )

        await ctx.report_progress(45, stage="generating_notes", message="تولید جزوه")

        async def _on_stage(stage_name: str, *_args: Any) -> None:
            ctx.ensure_active()
            pct_map = {
                "outline": 55,
                "chunking": 60,
                "structuring": 70,
                "merging": 80,
                "verifying": 85,
                "repairing": 88,
            }
            pct = pct_map.get(str(stage_name).strip().lower(), max(ctx.progress, 50))
            await ctx.report_progress(pct, stage=str(stage_name)[:64])

        kwargs: dict[str, Any] = {"submission_id": submission_id, "on_stage": _on_stage}
        if self._generate_fn is not None:
            kwargs["generate_fn"] = self._generate_fn
        if self._structure_transcript_fn is not None:
            kwargs["structure_transcript_fn"] = self._structure_transcript_fn

        normalized = NormalizedDocument.from_source_text(
            transcript.to_text(), source_type="txt", title=title
        )
        finalized = await generate_transcript_booklet(
            normalized, settings, self._http_session, **kwargs
        )
        ctx.ensure_active()
        notes = finalized.notes
        if notes is None:
            raise PermanentJobError(
                "booklet finalization returned no notes",
                error_code="note_structure",
                safe_message="ساختار جزوهٔ تولیدشده معتبر نیست.",
            )
        notes_json = notes.to_json()
        await ctx.report_progress(92, stage="saving_result", message="ذخیرهٔ نتیجهٔ جزوه")
        await ctx.db.save_transcription(
            submission_id,
            engine=chosen,
            text=transcript.to_text(),
            notes_json=notes_json,
            speaker_turns_json=transcript.to_speaker_turns_json(),
            diarization_attempted=transcript.diarization_attempted,
            overlap_count=transcript.overlap_estimate(),
        )
        await ctx.db.jobs.assert_lease_active(
            ctx.job.job_id, worker_id=ctx.worker_id, lease_token=ctx.lease_token
        )
        outputs = await persist_booklet_outputs(
            ctx,
            notes,
            submission_id=submission_id,
            title=title,
            file_name=file_name,
            output_formats=output_formats,
            pdf_engine=getattr(settings, "note_pdf_engine", "typst"),
        )
        ctx.ensure_active()
        if billed_seconds > 0 and hold_state in {"reserved", "held"}:
            await ctx.db.settle_hold_for_job(
                submission_id,
                billed_seconds,
                job_id=ctx.job.job_id,
                worker_id=ctx.worker_id,
                lease_token=ctx.lease_token,
            )
        else:
            await ctx.db.jobs.assert_lease_active(
                ctx.job.job_id, worker_id=ctx.worker_id, lease_token=ctx.lease_token
            )
        await ctx.db.study_packs.study_pack_finalize(
            user_id, outputs["pack_id"], status="ready"
        )
        await ctx.db.set_submission_status(submission_id, "done")

        return {
            **outputs,
            "kind": "media_transcription",
            "submission_id": submission_id,
            "provider": chosen,
            "external_job_id": external_job_id,
            "title": getattr(notes, "title", "") or title,
            "text_chars": len(transcript.to_text()),
            "notes_chars": len(notes_json),
            "billed_seconds": billed_seconds if hold_state in {"reserved", "held", "settled"} else 0,
            "hold_state": hold_state,
        }
