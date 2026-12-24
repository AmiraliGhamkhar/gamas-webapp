"""The durable ``media_transcription`` job: media in, ordinary booklet out.

Only obtaining the text differs from a text booklet, so billing, rendering,
the Library, retry and cancel are inherited unchanged.

Provider policy: the local model is primary. An external provider is used only
with the user's recorded consent, and only when the local model is busy, cannot
take the recording, or failed. Without consent the job waits for the local slot.
"""

from __future__ import annotations

import asyncio
import random
import wave
from pathlib import Path
from typing import Any

from ..job_service import TextBookletProcessor
from ..job_worker import JobContext, PermanentJobError
from .adapters import BaseProviderAdapter, build_adapter
from .db import AsrRepository
from .errors import AmbiguousOutcomeError, AsrError, ProviderNotConfiguredError
from .health import ProviderHealthStore
from .local import LocalSlot, local_available, tinyasr_inference
from .models import Transcript
from .prep import prepare_audio
from .routing import (
    EXTERNAL_PROVIDERS,
    ProviderCandidate,
    choose_provider,
    eligible_providers,
    explicit_asr_selection,
    provider_timeout,
)
from .storage import MediaStorage, _require_inside

_SLOT_POLL_SECONDS = 2.0

#: Attempt-plan step kinds: try the local slot without waiting, call one
#: external provider, or wait for the local slot as the last resort.
_LOCAL_TRY = "local_try"
_EXTERNAL = "external"
_LOCAL_WAIT = "local_wait"


async def _execute_plan(
    ctx: JobContext,
    steps: list[tuple[str, str]],
    slot: LocalSlot,
    run: Any,
) -> tuple[Transcript, str] | None:
    """Run the plan's attempts in order; the first transcript wins.

    The local slot is held only while the local model runs and is always
    released, whatever the outcome.
    """
    try:
        local_tried = False
        for step, name in steps:
            transcript = None
            if step == _LOCAL_TRY:
                if not slot.try_acquire():
                    continue
                local_tried = True
                transcript = await run(name)
                slot.release()
            elif step == _EXTERNAL:
                transcript = await run(name)
            elif not local_tried:  # _LOCAL_WAIT
                await ctx.report_progress(
                    14, stage="waiting_for_transcriber", message="در انتظار آزاد شدن مدل"
                )
                while not slot.try_acquire():
                    ctx.ensure_active()
                    await asyncio.sleep(_SLOT_POLL_SECONDS)
                local_tried = True
                transcript = await run(name)
            if transcript is not None:
                return transcript, name
    finally:
        slot.release()
    return None


def _attempt_plan(
    settings: Any,
    *,
    local: bool,
    external: list[ProviderCandidate],
    rng: random.Random,
) -> list[tuple[str, str]]:
    """The ordered provider attempts for one recording.

    Historic policy (no ``ASR_PROVIDER``): the local model first when its slot
    is free, then consented external providers by weight, then wait for the
    local slot. Explicit ``ASR_PROVIDER``/``ASR_FALLBACK``: exactly that order;
    a busy local slot is skipped while a later eligible provider exists and is
    waited for only when nothing else succeeded.
    """
    eligible_external = {candidate.name for candidate in external}
    if explicit_asr_selection(settings):
        plan: list[tuple[str, str]] = []
        for name in settings.asr_providers:
            if name == "tinyasr" and local:
                plan.append((_LOCAL_TRY, name))
            elif name in eligible_external:
                plan.append((_EXTERNAL, name))
        if local:
            plan.append((_LOCAL_WAIT, "tinyasr"))
        return plan
    plan = [(_LOCAL_TRY, "tinyasr")] if local else []
    remaining = list(external)
    while remaining:
        name = choose_provider(remaining, rng=rng)
        remaining = [c for c in remaining if c.name != name]
        plan.append((_EXTERNAL, name))
    if local:
        plan.append((_LOCAL_WAIT, "tinyasr"))
    return plan


class MediaTranscriptionProcessor(TextBookletProcessor):
    transcription_engine = "server_asr"
    # The payload language is the spoken one; the booklet writer picks its own.
    booklet_language = "auto"

    def __init__(
        self,
        *args: Any,
        adapters: dict[str, BaseProviderAdapter] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._adapters = adapters or {}

    async def _obtain_text(self, ctx: JobContext, submission_id: int) -> str:
        # A later attempt reuses the stored transcript: no second provider charge.
        prior = await ctx.db.transcription(submission_id)
        if prior and str(prior.get("text") or "").strip():
            return str(prior["text"])

        settings = self._settings
        repo = AsrRepository(ctx.db)
        storage = MediaStorage(settings.asr_media_dir)
        upload_id = str(ctx.payload.get("upload_id") or "")
        language = str(ctx.payload.get("language") or "fa")
        record = await repo.get_upload(upload_id, ctx.user_id)
        source = None
        if record is not None and record["status"] == "committed":
            source = _require_inside(storage.root, Path(record["storage_path"]))
        if record is None or source is None or not source.is_file():
            raise PermanentJobError(
                "uploaded media missing",
                error_code="missing_input_file",
                safe_message="فایل بارگذاری‌شده یافت نشد یا حذف شده است.",
            )

        await ctx.report_progress(12, stage="preparing_audio", message="آماده‌سازی صدا")
        prepared, _ = await prepare_audio(
            source, settings=settings, work_dir=storage.root / "prep",
            media_type=record["media_type"],
        )
        try:
            with wave.open(str(prepared), "rb") as audio:
                duration = audio.getnframes() / audio.getframerate()
            if duration > settings.max_media_duration_seconds:
                raise PermanentJobError(
                    "media too long",
                    error_code="media_too_long",
                    safe_message="مدت زمان فایل بیش از حد مجاز است.",
                )
            transcript, provider = await self._transcribe(
                ctx, repo, storage, prepared,
                upload_id=upload_id, language=language,
                file_size=record["total_bytes"], duration=duration,
            )
            text = transcript.to_text().strip()
            if not text:
                raise PermanentJobError(
                    "empty transcript",
                    error_code="no_speech",
                    safe_message="گفتاری در این فایل تشخیص داده نشد.",
                )
            await self._retain_audio(
                ctx, repo, storage, prepared, submission_id=submission_id,
                upload_id=upload_id, provider=provider, language=language, duration=duration,
            )
            return text
        finally:
            prepared.unlink(missing_ok=True)

    # -- provider policy -------------------------------------------------
    async def _external_candidates(
        self,
        ctx: JobContext,
        health: ProviderHealthStore,
        *,
        language: str,
        file_size: int,
        duration: float,
    ) -> list[ProviderCandidate]:
        """Healthy external providers that may receive this recording.

        None at all unless the user consented to sending it off this host.
        """
        if ctx.payload.get("external_consent") is not True:
            return []
        settings = self._settings
        unavailable = [
            name for name in settings.asr_providers
            if name in EXTERNAL_PROVIDERS and not await health.is_available(name)
        ]
        candidates = eligible_providers(
            settings, language=language, media_type="audio", file_size=file_size,
            duration_seconds=duration, external_transfer_authorized=True,
            unavailable=unavailable,
        )
        return [c for c in candidates if c.name in EXTERNAL_PROVIDERS]

    async def _transcribe(
        self,
        ctx: JobContext,
        repo: AsrRepository,
        storage: MediaStorage,
        prepared: Path,
        *,
        upload_id: str,
        language: str,
        file_size: int,
        duration: float,
    ) -> tuple[Transcript, str]:
        settings = self._settings
        health = ProviderHealthStore(repo)
        local = local_available(settings) and duration <= settings.tinyasr_max_duration_seconds
        external = await self._external_candidates(
            ctx, health, language=language, file_size=file_size, duration=duration
        )
        if not local and not external:
            raise ProviderNotConfiguredError(
                safe_message="سرویس تبدیل گفتار به متن اکنون در دسترس نیست.",
            )

        attempt_index = len(await repo.attempts_for_submission(ctx.submission_id or 0))
        last_error: AsrError | None = None
        slot = LocalSlot(storage.root)
        steps = _attempt_plan(
            settings, local=local, external=external, rng=random.Random(ctx.job_id)
        )

        async def run(name: str) -> Transcript | None:
            nonlocal attempt_index, last_error
            request_id = f"{ctx.job_id}:{attempt_index}"
            attempt_id = await repo.create_attempt(
                submission_id=ctx.submission_id, user_id=ctx.user_id,
                upload_id=upload_id, provider=name, model=None, language=language,
                request_id=request_id, attempt_index=attempt_index,
            )
            attempt_index += 1
            ctx.ensure_active()
            await ctx.report_progress(15, stage="transcribing", message="تبدیل گفتار به متن")
            try:
                adapter = self._adapters.get(name) or build_adapter(
                    name, settings, tinyasr_inference_fn=tinyasr_inference
                )
                result = await adapter.transcribe(
                    prepared, language=language, model=None, request_id=request_id,
                    timeout=provider_timeout(settings, name),
                    session=self._http_session, settings=settings,
                )
            except AsrError as exc:
                await repo.update_attempt(
                    attempt_id, status="failed", error_code=exc.error_code,
                    safe_error=exc.safe_message, finished=True,
                )
                if name in EXTERNAL_PROVIDERS:
                    await health.note_failure(name, error_code=exc.error_code)
                # Keep a retryable cause: it decides whether the job may retry.
                if last_error is None or not last_error.transient:
                    last_error = exc
                return None
            await repo.update_attempt(
                attempt_id, status="succeeded", external_job_id=result.external_job_id,
                final_cost_cents=result.final_cost_cents, finished=True,
            )
            if name in EXTERNAL_PROVIDERS:
                await health.note_success(name)
            return result.transcript

        outcome = await _execute_plan(ctx, steps, slot, run)
        if outcome is not None:
            return outcome

        if last_error is None:  # pragma: no cover - every plan attempts a provider
            raise ProviderNotConfiguredError(
                safe_message="سرویس تبدیل گفتار به متن اکنون در دسترس نیست.",
            )
        if isinstance(last_error, AmbiguousOutcomeError):
            last_error.transient = False  # never resubmit automatically
        raise last_error

    async def _retain_audio(
        self,
        ctx: JobContext,
        repo: AsrRepository,
        storage: MediaStorage,
        prepared: Path,
        *,
        submission_id: int,
        upload_id: str,
        provider: str,
        language: str,
        duration: float,
    ) -> None:
        """Keep the extracted audio privately, per the configured retention."""
        asset_id = await repo.create_audio_asset(
            user_id=ctx.user_id, submission_id=submission_id, storage_path="",
            byte_size=0, sha256="", media_type="audio", duration_seconds=duration,
            retention_days=self._settings.asr_retained_audio_days,
        )
        path, digest, size = storage.place_audio_asset_from_file(
            ctx.user_id, asset_id, prepared, ext="wav"
        )
        relative = str(path.relative_to(storage.root))
        await repo.set_audio_asset_file(asset_id, relative, size, digest)
        await repo.set_submission_provider(
            submission_id, provider=provider, language=language, media_upload_id=upload_id,
            audio_storage_path=relative, audio_duration_seconds=duration,
        )
