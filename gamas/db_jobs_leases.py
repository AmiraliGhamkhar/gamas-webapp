"""Worker-side operations for :class:`gamas.db_jobs.JobRepository`: atomic claims,
heartbeats and progress, and lease-fenced complete/retry/fail/shutdown transitions.

Part of :mod:`gamas.db_jobs`; import public names from there.
"""

from __future__ import annotations

import logging
import math
import uuid
from collections.abc import Collection
from datetime import timedelta
from typing import Any

from .db_core import _rows, iso
from .db_jobs_model import (
    DEFAULT_SHUTDOWN_RELEASE_FA,
    JobNotFoundError,
    JobRecord,
    LeaseLostError,
    SUPPORTED_JOB_TYPES,
    _JOB_COLUMNS,
    _row_to_record,
    _validate_lease_seconds,
    _validate_worker_id,
    iso_utc_precise,
    normalize_error_code,
    normalize_progress_message,
    normalize_stage,
    sanitize_safe_error,
    serialize_result_reference,
    validate_job_transition,
)
from .db_jobs_base import _JobRepositoryBase

logger = logging.getLogger("gamas.db.jobs")


class _JobLeases(_JobRepositoryBase):
    """Atomic claims and lease-fenced worker transitions."""

    # ---------------------------------------------------------- atomic claims
    async def claim_next(
        self,
        *,
        worker_id: str,
        lease_seconds: float,
        job_types: Collection[str] | None = None,
        sources: Collection[str] | None = None,
        max_running_per_user: int | None = None,
        max_running_global: int | None = None,
    ) -> JobRecord | None:
        """Atomically claim the next eligible job, returning ``None`` when idle.

        Ordering is ``priority DESC``, fewest currently running jobs for that
        user ``ASC`` (preventing one user's backlog from starving another),
        ``available_at ASC``, ``created_at ASC``, ``rowid ASC``.
        """
        wid = _validate_worker_id(worker_id)
        lease = _validate_lease_seconds(lease_seconds)

        filters: list[str] = [
            "j.status IN ('queued', 'retry_wait')",
            "j.available_at <= ?",
            "j.attempts < j.max_attempts",
        ]
        now_dt = self._now_dt()
        now_str = iso_utc_precise(now_dt)
        lock_str = iso_utc_precise(now_dt + timedelta(seconds=lease))
        token = uuid.uuid4().hex
        filter_params: list[Any] = [now_str]

        allowed_types = set(SUPPORTED_JOB_TYPES)
        if job_types is not None:
            allowed_types.intersection_update(
                str(t).strip().lower() for t in job_types if str(t).strip()
            )
        clean_types = sorted(allowed_types)
        if not clean_types:
            return None
        placeholders = ",".join("?" for _ in clean_types)
        filters.append(f"j.job_type IN ({placeholders})")
        filter_params.extend(clean_types)

        if sources is not None:
            clean_sources = sorted({str(s).strip().lower() for s in sources if str(s).strip()})
            if not clean_sources:
                return None
            placeholders = ",".join("?" for _ in clean_sources)
            filters.append(f"j.source IN ({placeholders})")
            filter_params.extend(clean_sources)

        if max_running_per_user is not None:
            per_user_cap = max(1, int(max_running_per_user))
            filters.append(
                "(SELECT COUNT(*) FROM jobs r "
                "WHERE r.user_id = j.user_id AND r.status = 'running') < ?"
            )
            filter_params.append(per_user_cap)

        where_sql = " AND ".join(filters)
        sql = (
            "WITH candidate AS ("
            "  SELECT j.job_id FROM jobs j "
            f"  WHERE {where_sql} "
            "  ORDER BY "
            "    j.priority DESC, "
            "    (SELECT COUNT(*) FROM jobs r "
            "     WHERE r.user_id = j.user_id AND r.status = 'running') ASC, "
            "    j.available_at ASC, "
            "    j.created_at ASC, "
            "    j.rowid ASC "
            "  LIMIT 1"
            ") "
            "UPDATE jobs "
            "SET status = 'running', "
            "    stage = 'running', "
            "    attempts = attempts + 1, "
            "    worker_id = ?, "
            "    lease_token = ?, "
            "    locked_until = ?, "
            "    heartbeat_at = ?, "
            "    started_at = COALESCE(started_at, ?), "
            "    updated_at = ? "
            "WHERE job_id = (SELECT job_id FROM candidate) "
            "  AND status IN ('queued', 'retry_wait') "
            "  AND available_at <= ? "
            "  AND attempts < max_attempts "
            f"RETURNING {_JOB_COLUMNS}"
        )

        async with self._core._transaction():
            if max_running_global is not None:
                cap = max(1, int(max_running_global))
                cnt_rows = await _rows(
                    self._core.db,
                    "SELECT COUNT(*) FROM jobs WHERE status = 'running'",
                )
                if cnt_rows and int(cnt_rows[0][0]) >= cap:
                    return None
            # Re-read the clock once the write lock is held so timestamps stay monotonic.
            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            lock_str = iso_utc_precise(now_dt + timedelta(seconds=lease))
            filter_params[0] = now_str
            rows = list(
                await self._core.db.execute_fetchall(
                    sql,
                    (
                        *filter_params,
                        wid,
                        token,
                        lock_str,
                        now_str,
                        now_str,
                        now_str,
                        now_str,
                    ),
                )
            )
            if not rows:
                return None
            record = _row_to_record(rows[0])

        logger.info(
            "durable_job_claimed job_id=%s job_type=%s worker=%s attempt=%d/%d",
            record.job_id,
            record.job_type,
            wid,
            record.attempts,
            record.max_attempts,
        )
        return record

    async def claim_specific(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_seconds: float,
        ignore_available_at: bool = False,
    ) -> JobRecord | None:
        """Atomically claim one known ``job_id`` if currently claimable."""
        wid = _validate_worker_id(worker_id)
        lease = _validate_lease_seconds(lease_seconds)
        token = uuid.uuid4().hex
        async with self._core._transaction():
            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            lock_str = iso_utc_precise(now_dt + timedelta(seconds=lease))
            avail_clause = "" if ignore_available_at else "AND available_at <= ? "
            params: list[Any] = [
                wid,
                token,
                lock_str,
                now_str,
                now_str,
                now_str,
                str(job_id),
            ]
            if not ignore_available_at:
                params.append(now_str)
            rows = list(
                await self._core.db.execute_fetchall(
                    "UPDATE jobs "
                    "SET status = 'running', "
                    "    stage = 'running', "
                    "    attempts = attempts + 1, "
                    "    worker_id = ?, "
                    "    lease_token = ?, "
                    "    locked_until = ?, "
                    "    heartbeat_at = ?, "
                    "    started_at = COALESCE(started_at, ?), "
                    "    updated_at = ? "
                    "WHERE job_id = ? "
                    "  AND status IN ('queued', 'retry_wait') "
                    f"  {avail_clause}"
                    "  AND attempts < max_attempts "
                    f"RETURNING {_JOB_COLUMNS}",
                    tuple(params),
                )
            )
            return _row_to_record(rows[0]) if rows else None

    # ------------------------------------------------- lease & progress ops
    async def heartbeat(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
        lease_seconds: float,
        progress: int | None = None,
        stage: str | None = None,
        progress_message: str | None = None,
    ) -> JobRecord:
        """Renew the lease of a running job; fenced by ``(worker_id, lease_token)``."""
        wid = _validate_worker_id(worker_id)
        lease = _validate_lease_seconds(lease_seconds)
        async with self._core._transaction():
            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            lock_str = iso_utc_precise(now_dt + timedelta(seconds=lease))
            updates = ["locked_until = ?", "heartbeat_at = ?", "updated_at = ?"]
            params: list[Any] = [lock_str, now_str, now_str]
            if progress is not None:
                clamped = max(0, min(100, int(progress)))
                updates.append("progress = MAX(progress, ?)")
                params.append(clamped)
            if stage is not None:
                updates.append("stage = ?")
                params.append(normalize_stage(stage))
            if progress_message is not None:
                updates.append("progress_message = ?")
                params.append(normalize_progress_message(progress_message))
            params.extend([str(job_id), wid, str(lease_token)])
            rows = list(
                await self._core.db.execute_fetchall(
                    f"UPDATE jobs SET {', '.join(updates)} "
                    "WHERE job_id = ? AND status = 'running' "
                    "  AND worker_id = ? AND lease_token = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    tuple(params),
                )
            )
            if not rows:
                await self._raise_lease_error_locked(str(job_id), wid, str(lease_token))
            return _row_to_record(rows[0])

    async def assert_lease_active(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
    ) -> None:
        """Raise :class:`LeaseLostError` unless *(worker_id, lease_token)* owns a live lease."""
        wid = _validate_worker_id(worker_id)
        now_str = iso_utc_precise(self._now_dt())
        rows = await _rows(
            self._core.db,
            "SELECT 1 FROM jobs "
            "WHERE job_id = ? AND status = 'running' "
            "  AND worker_id = ? AND lease_token = ? "
            "  AND locked_until > ?",
            (str(job_id), wid, str(lease_token), now_str),
        )
        if not rows:
            raise LeaseLostError(
                str(job_id), "worker lease expired or reassigned"
            )

    async def update_progress(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
        progress: int,
        stage: str | None = None,
        progress_message: str | None = None,
        extend_lease_seconds: float | None = None,
    ) -> JobRecord:
        """Persist monotonic progress (``0..100``) for a running leased job."""
        wid = _validate_worker_id(worker_id)
        clamped = max(0, min(100, int(progress)))
        async with self._core._transaction():
            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            updates = ["progress = MAX(progress, ?)", "heartbeat_at = ?", "updated_at = ?"]
            params: list[Any] = [clamped, now_str, now_str]
            if stage is not None:
                updates.append("stage = ?")
                params.append(normalize_stage(stage))
            if progress_message is not None:
                updates.append("progress_message = ?")
                params.append(normalize_progress_message(progress_message))
            if extend_lease_seconds is not None:
                lease = _validate_lease_seconds(extend_lease_seconds)
                updates.append("locked_until = ?")
                params.append(iso_utc_precise(now_dt + timedelta(seconds=lease)))
            params.extend([str(job_id), wid, str(lease_token)])
            rows = list(
                await self._core.db.execute_fetchall(
                    f"UPDATE jobs SET {', '.join(updates)} "
                    "WHERE job_id = ? AND status = 'running' "
                    "  AND worker_id = ? AND lease_token = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    tuple(params),
                )
            )
            if not rows:
                await self._raise_lease_error_locked(str(job_id), wid, str(lease_token))
            return _row_to_record(rows[0])

    # -------------------------------------------------- transition mutations
    async def complete(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
        result_reference: str | dict[str, Any] | None = None,
        progress_message: str = "",
    ) -> JobRecord:
        """Transition ``running -> completed`` and store ``result_reference``."""
        wid = _validate_worker_id(worker_id)
        ref_str = serialize_result_reference(result_reference)
        msg = normalize_progress_message(progress_message)
        async with self._core._transaction():
            now_str = iso_utc_precise(self._now_dt())
            rows = list(
                await self._core.db.execute_fetchall(
                    "UPDATE jobs "
                    "SET status = 'completed', "
                    "    stage = 'completed', "
                    "    progress = 100, "
                    "    progress_message = CASE WHEN ? <> '' THEN ? ELSE progress_message END, "
                    "    locked_until = NULL, "
                    "    lease_token = NULL, "
                    "    error_code = NULL, "
                    "    safe_error_message = NULL, "
                    "    result_reference = COALESCE(?, result_reference), "
                    "    heartbeat_at = ?, "
                    "    updated_at = ?, "
                    "    finished_at = ? "
                    "WHERE job_id = ? AND status = 'running' "
                    "  AND worker_id = ? AND lease_token = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    (
                        msg,
                        msg,
                        ref_str,
                        now_str,
                        now_str,
                        now_str,
                        str(job_id),
                        wid,
                        str(lease_token),
                    ),
                )
            )
            if not rows:
                await self._raise_lease_error_locked(
                    str(job_id), wid, str(lease_token), target="completed"
                )
            record = _row_to_record(rows[0])
        logger.info(
            "durable_job_completed job_id=%s job_type=%s attempts=%d/%d",
            record.job_id,
            record.job_type,
            record.attempts,
            record.max_attempts,
        )
        return record

    async def schedule_retry(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
        delay_seconds: float,
        error_code: str,
        safe_error_message: str | None = None,
    ) -> JobRecord:
        """Transition ``running -> retry_wait``, or terminal ``failed`` at ``max_attempts``."""
        wid = _validate_worker_id(worker_id)
        delay = max(0.0, float(delay_seconds))
        if not math.isfinite(delay):
            raise ValueError("delay_seconds must be finite")
        code = normalize_error_code(error_code, default="transient_error")
        safe_msg = sanitize_safe_error(safe_error_message)

        async with self._core._transaction():
            current_rows = await _rows(
                self._core.db,
                "SELECT status, worker_id, lease_token, attempts, max_attempts, submission_id "
                "FROM jobs WHERE job_id = ?",
                (str(job_id),),
            )
            if not current_rows:
                raise JobNotFoundError(str(job_id))
            cur = current_rows[0]
            if cur["status"] != "running":
                validate_job_transition(str(cur["status"]), "retry_wait")
                raise LeaseLostError(str(job_id), f"status is {cur['status']!r}")
            if str(cur["worker_id"] or "") != wid or str(cur["lease_token"] or "") != str(lease_token):
                raise LeaseLostError(str(job_id), "worker_id or lease_token mismatch")

            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            attempts = int(cur["attempts"])
            max_attempts = int(cur["max_attempts"])

            if attempts >= max_attempts:
                rows = list(
                    await self._core.db.execute_fetchall(
                        "UPDATE jobs "
                        "SET status = 'failed', "
                        "    stage = 'failed', "
                        "    locked_until = NULL, "
                        "    lease_token = NULL, "
                        "    error_code = ?, "
                        "    safe_error_message = ?, "
                        "    updated_at = ?, "
                        "    finished_at = ? "
                        "WHERE job_id = ? AND status = 'running' "
                        "  AND worker_id = ? AND lease_token = ? "
                        f"RETURNING {_JOB_COLUMNS}",
                        (code, safe_msg, now_str, now_str, str(job_id), wid, str(lease_token)),
                    )
                )
                if not rows:
                    await self._raise_lease_error_locked(str(job_id), wid, str(lease_token))
                record = _row_to_record(rows[0])
                await self._close_submission_on_terminal_failure_locked(
                    record, now_sec=iso(now_dt), now_str=now_str
                )
                refreshed = await _rows(
                    self._core.db,
                    f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ?",
                    (str(job_id),),
                )
                if refreshed:
                    record = _row_to_record(refreshed[0])
                logger.warning(
                    "durable_job_failed_max_attempts job_id=%s job_type=%s attempts=%d/%d error_code=%s",
                    record.job_id,
                    record.job_type,
                    record.attempts,
                    record.max_attempts,
                    code,
                )
                return record

            avail_str = iso_utc_precise(now_dt + timedelta(seconds=delay))
            rows = list(
                await self._core.db.execute_fetchall(
                    "UPDATE jobs "
                    "SET status = 'retry_wait', "
                    "    stage = 'retry_wait', "
                    "    progress = 0, "
                    "    progress_message = '', "
                    "    available_at = ?, "
                    "    locked_until = NULL, "
                    "    lease_token = NULL, "
                    "    worker_id = NULL, "
                    "    error_code = ?, "
                    "    safe_error_message = ?, "
                    "    updated_at = ? "
                    "WHERE job_id = ? AND status = 'running' "
                    "  AND worker_id = ? AND lease_token = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    (avail_str, code, safe_msg, now_str, str(job_id), wid, str(lease_token)),
                )
            )
            if not rows:
                await self._raise_lease_error_locked(str(job_id), wid, str(lease_token))
            record = _row_to_record(rows[0])

        logger.warning(
            "durable_job_retry_scheduled job_id=%s job_type=%s attempt=%d/%d delay_s=%.2f error_code=%s",
            record.job_id,
            record.job_type,
            record.attempts,
            record.max_attempts,
            delay,
            code,
        )
        return record

    async def fail(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
        error_code: str,
        safe_error_message: str | None = None,
        result_reference: str | dict[str, Any] | None = None,
        close_submission: bool = False,
    ) -> JobRecord:
        """Transition ``running -> failed`` (terminal)."""
        wid = _validate_worker_id(worker_id)
        code = normalize_error_code(error_code, default="internal_error")
        safe_msg = sanitize_safe_error(safe_error_message)
        ref_str = serialize_result_reference(result_reference)
        async with self._core._transaction():
            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            rows = list(
                await self._core.db.execute_fetchall(
                    "UPDATE jobs "
                    "SET status = 'failed', "
                    "    stage = 'failed', "
                    "    locked_until = NULL, "
                    "    lease_token = NULL, "
                    "    error_code = ?, "
                    "    safe_error_message = ?, "
                    "    result_reference = COALESCE(?, result_reference), "
                    "    updated_at = ?, "
                    "    finished_at = ? "
                    "WHERE job_id = ? AND status = 'running' "
                    "  AND worker_id = ? AND lease_token = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    (
                        code,
                        safe_msg,
                        ref_str,
                        now_str,
                        now_str,
                        str(job_id),
                        wid,
                        str(lease_token),
                    ),
                )
            )
            if not rows:
                await self._raise_lease_error_locked(
                    str(job_id), wid, str(lease_token), target="failed"
                )
            record = _row_to_record(rows[0])
            if close_submission:
                await self._close_submission_on_terminal_failure_locked(
                    record, now_sec=iso(now_dt), now_str=now_str
                )
                refreshed = await _rows(
                    self._core.db,
                    f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ?",
                    (str(job_id),),
                )
                if refreshed:
                    record = _row_to_record(refreshed[0])
        logger.warning(
            "durable_job_failed job_id=%s job_type=%s attempts=%d/%d error_code=%s",
            record.job_id,
            record.job_type,
            record.attempts,
            record.max_attempts,
            code,
        )
        return record

    async def release_for_shutdown(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
        refund_attempt: bool = True,
        error_code: str = "worker_shutdown",
        safe_error_message: str = DEFAULT_SHUTDOWN_RELEASE_FA,
    ) -> JobRecord:
        """Release a running job cleanly back to ``queued`` on worker shutdown.

        When ``refund_attempt`` is ``False`` and ``attempts >= max_attempts``,
        the job transitions to terminal ``failed`` instead of re-entering an
        unclaimable ``queued`` state.
        """
        wid = _validate_worker_id(worker_id)
        code = normalize_error_code(error_code, default="worker_shutdown")
        safe_msg = sanitize_safe_error(safe_error_message, fallback=DEFAULT_SHUTDOWN_RELEASE_FA)

        async with self._core._transaction():
            current_rows = await _rows(
                self._core.db,
                "SELECT status, worker_id, lease_token, attempts, max_attempts "
                "FROM jobs WHERE job_id = ?",
                (str(job_id),),
            )
            if not current_rows:
                raise JobNotFoundError(str(job_id))
            cur = current_rows[0]
            if cur["status"] != "running":
                validate_job_transition(str(cur["status"]), "queued")
                raise LeaseLostError(str(job_id), f"status is {cur['status']!r}")
            if str(cur["worker_id"] or "") != wid or str(cur["lease_token"] or "") != str(lease_token):
                raise LeaseLostError(str(job_id), "worker_id or lease_token mismatch")

            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            attempts = int(cur["attempts"])
            max_attempts = int(cur["max_attempts"])
            new_attempts = max(0, attempts - 1) if refund_attempt else attempts

            if new_attempts >= max_attempts:
                rows = list(
                    await self._core.db.execute_fetchall(
                        "UPDATE jobs "
                        "SET status = 'failed', "
                        "    stage = 'failed', "
                        "    locked_until = NULL, "
                        "    lease_token = NULL, "
                        "    error_code = ?, "
                        "    safe_error_message = ?, "
                        "    updated_at = ?, "
                        "    finished_at = ? "
                        "WHERE job_id = ? AND status = 'running' "
                        "  AND worker_id = ? AND lease_token = ? "
                        f"RETURNING {_JOB_COLUMNS}",
                        (code, safe_msg, now_str, now_str, str(job_id), wid, str(lease_token)),
                    )
                )
                if not rows:
                    await self._raise_lease_error_locked(str(job_id), wid, str(lease_token))
                record = _row_to_record(rows[0])
                await self._close_submission_on_terminal_failure_locked(
                    record, now_sec=iso(now_dt), now_str=now_str
                )
                refreshed = await _rows(
                    self._core.db,
                    f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ?",
                    (str(job_id),),
                )
                if refreshed:
                    record = _row_to_record(refreshed[0])
                return record

            rows = list(
                await self._core.db.execute_fetchall(
                    "UPDATE jobs "
                    "SET status = 'queued', "
                    "    stage = 'queued', "
                    "    progress = 0, "
                    "    progress_message = '', "
                    "    attempts = ?, "
                    "    available_at = ?, "
                    "    locked_until = NULL, "
                    "    lease_token = NULL, "
                    "    worker_id = NULL, "
                    "    error_code = ?, "
                    "    safe_error_message = ?, "
                    "    updated_at = ? "
                    "WHERE job_id = ? AND status = 'running' "
                    "  AND worker_id = ? AND lease_token = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    (
                        new_attempts,
                        now_str,
                        code,
                        safe_msg,
                        now_str,
                        str(job_id),
                        wid,
                        str(lease_token),
                    ),
                )
            )
            if not rows:
                await self._raise_lease_error_locked(str(job_id), wid, str(lease_token))
            record = _row_to_record(rows[0])

        logger.info(
            "durable_job_released_for_shutdown job_id=%s attempts=%d/%d",
            record.job_id,
            record.attempts,
            record.max_attempts,
        )
        return record
