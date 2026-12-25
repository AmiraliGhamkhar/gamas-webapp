"""Cancellation and expired-lease recovery for :class:`gamas.db_jobs.JobRepository`.

Part of :mod:`gamas.db_jobs`; import public names from there.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from .db_core import _rows, iso
from .db_jobs_model import (
    DEFAULT_CANCELLED_MESSAGE_FA,
    DEFAULT_LEASE_EXPIRED_FAILED_FA,
    DEFAULT_LEASE_EXPIRED_RETRY_FA,
    InvalidJobTransitionError,
    JobNotFoundError,
    JobQueueError,
    JobRecord,
    LeaseLostError,
    SUPPORTED_JOB_TYPES,
    _JOB_COLUMNS,
    _row_to_record,
    compute_backoff_seconds,
    iso_utc_precise,
    normalize_error_code,
    sanitize_safe_error,
    validate_job_transition,
)
from .db_jobs_base import _JobRepositoryBase

logger = logging.getLogger("gamas.db.jobs")


class _JobRecovery(_JobRepositoryBase):
    """Cancellation and expired-lease recovery."""

    async def cancel(
        self,
        job_id: str,
        *,
        user_id: int | None = None,
        allow_running: bool = False,
        worker_id: str | None = None,
        lease_token: str | None = None,
        reason_code: str = "cancelled",
        safe_error_message: str = DEFAULT_CANCELLED_MESSAGE_FA,
        close_submission: bool = False,
    ) -> JobRecord:
        """Cancel a non-terminal job (owner-scoped when ``user_id`` is given)."""
        code = normalize_error_code(reason_code, default="cancelled")
        safe_msg = sanitize_safe_error(safe_error_message, fallback=DEFAULT_CANCELLED_MESSAGE_FA)
        async with self._core._transaction():
            rows = await _rows(
                self._core.db,
                "SELECT user_id, status, worker_id, lease_token FROM jobs WHERE job_id = ?",
                (str(job_id),),
            )
            if not rows:
                raise JobNotFoundError(str(job_id))
            cur = rows[0]
            if user_id is not None and int(cur["user_id"]) != int(user_id):
                raise JobNotFoundError(str(job_id))
            cur_status = str(cur["status"])
            validate_job_transition(cur_status, "cancelled")
            if cur_status == "running":
                if not allow_running:
                    raise InvalidJobTransitionError(
                        cur_status, "cancelled", detail="running job requires allow_running=True"
                    )
                if worker_id is not None and str(cur["worker_id"] or "") != worker_id.strip():
                    raise LeaseLostError(str(job_id), "worker_id mismatch on cancel")
                if lease_token is not None and str(cur["lease_token"] or "") != str(lease_token):
                    raise LeaseLostError(str(job_id), "lease_token mismatch on cancel")

            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            updated = list(
                await self._core.db.execute_fetchall(
                    "UPDATE jobs "
                    "SET status = 'cancelled', "
                    "    stage = 'cancelled', "
                    "    locked_until = NULL, "
                    "    lease_token = NULL, "
                    "    error_code = ?, "
                    "    safe_error_message = ?, "
                    "    updated_at = ?, "
                    "    finished_at = ? "
                    "WHERE job_id = ? AND status = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    (code, safe_msg, now_str, now_str, str(job_id), cur_status),
                )
            )
            if not updated:
                raise LeaseLostError(str(job_id), "status changed concurrently during cancel")
            record = _row_to_record(updated[0])
            if close_submission:
                await self._close_submission_on_terminal_failure_locked(
                    record,
                    now_sec=iso(now_dt),
                    now_str=now_str,
                    submission_error=code,
                    error_kind="cancelled",
                )
                # The release above bubbles the billing state to ``released``;
                # return the row that callers (and the API) should observe.
                refreshed = await _rows(
                    self._core.db,
                    f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ?",
                    (str(job_id),),
                )
                if refreshed:
                    record = _row_to_record(refreshed[0])
        logger.info("durable_job_cancelled job_id=%s prev=%s reason=%s", record.job_id, cur_status, code)
        return record

    async def cancel_unsupported(self) -> list[JobRecord]:
        """Cancel waiting jobs no handler can run, releasing their reservations.

        Rows admitted under an older contract are never claimed, so without this
        they would stay queued with credit locked. Each cancellation is the
        normal single-transaction one. Running jobs are picked up after lease
        recovery returns them to ``retry_wait``.
        """
        types = sorted(SUPPORTED_JOB_TYPES)
        rows = await _rows(
            self._core.read_db,
            "SELECT job_id FROM jobs WHERE status IN ('queued', 'retry_wait') "
            f"AND job_type NOT IN ({','.join('?' for _ in types)})",
            tuple(types),
        )
        cancelled: list[JobRecord] = []
        for row in rows:
            try:
                cancelled.append(
                    await self.cancel(
                        row["job_id"],
                        reason_code="unsupported_job_type",
                        safe_error_message="نوع پردازش درخواستی پشتیبانی نمی‌شود.",
                        close_submission=True,
                    )
                )
            except JobQueueError:
                continue  # another worker retired or removed it first
        return cancelled

    # ----------------------------------------------- expired lease recovery
    async def recover_expired_leases(
        self,
        *,
        base_backoff_seconds: float = 5.0,
        max_backoff_seconds: float = 300.0,
        backoff_factor: float = 2.0,
        limit: int = 100,
    ) -> list[JobRecord]:
        """Requeue or terminally fail running jobs whose lease expired.

        * If ``attempts < max_attempts``: transitions ``running -> retry_wait``
          with bounded exponential backoff (keeping any open billing hold intact
          for the next attempt).
        * If ``attempts >= max_attempts``: transitions ``running -> failed``,
          releases any open billing hold, closes non-terminal linked submission
          (preserving ``partial`` when a transcript already exists), and closes
          any still-processing Study Pack.
        """
        batch = max(1, min(500, int(limit)))
        recovered: list[JobRecord] = []
        async with self._core._transaction():
            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            now_sec = iso(now_dt)
            expired = await _rows(
                self._core.db,
                "SELECT job_id, attempts, max_attempts, lease_token "
                "FROM jobs "
                "WHERE status = 'running' AND locked_until <= ? "
                "ORDER BY locked_until ASC LIMIT ?",
                (now_str, batch),
            )
            for row in expired:
                jid = str(row["job_id"])
                attempts = int(row["attempts"])
                max_attempts = int(row["max_attempts"])
                expected_token = str(row["lease_token"] or "")
                if attempts < max_attempts:
                    delay = compute_backoff_seconds(
                        attempts,
                        base_seconds=base_backoff_seconds,
                        max_seconds=max_backoff_seconds,
                        factor=backoff_factor,
                        jitter_ratio=0.0,
                    )
                    avail_str = iso_utc_precise(now_dt + timedelta(seconds=delay))
                    updated = list(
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
                            "    error_code = 'lease_expired', "
                            "    safe_error_message = ?, "
                            "    updated_at = ? "
                            "WHERE job_id = ? AND status = 'running' "
                            "  AND lease_token = ? AND locked_until <= ? "
                            f"RETURNING {_JOB_COLUMNS}",
                            (
                                avail_str,
                                DEFAULT_LEASE_EXPIRED_RETRY_FA,
                                now_str,
                                jid,
                                expected_token,
                                now_str,
                            ),
                        )
                    )
                    if updated:
                        recovered.append(_row_to_record(updated[0]))
                else:
                    updated = list(
                        await self._core.db.execute_fetchall(
                            "UPDATE jobs "
                            "SET status = 'failed', "
                            "    stage = 'failed', "
                            "    locked_until = NULL, "
                            "    lease_token = NULL, "
                            "    error_code = 'lease_expired', "
                            "    safe_error_message = ?, "
                            "    updated_at = ?, "
                            "    finished_at = ? "
                            "WHERE job_id = ? AND status = 'running' "
                            "  AND lease_token = ? AND locked_until <= ? "
                            f"RETURNING {_JOB_COLUMNS}",
                            (
                                DEFAULT_LEASE_EXPIRED_FAILED_FA,
                                now_str,
                                now_str,
                                jid,
                                expected_token,
                                now_str,
                            ),
                        )
                    )
                    if updated:
                        rec = _row_to_record(updated[0])
                        await self._close_submission_on_terminal_failure_locked(
                            rec,
                            now_sec=now_sec,
                            now_str=now_str,
                            submission_error="worker lease expired after max attempts",
                            error_kind="cancelled",
                        )
                        refreshed = await _rows(
                            self._core.db,
                            f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ?",
                            (jid,),
                        )
                        if refreshed:
                            rec = _row_to_record(refreshed[0])
                        recovered.append(rec)

        if recovered:
            retried = sum(1 for r in recovered if r.status == "retry_wait")
            failed = sum(1 for r in recovered if r.status == "failed")
            logger.warning(
                "durable_job_leases_recovered total=%d retry_wait=%d failed=%d",
                len(recovered),
                retried,
                failed,
            )
        return recovered
