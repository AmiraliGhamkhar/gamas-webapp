"""Job admission for :class:`gamas.db_jobs.JobRepository`: idempotent enqueue (with and
without a submission) and capacity enforcement inside ``BEGIN IMMEDIATE``.

Part of :mod:`gamas.db_jobs`; import public names from there.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from typing import Any

from .db_core import _rows, iso
from .db_jobs_model import (
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_MAX_PAYLOAD_BYTES,
    DEFAULT_QUEUE_FULL_MESSAGE_FA,
    DuplicateJobError,
    EnqueueResult,
    InvalidJobPayloadError,
    MAX_ALLOWED_ATTEMPTS,
    MAX_PRIORITY,
    MIN_PRIORITY,
    PRIORITY_NORMAL,
    QueueCapacityError,
    SUPPORTED_JOB_TYPES,
    UnsupportedJobTypeError,
    UserJobLimitError,
    VALID_JOB_SOURCES,
    _CONTROL_CHAR_RE,
    _JOB_COLUMNS,
    _JOB_TYPE_RE,
    _row_to_record,
    _validate_user_id,
    iso_utc_precise,
    new_durable_job_id,
    normalize_idempotency_key,
    serialize_payload,
)
from .db_jobs_base import _JobRepositoryBase

logger = logging.getLogger("gamas.db.jobs")


class _JobAdmission(_JobRepositoryBase):
    """Idempotent, capacity-checked job admission."""

    # --------------------------------------------------------------- enqueue
    async def enqueue(
        self,
        *,
        user_id: int,
        job_type: str,
        payload: dict[str, Any] | None = None,
        source: str = "web",
        priority: int = PRIORITY_NORMAL,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        available_at: datetime | None = None,
        idempotency_key: str | None = None,
        submission_id: int | None = None,
        job_id: str | None = None,
        max_active_per_user: int | None = None,
        max_queued_global: int | None = None,
        max_active_global: int | None = None,
        max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
        on_duplicate: str = "return",
    ) -> EnqueueResult:
        """Atomically enqueue a durable job with idempotency and capacity checks.

        ``on_duplicate`` controls behavior when ``(user_id, idempotency_key)``
        already exists: ``"return"`` (default) returns the existing job without
        charging capacity; ``"raise"`` raises :class:`DuplicateJobError`.
        """
        uid = _validate_user_id(user_id)
        jtype = str(job_type or "").strip().lower()
        if jtype not in SUPPORTED_JOB_TYPES:
            raise UnsupportedJobTypeError(jtype)
        if not _JOB_TYPE_RE.fullmatch(jtype):
            raise InvalidJobPayloadError(f"invalid job_type: {job_type!r}")
        src = str(source or "web").strip().lower()
        if src not in VALID_JOB_SOURCES:
            raise InvalidJobPayloadError(f"invalid job source: {source!r}")
        if isinstance(priority, bool) or not isinstance(priority, int):
            raise InvalidJobPayloadError("priority must be an integer")
        if priority < MIN_PRIORITY or priority > MAX_PRIORITY:
            raise InvalidJobPayloadError(
                f"priority must be between {MIN_PRIORITY} and {MAX_PRIORITY}"
            )
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int):
            raise InvalidJobPayloadError("max_attempts must be an integer")
        if max_attempts < 1 or max_attempts > MAX_ALLOWED_ATTEMPTS:
            raise InvalidJobPayloadError(
                f"max_attempts must be between 1 and {MAX_ALLOWED_ATTEMPTS}"
            )
        if on_duplicate not in {"return", "raise"}:
            raise ValueError("on_duplicate must be 'return' or 'raise'")

        idem_key = normalize_idempotency_key(idempotency_key)
        payload_json = serialize_payload(payload, max_bytes=max_payload_bytes)
        jid = (
            str(job_id).strip()
            if job_id is not None and str(job_id).strip()
            else new_durable_job_id(submission_id)
        )
        if len(jid) > 128 or _CONTROL_CHAR_RE.search(jid):
            raise InvalidJobPayloadError("invalid job_id")
        sub_id = int(submission_id) if submission_id is not None else None

        try:
            async with self._core._transaction():
                if idem_key is not None:
                    existing_rows = await _rows(
                        self._core.db,
                        f"SELECT {_JOB_COLUMNS} FROM jobs "
                        "WHERE user_id = ? AND idempotency_key = ? LIMIT 1",
                        (uid, idem_key),
                    )
                    if existing_rows:
                        existing = _row_to_record(existing_rows[0])
                        if on_duplicate == "raise":
                            raise DuplicateJobError(existing)
                        return EnqueueResult(job=existing, created=False, deduplicated=True)

                await self._enforce_capacity_locked(
                    uid,
                    max_active_per_user=max_active_per_user,
                    max_queued_global=max_queued_global,
                    max_active_global=max_active_global,
                )

                now_dt = self._now_dt()
                now_str = iso_utc_precise(now_dt)
                avail_str = iso_utc_precise(available_at) if available_at is not None else now_str

                rows = list(
                    await self._core.db.execute_fetchall(
                        "INSERT INTO jobs("
                        "job_id, user_id, submission_id, job_type, source, status, stage, "
                        "payload, priority, attempts, max_attempts, available_at, "
                        "progress, progress_message, idempotency_key, created_at, updated_at"
                        ") VALUES (?, ?, ?, ?, ?, 'queued', 'queued', ?, ?, 0, ?, ?, 0, '', ?, ?, ?) "
                        f"RETURNING {_JOB_COLUMNS}",
                        (
                            jid,
                            uid,
                            sub_id,
                            jtype,
                            src,
                            payload_json,
                            priority,
                            max_attempts,
                            avail_str,
                            idem_key,
                            now_str,
                            now_str,
                        ),
                    )
                )
                record = _row_to_record(rows[0])
        except sqlite3.IntegrityError:
            # Handle race against a concurrent writer with the same idempotency key.
            if idem_key is not None:
                again = await self.get_by_idempotency_key(uid, idem_key)
                if again is not None:
                    if on_duplicate == "raise":
                        raise DuplicateJobError(again) from None
                    return EnqueueResult(job=again, created=False, deduplicated=True)
            raise

        logger.info(
            "durable_job_enqueued job_id=%s job_type=%s source=%s submission=%s priority=%d max_attempts=%d",
            record.job_id,
            record.job_type,
            record.source,
            record.submission_id,
            record.priority,
            record.max_attempts,
        )
        return EnqueueResult(job=record, created=True, deduplicated=False)

    async def enqueue_with_submission(
        self,
        *,
        user_id: int,
        job_type: str,
        submission_kind: str,
        filename: str | None,
        payload: dict[str, Any] | None = None,
        source: str = "web",
        priority: int = PRIORITY_NORMAL,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        available_at: datetime | None = None,
        idempotency_key: str | None = None,
        job_id: str | None = None,
        max_active_per_user: int | None = None,
        max_queued_global: int | None = None,
        max_active_global: int | None = None,
        max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
        pack_title: str | None = None,
        pack_source_type: str | None = None,
        on_duplicate: str = "return",
        reserved_seconds: int = 0,
    ) -> EnqueueResult:
        """Atomically create a ``submissions`` row, optional ``study_packs`` row, and ``jobs`` row.

        Idempotency is checked *before* inserting the submission, so duplicate
        requests never create orphan submissions or Study Packs and never fail
        spuriously when the queue is full.

        When ``reserved_seconds > 0`` the credit reservation is part of the same
        transaction: the balance is checked, the ``holds`` row and its FIFO
        allocations are written, and ``jobs.reserved_seconds``/``billing_status``
        are stamped before the commit. A job therefore can never exist without
        the credits that fund it, and an insufficient balance rolls back the
        submission, the Study Pack and the job together.
        """
        uid = _validate_user_id(user_id)
        jtype = str(job_type or "").strip().lower()
        if jtype not in SUPPORTED_JOB_TYPES:
            raise UnsupportedJobTypeError(jtype)
        if not _JOB_TYPE_RE.fullmatch(jtype):
            raise InvalidJobPayloadError(f"invalid job_type: {job_type!r}")
        src = str(source or "web").strip().lower()
        if src not in VALID_JOB_SOURCES:
            raise InvalidJobPayloadError(f"invalid job source: {source!r}")
        if isinstance(priority, bool) or not isinstance(priority, int) or not (
            MIN_PRIORITY <= priority <= MAX_PRIORITY
        ):
            raise InvalidJobPayloadError(
                f"priority must be an integer between {MIN_PRIORITY} and {MAX_PRIORITY}"
            )
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not (
            1 <= max_attempts <= MAX_ALLOWED_ATTEMPTS
        ):
            raise InvalidJobPayloadError(
                f"max_attempts must be an integer between 1 and {MAX_ALLOWED_ATTEMPTS}"
            )
        if on_duplicate not in {"return", "raise"}:
            raise ValueError("on_duplicate must be 'return' or 'raise'")

        if isinstance(reserved_seconds, bool) or not isinstance(reserved_seconds, int):
            raise InvalidJobPayloadError("reserved_seconds must be an integer")
        if reserved_seconds < 0 or reserved_seconds > 86_400:
            raise InvalidJobPayloadError(
                "reserved_seconds must be between 0 and 86400"
            )
        idem_key = normalize_idempotency_key(idempotency_key)
        base_payload = dict(payload) if payload is not None else {}
        # Validate payload upfront before starting the write transaction.
        serialize_payload(base_payload, max_bytes=max_payload_bytes)
        charge = int(reserved_seconds)

        async with self._core._transaction():
            if idem_key is not None:
                existing_rows = await _rows(
                    self._core.db,
                    f"SELECT {_JOB_COLUMNS} FROM jobs "
                    "WHERE user_id = ? AND idempotency_key = ? LIMIT 1",
                    (uid, idem_key),
                )
                if existing_rows:
                    existing = _row_to_record(existing_rows[0])
                    if on_duplicate == "raise":
                        raise DuplicateJobError(existing)
                    return EnqueueResult(job=existing, created=False, deduplicated=True)

            await self._enforce_capacity_locked(
                uid,
                max_active_per_user=max_active_per_user,
                max_queued_global=max_queued_global,
                max_active_global=max_active_global,
                include_unlinked_submissions=True,
            )

            now_dt = self._now_dt()
            now_sec = iso(now_dt)
            now_str = iso_utc_precise(now_dt)
            avail_str = iso_utc_precise(available_at) if available_at is not None else now_str

            sub_cur = await self._core.db.execute(
                "INSERT INTO submissions(user_id, kind, filename, status, created_at) "
                "VALUES (?, ?, ?, 'pending', ?)",
                (uid, str(submission_kind), filename, now_sec),
            )
            submission_id = int(sub_cur.lastrowid or 0)
            base_payload["submission_id"] = submission_id

            if pack_title is not None:
                clean_title = (pack_title or "").strip()[:200] or "بستهٔ مطالعاتی"
                clean_name = (filename or "").strip()[:255]
                pack_cur = await self._core.db.execute(
                    "INSERT INTO study_packs("
                    "user_id, title, source_type, status, created_at, updated_at, "
                    "submission_id, source_filename"
                    ") VALUES (?, ?, ?, 'processing', ?, ?, ?, ?)",
                    (
                        uid,
                        clean_title,
                        str(pack_source_type or submission_kind or "upload"),
                        now_str,
                        now_str,
                        submission_id,
                        clean_name,
                    ),
                )
                base_payload["pack_id"] = int(pack_cur.lastrowid or 0)

            payload_json = serialize_payload(base_payload, max_bytes=max_payload_bytes)
            jid = (job_id or "").strip() or new_durable_job_id(submission_id)
            billing_status = "none"
            if charge > 0:
                # Raises InsufficientBalanceError/UserBannedError, rolling back
                # the submission and Study Pack inserted above.
                hold_state = await self._core._reserve_locked(
                    uid, submission_id, charge
                )
                if hold_state in {"reserved", "held"}:
                    billing_status = "reserved"
                elif hold_state == "settled":
                    # Idempotent replay of an already settled submission.
                    billing_status = "settled"
            rows = list(
                await self._core.db.execute_fetchall(
                    "INSERT INTO jobs("
                    "job_id, user_id, submission_id, job_type, source, status, stage, "
                    "payload, priority, attempts, max_attempts, available_at, "
                    "progress, progress_message, idempotency_key, created_at, updated_at, "
                    "reserved_seconds, billing_status"
                    ") VALUES (?, ?, ?, ?, ?, 'queued', 'queued', ?, ?, 0, ?, ?, 0, '', "
                    "?, ?, ?, ?, ?) "
                    f"RETURNING {_JOB_COLUMNS}",
                    (
                        jid,
                        uid,
                        submission_id,
                        jtype,
                        src,
                        payload_json,
                        priority,
                        max_attempts,
                        avail_str,
                        idem_key,
                        now_str,
                        now_str,
                        charge if billing_status in {"reserved", "settled"} else 0,
                        billing_status,
                    ),
                )
            )
            record = _row_to_record(rows[0])

        logger.info(
            "durable_job_enqueued job_id=%s job_type=%s source=%s submission=%s priority=%d "
            "max_attempts=%d reserved_seconds=%d billing_status=%s",
            record.job_id,
            record.job_type,
            record.source,
            record.submission_id,
            record.priority,
            record.max_attempts,
            record.reserved_seconds,
            record.billing_status,
        )
        return EnqueueResult(job=record, created=True, deduplicated=False)

    async def _enforce_capacity_locked(
        self,
        user_id: int,
        *,
        max_active_per_user: int | None,
        max_queued_global: int | None,
        max_active_global: int | None,
        include_unlinked_submissions: bool = False,
    ) -> None:
        if max_active_per_user is not None:
            limit = int(max_active_per_user)
            if limit < 1:
                raise ValueError("max_active_per_user must be >= 1")
            rows = await _rows(
                self._core.db,
                "SELECT COUNT(*) FROM jobs "
                "WHERE user_id = ? AND status IN ('queued', 'running', 'retry_wait')",
                (user_id,),
            )
            active_for_user = int(rows[0][0]) if rows else 0
            if include_unlinked_submissions:
                # Also count legacy pending/processing submissions without a jobs row.
                sub_rows = await _rows(
                    self._core.db,
                    "SELECT COUNT(*) FROM submissions s "
                    "WHERE s.user_id = ? AND s.status IN ('pending', 'processing') "
                    "AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.submission_id = s.submission_id)",
                    (user_id,),
                )
                active_for_user += int(sub_rows[0][0]) if sub_rows else 0
            if active_for_user >= limit:
                raise UserJobLimitError(limit=limit, current=active_for_user)

        if max_queued_global is not None:
            limit = int(max_queued_global)
            if limit < 1:
                raise ValueError("max_queued_global must be >= 1")
            rows = await _rows(
                self._core.db,
                "SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'retry_wait')",
            )
            pending_global = int(rows[0][0]) if rows else 0
            if pending_global >= limit:
                raise QueueCapacityError(
                    DEFAULT_QUEUE_FULL_MESSAGE_FA,
                    limit=limit,
                    current=pending_global,
                    scope="global",
                )

        if max_active_global is not None:
            limit = int(max_active_global)
            if limit < 1:
                raise ValueError("max_active_global must be >= 1")
            rows = await _rows(
                self._core.db,
                "SELECT COUNT(*) FROM jobs "
                "WHERE status IN ('queued', 'running', 'retry_wait')",
            )
            active_global = int(rows[0][0]) if rows else 0
            if active_global >= limit:
                raise QueueCapacityError(
                    DEFAULT_QUEUE_FULL_MESSAGE_FA,
                    limit=limit,
                    current=active_global,
                    scope="global_active",
                )
