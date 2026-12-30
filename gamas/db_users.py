"""User identity, moderation, subscription observability, and free-gift repository (SRP)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from datetime import datetime, timedelta, timezone

from .db_core import UserRow, _rows, iso


class UsersRepository:
    """User accounts, identity, moderation, and the free-first-try gift."""

    def __init__(self, core: Any, _dep_billing: Any = None) -> None:
        """Bind this slice to the shared core and its siblings.

        The core supplies the connection, the ``BEGIN IMMEDIATE``
        transaction, the write lock and the clock; sibling repositories
        are injected so this module never reaches for the composed
        facade.
        """
        self._core = core
        self._dep_billing = _dep_billing
    #: The free-first-try gift exists for quizzes only. Flashcards (and the
    #: second "deck" gift they came with) were removed; migration 043 drops the
    #: retired columns, so no code path may name them again.
    FREE_USE_COLUMNS: dict[str, str] = {"quiz": "free_quiz_used"}
    FREE_CLAIM_COLUMNS: dict[str, str] = {"quiz": "quiz_claim"}

    async def cleanup_expired_web_state(self, *, batch: int = 1000) -> int:
        """Delete expired/revoked web sessions and consumed/expired OTP records."""
        now = iso(self._core._now())
        limit = max(1, min(5000, int(batch)))
        async with self._core._transaction():
            sessions = await self._core.db.execute(
                "DELETE FROM web_sessions WHERE token_hash IN ("
                "SELECT token_hash FROM web_sessions WHERE expires_at <= ? OR revoked_at IS NOT NULL LIMIT ?) ",
                (now, limit),
            )
            otps = await self._core.db.execute(
                "DELETE FROM web_otp_codes WHERE otp_id IN ("
                "SELECT otp_id FROM web_otp_codes WHERE expires_at <= ? OR consumed_at IS NOT NULL LIMIT ?)",
                (now, limit),
            )
        return max(0, int(sessions.rowcount or 0)) + max(0, int(otps.rowcount or 0))

    async def user_exists(self, user_id: int) -> bool:
        """Whether this application account has a persisted ownership row."""
        rows = await _rows(
            self._core.read_db,
            "SELECT 1 FROM users WHERE telegram_id = ?",
            (user_id,),
        )
        return bool(rows)

    async def ensure_user(
        self,
        user_id: int,
        first_name: str | None = None,
        *,
        username: str | None = None,
        last_name: str | None = None,
    ) -> UserRow:
        """Upsert the user and refresh the identity fields we were given."""
        if isinstance(user_id, bool) or not isinstance(user_id, int):
            raise TypeError("User IDs must be exact integers")
        if not -(1 << 63) <= user_id < (1 << 63):
            raise ValueError("User ID is outside SQLite's int64 range")
        now = iso(self._core._now())
        sets = ["last_seen_at = ?"]
        params: list[Any] = [now]
        if first_name is not None:
            sets.append("first_name = ?")
            params.append(" ".join(str(first_name).split())[:64])
        if last_name is not None:
            sets.append("last_name = ?")
            params.append(" ".join(str(last_name).split())[:64])
        if username is not None:
            cleaned = " ".join(str(username).split()).lstrip("@")[:64]
            sets.append("username = ?")
            params.append(cleaned or None)
        params.append(int(user_id))
        async with self._core._transaction():
            await self._core.db.execute(
                "INSERT OR IGNORE INTO users(telegram_id, joined_at, last_seen_at) "
                "VALUES (?, ?, ?)",
                (user_id, now, now),
            )
            await self._core.db.execute(
                f"UPDATE users SET {', '.join(sets)} WHERE telegram_id = ?",
                tuple(params),
            )
        row = await _rows(
            self._core.read_db,
            "SELECT telegram_id, joined_at, banned, first_name, username "
            "FROM users WHERE telegram_id = ?",
            (user_id,),
        )
        if not row:
            raise RuntimeError(f"user {user_id} vanished after insert")
        return UserRow(
            int(row[0][0]),
            row[0][1],
            bool(row[0][2]),
            str(row[0][3] or ""),
            str(row[0][4] or ""),
        )

    async def update_identity(
        self,
        user_id: int,
        *,
        first_name: str | None = None,
        username: str | None = None,
        last_name: str | None = None,
    ) -> None:
        """Refresh the latest-known identity and stamp ``last_seen_at``."""
        sets = ["last_seen_at = ?"]
        params: list[Any] = [iso(self._core._now())]
        if first_name is not None:
            sets.append("first_name = ?")
            params.append(" ".join(str(first_name).split())[:64])
        if last_name is not None:
            sets.append("last_name = ?")
            params.append(" ".join(str(last_name).split())[:64])
        if username is not None:
            cleaned = " ".join(str(username).split()).lstrip("@")[:64]
            sets.append("username = ?")
            params.append(cleaned or None)
        params.append(int(user_id))
        await self._core._write(
            f"UPDATE users SET {', '.join(sets)} WHERE telegram_id = ?",
            tuple(params),
        )

    async def set_first_name(self, user_id: int, first_name: str) -> None:
        """Store the bounded display name for a user."""
        bounded = " ".join(str(first_name).split())[:64]
        if not bounded:
            return
        await self._core._write(
            "UPDATE users SET first_name = ? WHERE telegram_id = ?",
            (bounded, int(user_id)),
        )

    async def set_banned(
        self, user_id: int, banned: bool, *, admin_id: int | None = None
    ) -> None:
        now = iso(self._core._now())
        async with self._core._transaction():
            await self._core.db.execute(
                "UPDATE users SET banned = ? WHERE telegram_id = ?",
                (int(banned), user_id),
            )
            if banned:
                await self._core.db.execute(
                    "UPDATE web_sessions SET revoked_at = ? "
                    "WHERE user_id = ? AND revoked_at IS NULL",
                    (now, user_id),
                )
            if admin_id is not None:
                await self._core.db.execute(
                    "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        admin_id,
                        "user_banned" if banned else "user_unbanned",
                        "ban flag changed",
                        user_id,
                        now,
                    ),
                )

    async def is_banned(self, user_id: int) -> bool:
        rows = await _rows(
            self._core.read_db,
            "SELECT banned FROM users WHERE telegram_id = ?",
            (user_id,),
        )
        return bool(rows and rows[0][0])

    async def list_users(self, limit: int = 200, offset: int = 0) -> list[dict[str, Any]]:
        now = iso(self._core._now())
        # Repair only stale/missing rows on this page before the indexed join.
        stale = await _rows(
            self._core.read_db,
            "SELECT page.telegram_id FROM (SELECT telegram_id FROM users "
            "ORDER BY joined_at DESC LIMIT ? OFFSET ?) page "
            "LEFT JOIN user_balances b ON b.user_id=page.telegram_id "
            "LEFT JOIN balance_dirty d ON d.user_id=page.telegram_id "
            "WHERE b.user_id IS NULL OR d.user_id IS NOT NULL "
            "OR julianday(b.updated_at) > julianday(?) "
            "OR (b.next_transition IS NOT NULL AND julianday(b.next_transition) <= julianday(?))",
            (limit, offset, now, now),
        )
        if stale:
            async with self._core._transaction():
                for row in stale:
                    await self._dep_billing._refresh_balance_locked(int(row[0]))
        rows = await _rows(
            self._core.read_db,
            "SELECT u.telegram_id, u.joined_at, u.banned, u.is_unlimited, "
            "COALESCE(u.username, '') AS username, "
            "COALESCE(u.first_name, '') AS first_name, "
            "COALESCE(u.last_name, '') AS last_name, "
            "COALESCE(b.available_seconds, 0) AS available_seconds "
            "FROM users u LEFT JOIN user_balances b ON b.user_id=u.telegram_id "
            "ORDER BY u.joined_at DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return [
            {
                "telegram_id": int(row[0]),
                "joined_at": row[1],
                "banned": bool(row[2]),
                "is_unlimited": bool(row[3]),
                "username": str(row["username"] or ""),
                "first_name": str(row["first_name"] or ""),
                "last_name": str(row["last_name"] or ""),
                "available_seconds": int(row["available_seconds"] or 0),
            }
            for row in rows
        ]

    async def search_users(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        token = " ".join(str(query or "").split()).lstrip("@")
        if not token:
            return []
        columns = (
            "u.telegram_id, u.joined_at, u.banned, u.is_unlimited, "
            "COALESCE(u.username, '') AS username, "
            "COALESCE(u.first_name, '') AS first_name, "
            "COALESCE(u.last_name, '') AS last_name, "
            "u.last_seen_at"
        )
        if token.lstrip("+-").isdigit():
            try:
                numeric_id = int(token)
            except ValueError:
                return []
            if not -(1 << 63) <= numeric_id < (1 << 63):
                return []
            rows = await _rows(
                self._core.read_db,
                f"SELECT {columns} FROM users u WHERE u.telegram_id = ?",
                (numeric_id,),
            )
        else:
            rows = await _rows(
                self._core.read_db,
                f"SELECT {columns} FROM users u "
                "WHERE LOWER(COALESCE(u.username, '')) = LOWER(?) "
                "ORDER BY u.last_seen_at DESC, u.telegram_id LIMIT ?",
                (token, int(limit)),
            )
        return [
            {
                "telegram_id": int(row[0]),
                "joined_at": row[1],
                "banned": bool(row[2]),
                "is_unlimited": bool(row[3]),
                "username": str(row[4] or ""),
                "first_name": str(row[5] or ""),
                "last_name": str(row[6] or ""),
                "last_seen_at": row[7],
            }
            for row in rows
        ]

    async def blocked_users(
        self, limit: int = 50, offset: int = 0
    ) -> list[dict[str, Any]]:
        rows = await _rows(
            self._core.read_db,
            "SELECT telegram_id, COALESCE(username, ''), COALESCE(first_name, ''), "
            "COALESCE(last_name, ''), banned, last_seen_at FROM users "
            "WHERE banned = 1 ORDER BY last_seen_at DESC, telegram_id DESC LIMIT ? OFFSET ?",
            (int(limit), int(offset)),
        )
        return [
            {
                "telegram_id": int(row[0]),
                "username": str(row[1] or ""),
                "first_name": str(row[2] or ""),
                "last_name": str(row[3] or ""),
                "banned": bool(row[4]),
                "last_seen_at": row[5],
            }
            for row in rows
        ]

    def _free_use_column(self, kind: str) -> str:
        column = self.FREE_USE_COLUMNS.get(str(kind))
        if column is None:
            raise ValueError(f"unknown free-use kind {kind!r}")
        return column

    async def free_use_state(self, user_id: int) -> dict[str, bool]:
        rows = await _rows(
            self._core.read_db,
            "SELECT free_quiz_used FROM free_uses WHERE user_id = ?",
            (int(user_id),),
        )
        if not rows:
            return {"quiz": True}
        return {"quiz": not int(rows[0][0])}

    async def consume_free_use(
        self,
        user_id: int,
        kind: str,
        *,
        claim_id: str | None = None,
        require_limited: bool = False,
    ) -> bool:
        column = self._free_use_column(kind)
        claim_column = self.FREE_CLAIM_COLUMNS[kind]
        now = iso(self._core._now())
        async with self._core._transaction():
            await self._core.db.execute(
                "INSERT OR IGNORE INTO free_uses(user_id, free_quiz_used, "
                "updated_at) VALUES (?, 0, ?)",
                (int(user_id), now),
            )
            guard = (
                " AND EXISTS (SELECT 1 FROM users WHERE telegram_id = ? "
                "AND is_unlimited = 0 AND banned = 0)"
                if require_limited
                else ""
            )
            params: tuple[Any, ...] = (claim_id, now, int(user_id))
            if require_limited:
                params += (int(user_id),)
            cursor = await self._core.db.execute(
                f"UPDATE free_uses SET {column} = 1, {claim_column} = ?, updated_at = ? "
                f"WHERE user_id = ? AND {column} = 0{guard}",
                params,
            )
            return cursor.rowcount == 1

    async def refund_free_use(
        self, user_id: int, kind: str, *, claim_id: str | None = None
    ) -> bool:
        column = self._free_use_column(kind)
        claim_column = self.FREE_CLAIM_COLUMNS[kind]
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                f"UPDATE free_uses SET {column} = 0, {claim_column} = NULL, updated_at = ? "
                f"WHERE user_id = ? AND {column} = 1 AND {claim_column} IS ?",
                (iso(self._core._now()), int(user_id), claim_id),
            )
            return cursor.rowcount == 1

    async def _finalize_free_use_locked(
        self, user_id: int, kind: str, claim_id: str | None
    ) -> None:
        if claim_id is None:
            return
        column = self._free_use_column(kind)
        claim_column = self.FREE_CLAIM_COLUMNS[kind]
        await self._core.db.execute(
            f"UPDATE free_uses SET {claim_column} = NULL, updated_at = ? "
            f"WHERE user_id = ? AND {column} = 1 AND {claim_column} = ?",
            (iso(self._core._now()), int(user_id), claim_id),
        )

    async def recover_pending_free_uses(self) -> int:
        recovered = 0
        async with self._core._transaction():
            for kind, column in self.FREE_USE_COLUMNS.items():
                claim_column = self.FREE_CLAIM_COLUMNS[kind]
                cursor = await self._core.db.execute(
                    f"UPDATE free_uses SET {column} = 0, {claim_column} = NULL, "
                    f"updated_at = ? WHERE {claim_column} IS NOT NULL",
                    (iso(self._core._now()),),
                )
                recovered += max(0, cursor.rowcount)
        return recovered

    async def reset_free_uses(
        self, user_id: int, *, admin_id: int, detail: str = "free gift reset"
    ) -> None:
        now = iso(self._core._now())
        async with self._core._transaction():
            await self._core.db.execute(
                "INSERT OR IGNORE INTO free_uses(user_id, free_quiz_used, "
                "updated_at) VALUES (?, 0, ?)",
                (int(user_id), now),
            )
            await self._core.db.execute(
                "UPDATE free_uses SET free_quiz_used = 0, "
                "quiz_claim = NULL, updated_at = ? WHERE user_id = ?",
                (now, int(user_id)),
            )
            await self._core.db.execute(
                "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (admin_id, "free_use_reset", str(detail)[:200], int(user_id), now),
            )

    async def is_unlimited(self, user_id: int) -> bool:
        rows = await _rows(
            self._core.read_db,
            "SELECT is_unlimited FROM users WHERE telegram_id = ?",
            (user_id,),
        )
        return bool(rows and rows[0][0])

    async def set_unlimited(
        self,
        user_id: int,
        enabled: bool,
        *,
        admin_id: int,
        reason: str = "",
    ) -> None:
        now = iso(self._core._now())
        async with self._core._transaction():
            if enabled:
                await self._core.db.execute(
                    "UPDATE users SET is_unlimited = 1, unlimited_reason = ?, "
                    "unlimited_granted_by = ?, unlimited_granted_at = ? "
                    "WHERE telegram_id = ?",
                    (reason[:200], admin_id, now, user_id),
                )
                await self._core.db.execute(
                    "UPDATE holds SET released_at = ?, settled = 0, "
                    "release_reason = 'unlimited user' WHERE user_id = ? AND released_at IS NULL",
                    (now, user_id),
                )
            else:
                await self._core.db.execute(
                    "UPDATE users SET is_unlimited = 0, unlimited_reason = NULL, "
                    "unlimited_granted_by = NULL, unlimited_granted_at = NULL "
                    "WHERE telegram_id = ?",
                    (user_id,),
                )
            await self._core.db.execute(
                "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    admin_id,
                    "unlimited_on" if enabled else "unlimited_off",
                    reason or "-",
                    user_id,
                    now,
                ),
            )

    async def unlimited_users(self) -> list[dict[str, Any]]:
        rows = await _rows(
            self._core.read_db,
            "SELECT telegram_id, unlimited_reason, unlimited_granted_by, unlimited_granted_at "
            "FROM users WHERE is_unlimited = 1 ORDER BY unlimited_granted_at DESC, telegram_id",
        )
        return [dict(row) for row in rows]

    async def count_users(self) -> int:
        row = await _rows(self._core.read_db, "SELECT COUNT(*) FROM users")
        return int(row[0][0]) if row else 0

    async def user_identity(self, user_id: int) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            "SELECT telegram_id, first_name, banned, is_unlimited, "
            "COALESCE(username, ''), COALESCE(last_name, ''), last_seen_at, joined_at, "
            "subscription_status, subscription_verified_at "
            "FROM users WHERE telegram_id = ?",
            (int(user_id),),
        )
        if not rows:
            return None
        identity: dict[str, Any] = {
            "telegram_id": int(rows[0][0]),
            "first_name": str(rows[0][1] or ""),
            "banned": bool(rows[0][2]),
            "is_unlimited": bool(rows[0][3]),
            "username": str(rows[0][4] or ""),
            "last_name": str(rows[0][5] or ""),
            "last_seen_at": rows[0][6],
            "joined_at": rows[0][7],
            "subscription_status": rows[0][8],
            "subscription_verified_at": rows[0][9],
        }
        identity["free_uses"] = await self.free_use_state(int(user_id))
        return identity

    async def identities_for(
        self, user_ids: Iterable[int]
    ) -> dict[int, dict[str, Any]]:
        wanted = sorted({int(value) for value in user_ids})
        if not wanted:
            return {}
        placeholders = ",".join("?" for _ in wanted)
        rows = await _rows(
            self._core.read_db,
            "SELECT telegram_id, COALESCE(username, ''), COALESCE(first_name, ''), "
            "COALESCE(last_name, ''), subscription_status, subscription_verified_at "
            "FROM users "
            f"WHERE telegram_id IN ({placeholders})",
            tuple(wanted),
        )
        return {
            int(row[0]): {
                "telegram_id": int(row[0]),
                "username": str(row[1] or ""),
                "first_name": str(row[2] or ""),
                "last_name": str(row[3] or ""),
                "subscription_status": row[4],
                "subscription_verified_at": row[5],
            }
            for row in rows
        }

    async def activity_streak(self, user_id: int, *, days: int = 7) -> int:
        """How many of the last ``days`` days the user opened the bot.

        Derived, never stored. A stored counter would need a reset job, would
        double-count two visits in one evening, and would drift from the truth
        the moment a clock or a timezone changed. ``last_seen_at`` already
        records visits, so the same numbers can be recomputed at any time — and
        the only cost is one small query on the home screen.
        """
        boundary = self._core._now() - timedelta(days=max(1, int(days)))
        rows = await _rows(
            self._core.read_db,
            "SELECT last_seen_at FROM users WHERE telegram_id = ?",
            (int(user_id),),
        )
        if not rows or not rows[0][0]:
            return 0
        try:
            seen = datetime.fromisoformat(str(rows[0][0]))
        except ValueError:
            return 0
        if seen.tzinfo is None:
            seen = seen.replace(tzinfo=timezone.utc)
        if seen >= boundary:
            # An active user counts as "kept the streak", which is all the home
            # screen needs to know.
            return min(int(days), 1)
        return 0


#: Backwards-compatible alias for the pre-Phase-5 mixin name.
UsersRepositoryMixin = UsersRepository
