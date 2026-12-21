"""Transport-neutral media transcription service: upload lifecycle + admission.

The service owns the resumable upload lifecycle, consent recording, eligibility
checks at admission, and the atomic enqueue of the ``media_transcription`` job.
Provider *selection* and transcription itself run in the durable worker (see
:mod:`gamas.asr.jobs`), so a request never decides a provider and never performs
transcription inline.
"""

from __future__ import annotations

import secrets
import uuid
from typing import Any

from ..config import Settings
from ..job_service import JOB_TYPE_MEDIA_TRANSCRIPTION, booklet_price_seconds
from .db import AsrRepository
from .errors import (
    AsrError,
    ConsentRequiredError,
    ProviderNotConfiguredError,
)
from .health import ProviderHealthStore
from .models import normalize_language
from .routing import eligible_providers
from .storage import MediaStorage, MediaStorageError


class MediaTranscriptionService:
    """Owns uploads, consent, and admission for media transcription jobs."""

    def __init__(
        self,
        db: Any,
        settings: Settings,
        *,
        storage: MediaStorage | None = None,
        repo: AsrRepository | None = None,
        health: ProviderHealthStore | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._storage = storage or MediaStorage(settings.asr_media_dir)
        self._repo = repo or AsrRepository(db)
        self._health = health or ProviderHealthStore(self._repo)

    # -- resumable upload ------------------------------------------------
    async def create_upload_session(
        self,
        *,
        user_id: int,
        filename: str | None,
        mime_type: str | None,
        media_type: str,
        total_bytes: int,
        chunk_size: int | None = None,
        chunk_count: int | None = None,
        content_sha256: str | None = None,
        upload_ttl_seconds: int = 86400,
    ) -> dict[str, Any]:
        if media_type not in {"audio", "video"}:
            raise AsrError(
                "invalid media_type", error_code="invalid_media_type", transient=False,
                safe_message="نوع رسانه نامعتبر است.",
            )
        if total_bytes <= 0 or total_bytes > self._settings.asr_max_file_size_bytes:
            raise AsrError(
                "file size out of range",
                error_code="file_too_large",
                transient=False,
                safe_message="حجم فایل خارج از محدودهٔ مجاز است.",
            )
        chunk_size = chunk_size or self._settings.asr_chunk_size_bytes
        if chunk_size < 1024 * 1024:
            chunk_size = 1024 * 1024
        if chunk_count is None:
            chunk_count = max(1, (total_bytes + chunk_size - 1) // chunk_size)
        upload_id = uuid.uuid4().hex
        return await self._repo.create_upload(
            upload_id=upload_id,
            user_id=user_id,
            filename=filename,
            mime_type=mime_type,
            media_type=media_type,
            total_bytes=int(total_bytes),
            chunk_size=int(chunk_size),
            chunk_count=int(chunk_count),
            content_sha256=content_sha256,
            upload_ttl_seconds=upload_ttl_seconds,
        )

    async def append_chunk(
        self,
        user_id: int,
        upload_id: str,
        index: int,
        data: bytes,
    ) -> dict[str, Any]:
        record = await self._repo.get_upload(upload_id, user_id)
        if record is None:
            raise MediaStorageError(
                "upload not found", safe_message="جلسهٔ بارگذاری یافت نشد."
            )
        if record["status"] != "initiated":
            raise MediaStorageError(
                "upload already finalized", safe_message="بارگذاری پایان‌یافته است."
            )
        if index < 0 or (record["chunk_count"] and index >= record["chunk_count"]):
            raise MediaStorageError(
                "chunk index out of range", safe_message="بخش نامعتبر است."
            )
        if not data:
            raise MediaStorageError("empty chunk", safe_message="بخش خالی است.")
        received = self._storage.received_bytes(user_id, upload_id)
        if received + len(data) > record["total_bytes"]:
            raise MediaStorageError(
                "upload exceeds declared size",
                safe_message="دادهٔ دریافتی بیش از حجم اعلام‌شده است.",
            )
        # Reserve disk space conservatively before writing the next chunk.
        free = self._storage.free_bytes()
        if free and len(data) + self._settings.asr_min_free_bytes > free:
            raise MediaStorageError(
                "insufficient disk space", safe_message="فضای دیسک کافی نیست."
            )
        self._storage.write_chunk_part(user_id, upload_id, index, data)
        received = self._storage.received_bytes(user_id, upload_id)
        await self._repo.update_received_bytes(upload_id, user_id, received)
        return record

    async def commit_upload(
        self,
        user_id: int,
        upload_id: str,
        *,
        total_chunks: int,
        filename: str | None = None,
        expected_size: int | None = None,
        expected_sha256: str | None = None,
    ) -> dict[str, Any]:
        record = await self._repo.get_upload(upload_id, user_id)
        if record is None:
            raise MediaStorageError(
                "upload not found", safe_message="جلسهٔ بارگذاری یافت نشد."
            )
        if record["status"] != "initiated":
            raise MediaStorageError(
                "upload already finalized", safe_message="بارگذاری پایان‌یافته است."
            )
        name = filename or record["filename"] or "upload"
        try:
            path = self._storage.commit_upload(
                user_id,
                upload_id,
                total_chunks=total_chunks,
                filename=name,
                expected_size=expected_size,
                expected_sha256=expected_sha256,
            )
        except MediaStorageError as exc:
            await self._repo.mark_upload_failed(upload_id, user_id, exc.error_code)
            raise
        relative = str(path.relative_to(self._storage.root))
        await self._repo.mark_upload_committed(upload_id, user_id, relative)
        return await self._repo.get_upload(upload_id, user_id)

    async def abandon_upload(self, user_id: int, upload_id: str) -> None:
        self._storage.remove_upload(user_id, upload_id)
        await self._repo.mark_upload_failed(upload_id, user_id, "abandoned")

    async def list_uploads(self, user_id: int) -> list[dict[str, Any]]:
        return await self._repo.list_user_uploads(user_id)

    # -- admission + consent --------------------------------------------
    def _eligibility(
        self,
        *,
        language: str,
        media_type: str,
        file_size: int,
        duration_seconds: float | None,
        external_transfer_authorized: bool,
    ) -> tuple[list[Any], bool]:
        """Return (local_or_all_candidates, needs_external_consent)."""
        local = eligible_providers(
            self._settings,
            language=language,
            media_type=media_type,
            file_size=file_size,
            duration_seconds=duration_seconds,
            external_transfer_authorized=False,
        )
        if local:
            return local, False
        external = eligible_providers(
            self._settings,
            language=language,
            media_type=media_type,
            file_size=file_size,
            duration_seconds=duration_seconds,
            external_transfer_authorized=external_transfer_authorized,
        )
        return external, True

    async def validate_submission(
        self,
        *,
        user_id: int,
        upload_id: str,
        language: str,
        media_type: str | None = None,
        file_size: int | None = None,
        duration_seconds: float | None = None,
        consent: dict[str, Any],
        title: str = "",
        file_name: str = "",
        output_formats: list[str] | None = None,
        delete_original: bool = False,
    ) -> dict[str, Any]:
        """Validate eligibility and consent; return the normalized job payload."""
        record = await self._repo.get_upload(upload_id, user_id)
        if record is None or record["status"] != "committed":
            raise MediaStorageError(
                "upload not committed", safe_message="فایل بارگذاری نهایی نشده است."
            )
        # Media metadata comes from the server-verified upload record, never the
        # client body (which is never trusted for provider/size decisions).
        media_type = media_type or record["media_type"]
        file_size = file_size if file_size is not None else int(record["total_bytes"])
        lang = normalize_language(language)
        external_transfer = bool(consent.get("external_transfer"))
        authorized_providers = set(consent.get("providers") or [])
        candidates, needs_consent = self._eligibility(
            language=lang,
            media_type=media_type,
            file_size=file_size or record["total_bytes"],
            duration_seconds=duration_seconds,
            external_transfer_authorized=external_transfer
            and bool(authorized_providers & set(self._settings.asr_providers)),
        )
        if not candidates:
            if needs_consent and not external_transfer:
                raise ConsentRequiredError()
            raise ProviderNotConfiguredError()
        if needs_consent and not external_transfer:
            # External providers are the only option and the user has not opted in.
            raise ConsentRequiredError(
                ", ".join(p.name for p in candidates)
            )
        from ..job_service import validate_media_transcription_payload

        payload = validate_media_transcription_payload(
            {
                "upload_id": upload_id,
                "media_type": media_type,
                "language": lang,
                "title": title,
                "file_name": file_name or (record["filename"] or ""),
                "output_formats": output_formats or ["pdf"],
                "duration_seconds": duration_seconds,
                "file_size": file_size or record["total_bytes"],
                "consent_external": external_transfer,
                "consent_providers": sorted(authorized_providers),
                "delete_original": delete_original,
            }
        )
        return payload

    async def submit(
        self,
        *,
        user_id: int,
        upload_id: str,
        payload: dict[str, Any],
        consent: dict[str, Any],
    ) -> dict[str, Any]:
        """Atomically enqueue the job (with credit reservation) and record consent."""
        result = await self._db.enqueue_with_submission(
            user_id=user_id,
            job_type=JOB_TYPE_MEDIA_TRANSCRIPTION,
            submission_kind="media_transcription",
            filename=payload.get("file_name") or "media_transcript.txt",
            payload=payload,
            source="web",
            reserved_seconds=booklet_price_seconds(),
            create_study_pack=True,
            study_pack_source_type="media",
            pack_title=payload.get("title") or "جزوهٔ صوتی",
        )
        authorized = set(consent.get("providers") or [])
        await self._repo.record_consent(
            result.submission_id,
            providers=sorted(authorized),
            external_transfer=bool(consent.get("external_transfer")),
        )
        # Stash the upload reference on the submission for the worker.
        await self._repo.set_submission_provider(
            result.submission_id,
            provider="",
            language=payload.get("language", "fa"),
            media_upload_id=upload_id,
            audio_storage_path=None,
            audio_duration_seconds=payload.get("duration_seconds"),
        )
        return {
            "submission_id": result.submission_id,
            "job_id": result.job_id,
        }
