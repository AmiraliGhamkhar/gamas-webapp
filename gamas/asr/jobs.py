"""The durable upload jobs: any upload in, ordinary booklet out.

One processor serves both upload job types: ``media_transcription`` (a
recording or video; also every upload admitted before ``document_ingestion``
existed, which the worker keeps running unchanged) and ``document_ingestion``
(a document or a deck). The kind of the stored upload, not the job type,
decides how the text is obtained.

The job takes every kind the upload area accepts — a recording, a video (its
audio track is extracted by the PyAV media worker), a document (text layer,
extracted in a bounded child process) or a PowerPoint deck (slide text and
notes plus per-slide narration transcribed by ASR). Only obtaining the text
differs from a text booklet, so billing, rendering, the Library, retry and
cancel are inherited unchanged.

Provider policy: the local model is primary. An external provider is used only
with the user's recorded consent, and only when the local model is busy, cannot
take the recording, or failed. Without consent the job waits for the local slot.
"""

from __future__ import annotations

import asyncio
import random
import secrets
from dataclasses import replace
from pathlib import Path
from typing import Any

from ..document_ingest import DocumentRejected, extract_document_source
from ..fileio import run_file_io
from ..ingest_warnings import (
    LEGACY_MEDIA_CODES,
    MAX_REPORT_BYTES,
    build_report,
    dumps_report,
    image_only_slides,
    loads_report,
)
from ..job_service import TextBookletProcessor
from ..job_worker import JobContext, PermanentJobError
from ..media import MediaToolError, convert_to_pptx
from ..presentations import PresentationContent, PresentationError, load_presentation
from ..textnorm import to_persian_digits
from ..upload_kinds import KIND_DOCUMENT, KIND_PRESENTATION, KIND_VIDEO, classify_extension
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
from .upload_sources import compose_presentation_source, link_or_copy, remove_tree, wav_duration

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
        # A later attempt reuses the stored source: no second provider charge.
        prior = await ctx.db.transcription(submission_id)
        if prior and str(prior.get("text") or "").strip():
            return str(prior["text"])

        repo = AsrRepository(ctx.db)
        storage = MediaStorage(self._settings.asr_media_dir)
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
        kind = str(record["media_type"])
        if kind == KIND_DOCUMENT:
            text, report = await self._document_text(ctx, storage, source, record)
            await self._store_report(ctx, storage, upload_id, report)
        elif kind == KIND_PRESENTATION:
            text, report = await self._presentation_text(
                ctx, repo, storage, source, record, upload_id=upload_id, language=language
            )
            await self._store_report(ctx, storage, upload_id, report)
        else:
            text = await self._recording_text(
                ctx, repo, storage, source, record,
                submission_id=submission_id, upload_id=upload_id, language=language,
            )
        return self._bounded_source(text)

    async def _store_report(
        self, ctx: JobContext, storage: MediaStorage, upload_id: str, report: dict[str, Any]
    ) -> None:
        """Persist what ingestion skipped, so a reused source still reports it."""
        await run_file_io(
            storage.write_ingest_report, ctx.user_id, upload_id, dumps_report(report)
        )

    async def _result_extras(self, ctx: JobContext) -> dict[str, Any]:
        """Image-only pages and other skipped content, for the completed job."""
        upload_id = str(ctx.payload.get("upload_id") or "")
        if not upload_id:
            return {}
        try:
            storage = MediaStorage(self._settings.asr_media_dir)
            data = await run_file_io(
                storage.read_ingest_report, ctx.user_id, upload_id, MAX_REPORT_BYTES
            )
        except (OSError, AsrError):
            return {}  # a missing report never fails a finished booklet
        return loads_report(data)

    def _bounded_source(self, text: str) -> str:
        """Refuse (never cut) a source larger than the booklet input cap."""
        if len(text.encode("utf-8")) > self._max_text_bytes:
            raise PermanentJobError(
                "source text exceeds the booklet input cap",
                error_code="input_too_large",
                safe_message="متن استخراج‌شده از این فایل از سقف ورودی جزوه بیشتر است؛ "
                "فایل را به چند بخش تقسیم کنید.",
            )
        return text

    async def _recording_text(
        self,
        ctx: JobContext,
        repo: AsrRepository,
        storage: MediaStorage,
        source: Path,
        record: dict[str, Any],
        *,
        submission_id: int,
        upload_id: str,
        language: str,
    ) -> str:
        settings = self._settings
        if record["media_type"] == KIND_VIDEO:
            await ctx.report_progress(12, stage="extracting_audio", message="استخراج صدا از ویدیو")
        else:
            await ctx.report_progress(12, stage="preparing_audio", message="آماده‌سازی صدا")
        prepared, _ = await prepare_audio(
            source, settings=settings, work_dir=storage.root / "prep",
            media_type=record["media_type"],
        )
        try:
            duration = await run_file_io(wav_duration, prepared)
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

    # -- documents and decks -----------------------------------------------
    async def _document_text(
        self, ctx: JobContext, storage: MediaStorage, source: Path, record: dict[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        await ctx.report_progress(12, stage="extracting_text", message="استخراج متن سند")
        _kind, fmt = classify_extension(str(record["filename"] or ""))
        try:
            extracted = await extract_document_source(
                source, fmt, self._settings, storage.root / "prep"
            )
        except DocumentRejected as exc:
            raise PermanentJobError(
                f"document refused: {exc.code}", error_code=exc.code, safe_message=str(exc)
            ) from exc
        report = build_report(
            image_only_pages=extracted.image_only_pages,
            image_only_count=extracted.image_only_count,
            unit="page",
        )
        return extracted.text, report

    async def _presentation_text(
        self,
        ctx: JobContext,
        repo: AsrRepository,
        storage: MediaStorage,
        source: Path,
        record: dict[str, Any],
        *,
        upload_id: str,
        language: str,
    ) -> tuple[str, dict[str, Any]]:
        settings = self._settings
        await ctx.report_progress(12, stage="extracting_text", message="استخراج متن اسلایدها")
        work = storage.root / "prep" / f"deck_{secrets.token_hex(8)}"
        conversion_codes: list[str] = []
        try:
            content = await self._read_deck(source, record, work, conversion_codes)
            narration = await self._narrate_deck(
                ctx, repo, storage, content, work, upload_id=upload_id, language=language
            )
        finally:
            await run_file_io(remove_tree, [work])
        text = compose_presentation_source(content.slides, narration)
        if not text:
            # Every slide is an image (or blank): there is no text layer to read
            # and no OCR, so the job fails clearly instead of an empty booklet.
            raise PermanentJobError(
                "deck has no text or narration",
                error_code="document_no_text",
                safe_message="همهٔ اسلایدهای این ارائه فقط تصویرند و متن قابل‌انتخاب یا گفتاری ندارند؛ "
                "متن از روی تصویر خوانده نمی‌شود (بدون OCR). نسخهٔ دارای متن یا صدای روایت را بارگذاری کنید.",
            )
        if len(text) > settings.document_max_chars:
            raise PermanentJobError(
                "deck text exceeds DOCUMENT_MAX_CHARS",
                error_code="document_too_long",
                safe_message=f"متن این ارائه از سقف {to_persian_digits(settings.document_max_chars)} "
                "نویسه بیشتر است؛ آن را به چند بخش تقسیم کنید.",
            )
        skipped = image_only_slides(
            content.slide_count,
            (slide.number for slide in content.slides if not slide.is_empty),
            (number for number, spoken in narration.items() if any(s.strip() for s in spoken)),
        )
        report = build_report(
            image_only_pages=skipped,
            image_only_count=len(skipped),
            unit="slide",
            legacy_media_omitted=bool(LEGACY_MEDIA_CODES.intersection(conversion_codes)),
        )
        return text, report

    async def _read_deck(
        self, source: Path, record: dict[str, Any], work: Path, conversion_codes: list[str]
    ) -> PresentationContent:
        """Slides and slide-linked media of a deck (legacy ppt converted first)."""
        settings = self._settings
        _kind, fmt = classify_extension(str(record["filename"] or ""))
        # A private working copy: the deck reader budgets its whole directory.
        deck = await run_file_io(link_or_copy, source, work / "deck" / f"source.{fmt}")
        if fmt == "ppt":
            try:
                # The converter drops embedded sound/video; its diagnostics say
                # so, and the job reports it (admission refuses detected cases).
                deck = await convert_to_pptx(
                    deck, work / "converted", settings, warnings_out=conversion_codes
                )
            except MediaToolError as exc:
                raise PermanentJobError(
                    "legacy deck conversion failed",
                    error_code="legacy_presentation",
                    safe_message="تبدیل فایل قدیمی PowerPoint (ppt) ناموفق بود؛ "
                    "ارائه را با قالب pptx ذخیره و دوباره بارگذاری کنید.",
                ) from exc
        deck_settings = replace(
            settings,
            presentation_include_slide_text=True,
            presentation_include_video_audio=True,
            presentation_include_unreferenced_media=False,
        )
        try:
            content = await load_presentation(deck, work / "media", deck_settings)
        except PresentationError as exc:
            raise PermanentJobError(
                "deck unreadable", error_code="unreadable_presentation", safe_message=str(exc)
            ) from exc
        if content.slide_count > settings.document_max_pages:
            raise PermanentJobError(
                "deck exceeds DOCUMENT_MAX_PAGES",
                error_code="document_too_many_pages",
                safe_message=f"این ارائه {to_persian_digits(content.slide_count)} اسلاید دارد و از سقف "
                f"{to_persian_digits(settings.document_max_pages)} اسلاید بیشتر است.",
            )
        return content

    async def _narrate_deck(
        self,
        ctx: JobContext,
        repo: AsrRepository,
        storage: MediaStorage,
        content: PresentationContent,
        work: Path,
        *,
        upload_id: str,
        language: str,
    ) -> dict[int, list[str]]:
        """Transcribe each slide's embedded narration, in slide order.

        A silent embedded video is skipped (it carries no narration); the sum
        of narration is bounded by MAX_MEDIA_DURATION_SECONDS and refused above.
        """
        narration: dict[int, list[str]] = {}
        spoken_by_part: dict[Path, str] = {}
        total = 0.0
        for clip in content.clips:
            if clip.slide_number is None:
                continue
            ctx.ensure_active()
            if clip.path not in spoken_by_part:
                await ctx.report_progress(
                    13, stage="extracting_audio",
                    message=f"استخراج صدای اسلاید {to_persian_digits(clip.slide_number)}",
                )
                spoken, seconds = await self._transcribe_clip(
                    ctx, repo, storage, clip.path, clip.kind, work,
                    upload_id=upload_id, language=language, total=total,
                )
                total += seconds
                spoken_by_part[clip.path] = spoken
            if spoken_by_part[clip.path]:
                narration.setdefault(clip.slide_number, []).append(spoken_by_part[clip.path])
        return narration

    async def _transcribe_clip(
        self,
        ctx: JobContext,
        repo: AsrRepository,
        storage: MediaStorage,
        clip_path: Path,
        kind: str,
        work: Path,
        *,
        upload_id: str,
        language: str,
        total: float,
    ) -> tuple[str, float]:
        settings = self._settings
        try:
            prepared, _ = await prepare_audio(
                clip_path, settings=settings, work_dir=work / "prep", media_type=kind
            )
        except AsrError as exc:
            if exc.error_code == "media_no_audio":
                return "", 0.0
            raise
        try:
            duration = await run_file_io(wav_duration, prepared)
            if duration < settings.presentation_min_clip_seconds:
                return "", 0.0
            if total + duration > settings.max_media_duration_seconds:
                raise PermanentJobError(
                    "deck narration exceeds MAX_MEDIA_DURATION_SECONDS",
                    error_code="media_too_long",
                    safe_message="مدت کل صدای روایت این ارائه بیش از حد مجاز است.",
                )
            size = await run_file_io(lambda: prepared.stat().st_size)
            transcript, _provider = await self._transcribe(
                ctx, repo, storage, prepared,
                upload_id=upload_id, language=language, file_size=size, duration=duration,
            )
            return transcript.to_text().strip(), duration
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
                if name in EXTERNAL_PROVIDERS and (
                    exc.transient
                    or exc.error_code not in {
                        "provider_file_too_large",
                        "provider_language_unsupported",
                        "media_input",
                        "invalid_audio",
                    }
                ):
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


class DocumentIngestionProcessor(MediaTranscriptionProcessor):
    """``document_ingestion``: an uploaded document or deck, read in the worker.

    The same processor as ``media_transcription`` (a narrated deck still uses
    the local-first, consent-gated speech policy); only the recorded engine
    differs, because the source is mostly a text layer rather than speech.
    """

    transcription_engine = "document_text"
