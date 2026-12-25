"""Media upload lifecycle and transcription admission.

A request never transcribes: it stores private bytes, checks them, records the
user's consent in the job payload and enqueues. Transcription, including any
external provider, happens in the durable worker (:mod:`gamas.asr.jobs`).
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from ..config import Settings
from ..credits import BOOKLET_GENERATION_CREDITS
from ..db_core import InsufficientBalanceError, UserBannedError
from ..job_service import (
    JOB_TYPE_DOCUMENT_INGESTION,
    JOB_TYPE_MEDIA_TRANSCRIPTION,
    JobSubmissionService,
    booklet_price_seconds,
)
from ..fileio import run_file_io
from ..media import MediaToolError, probe_media
from ..upload_kinds import (
    EXTENSIONS,
    KIND_PRESENTATION,
    MEDIA_KINDS,
    PackageLimits,
    UploadRejected,
    classify_extension,
    extensions_by_kind,
    legacy_presentation_has_audio,
    presentation_has_media,
    sniff_upload,
)
from .db import AsrRepository
from .errors import AsrError, ConsentRequiredError, MediaStorageError, ProviderNotConfiguredError
from .local import local_available
from .routing import EXTERNAL_PROVIDERS, eligible_providers
from .storage import MediaStorage

#: extension -> upload kind (audio, video, document, presentation).
ALLOWED_EXTENSIONS: dict[str, str] = {suffix: kind for suffix, (kind, _fmt) in EXTENSIONS.items()}
LANGUAGES = ("fa", "en")
LEGACY_PRESENTATION_AUDIO_MESSAGE = (
    "این ارائهٔ قدیمی (ppt) صدا یا گفتار جاسازی‌شده دارد که از قالب ppt به متن تبدیل نمی‌شود؛ "
    "ارائه را در PowerPoint با قالب pptx ذخیره و دوباره بارگذاری کنید."
)


def _rejected(code: str, safe_message: str) -> MediaStorageError:
    return MediaStorageError(code, error_code=code, safe_message=safe_message)


class MediaTranscriptionService:
    """Owns resumable media uploads and their admission to the durable queue."""

    def __init__(
        self,
        db: Any,
        settings: Settings,
        *,
        storage: MediaStorage | None = None,
        repo: AsrRepository | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._storage = storage or MediaStorage(settings.asr_media_dir)
        self._repo = repo or AsrRepository(db)

    # -- capability ------------------------------------------------------
    def external_providers(
        self, language: str, file_size: int = 1, duration: float | None = None
    ) -> list[str]:
        """External providers that could take a job *if* the user consents."""
        return [
            candidate.name
            for candidate in eligible_providers(
                self._settings,
                language=language,
                media_type="audio",
                file_size=file_size,
                duration_seconds=duration,
                external_transfer_authorized=True,
            )
            if candidate.name in EXTERNAL_PROVIDERS
        ]

    def capabilities(self) -> dict[str, Any]:
        local = local_available(self._settings)
        external = bool(self.external_providers("fa"))
        media = local or external
        settings = self._settings
        by_kind = extensions_by_kind()
        kinds = {
            kind: {
                "extensions": by_kind[kind],
                "max_file_size_bytes": self.max_file_size(kind),
                # Documents need no speech recognition; a narrated deck does
                # (checked at admission), its slide text alone does not.
                "available": media if kind in MEDIA_KINDS else True,
            }
            for kind in by_kind
        }
        return {
            # Kept for older clients: true when *some* kind can be processed.
            "available": True,
            "media_available": media,
            "local_available": local,
            "external_available": external,
            "max_file_size_bytes": settings.asr_max_file_size_bytes,
            "max_duration_seconds": int(settings.max_media_duration_seconds),
            "local_max_duration_seconds": int(settings.tinyasr_max_duration_seconds),
            "extensions": sorted(
                suffix for kind, values in by_kind.items()
                if kind not in MEDIA_KINDS or media
                for suffix in values
            ),
            "kinds": kinds,
            "document_max_pages": int(settings.document_max_pages),
            "document_max_chars": int(settings.document_max_chars),
            "price_credits": BOOKLET_GENERATION_CREDITS,
            # Deprecated ledger-second mirror (API_CONTRACT).
            "price_seconds": booklet_price_seconds(),
        }

    def max_file_size(self, kind: str) -> int:
        """Per-kind upload ceiling; documents are parsed, so they get a smaller one."""
        if kind in MEDIA_KINDS or kind == KIND_PRESENTATION:
            return int(self._settings.asr_max_file_size_bytes)
        return int(self._settings.document_max_file_size_bytes)

    def _package_limits(self) -> tuple[PackageLimits, PackageLimits]:
        document = PackageLimits()
        deck = PackageLimits(
            max_unpacked_bytes=int(self._settings.presentation_max_unpacked_bytes)
        )
        return document, deck

    # -- resumable upload ------------------------------------------------
    async def create_upload_session(
        self,
        *,
        user_id: int,
        filename: str,
        mime_type: str,
        total_bytes: int,
        upload_ttl_seconds: int = 86400,
    ) -> dict[str, Any]:
        try:
            media_type, _fmt = classify_extension(filename)
        except UploadRejected as exc:
            raise _rejected(exc.code, exc.message) from exc
        declared = mime_type.split("/", 1)[0].lower()
        # The browser's MIME type is only a hint (the bytes decide at commit),
        # but an image or font claimed under a document name is refused early.
        if declared not in {"", "audio", "video", "application", "text"}:
            raise _rejected("unsupported_media_type", "این نوع فایل پشتیبانی نمی‌شود.")
        if total_bytes <= 0 or total_bytes > self.max_file_size(media_type):
            raise _rejected("file_too_large", "حجم فایل خارج از محدودهٔ مجاز است.")
        if media_type in MEDIA_KINDS and not self.capabilities()["media_available"]:
            raise ProviderNotConfiguredError()
        # Refuse before the user spends bandwidth on a job they cannot admit.
        if await self._db.is_banned(user_id):
            raise UserBannedError(user_id)
        price = booklet_price_seconds()
        available = await self._db.available_seconds(user_id)
        if available < price:
            raise InsufficientBalanceError(available, price)
        free = self._storage.free_bytes()
        if free and total_bytes * 2 + self._settings.asr_min_free_bytes > free:
            raise _rejected("storage_full", "فضای کافی روی سرور وجود ندارد.")
        await self._evict_unsubmitted(
            user_id, keep=self._settings.asr_max_concurrent_uploads - 1
        )
        chunk_size = max(1024 * 1024, self._settings.asr_chunk_size_bytes)
        return await self._repo.create_upload(
            upload_id=uuid.uuid4().hex,
            user_id=user_id,
            filename=filename[:200],
            mime_type=mime_type[:100],
            media_type=media_type,
            total_bytes=total_bytes,
            chunk_size=chunk_size,
            chunk_count=(total_bytes + chunk_size - 1) // chunk_size,
            content_sha256=None,
            upload_ttl_seconds=upload_ttl_seconds,
        )

    async def _evict_unsubmitted(self, user_id: int, *, keep: int) -> None:
        """Bound disk use: drop the oldest uploads that never became a job."""
        rows = await self._repo.list_user_uploads(user_id, statuses=("initiated", "committed"))
        unused = [
            row["upload_id"] for row in rows  # newest first
            if not await self._repo.upload_is_submitted(row["upload_id"], user_id)
        ]
        for upload_id in unused[max(0, keep):]:
            await self._discard(user_id, upload_id, "evicted")

    async def _owned_upload(self, user_id: int, upload_id: str) -> dict[str, Any]:
        record = await self._repo.get_upload(upload_id, user_id)
        if record is None:
            raise _rejected("upload_not_found", "جلسهٔ بارگذاری یافت نشد.")
        return record

    async def append_chunk(
        self, user_id: int, upload_id: str, index: int, data: bytes
    ) -> dict[str, Any]:
        """Store one chunk. Re-sending a chunk after a lost response is safe."""
        record = await self._owned_upload(user_id, upload_id)
        if record["status"] != "initiated":
            raise _rejected("upload_finalized", "بارگذاری پایان‌یافته است.")
        if index < 0 or index >= record["chunk_count"]:
            raise _rejected("invalid_chunk", "بخش نامعتبر است.")
        expected = min(record["chunk_size"], record["total_bytes"] - index * record["chunk_size"])
        if len(data) != expected:
            raise _rejected("invalid_chunk", "اندازهٔ بخش بارگذاری نادرست است.")
        free = self._storage.free_bytes()
        if free and len(data) + self._settings.asr_min_free_bytes > free:
            raise _rejected("storage_full", "فضای کافی روی سرور وجود ندارد.")
        self._storage.write_chunk_part(user_id, upload_id, index, data)
        received = self._storage.received_bytes(user_id, upload_id)
        await self._repo.update_received_bytes(upload_id, user_id, received)
        return {**record, "received_bytes": received}

    async def commit_upload(self, user_id: int, upload_id: str) -> dict[str, Any]:
        """Assemble and verify the file. Repeating a successful commit is a no-op."""
        record = await self._owned_upload(user_id, upload_id)
        if record["status"] == "committed":
            return record
        if record["status"] != "initiated":
            raise _rejected("upload_finalized", "بارگذاری پایان‌یافته است.")
        path = self._storage.commit_upload(
            user_id,
            upload_id,
            total_chunks=record["chunk_count"],
            filename=record["filename"] or "upload",
            expected_size=record["total_bytes"],
        )
        try:
            await self._inspect(path, record)
        except AsrError:
            await self._discard(user_id, upload_id, "rejected_media")
            raise
        await self._repo.mark_upload_committed(
            upload_id, user_id, str(path.relative_to(self._storage.root))
        )
        return await self._owned_upload(user_id, upload_id)

    async def _inspect(self, path: Path, record: dict[str, Any]) -> float | None:
        """Validate the committed bytes for the upload's kind.

        Media is decoded (it must be real media with sound, within limits);
        documents and decks are checked by magic bytes and a bounded package
        scan. Nothing heavy runs here: text extraction happens in the worker.
        """
        kind = str(record["media_type"])
        if kind in MEDIA_KINDS:
            return await self._inspect_media(path, kind)
        _kind, fmt = classify_extension(str(record["filename"] or ""))
        document, deck = self._package_limits()
        try:
            await run_file_io(
                sniff_upload, path, fmt,
                document_limits=document, presentation_limits=deck,
            )
        except UploadRejected as exc:
            raise _rejected(exc.code, exc.message) from exc
        except OSError as exc:
            raise _rejected("unreadable_document", "فایل خوانده نشد.") from exc
        if fmt == "ppt" and await run_file_io(
            legacy_presentation_has_audio, path,
            max_bytes=self.max_file_size(KIND_PRESENTATION),
        ):
            # Its narration needs speech recognition, but the legacy converter
            # drops embedded sound: refuse now rather than fail (or silently
            # lose the narration) in the worker.
            raise _rejected("legacy_presentation_audio", LEGACY_PRESENTATION_AUDIO_MESSAGE)
        return None

    async def _inspect_media(self, path: Path, kind: str) -> float | None:
        try:
            info = await probe_media(path, self._settings)
        except MediaToolError as exc:
            raise _rejected("unreadable_media", "فایل رسانه‌ای خوانده نشد.") from exc
        if not info.has_audio:
            if kind == "video":
                raise _rejected(
                    "media_no_audio",
                    "این ویدیو صدا ندارد؛ برای ساخت جزوه، ویدیوی دارای صدای درس را بارگذاری کنید.",
                )
            raise _rejected("media_no_audio", "فایل رسانه‌ای فاقد صدا است.")
        if info.duration and info.duration > self._settings.max_media_duration_seconds:
            raise _rejected("media_too_long", "مدت زمان فایل بیش از حد مجاز است.")
        return info.duration

    async def _discard(self, user_id: int, upload_id: str, reason: str) -> None:
        self._storage.remove_upload(user_id, upload_id)
        await self._repo.mark_upload_failed(upload_id, user_id, reason)

    async def abandon_upload(self, user_id: int, upload_id: str) -> None:
        await self._owned_upload(user_id, upload_id)
        if await self._repo.upload_is_submitted(upload_id, user_id):
            raise _rejected("upload_in_use", "این فایل در حال پردازش است.")
        await self._discard(user_id, upload_id, "abandoned")

    # -- admission -------------------------------------------------------
    async def submit(
        self,
        *,
        user_id: int,
        upload_id: str,
        language: str,
        title: str,
        output_formats: list[str],
        external_consent: bool,
    ) -> Any:
        """Validate and atomically enqueue. One upload yields one job."""
        if language not in LANGUAGES:
            raise _rejected("unsupported_language", "این زبان پشتیبانی نمی‌شود.")
        record = await self._owned_upload(user_id, upload_id)
        if record["status"] != "committed":
            raise _rejected("upload_not_committed", "بارگذاری فایل کامل نشده است.")
        path = self._storage.root / record["storage_path"]
        duration = await self._inspect(path, record)
        consented = await self._speech_consent(
            record, path, language=language, duration=duration, external_consent=external_consent
        )
        service = JobSubmissionService.from_settings(
            self._db, self._settings, text_storage_dir=self._settings.db_path.parent / "job_inputs"
        )
        # Recordings are transcribed; documents and decks are read in the worker
        # under their own job type (``media_transcription`` rows admitted before
        # it existed keep working, see gamas.asr.jobs).
        job_type = (
            JOB_TYPE_MEDIA_TRANSCRIPTION
            if record["media_type"] in MEDIA_KINDS
            else JOB_TYPE_DOCUMENT_INGESTION
        )
        result = await service.submit_job(
            user_id=user_id,
            job_type=job_type,
            payload={
                "upload_id": upload_id,
                "title": title,
                "file_name": record["filename"],
                "language": language,
                "output_formats": output_formats,
                # Written with the job row, so the worker can never miss it.
                "external_consent": bool(consented),
            },
            source="web",
            idempotency_key=f"media:{upload_id}",
            create_submission=True,
            submission_kind=job_type,
            create_study_pack=True,
            study_pack_source_type=(
                "media" if record["media_type"] in MEDIA_KINDS else str(record["media_type"])
            ),
        )
        submission_id = result.job.submission_id
        if result.created and submission_id is not None:
            await self._repo.record_consent(
                submission_id,
                providers=consented,
                external_transfer=bool(consented),
            )
            await self._repo.link_upload(submission_id, upload_id, language)
        return result

    async def _needs_speech(self, record: dict[str, Any], path: Path) -> bool:
        kind = str(record["media_type"])
        if kind in MEDIA_KINDS:
            return True
        if kind != KIND_PRESENTATION:
            return False
        _kind, fmt = classify_extension(str(record["filename"] or ""))
        try:
            return await run_file_io(presentation_has_media, path, fmt)
        except (OSError, ValueError) as exc:
            raise _rejected("unreadable_document", "فایل ارائه خوانده نشد.") from exc

    async def _speech_consent(
        self,
        record: dict[str, Any],
        path: Path,
        *,
        language: str,
        duration: float | None,
        external_consent: bool,
    ) -> list[str]:
        """External providers this job may use; refuses when speech cannot run.

        A document needs no recognition; a narrated deck and every recording
        follow the same local-first, consent-gated provider policy.
        """
        if not await self._needs_speech(record, path):
            return []
        local = local_available(self._settings) and (
            duration is None or duration <= self._settings.tinyasr_max_duration_seconds
        )
        external = self.external_providers(language, record["total_bytes"], duration)
        if not local and not external:
            raise ProviderNotConfiguredError()
        if not local and not external_consent:
            raise ConsentRequiredError()
        return external if external_consent else []
