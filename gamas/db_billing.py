"""Append-only second-granularity ledger, FIFO credit lots, and hold lifecycle (SRP / B1–B9)."""

from __future__ import annotations

from datetime import timedelta
import logging
import sqlite3
from typing import Any

import aiosqlite

from .credits import signed_seconds_to_credits
from .metrics import METRICS
from .db_core import InsufficientBalanceError, UserBannedError, _rows, iso

logger = logging.getLogger("gamas.db.billing")


class BillingRepository:
    """Single-responsibility persistence slice for billing ledger, lots, and holds."""

    def __init__(self, core: Any) -> None:
        """Bind this slice to the shared core and its siblings.

        The core supplies the connection, the ``BEGIN IMMEDIATE``
        transaction, the write lock and the clock; sibling repositories
        are injected so this module never reaches for the composed
        facade.
        """
        self._core = core

    async def _credit_lots(
        self,
        user_id: int,
        at: str,
        before_id: int | None = None,
        *,
        conn: aiosqlite.Connection | None = None,
    ) -> list[sqlite3.Row]:
        handle = conn if conn is not None else self._core.db
        return await _rows(
            handle,
            "SELECT l.id, l.seconds "
            "- COALESCE((SELECT SUM(a.seconds) FROM debit_allocations a "
            "WHERE a.credit_id = l.id), 0) "
            "- COALESCE((SELECT SUM(a.seconds) FROM hold_allocations a "
            "JOIN holds h ON h.submission_id = a.submission_id "
            "WHERE a.credit_id = l.id AND h.released_at IS NULL), 0) AS remaining "
            "FROM ledger l WHERE l.user_id = ? AND l.kind = 'credit' "
            "AND julianday(l.created_at) <= julianday(?) "
            "AND (l.expires_at IS NULL OR julianday(l.expires_at) > julianday(?)) "
            "AND (? IS NULL OR l.id < ?) "
            "ORDER BY l.expires_at IS NULL, julianday(l.expires_at), l.id",
            (user_id, at, at, before_id, before_id),
        )

    async def _backfill_failed_transcript_status_locked(self) -> None:
        """Upgrade old failed rows when their non-empty transcript was saved."""
        if await _rows(
            self._core.db,
            "SELECT 1 FROM billing_migrations WHERE name = 'failed_transcript_partial_v1'",
        ):
            return
        await self._core.db.execute(
            "UPDATE submissions SET status = 'partial' "
            "WHERE status = 'failed' AND EXISTS ("
            "SELECT 1 FROM transcriptions t "
            "WHERE t.submission_id = submissions.submission_id "
            "AND length(trim(COALESCE(t.text, ''))) > 0)"
        )
        await self._core.db.execute(
            "INSERT INTO billing_migrations(name) VALUES ('failed_transcript_partial_v1')"
        )

    async def _backfill_allocations(self) -> None:
        """Replay legacy usage once, without ever charging future purchases."""
        async with self._core._transaction():
            if await _rows(
                self._core.db,
                "SELECT 1 FROM billing_migrations WHERE name = 'credit_lots_v1'",
            ):
                await self._backfill_failed_transcript_status_locked()
                return
            events = await _rows(
                self._core.db,
                "SELECT l.id, l.user_id, l.seconds, COALESCE("
                "(SELECT h.created_at FROM holds h WHERE l.note = "
                "'submission:' || h.submission_id AND h.settled = 1), l.created_at) "
                "AS created_at, 'debit' AS kind FROM ledger l WHERE l.kind = 'debit' "
                "AND NOT EXISTS (SELECT 1 FROM debit_allocations a WHERE a.debit_id = l.id) "
                "UNION ALL "
                "SELECT submission_id, user_id, seconds, created_at, 'hold' "
                "FROM holds WHERE released_at IS NULL ORDER BY created_at, id",
            )
            for event in events:
                remaining = int(event["seconds"])
                for credit_id, available in await self._credit_lots(
                    event["user_id"],
                    event["created_at"],
                    event["id"] if event["kind"] == "debit" else None,
                ):
                    used = min(remaining, max(0, available))
                    if used:
                        table, key = (
                            ("debit_allocations", "debit_id")
                            if event["kind"] == "debit"
                            else ("hold_allocations", "submission_id")
                        )
                        await self._core.db.execute(
                            f"INSERT INTO {table}({key}, credit_id, seconds) VALUES (?, ?, ?)",
                            (event["id"], credit_id, used),
                        )
                        remaining -= used
                    if not remaining:
                        break
                if remaining:
                    logger.warning(
                        "legacy billing event has %s unallocated seconds: %s %s",
                        remaining,
                        event["kind"],
                        event["id"],
                    )
            await self._core.db.execute(
                "UPDATE submissions SET delivered_at = COALESCE("
                "(SELECT released_at FROM holds WHERE holds.submission_id = "
                "submissions.submission_id AND settled = 1), finished_at) "
                "WHERE status = 'done' OR submission_id IN "
                "(SELECT submission_id FROM holds WHERE settled = 1)"
            )
            await self._core.db.execute(
                "INSERT INTO billing_migrations(name) VALUES ('credit_lots_v1')"
            )
            await self._backfill_failed_transcript_status_locked()

    async def _refresh_balance_locked(self, user_id: int) -> int:
        """Recompute the cache from authoritative allocations inside the current write."""
        now = iso(self._core._now())
        exists = await _rows(self._core.db, "SELECT 1 FROM users WHERE telegram_id=?", (int(user_id),))
        if not exists:
            await self._core.db.execute("DELETE FROM balance_dirty WHERE user_id=?", (int(user_id),))
            return 0
        balance = await self._available_seconds_locked(int(user_id))
        # Credits can begin in the future or expire without a database write.
        transitions = await _rows(
            self._core.db,
            "SELECT moment FROM (SELECT created_at AS moment FROM ledger WHERE user_id=? AND kind='credit' "
            "UNION ALL SELECT expires_at AS moment FROM ledger WHERE user_id=? AND kind='credit' AND expires_at IS NOT NULL) "
            "WHERE julianday(moment) > julianday(?) ORDER BY julianday(moment) LIMIT 1",
            (int(user_id), int(user_id), now),
        )
        next_transition = transitions[0][0] if transitions else None
        await self._core.db.execute(
            "INSERT INTO user_balances(user_id,available_seconds,updated_at,next_transition) VALUES(?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET available_seconds=excluded.available_seconds, "
            "updated_at=excluded.updated_at,next_transition=excluded.next_transition",
            (int(user_id), balance, now, next_transition),
        )
        await self._core.db.execute("DELETE FROM balance_dirty WHERE user_id=?", (int(user_id),))
        return balance

    async def _flush_balance_dirty_locked(self, limit: int | None = None) -> int:
        sql = "SELECT user_id FROM balance_dirty ORDER BY user_id"
        params: tuple[Any, ...] = ()
        if limit is not None:
            sql += " LIMIT ?"
            params = (int(limit),)
        rows = await _rows(self._core.db, sql, params)
        for row in rows:
            await self._refresh_balance_locked(int(row[0]))
        return len(rows)

    async def _backfill_user_balances(self) -> None:
        """Resume a chunked, idempotent migration before serving balance reads."""
        while True:
            async with self._core._transaction():
                state = (await _rows(self._core.db, "SELECT last_user_id,done FROM balance_backfill_state WHERE id=1"))[0]
                if state[1]:
                    break
                if state[0] is None:
                    rows = await _rows(self._core.db, "SELECT telegram_id FROM users ORDER BY telegram_id LIMIT 500")
                else:
                    rows = await _rows(self._core.db, "SELECT telegram_id FROM users WHERE telegram_id > ? ORDER BY telegram_id LIMIT 500", (state[0],))
                for row in rows:
                    await self._refresh_balance_locked(int(row[0]))
                last_id = int(rows[-1][0]) if rows else state[0]
                await self._core.db.execute("UPDATE balance_backfill_state SET last_user_id=?, done=? WHERE id=1", (last_id, int(len(rows) < 500)))
        # An offline importer or interrupted migration can leave dirty markers.
        while True:
            async with self._core._transaction():
                count = await self._flush_balance_dirty_locked(500)
            if count < 500:
                break

    async def _check_user_balances(self) -> None:
        async with self._core._transaction():
            rows = await _rows(self._core.db, "SELECT telegram_id FROM users ORDER BY telegram_id LIMIT 20")
            for row in rows:
                user_id = int(row[0])
                cached = await _rows(self._core.db, "SELECT available_seconds FROM user_balances WHERE user_id=?", (user_id,))
                actual = await self._available_seconds_locked(user_id)
                if not cached or int(cached[0][0]) != actual:
                    logger.warning("balance cache mismatch user=%s", user_id)
                    METRICS.record_balance_repair()
                    await self._refresh_balance_locked(user_id)

    async def active_credit_expiry(self, user_id: int) -> str | None:
        """Earliest unpaid-out credit lot expiry for ``user_id`` (or None).

        A lot counts as live when it still has credit remaining after whatever
        has been debited against it.
        """
        rows = await _rows(
            self._core.read_db,
            """
            SELECT MIN(l.expires_at) AS expires_at
            FROM ledger l
            WHERE l.user_id = ? AND l.kind = 'credit'
              AND l.expires_at IS NOT NULL
              AND julianday(l.expires_at) > julianday(?)
              AND l.seconds > COALESCE(
                  (SELECT SUM(d.seconds) FROM debit_allocations d
                   WHERE d.credit_id = l.id),
                  0
              )
            """,
            (int(user_id), iso(self._core._now())),
        )
        if not rows:
            return None
        return rows[0][0]

    async def available_seconds(self, user_id: int) -> int:
        if not self._core._balances_ready:
            if self._core._read_db is not None:
                return sum(max(0, int(row[1])) for row in await self._credit_lots(user_id, iso(self._core._now()), conn=self._core._read_db))
            async with self._core._write_lock:
                return await self._available_seconds_locked(user_id)
        rows = await _rows(
            self._core.read_db,
            "SELECT available_seconds FROM user_balances b WHERE b.user_id=? "
            "AND julianday(b.updated_at) <= julianday(?) "
            "AND (b.next_transition IS NULL OR julianday(b.next_transition) > julianday(?)) "
            "AND NOT EXISTS (SELECT 1 FROM balance_dirty d WHERE d.user_id=b.user_id)",
            (int(user_id), iso(self._core._now()), iso(self._core._now())),
        )
        if rows:
            return int(rows[0][0])
        async with self._core._transaction():
            return await self._refresh_balance_locked(int(user_id))

    async def grant_free_plan_once(self, user_id: int, seconds: int) -> bool:
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                "INSERT INTO ledger(user_id, seconds, kind, note, created_at) "
                "SELECT ?, ?, 'credit', 'free_plan', ? "
                "WHERE NOT EXISTS ("
                "  SELECT 1 FROM ledger WHERE user_id = ? AND note = 'free_plan'"
                ")",
                (user_id, seconds, iso(self._core._now()), user_id),
            )
            return cursor.rowcount > 0

    async def _add_credit_locked(
        self,
        user_id: int,
        seconds: int,
        *,
        note: str,
        validity_days: int | None = None,
    ) -> int:
        """Insert one credit lot inside the caller's transaction.

        This is the single way a credit lot is created; callers that already hold
        a transaction (a redemption, for instance) use this instead of
        :meth:`add_credit`, which would try to open a nested ``BEGIN IMMEDIATE``.
        The insert is what marks the balance cache dirty, so the caller's commit
        also refreshes ``available_seconds``. Returns the new ``ledger.id``.
        """
        now_dt = self._core._now()
        expires = (
            iso(now_dt + timedelta(days=validity_days)) if validity_days else None
        )
        cursor = await self._core.db.execute(
            "INSERT INTO ledger(user_id, seconds, kind, note, expires_at, created_at) "
            "VALUES (?, ?, 'credit', ?, ?, ?)",
            (int(user_id), int(seconds), note, expires, iso(now_dt)),
        )
        return int(cursor.lastrowid or 0)

    async def add_credit(
        self,
        user_id: int,
        seconds: int,
        *,
        note: str,
        validity_days: int | None = None,
        admin_id: int | None = None,
    ) -> None:
        now = iso(self._core._now())
        async with self._core._transaction():
            await self._add_credit_locked(
                user_id,
                seconds,
                note=note,
                validity_days=validity_days,
            )
            if admin_id is not None:
                await self._core.db.execute(
                    "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                    "VALUES (?, 'grant_credit', ?, ?, ?)",
                    (admin_id, note, user_id, now),
                )

    async def reserve(self, user_id: int, submission_id: int, seconds: int) -> None:
        """Reserve *seconds* for *submission_id*.

        The whole check-and-hold runs inside one ``BEGIN IMMEDIATE``
        transaction, so two concurrent admissions for the same balance can
        never both succeed. Callers that already hold the write lock (atomic
        job admission) use :meth:`_reserve_locked` instead.
        """
        if seconds <= 0:
            raise ValueError("reservation must be positive")
        async with self._core._transaction():
            await self._reserve_locked(user_id, submission_id, seconds)

    async def _reserve_locked(
        self,
        user_id: int,
        submission_id: int,
        seconds: int,
    ) -> str:
        """Reservation body shared by :meth:`reserve` and atomic admission.

        An existing hold is always checked first, so a replayed admission or a
        worker re-running settlement never looks like a fresh charge. Returns
        ``"reserved"``, ``"held"`` (reused open hold), ``"settled"`` (already
        charged), ``"unlimited"`` (never billed) or ``"none"`` when *seconds*
        is zero. Must run inside a write transaction.
        """
        if seconds < 0:
            raise ValueError("reservation must be positive")
        rows = await _rows(
            self._core.db,
            "SELECT is_unlimited, banned FROM users WHERE telegram_id = ?",
            (user_id,),
        )
        if rows and rows[0][1]:
            raise UserBannedError("⛔ دسترسی شما به ربات مسدود شده است.")
        owner = await _rows(
            self._core.db,
            "SELECT 1 FROM submissions WHERE submission_id = ? AND user_id = ?",
            (submission_id, user_id),
        )
        if not owner:
            raise ValueError("submission does not belong to user")
        retired = await _rows(
            self._core.db,
            "SELECT settled, release_reason FROM retired_holds WHERE submission_id = ?",
            (submission_id,),
        )
        if retired:
            if int(retired[0][0] or 0) == 1:
                return "settled"
            if str(retired[0][1] or "") == "unlimited user":
                return "unlimited"
            raise ValueError("submission already has a retired hold")
        existing = await _rows(
            self._core.db,
            "SELECT user_id, seconds, released_at, settled, release_reason "
            "FROM holds WHERE submission_id = ?",
            (submission_id,),
        )
        if existing:
            hold_uid, hold_seconds, released_at, settled, release_reason = existing[0]
            if int(hold_uid) != int(user_id):
                raise ValueError("submission hold does not belong to user")
            if int(settled or 0) == 1:
                return "settled"
            if released_at is None:
                if int(hold_seconds) >= int(seconds):
                    return "held"
                raise ValueError("submission hold is smaller than the tariff")
            if str(release_reason or "") == "unlimited user":
                return "unlimited"
            raise ValueError("submission hold was already released")
        if rows and rows[0][0]:
            return "unlimited"
        if seconds == 0:
            return "none"
        available = await self._available_seconds_locked(user_id)
        if available < seconds:
            raise InsufficientBalanceError(available, seconds)
        now = iso(self._core._now())
        await self._core.db.execute(
            "INSERT INTO holds(submission_id, user_id, seconds, created_at) "
            "VALUES (?, ?, ?, ?)",
            (submission_id, user_id, seconds, now),
        )
        remaining = int(seconds)
        for credit_id, lot_available in await self._credit_lots(user_id, now):
            used = min(remaining, max(0, lot_available))
            if used:
                await self._core.db.execute(
                    "INSERT INTO hold_allocations(submission_id, credit_id, seconds) "
                    "VALUES (?, ?, ?)",
                    (submission_id, credit_id, used),
                )
                remaining -= used
            if not remaining:
                break
        if remaining:
            raise InsufficientBalanceError(seconds - remaining, seconds)
        return "reserved"

    async def ensure_reservation(
        self,
        user_id: int,
        submission_id: int,
        seconds: int,
        *,
        allow_failed: bool = False,
    ) -> str:
        """Reserve *seconds* for a submission, topping up an open hold if needed.

        Admission reserves a *server estimate*; the worker may then measure a
        larger real cost (for example, a recording longer than the client estimate). In that
        case the open hold is increased by the difference instead of failing the
        job it was admitted for, and the extra seconds are allocated from the
        same FIFO credit lots. A top-up that cannot be covered raises
        :class:`InsufficientBalanceError` and changes nothing. Returns the same
        states as :meth:`_reserve_locked`.
        """
        if seconds <= 0:
            raise ValueError("reservation must be positive")
        async with self._core._transaction():
            existing = await _rows(
                self._core.db,
                "SELECT seconds, released_at, settled FROM holds "
                "WHERE submission_id = ?",
                (int(submission_id),),
            )
            if not existing or existing[0][1] is not None:
                # No open hold: a first reservation, or a replay that must see
                # the settled/unlimited/refused state from ``_reserve_locked``.
                return await self._reserve_locked(
                    int(user_id), int(submission_id), int(seconds)
                )
            if allow_failed:
                # A bot job that already settled its charge and later failed
                # during booklet delivery may retry the work; it must not be
                # charged twice. Only a new hold is refused, not the work.
                failed = await _rows(
                    self._core.db,
                    "SELECT 1 FROM ledger WHERE kind = 'debit' AND submission_id = ?",
                    (int(submission_id),),
                )
                if failed:
                    return "settled"
            held = int(existing[0][0])
            if held >= int(seconds):
                return "held"
            now = iso(self._core._now())
            shortfall = int(seconds) - held
            available = await self._available_seconds_locked(int(user_id))
            if available < shortfall:
                raise InsufficientBalanceError(available, shortfall)
            remaining = shortfall
            for credit_id, lot_available in await self._credit_lots(
                int(user_id), now
            ):
                used = min(remaining, max(0, lot_available))
                if used:
                    cursor = await self._core.db.execute(
                        "UPDATE hold_allocations SET seconds = seconds + ? "
                        "WHERE submission_id = ? AND credit_id = ?",
                        (used, int(submission_id), int(credit_id)),
                    )
                    if not cursor.rowcount:
                        await self._core.db.execute(
                            "INSERT INTO hold_allocations(submission_id, credit_id, seconds) "
                            "VALUES (?, ?, ?)",
                            (int(submission_id), int(credit_id), used),
                        )
                    remaining -= used
                if not remaining:
                    break
            if remaining:
                raise InsufficientBalanceError(int(seconds) - remaining, int(seconds))
            await self._core.db.execute(
                "UPDATE holds SET seconds = ? WHERE submission_id = ? AND released_at IS NULL",
                (int(seconds), int(submission_id)),
            )
            return "held"

    async def ensure_submission_hold(
        self, user_id: int, submission_id: int, seconds: int
    ) -> str:
        """Idempotently ensure one active/settled hold exists for *submission_id*.

        Used by retryable durable jobs so re-executed attempts reuse an open
        hold (``"held"``) or respect an already-settled debit (``"settled"``)
        instead of hitting the ``UNIQUE(submission_id)`` constraint or double
        charging the user. Returns ``"reserved"``, ``"held"``, ``"settled"``,
        or ``"unlimited"``.
        """
        if seconds <= 0:
            raise ValueError("reservation must be positive")
        async with self._core._transaction():
            return await self._reserve_locked(user_id, submission_id, seconds)

    async def _available_seconds_locked(self, user_id: int) -> int:
        return sum(
            max(0, int(row[1]))
            for row in await self._credit_lots(user_id, iso(self._core._now()))
        )

    async def settle_hold(self, submission_id: int, measured_seconds: int) -> None:
        """Settle one open reservation into a measured debit, exactly once.

        The measurement is clamped to what was reserved, the debit is allocated
        to the same credit lots the hold used, and the hold is closed in the
        same transaction. A hold that is already released or settled is a
        no-op, so a worker retrying settlement can never double-charge; the
        durable ``jobs.billing_status`` is finalised here as well, which is what
        makes crash recovery able to tell a settled job from a lost one.
        """
        async with self._core._transaction():
            now = iso(self._core._now())
            status = await self._settle_hold_locked(submission_id, measured_seconds, now)
            if status == "none":
                await self._core.db.execute(
                    "UPDATE submissions SET delivered_at = COALESCE(delivered_at, ?) "
                    "WHERE submission_id = ? AND NOT EXISTS "
                    "(SELECT 1 FROM holds WHERE submission_id = ? "
                    "AND COALESCE(release_reason, '') != 'unlimited user') "
                    "AND NOT EXISTS (SELECT 1 FROM retired_holds WHERE submission_id = ? "
                    "AND COALESCE(release_reason, '') != 'unlimited user')",
                    (now, submission_id, submission_id, submission_id),
                )
                return

    async def settle_hold_for_job(
        self,
        submission_id: int,
        measured_seconds: int,
        *,
        job_id: str,
        worker_id: str,
        lease_token: str,
    ) -> str:
        """Atomically verify the worker's active lease and settle the job's hold.

        Prevents a split-brain or lease-expired worker from charging a user's
        credits after another worker recovered, reassigned, or failed the job.
        """
        from .db_jobs import LeaseLostError, iso_utc_precise

        async with self._core._transaction():
            now_dt = self._core._now()
            now_str = iso_utc_precise(now_dt)
            lease_rows = await _rows(
                self._core.db,
                "SELECT 1 FROM jobs "
                "WHERE job_id = ? AND status = 'running' "
                "  AND worker_id = ? AND lease_token = ? "
                "  AND locked_until > ?",
                (str(job_id), str(worker_id).strip(), str(lease_token), now_str),
            )
            if not lease_rows:
                raise LeaseLostError(
                    str(job_id), "worker lease expired or reassigned before settlement"
                )
            now = iso(now_dt)
            return await self._settle_hold_locked(submission_id, measured_seconds, now)

    async def _settle_hold_locked(
        self, submission_id: int, measured_seconds: int, now: str
    ) -> str:
        """Settlement body; returns ``settled``, ``unlimited`` or ``none``."""
        rows = await _rows(
            self._core.db,
            "SELECT h.user_id, h.seconds, u.is_unlimited FROM holds h "
            "JOIN users u ON u.telegram_id = h.user_id "
            "WHERE h.submission_id = ? AND h.released_at IS NULL",
            (submission_id,),
        )
        if not rows:
            return "none"
        user_id, reserved, unlimited = rows[0]
        if not unlimited:
            allocations = await _rows(
                self._core.db,
                "SELECT a.credit_id, a.seconds FROM hold_allocations a "
                "JOIN ledger l ON l.id = a.credit_id WHERE a.submission_id = ? "
                "ORDER BY l.expires_at IS NULL, julianday(l.expires_at), l.id",
                (submission_id,),
            )
            charge = max(0, min(int(measured_seconds), reserved))
            charge = min(charge, sum(row[1] for row in allocations))
            cursor = await self._core.db.execute(
                "INSERT INTO ledger(user_id, seconds, kind, note, created_at, submission_id) "
                "VALUES (?, ?, 'debit', ?, ?, ?)",
                (user_id, charge, f"submission:{submission_id}", now, submission_id),
            )
            debit_id = int(cursor.lastrowid or 0)
            remaining = charge
            for credit_id, seconds in allocations:
                used = min(remaining, seconds)
                if used:
                    await self._core.db.execute(
                        "INSERT INTO debit_allocations(debit_id, credit_id, seconds) "
                        "VALUES (?, ?, ?)",
                        (debit_id, credit_id, used),
                    )
                    remaining -= used
        await self._core.db.execute(
            "UPDATE holds SET released_at = ?, settled = ?, release_reason = ? "
            "WHERE submission_id = ? AND released_at IS NULL",
            (
                now,
                int(not unlimited),
                "unlimited user" if unlimited else None,
                submission_id,
            ),
        )
        await self._core.db.execute(
            "UPDATE submissions SET delivered_at = COALESCE(delivered_at, ?) "
            "WHERE submission_id = ?",
            (now, submission_id),
        )
        await self._link_job_billing_locked(
            submission_id,
            "released" if unlimited else "settled",
            now=now,
        )
        return "unlimited" if unlimited else "settled"

    async def _link_job_billing_locked(
        self, submission_id: int, status: str, *, now: str
    ) -> None:
        """Keep the owning durable job's billing state in step with the hold.

        Only ``reserved`` jobs move here: a job that never priced a reservation
        (unlimited users, media jobs) keeps ``billing_status = 'none'``, and a
        job already finalised keeps its first terminal state, so a replayed
        settlement or release is a no-op.
        """
        await self._core.db.execute(
            "UPDATE jobs SET billing_status = ?, updated_at = ? "
            "WHERE submission_id = ? AND billing_status = 'reserved'",
            (str(status), now, int(submission_id)),
        )

    async def release_hold(self, submission_id: int, reason: str) -> bool:
        """Release an open reservation without charging it (exactly once).

        Returns ``False`` for an already released/settled hold, which makes a
        replayed cancellation or failure path a no-op instead of a second
        refund. The owning durable job's ``billing_status`` follows in the same
        transaction.
        """
        async with self._core._transaction():
            now = iso(self._core._now())
            cursor = await self._core.db.execute(
                "UPDATE holds SET released_at = ?, settled = 0, release_reason = ? "
                "WHERE submission_id = ? AND released_at IS NULL",
                (now, reason[:200], submission_id),
            )
            released = bool(cursor.rowcount)
            if released:
                await self._link_job_billing_locked(submission_id, "released", now=now)
            return released

    async def spend_seconds(
        self,
        user_id: int,
        seconds: int,
        note: str,
        *,
        operation_id: str | None = None,
    ) -> bool:
        if seconds <= 0:
            raise ValueError("spend must be positive")
        async with self._core._transaction():
            rows = await _rows(
                self._core.db,
                "SELECT is_unlimited, banned FROM users WHERE telegram_id = ?",
                (user_id,),
            )
            if not rows:
                raise ValueError("unknown user")
            if rows[0][1]:
                raise UserBannedError("⛔ دسترسی شما به ربات مسدود شده است.")
            if rows[0][0]:
                return False
            available = await self._available_seconds_locked(user_id)
            if available < seconds:
                raise InsufficientBalanceError(available, seconds)
            now = iso(self._core._now())
            cursor = await self._core.db.execute(
                "INSERT INTO ledger(user_id, seconds, kind, note, created_at) "
                "VALUES (?, ?, 'debit', ?, ?)",
                (user_id, int(seconds), note[:200], now),
            )
            remaining = seconds
            for credit_id, lot_seconds in await self._credit_lots(user_id, now):
                used = min(remaining, max(0, lot_seconds))
                if used:
                    await self._core.db.execute(
                        "INSERT INTO debit_allocations(debit_id, credit_id, seconds) "
                        "VALUES (?, ?, ?)",
                        (cursor.lastrowid, credit_id, used),
                    )
                    remaining -= used
                if not remaining:
                    break
            if remaining:
                raise InsufficientBalanceError(seconds - remaining, seconds)
            if operation_id is not None:
                if not operation_id:
                    raise ValueError("learning charge operation_id must not be empty")
                await self._core.db.execute(
                    "INSERT INTO learning_charges(operation_id, user_id, debit_id, seconds, "
                    "note, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)",
                    (
                        operation_id,
                        int(user_id),
                        cursor.lastrowid,
                        int(seconds),
                        note[:200],
                        now,
                        now,
                    ),
                )
            return True

    async def _finalize_learning_charge_locked(
        self, user_id: int, operation_id: str | None, refund_seconds_value: int = 0
    ) -> None:
        if operation_id is None:
            if refund_seconds_value:
                raise ValueError("refund requires a paid learning charge")
            return
        if refund_seconds_value:
            rows = await _rows(
                self._core.db,
                "SELECT debit_id, seconds FROM learning_charges "
                "WHERE operation_id = ? AND user_id = ? AND status = 'pending'",
                (operation_id, int(user_id)),
            )
            if not rows or not 0 < refund_seconds_value <= int(rows[0][1]):
                METRICS.record_db_error()
                raise ValueError("invalid pro-rata learning refund")
            await self._refund_debit_locked(
                user_id, int(rows[0][0]), refund_seconds_value,
                "pro-rata learning refund", iso(self._core._now()),
            )
        cursor = await self._core.db.execute(
            "UPDATE learning_charges SET status = 'finalized', updated_at = ? "
            "WHERE operation_id = ? AND user_id = ? AND status = 'pending'",
            (iso(self._core._now()), operation_id, int(user_id)),
        )
        if cursor.rowcount != 1:
            raise ValueError("learning charge is not pending for this user")

    async def _existing_refund_locked(
        self, user_id: int, debit_id: int
    ) -> sqlite3.Row | None:
        """The already-committed refund of *debit_id*, if one exists.

        Refunds are exactly-once: the unique index on
        ``ledger.refund_of_debit_id`` is the authority, and this read lets a
        retried request return the original effect instead of minting a second
        credit. Scoped by user so a foreign debit id can never leak an amount.
        """
        rows = await _rows(
            self._core.db,
            "SELECT refund_ledger_id, seconds, note, created_at FROM ledger_refunds "
            "WHERE debit_id = ? AND user_id = ?",
            (int(debit_id), int(user_id)),
        )
        return rows[0] if rows else None

    async def _refund_debit_locked(
        self, user_id: int, debit_id: int, seconds: int, note: str, now: str
    ) -> int:
        """Mint a refund backed by the original debit, inside a transaction.

        Returns the refund step's ``ledger.id``. A repeated refund of the same
        debit is a no-op that returns the original refund row; the amount can
        never exceed the debit itself, and both the refund row and its
        ``ledger_refunds`` link are written in the same ``BEGIN IMMEDIATE``
        transaction as the credit lot.
        """
        existing = await self._existing_refund_locked(user_id, debit_id)
        if existing is not None:
            if int(existing[1]) != int(seconds):
                METRICS.record_db_error()
                raise ValueError("debit was already refunded for a different amount")
            return int(existing[0])
        debit = await _rows(
            self._core.db,
            "SELECT seconds, kind FROM ledger WHERE id = ? AND user_id = ?",
            (int(debit_id), int(user_id)),
        )
        if not debit or str(debit[0][1]) != "debit":
            METRICS.record_db_error()
            raise ValueError("refund requires the original debit")
        if not 0 < int(seconds) <= int(debit[0][0]):
            METRICS.record_db_error()
            raise ValueError("refund exceeds the original debit")
        rows = await _rows(
            self._core.db,
            "SELECT l.id, l.expires_at, a.seconds, julianday(l.expires_at) FROM debit_allocations a "
            "JOIN ledger l ON l.id = a.credit_id "
            "JOIN ledger d ON d.id = a.debit_id "
            "WHERE d.id = ? AND d.user_id = ? AND d.kind = 'debit' "
            "AND l.user_id = d.user_id ORDER BY l.id",
            (int(debit_id), int(user_id)),
        )
        if not rows or sum(int(row[2]) for row in rows) < seconds:
            METRICS.record_db_error()
            raise ValueError("refund requires sufficient original debit allocations")
        expiring = [row for row in rows if row[1] is not None]
        if any(row[3] is None for row in expiring):
            METRICS.record_db_error()
            logger.warning("refund rejected for invalid credit expiry debit_id=%s", debit_id)
            raise ValueError("invalid source credit expiry")
        # Use the same SQLite timestamp semantics as balance calculation, not
        # lexical order: imported values may have offsets or mixed formats.
        earliest = min(expiring, key=lambda row: row[3])[1] if expiring else None
        lot_ids = ",".join(str(row[0]) for row in rows)
        cursor = await self._core.db.execute(
            "INSERT INTO ledger(user_id, seconds, kind, note, expires_at, created_at, "
            "refund_of_debit_id) VALUES (?, ?, 'credit', ?, ?, ?, ?)",
            (int(user_id), int(seconds), "refund: " + note[:180] + " lots:" + lot_ids,
             earliest, now, int(debit_id)),
        )
        refund_id = int(cursor.lastrowid or 0)
        # The unique index on ``ledger.refund_of_debit_id`` and this bounds
        # trigger make a second refund of the same debit impossible even if a
        # future caller bypasses the Python guard.
        await self._core.db.execute(
            "INSERT INTO ledger_refunds(debit_id, refund_ledger_id, user_id, seconds, "
            "note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (int(debit_id), refund_id, int(user_id), int(seconds), note[:200], now),
        )
        return refund_id

    async def refund_learning_charge(self, user_id: int, operation_id: str) -> bool:
        async with self._core._transaction():
            rows = await _rows(
                self._core.db,
                "SELECT seconds, note, debit_id FROM learning_charges "
                "WHERE operation_id = ? AND user_id = ? AND status = 'pending'",
                (operation_id, int(user_id)),
            )
            if not rows:
                return False
            now = iso(self._core._now())
            await self._refund_debit_locked(user_id, int(rows[0][2]), int(rows[0][0]), str(rows[0][1]), now)
            await self._core.db.execute(
                "UPDATE learning_charges SET status = 'refunded', updated_at = ? "
                "WHERE operation_id = ? AND user_id = ? AND status = 'pending'",
                (now, operation_id, int(user_id)),
            )
            return True

    async def recover_pending_learning_charges(self) -> int:
        async with self._core._transaction():
            now = iso(self._core._now())
            recovered = 0
            while True:
                rows = await _rows(
                    self._core.db,
                    "SELECT operation_id, user_id, debit_id, seconds, note "
                    "FROM learning_charges WHERE status = 'pending' LIMIT 500",
                )
                if not rows:
                    return recovered
                for row in rows:
                    await self._refund_debit_locked(int(row[1]), int(row[2]), int(row[3]), str(row[4]), now)
                    await self._core.db.execute(
                        "UPDATE learning_charges SET status = 'refunded', updated_at = ? "
                        "WHERE operation_id = ? AND status = 'pending'",
                        (now, row[0]),
                    )
                    recovered += 1

    async def refund_seconds(
        self, user_id: int, seconds: int, note: str, *, debit_id: int | None = None
    ) -> int | None:
        """Refund a previous debit, exactly once.

        Returns the refund ledger id (the same id on a retried request) or
        ``None`` when there was nothing to refund. A refund always references
        the original debit, so it can never exceed it and a duplicate request
        can never credit twice.
        """
        if seconds <= 0:
            logger.warning("refund ignored user=%s seconds=%s", user_id, seconds)
            return None
        if debit_id is None:
            METRICS.record_db_error()
            raise ValueError("refund requires the original debit_id")
        async with self._core._transaction():
            return await self._refund_debit_locked(
                user_id, debit_id, int(seconds), note, iso(self._core._now())
            )

    # ------------------------------------------------ admission & integrity
    async def reserve_for_job(
        self,
        *,
        job_id: str,
        submission_id: int,
        user_id: int,
        seconds: int,
    ) -> str:
        """Reserve a job's price and stamp the reservation onto the job row.

        Used when the job already exists (a caller that enqueued with an
        explicit submission). Everything happens in one write transaction: the
        hold, its FIFO allocations and ``jobs.reserved_seconds``/``billing_status``.
        """
        if seconds <= 0:
            raise ValueError("reservation must be positive")
        async with self._core._transaction():
            state = await self._reserve_locked(
                int(user_id), int(submission_id), int(seconds)
            )
            if state in {"reserved", "held"}:
                await self._write_job_reservation_locked(
                    str(job_id), int(seconds), now=iso(self._core._now())
                )
            return state

    async def _write_job_reservation_locked(
        self, job_id: str, seconds: int, *, now: str
    ) -> None:
        """Stamp the reservation on a job row inside the caller's transaction."""
        await self._core.db.execute(
            "UPDATE jobs SET reserved_seconds = MAX(reserved_seconds, ?), "
            "billing_status = 'reserved', updated_at = ? "
            "WHERE job_id = ? AND billing_status IN ('none', 'reserved')",
            (int(seconds), now, str(job_id)),
        )

    async def reconcile_orphaned_reservations(self, *, limit: int = 200) -> int:
        """Release reservations whose owning job can never settle them.

        A crash between reserving and enqueuing (or a job cancelled while it
        held an open reservation) would otherwise keep credit locked until the
        operator noticed. The sweep is idempotent and bounded; each release is
        the same exactly-once ``release_hold`` update the failure paths use.

        Only reservations that are provably unreachable are released:

        * a job row that reached a terminal state while still ``reserved``;
        * a reservation whose submission has no live job at all.

        A live ``queued``/``running``/``retry_wait`` job keeps its reservation so
        retries never lose their credit.
        """
        now = iso(self._core._now())
        released = 0
        async with self._core._transaction():
            rows = await _rows(
                self._core.db,
                "SELECT h.submission_id, h.user_id FROM holds h "
                "JOIN jobs j ON j.submission_id = h.submission_id "
                "WHERE h.released_at IS NULL AND j.billing_status = 'reserved' "
                "AND j.status IN ('completed', 'failed', 'cancelled') "
                "ORDER BY h.id LIMIT ?",
                (max(1, int(limit)),),
            )
            for row in rows:
                cursor = await self._core.db.execute(
                    "UPDATE holds SET released_at = ?, settled = 0, release_reason = ? "
                    "WHERE submission_id = ? AND released_at IS NULL",
                    (now, "job ended while reserved", int(row[0])),
                )
                if cursor.rowcount:
                    released += 1
            await self._core.db.execute(
                "UPDATE jobs SET billing_status = 'released', updated_at = ? "
                "WHERE submission_id IN ("
                "  SELECT h.submission_id FROM holds h "
                "  WHERE h.released_at = ? AND h.release_reason = 'job ended while reserved'"
                ") AND billing_status = 'reserved'",
                (now, now),
            )

            stale = await _rows(
                self._core.db,
                "SELECT h.submission_id, h.user_id FROM holds h "
                "WHERE h.released_at IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.submission_id = h.submission_id "
                "  AND j.status IN ('queued', 'running', 'retry_wait')) "
                "AND NOT EXISTS (SELECT 1 FROM submissions s "
                "  WHERE s.submission_id = h.submission_id "
                "  AND s.status IN ('pending', 'processing')) "
                "ORDER BY h.id LIMIT ?",
                (max(1, int(limit)),),
            )
            for row in stale:
                cursor = await self._core.db.execute(
                    "UPDATE holds SET released_at = ?, settled = 0, release_reason = ? "
                    "WHERE submission_id = ? AND released_at IS NULL",
                    (now, "orphaned reservation", int(row[0])),
                )
                if cursor.rowcount:
                    released += 1
        if released:
            logger.warning("released %d orphaned credit reservation(s)", released)
            METRICS.record_balance_repair()
        return released

    async def set_ledger_maintenance(
        self, allowed: bool, *, operator: str, reason: str
    ) -> None:
        """Open/close the append-only guard around a deliberate maintenance task.

        Production never needs this: imports run before serving, and no runtime
        path updates or deletes ledger rows. It exists so an operator can repair
        a bad import, and every toggle is written to ``audit`` with who and why.
        """
        operator_id = str(operator or "").strip()[:200]
        if not operator_id or not str(reason or "").strip():
            raise ValueError("maintenance mode requires an operator and a reason")
        # One standalone write (kept inside the registry's write lock in the
        # tests) flips the guard and records who did it. The toggle is rare,
        # audited and idempotent, so it needs no uncommitted sub-transaction.
        now = iso(self._core._now())
        async with self._core._transaction():
            await self._core.db.execute(
                "INSERT INTO ledger_guard(id, writes_allowed, reason, updated_at) "
                "VALUES (1, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "writes_allowed = excluded.writes_allowed, "
                "reason = excluded.reason, updated_at = excluded.updated_at",
                (1 if allowed else 0, str(reason)[:400], now),
            )
            await self._core.db.execute(
                "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                "VALUES (0, ?, ?, NULL, ?)",
                (
                    "ledger_maintenance_on" if allowed else "ledger_maintenance_off",
                    f"operator:{operator_id} reason:{str(reason)[:200]}",
                    now,
                ),
            )
        logger.warning(
            "ledger append-only guard changed allowed=%s operator=%s",
            bool(allowed),
            operator_id,
        )

    async def financial_events(
        self, user_id: int, *, limit: int = 100, offset: int = 0
    ) -> list[dict[str, Any]]:
        """Owner-scoped audit projection of every credit movement."""
        rows = await _rows(
            self._core.read_db,
            "SELECT event_id, source, user_id, amount_seconds, transaction_type, "
            "reference_kind, reference_id, status, description, created_at "
            "FROM financial_events WHERE user_id = ? "
            "ORDER BY created_at DESC, event_id DESC LIMIT ? OFFSET ?",
            (int(user_id), max(1, min(500, int(limit))), max(0, int(offset))),
        )
        return [_with_credits(dict(row)) for row in rows]

    async def admin_financial_events(
        self,
        *,
        where: str = "1 = 1",
        params: tuple[Any, ...] = (),
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Administrative projection across users (authorization upstream).

        ``where``/``params`` are built by the admin route from whitelisted
        fragments only (``1 = 1`` or ``user_id = ?``); no client string is
        ever interpolated into SQL.
        """
        rows = await _rows(
            self._core.read_db,
            "SELECT event_id, source, user_id, amount_seconds, transaction_type, "
            "reference_kind, reference_id, status, description, created_at "
            f"FROM financial_events WHERE {where} "
            "ORDER BY created_at DESC, event_id DESC LIMIT ? OFFSET ?",
            (*params, max(1, min(500, int(limit))), max(0, int(offset))),
        )
        return [_with_credits(dict(row)) for row in rows]


def _with_credits(event: dict[str, Any]) -> dict[str, Any]:
    """Add the user-facing ``amount_credits`` beside the ledger seconds."""
    event["amount_credits"] = signed_seconds_to_credits(event.get("amount_seconds"))
    return event


# ---------------------------------------------------------------------------
# Credit-integrity operations (migration 049)
# ---------------------------------------------------------------------------


#: Backwards-compatible alias for the pre-Phase-5 mixin name.
BillingRepositoryMixin = BillingRepository
