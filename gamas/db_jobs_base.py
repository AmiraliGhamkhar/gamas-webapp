"""Shared state and helpers of :class:`gamas.db_jobs.JobRepository`: the core handle,
the UTC clock, lease-error and terminal-submission helpers, and read queries/maintenance.

Part of :mod:`gamas.db_jobs`; import public names from there.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from datetime import datetime, timedelta, timezone
from typing import Any

from .db_core import _rows
from .db_jobs_model import (
    DURABLE_JOB_STATUSES,
    JobNotFoundError,
    JobRecord,
    LeaseLostError,
    TERMINAL_DURABLE_STATUSES,
    _JOB_COLUMNS,
    _row_to_record,
    iso_utc_precise,
    normalize_idempotency_key,
    parse_iso_utc,
)


class _JobRepositoryBase:
    """Core handle, clock, locked helpers and read queries shared by the job repository slices."""

    def __init__(self, core: Any) -> None:
        self._core = core

    def _now_dt(self) -> datetime:
        now = self._core._now()
        if now.tzinfo is None:
            return now.replace(tzinfo=timezone.utc)
        return now.astimezone(timezone.utc)

    async def _close_submission_on_terminal_failure_locked(
        self,
        record: JobRecord,
        *,
        now_sec: str,
        now_str: str,
        submission_error: str | None = None,
        error_kind: str | None = None,
    ) -> None:
        if record.submission_id is None:
            return
        sub_id = int(record.submission_id)
        err_text = (submission_error or record.safe_error_message or record.error_code or "failed")[:500]
        kind = error_kind or record.error_code or "internal"
        await self._core.db.execute(
            "UPDATE submissions "
            "SET status = CASE WHEN EXISTS ("
            "  SELECT 1 FROM transcriptions t "
            "  WHERE t.submission_id = submissions.submission_id "
            "    AND length(trim(COALESCE(t.text, ''))) > 0"
            ") THEN 'partial' ELSE 'failed' END, "
            "error = COALESCE(error, ?), "
            "error_kind = COALESCE(error_kind, ?), "
            "finished_at = COALESCE(finished_at, ?) "
            "WHERE submission_id = ? AND status IN ('pending', 'processing')",
            (err_text, kind, now_sec, sub_id),
        )
        released = await self._core.db.execute(
            "UPDATE holds "
            "SET released_at = ?, settled = 0, "
            "    release_reason = COALESCE(release_reason, ?) "
            "WHERE submission_id = ? AND released_at IS NULL",
            (now_sec, f"job {record.status}: {record.error_code or 'failed'}"[:200], sub_id),
        )
        if released.rowcount:
            # Exactly-once release, mirrored on the job so reconciliation can
            # never mistake a closed reservation for a live one.
            await self._core.db.execute(
                "UPDATE jobs SET billing_status = 'released', updated_at = ? "
                "WHERE job_id = ? AND billing_status = 'reserved'",
                (now_str, str(record.job_id)),
            )
        await self._core.db.execute(
            "UPDATE study_packs "
            "SET status = 'failed', "
            "    error = CASE WHEN error = '' THEN ? ELSE error END, "
            "    error_kind = COALESCE(error_kind, ?), "
            "    updated_at = ? "
            "WHERE submission_id = ? AND user_id = ? "
            "  AND status = 'processing' AND deleted_at IS NULL",
            (err_text[:500], kind, now_str, sub_id, int(record.user_id)),
        )

    async def _raise_lease_error_locked(
        self,
        job_id: str,
        worker_id: str,
        lease_token: str,
        *,
        target: str | None = None,
    ) -> None:
        rows = await _rows(
            self._core.db,
            "SELECT status, worker_id, lease_token FROM jobs WHERE job_id = ?",
            (job_id,),
        )
        if not rows:
            raise JobNotFoundError(job_id)
        row = rows[0]
        status = str(row["status"])
        if status != "running":
            if target is not None and status in TERMINAL_DURABLE_STATUSES:
                raise LeaseLostError(job_id, f"job is already terminal ({status})")
            raise LeaseLostError(job_id, f"job status is {status!r}, not 'running'")
        if str(row["worker_id"] or "") != worker_id:
            raise LeaseLostError(job_id, "owned by another worker")
        if str(row["lease_token"] or "") != lease_token:
            raise LeaseLostError(job_id, "stale lease token")
        raise LeaseLostError(job_id, "concurrent modification")

    # --------------------------------------------------------------- queries
    async def get(
        self, job_id: str, *, user_id: int | None = None
    ) -> JobRecord | None:
        """Fetch one job by ``job_id`` (owner-scoped when ``user_id`` is given)."""
        if user_id is not None:
            rows = await _rows(
                self._core.read_db,
                f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ? AND user_id = ?",
                (str(job_id), int(user_id)),
            )
        else:
            rows = await _rows(
                self._core.read_db,
                f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ?",
                (str(job_id),),
            )
        return _row_to_record(rows[0]) if rows else None

    async def get_by_idempotency_key(
        self, user_id: int, idempotency_key: str
    ) -> JobRecord | None:
        key = normalize_idempotency_key(idempotency_key)
        if key is None:
            return None
        rows = await _rows(
            self._core.read_db,
            f"SELECT {_JOB_COLUMNS} FROM jobs WHERE user_id = ? AND idempotency_key = ? LIMIT 1",
            (int(user_id), key),
        )
        return _row_to_record(rows[0]) if rows else None

    async def get_by_submission_id(self, submission_id: int) -> JobRecord | None:
        rows = await _rows(
            self._core.read_db,
            f"SELECT {_JOB_COLUMNS} FROM jobs WHERE submission_id = ? "
            "ORDER BY created_at DESC LIMIT 1",
            (int(submission_id),),
        )
        return _row_to_record(rows[0]) if rows else None

    async def list_for_user(
        self,
        user_id: int,
        *,
        statuses: Collection[str] | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[JobRecord]:
        lim = max(1, min(200, int(limit)))
        off = max(0, int(offset))
        params: list[Any] = [int(user_id)]
        status_sql = ""
        if statuses is not None:
            clean = [str(s) for s in statuses if str(s) in DURABLE_JOB_STATUSES]
            if not clean:
                return []
            placeholders = ",".join("?" for _ in clean)
            status_sql = f" AND status IN ({placeholders})"
            params.extend(clean)
        params.extend([lim, off])
        rows = await _rows(
            self._core.read_db,
            f"SELECT {_JOB_COLUMNS} FROM jobs WHERE user_id = ?{status_sql} "
            "ORDER BY created_at DESC, job_id DESC LIMIT ? OFFSET ?",
            tuple(params),
        )
        return [_row_to_record(row) for row in rows]

    async def count_for_user(
        self,
        user_id: int,
        *,
        statuses: Collection[str] | None = None,
    ) -> int:
        params: list[Any] = [int(user_id)]
        status_sql = ""
        if statuses is not None:
            clean = [str(s) for s in statuses if str(s) in DURABLE_JOB_STATUSES]
            if not clean:
                return 0
            placeholders = ",".join("?" for _ in clean)
            status_sql = f" AND status IN ({placeholders})"
            params.extend(clean)
        rows = await _rows(
            self._core.read_db,
            f"SELECT COUNT(*) FROM jobs WHERE user_id = ?{status_sql}",
            tuple(params),
        )
        return int(rows[0][0]) if rows else 0

    async def next_available_at(
        self,
        *,
        job_types: Collection[str] | None = None,
        sources: Collection[str] | None = None,
    ) -> str | None:
        """Earliest ``available_at`` among claimable jobs, for low-overhead sleeping."""
        clauses = ["status IN ('queued', 'retry_wait')", "attempts < max_attempts"]
        params: list[Any] = []
        if job_types is not None:
            clean_types = sorted({str(t).strip().lower() for t in job_types if str(t).strip()})
            if not clean_types:
                return None
            clauses.append(f"job_type IN ({','.join('?' for _ in clean_types)})")
            params.extend(clean_types)
        if sources is not None:
            clean_sources = sorted({str(s).strip().lower() for s in sources if str(s).strip()})
            if not clean_sources:
                return None
            clauses.append(f"source IN ({','.join('?' for _ in clean_sources)})")
            params.extend(clean_sources)
        rows = await _rows(
            self._core.read_db,
            f"SELECT MIN(available_at) FROM jobs WHERE {' AND '.join(clauses)}",
            tuple(params),
        )
        if not rows or rows[0][0] is None:
            return None
        return str(rows[0][0])

    async def queue_stats(self) -> dict[str, Any]:
        """Aggregate counts and expired-lease count (privacy-safe, read-only)."""
        rows = await _rows(
            self._core.read_db,
            "SELECT status, COUNT(*) FROM jobs GROUP BY status",
        )
        by_status = dict.fromkeys(DURABLE_JOB_STATUSES, 0)
        for row in rows:
            st = str(row[0])
            if st in by_status:
                by_status[st] = int(row[1])
        now_str = iso_utc_precise(self._now_dt())
        expired_rows = await _rows(
            self._core.read_db,
            "SELECT COUNT(*) FROM jobs WHERE status = 'running' AND locked_until <= ?",
            (now_str,),
        )
        oldest_rows = await _rows(
            self._core.read_db,
            "SELECT MIN(created_at) FROM jobs WHERE status IN ('queued', 'retry_wait')",
        )
        return {
            "by_status": by_status,
            "queued": by_status["queued"],
            "running": by_status["running"],
            "retry_wait": by_status["retry_wait"],
            "completed": by_status["completed"],
            "failed": by_status["failed"],
            "cancelled": by_status["cancelled"],
            "pending": by_status["queued"] + by_status["retry_wait"],
            "active": by_status["queued"] + by_status["running"] + by_status["retry_wait"],
            "expired_leases": int(expired_rows[0][0]) if expired_rows else 0,
            "oldest_pending_at": str(oldest_rows[0][0]) if oldest_rows and oldest_rows[0][0] else None,
        }

    async def active_snapshot(self, *, limit: int = 100) -> dict[str, dict[str, Any]]:
        """Privacy-safe snapshot of currently running jobs (no user_id or payload)."""
        now_dt = self._now_dt()
        rows = await _rows(
            self._core.read_db,
            "SELECT job_id, submission_id, job_type, source, stage, worker_id, "
            "attempts, max_attempts, progress, started_at, created_at, locked_until, heartbeat_at "
            "FROM jobs WHERE status = 'running' ORDER BY started_at ASC LIMIT ?",
            (max(1, min(500, int(limit))),),
        )
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            anchor_raw = row["started_at"] or row["created_at"]
            try:
                elapsed = max(0.0, (now_dt - parse_iso_utc(str(anchor_raw))).total_seconds())
            except ValueError:
                elapsed = 0.0
            out[str(row["job_id"])] = {
                "submission_id": (
                    int(row["submission_id"]) if row["submission_id"] is not None else None
                ),
                "job_type": str(row["job_type"]),
                "source": str(row["source"]),
                "stage": str(row["stage"]),
                "worker_id": str(row["worker_id"] or ""),
                "attempts": int(row["attempts"]),
                "max_attempts": int(row["max_attempts"]),
                "progress": int(row["progress"]),
                "heartbeat_at": str(row["heartbeat_at"]) if row["heartbeat_at"] else None,
                "locked_until": str(row["locked_until"]) if row["locked_until"] else None,
                "elapsed_seconds": round(elapsed, 3),
            }
        return out

    async def expired_input_paths(self, *, older_than_days: int, batch: int = 500) -> list[str]:
        """Return input paths for old terminal jobs only; active/retryable inputs survive."""
        if older_than_days <= 0:
            return []
        cutoff = iso_utc_precise(self._now_dt() - timedelta(days=int(older_than_days)))
        rows = await _rows(
            self._core.read_db,
            "SELECT status, finished_at, payload FROM jobs ORDER BY finished_at LIMIT 10000",
        )
        candidates: set[str] = set()
        in_use: set[str] = set()
        for row in rows:
            try:
                payload = json.loads(str(row["payload"]))
            except (TypeError, ValueError):
                continue
            path = payload.get("storage_path") if isinstance(payload, dict) else None
            if not isinstance(path, str) or not path:
                continue
            if row["status"] not in ("completed", "failed", "cancelled"):
                in_use.add(path)
            elif row["finished_at"] and str(row["finished_at"]) < cutoff and len(candidates) < max(1, min(500, int(batch))):
                candidates.add(path)
        return sorted(candidates - in_use)

    async def prune_terminal(
        self, *, older_than_days: int, batch: int = 500
    ) -> int:
        """Delete one bounded batch of terminal jobs older than *older_than_days*."""
        if older_than_days <= 0:
            return 0
        cutoff = iso_utc_precise(self._now_dt() - timedelta(days=int(older_than_days)))
        limit = max(1, min(500, int(batch)))
        async with self._core._transaction():
            rows = await _rows(
                self._core.db,
                "SELECT job_id FROM jobs "
                "WHERE status IN ('completed', 'failed', 'cancelled') "
                "  AND finished_at IS NOT NULL AND finished_at < ? "
                "ORDER BY finished_at ASC LIMIT ?",
                (cutoff, limit),
            )
            ids = [str(row[0]) for row in rows]
            if not ids:
                return 0
            placeholders = ",".join("?" for _ in ids)
            cursor = await self._core.db.execute(
                f"DELETE FROM jobs WHERE job_id IN ({placeholders}) "
                "AND status IN ('completed', 'failed', 'cancelled')",
                tuple(ids),
            )
            return max(0, int(cursor.rowcount or 0))
