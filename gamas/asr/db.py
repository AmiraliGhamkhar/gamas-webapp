"""Durable rows for the server-side media transcription workflow.

Tracks resumable uploads, provider attempts (with external job IDs and costs),
durable retained audio, and a shared provider-health view. All rows are
owner-scoped through ``user_id`` and never store provider secrets. Mirrors the
``LibraryRepository`` slice style (delegates to :class:`gamas.db_core` I/O) so it
composes with the existing broker/transaction model unchanged.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from ..db_core import _rows
from ..db_jobs import iso_utc_precise
from .errors import AsrError


class MediaUploadError(AsrError):
    error_code = "media_upload_error"
    transient = False


class AsrRepository:
    """Owner-scoped persistence for uploads, attempts, audio assets and health."""

    def __init__(self, core: Any) -> None:
        # ``core`` is the live ``Database`` (a ``DatabaseCore`` subclass) that
        # owns the connection and transaction context.
        self._core = core

    def _now(self) -> str:
        """Current UTC time from the core clock, in the job queue's fixed format."""
        return iso_utc_precise(self._core._now())

    # -- media uploads -----------------------------------------------------
    async def create_upload(
        self,
        *,
        upload_id: str,
        user_id: int,
        filename: str | None,
        mime_type: str | None,
        media_type: str,
        total_bytes: int,
        chunk_size: int,
        chunk_count: int | None,
        content_sha256: str | None,
        upload_ttl_seconds: int = 86400,
    ) -> dict[str, Any]:
        now = self._core._now()
        created = iso_utc_precise(now)
        expires = iso_utc_precise(now + timedelta(seconds=upload_ttl_seconds))
        await self._core._write(
            "INSERT INTO media_uploads(upload_id, user_id, filename, mime_type, "
            "media_type, total_bytes, chunk_size, chunk_count, received_bytes, "
            "storage_path, status, content_sha256, created_at, expires_at) "
            "VALUES (?,?,?,?,?,?,?,?,0,NULL,'initiated',?,?,?)",
            (
                upload_id,
                user_id,
                filename,
                mime_type,
                media_type,
                int(total_bytes),
                int(chunk_size),
                chunk_count,
                content_sha256,
                created,
                expires,
            ),
        )
        record = await self.get_upload(upload_id, user_id)
        if record is None:
            raise MediaUploadError("upload row missing after insert")
        return record

    async def update_received_bytes(self, upload_id: str, user_id: int, received: int) -> None:
        await self._core._write(
            "UPDATE media_uploads SET received_bytes=? WHERE upload_id=? AND user_id=?",
            (int(received), upload_id, user_id),
        )

    async def get_upload(self, upload_id: str, user_id: int) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            "SELECT upload_id, user_id, filename, mime_type, media_type, "
            "total_bytes, chunk_size, chunk_count, received_bytes, storage_path, "
            "status, content_sha256, created_at, expires_at, committed_at, error "
            "FROM media_uploads WHERE upload_id = ? AND user_id = ?",
            (upload_id, user_id),
        )
        if not rows:
            return None
        keys = (
            "upload_id", "user_id", "filename", "mime_type", "media_type",
            "total_bytes", "chunk_size", "chunk_count", "received_bytes",
            "storage_path", "status", "content_sha256", "created_at",
            "expires_at", "committed_at", "error",
        )
        return dict(zip(keys, rows[0], strict=True))

    async def mark_upload_committed(
        self, upload_id: str, user_id: int, storage_path: str
    ) -> None:
        await self._core._write(
            "UPDATE media_uploads SET status='committed', storage_path=?, "
            "committed_at=?, received_bytes=total_bytes WHERE upload_id=? AND user_id=?",
            (storage_path, self._now(), upload_id, user_id),
        )

    async def mark_upload_failed(self, upload_id: str, user_id: int, error: str) -> None:
        await self._core._write(
            "UPDATE media_uploads SET status='failed', error=? WHERE upload_id=? AND user_id=?",
            (error[:500], upload_id, user_id),
        )

    async def abandon_expired_uploads(self, *, now: datetime | None = None) -> int:
        """Sweep initiated uploads whose TTL elapsed. Returns the count marked."""
        cutoff = iso_utc_precise(now or self._core._now())
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                "UPDATE media_uploads SET status='abandoned' "
                "WHERE status='initiated' AND expires_at IS NOT NULL AND expires_at < ?",
                (cutoff,),
            )
            return max(0, cursor.rowcount)

    async def list_user_uploads(
        self, user_id: int, *, statuses: tuple[str, ...] | None = None
    ) -> list[dict[str, Any]]:
        params: list[Any] = [user_id]
        where = "WHERE user_id = ?"
        if statuses:
            placeholders = ",".join("?" for _ in statuses)
            where += f" AND status IN ({placeholders})"
            params.extend(statuses)
        rows = await _rows(
            self._core.read_db,
            f"SELECT upload_id, media_type, status, filename, created_at, expires_at "
            f"FROM media_uploads {where} ORDER BY created_at DESC LIMIT 50",
            tuple(params),
        )
        keys = ("upload_id", "media_type", "status", "filename", "created_at", "expires_at")
        return [dict(zip(keys, row, strict=True)) for row in rows]

    async def link_upload(self, submission_id: int, upload_id: str, language: str) -> None:
        await self._core._write(
            "UPDATE submissions SET media_upload_id=?, stt_language=? WHERE submission_id=?",
            (upload_id, language, submission_id),
        )

    async def upload_is_submitted(self, upload_id: str, user_id: int) -> bool:
        """True once any job references the upload (its bytes must be kept)."""
        rows = await _rows(
            self._core.read_db,
            "SELECT 1 FROM jobs WHERE user_id = ? "
            "AND job_type IN ('media_transcription', 'document_ingestion') "
            "AND json_extract(payload, '$.upload_id') = ? LIMIT 1",
            (user_id, upload_id),
        )
        return bool(rows)

    # -- transcription attempts ------------------------------------------
    async def create_attempt(
        self,
        *,
        submission_id: int | None,
        user_id: int,
        upload_id: str | None,
        provider: str,
        model: str | None,
        language: str,
        request_id: str,
        estimated_cost_cents: int = 0,
        attempt_index: int = 0,
    ) -> int:
        created = self._now()
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                "INSERT INTO transcription_attempts(submission_id, user_id, upload_id, "
                "provider, model, language, status, request_id, estimated_cost_cents, "
                "created_at, attempt_index, started_at) VALUES (?,?,?,?,?,?,"
                "'selected',?,?,?,?,?)",
                (
                    submission_id,
                    user_id,
                    upload_id,
                    provider,
                    model,
                    language,
                    request_id,
                    int(estimated_cost_cents),
                    created,
                    attempt_index,
                    created,
                ),
            )
        return int(cursor.lastrowid or 0)

    async def update_attempt(
        self,
        attempt_id: int,
        *,
        status: str | None = None,
        external_job_id: str | None = None,
        final_cost_cents: int | None = None,
        error_code: str | None = None,
        safe_error: str | None = None,
        finished: bool = False,
    ) -> None:
        sets: list[str] = []
        params: list[Any] = []
        if status is not None:
            sets.append("status=?")
            params.append(status)
        if external_job_id is not None:
            sets.append("external_job_id=?")
            params.append(external_job_id)
        if final_cost_cents is not None:
            sets.append("final_cost_cents=?")
            params.append(int(final_cost_cents))
        if error_code is not None:
            sets.append("error_code=?")
            params.append(error_code)
        if safe_error is not None:
            sets.append("safe_error=?")
            params.append(safe_error[:500])
        if finished:
            sets.append("finished_at=?")
            params.append(self._now())
        if not sets:
            return
        params.append(attempt_id)
        await self._core._write(
            f"UPDATE transcription_attempts SET {', '.join(sets)} WHERE attempt_id=?",
            tuple(params),
        )

    async def get_attempt(self, attempt_id: int) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            "SELECT attempt_id, submission_id, user_id, upload_id, provider, "
            "model, language, status, external_job_id, request_id, "
            "estimated_cost_cents, final_cost_cents, error_code, safe_error, "
            "started_at, finished_at, attempt_index "
            "FROM transcription_attempts WHERE attempt_id=?",
            (attempt_id,),
        )
        if not rows:
            return None
        keys = (
            "attempt_id", "submission_id", "user_id", "upload_id", "provider",
            "model", "language", "status", "external_job_id", "request_id",
            "estimated_cost_cents", "final_cost_cents", "error_code", "safe_error",
            "started_at", "finished_at", "attempt_index",
        )
        return dict(zip(keys, rows[0], strict=True))

    async def attempts_for_submission(self, submission_id: int) -> list[dict[str, Any]]:
        rows = await _rows(
            self._core.read_db,
            "SELECT attempt_id, provider, model, language, status, external_job_id, "
            "error_code, safe_error, attempt_index, started_at, finished_at "
            "FROM transcription_attempts WHERE submission_id=? ORDER BY attempt_index",
            (submission_id,),
        )
        keys = (
            "attempt_id", "provider", "model", "language", "status",
            "external_job_id", "error_code", "safe_error", "attempt_index",
            "started_at", "finished_at",
        )
        return [dict(zip(keys, row, strict=True)) for row in rows]

    async def set_submission_provider(
        self,
        submission_id: int,
        *,
        provider: str,
        language: str,
        media_upload_id: str | None,
        audio_storage_path: str | None,
        audio_duration_seconds: float | None,
    ) -> None:
        await self._core._write(
            "UPDATE submissions SET stt_provider=?, stt_language=?, "
            "media_upload_id=?, audio_storage_path=?, audio_duration_seconds=? "
            "WHERE submission_id=?",
            (
                provider,
                language,
                media_upload_id,
                audio_storage_path,
                audio_duration_seconds,
                submission_id,
            ),
        )

    async def record_consent(
        self,
        submission_id: int,
        *,
        providers: list[str],
        external_transfer: bool,
        consent_at: str | None = None,
    ) -> None:
        await self._core._write(
            "UPDATE submissions SET consent_external_transfer=?, consent_providers=?, "
            "consent_at=? WHERE submission_id=?",
            (
                1 if external_transfer else 0,
                json.dumps(sorted(set(providers)), ensure_ascii=False),
                consent_at or self._now(),
                submission_id,
            ),
        )

    async def get_consent(self, submission_id: int) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            "SELECT consent_external_transfer, consent_providers, consent_at "
            "FROM submissions WHERE submission_id=?",
            (submission_id,),
        )
        if not rows:
            return None
        flag, providers_json, when = rows[0]
        return {
            "external_transfer": bool(flag),
            "providers": json.loads(providers_json) if providers_json else [],
            "consent_at": when,
        }

    # -- audio assets ------------------------------------------------------
    async def create_audio_asset(
        self,
        *,
        user_id: int,
        submission_id: int | None,
        storage_path: str,
        byte_size: int,
        sha256: str,
        media_type: str | None,
        duration_seconds: float | None,
        retention_days: int = 0,
    ) -> int:
        now = self._core._now()
        created = iso_utc_precise(now)
        expires = (
            None
            if retention_days <= 0
            else iso_utc_precise(now + timedelta(days=retention_days))
        )
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                "INSERT INTO audio_assets(user_id, submission_id, storage_path, "
                "byte_size, sha256, media_type, duration_seconds, retention_policy, "
                "created_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    user_id,
                    submission_id,
                    storage_path,
                    int(byte_size),
                    sha256,
                    media_type,
                    duration_seconds,
                    "indefinite" if retention_days <= 0 else "temporary",
                    created,
                    expires,
                ),
            )
        return int(cursor.lastrowid or 0)

    async def set_audio_asset_file(
        self, asset_id: int, storage_path: str, byte_size: int, sha256: str
    ) -> None:
        await self._core._write(
            "UPDATE audio_assets SET storage_path=?, byte_size=?, sha256=? WHERE asset_id=?",
            (storage_path, byte_size, sha256, asset_id),
        )

    async def get_audio_asset(self, asset_id: int, user_id: int) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            "SELECT asset_id, user_id, submission_id, storage_path, byte_size, "
            "sha256, media_type, duration_seconds, retention_policy, created_at, "
            "expires_at, deleted_at, deleted_by, delete_reason FROM audio_assets "
            "WHERE asset_id=? AND user_id=?",
            (asset_id, user_id),
        )
        if not rows:
            return None
        keys = (
            "asset_id", "user_id", "submission_id", "storage_path", "byte_size",
            "sha256", "media_type", "duration_seconds", "retention_policy",
            "created_at", "expires_at", "deleted_at", "deleted_by", "delete_reason",
        )
        return dict(zip(keys, rows[0], strict=True))

    async def audio_asset_for_submission(self, submission_id: int) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            "SELECT asset_id, user_id, submission_id, storage_path, byte_size, "
            "sha256, media_type, duration_seconds, retention_policy, deleted_at "
            "FROM audio_assets WHERE submission_id=? AND deleted_at IS NULL "
            "ORDER BY asset_id DESC LIMIT 1",
            (submission_id,),
        )
        if not rows:
            return None
        keys = (
            "asset_id", "user_id", "submission_id", "storage_path", "byte_size",
            "sha256", "media_type", "duration_seconds", "retention_policy", "deleted_at",
        )
        return dict(zip(keys, rows[0], strict=True))

    async def mark_audio_deleted(
        self, asset_id: int, *, by_user_id: int | None = None, reason: str | None = None
    ) -> None:
        await self._core._write(
            "UPDATE audio_assets SET deleted_at=?, deleted_by=?, delete_reason=? "
            "WHERE asset_id=?",
            (self._now(), by_user_id, (reason or "")[:200], asset_id),
        )

    async def sweep_expired_audio(self) -> int:
        now = self._now()
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                "UPDATE audio_assets SET deleted_at=? WHERE retention_policy='temporary' "
                "AND expires_at IS NOT NULL AND expires_at < ? AND deleted_at IS NULL",
                (now, now),
            )
            return max(0, cursor.rowcount)

    # -- provider health ---------------------------------------------------
    async def health_record(self, provider: str) -> dict[str, Any]:
        rows = await _rows(
            self._core.read_db,
            "SELECT provider, healthy, consecutive_failures, last_success_at, "
            "last_error_at, last_error_code, updated_at FROM asr_provider_health "
            "WHERE provider=?",
            (provider,),
        )
        if rows:
            keys = (
                "provider", "healthy", "consecutive_failures", "last_success_at",
                "last_error_at", "last_error_code", "updated_at",
            )
            return dict(zip(keys, rows[0], strict=True))
        now = self._now()
        await self._core._write(
            "INSERT OR IGNORE INTO asr_provider_health(provider, healthy, "
            "consecutive_failures, updated_at) VALUES (?,1,0,?)",
            (provider, now),
        )
        return {
            "provider": provider,
            "healthy": 1,
            "consecutive_failures": 0,
            "last_success_at": None,
            "last_error_at": None,
            "last_error_code": None,
            "updated_at": now,
        }

    async def record_provider_success(self, provider: str) -> None:
        now = self._now()
        await self._core._write(
            "INSERT INTO asr_provider_health(provider, healthy, consecutive_failures, "
            "last_success_at, last_error_code, updated_at) VALUES (?,1,0,?,NULL,?) "
            "ON CONFLICT(provider) DO UPDATE SET healthy=1, consecutive_failures=0, "
            "last_success_at=excluded.last_success_at, last_error_code=NULL, "
            "updated_at=excluded.updated_at",
            (provider, now, now),
        )

    async def record_provider_failure(
        self, provider: str, *, error_code: str | None = None
    ) -> None:
        now = self._now()
        await self._core._write(
            "INSERT INTO asr_provider_health(provider, healthy, consecutive_failures, "
            "last_error_at, last_error_code, updated_at) VALUES (?,0,1,?,?,?) "
            "ON CONFLICT(provider) DO UPDATE SET "
            "consecutive_failures=consecutive_failures+1, "
            "last_error_at=excluded.last_error_at, "
            "last_error_code=excluded.last_error_code, updated_at=excluded.updated_at",
            (provider, now, error_code, now),
        )

    async def all_health(self) -> dict[str, dict[str, Any]]:
        rows = await _rows(
            self._core.read_db,
            "SELECT provider, healthy, consecutive_failures, last_error_at, "
            "last_error_code FROM asr_provider_health",
            (),
        )
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            out[row[0]] = {
                "provider": row[0],
                "healthy": bool(row[1]),
                "consecutive_failures": row[2],
                "last_error_at": row[3],
                "last_error_code": row[4],
            }
        return out
