"""Web identity persistence: sessions, accounts, one-time codes and roles.

Pure data access for :mod:`gamas.web_auth` and :mod:`gamas.web_rbac`. Every
statement and every transaction boundary is the one those modules used to
issue inline; the policy (lockout, cooldowns, timing equalization, escalation
guards) stays in the callers.

Two kinds of function:

* ``db``-taking functions own their statement: reads on the writer connection
  (read-your-writes, as before) or on the query-only connection, and
  single-statement writes through ``DatabaseCore._write``.
* ``tx``-taking functions run inside a transaction the caller opened with
  :func:`gamas.persistence.session.transaction`, so a multi-statement change
  (account creation, OTP issue, role change + audit) commits or rolls back as
  one unit.
"""

from __future__ import annotations

from typing import Any

from .persistence.errors import Row
from .persistence.session import WriteSession, primary_one, read_rows


# ------------------------------------------------------------------ sessions
async def web_session_insert(
    db: Any,
    *,
    token_hash: str,
    csrf_hash: str,
    user_id: int,
    created_at: str,
    expires_at: str,
) -> None:
    await db._write(
        "INSERT INTO web_sessions(token_hash, csrf_hash, user_id, created_at,"
        " last_seen_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
        (token_hash, csrf_hash, user_id, created_at, created_at, expires_at),
    )


async def web_session_lookup(db: Any, token_hash: str) -> Row | None:
    return await primary_one(
        db,
        "SELECT s.user_id, s.csrf_hash, s.created_at, s.last_seen_at, s.expires_at,"
        " s.revoked_at, u.banned"
        " FROM web_sessions s JOIN users u ON u.telegram_id = s.user_id"
        " WHERE s.token_hash = ?",
        (token_hash,),
    )


async def web_session_touch(db: Any, token_hash: str, now: str) -> None:
    await db._write(
        "UPDATE web_sessions SET last_seen_at = ? WHERE token_hash = ?",
        (now, token_hash),
    )


async def web_session_revoke(db: Any, token_hash: str, now: str) -> None:
    await db._write(
        "UPDATE web_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
        (now, token_hash),
    )


async def web_session_set_csrf(db: Any, token_hash: str, csrf_hash: str) -> None:
    await db._write(
        "UPDATE web_sessions SET csrf_hash = ? WHERE token_hash = ? AND revoked_at IS NULL",
        (csrf_hash, token_hash),
    )


async def web_sessions_revoke_all(db: Any, user_id: int, now: str) -> None:
    await db._write(
        "UPDATE web_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
        (now, user_id),
    )


async def web_sessions_revoke_others(
    db: Any, user_id: int, keep_token_hash: str, now: str
) -> None:
    await db._write(
        "UPDATE web_sessions SET revoked_at = ? WHERE user_id = ?"
        " AND token_hash != ? AND revoked_at IS NULL",
        (now, user_id, keep_token_hash),
    )


# ------------------------------------------------------------------ accounts
async def web_account_profile(db: Any, user_id: int) -> Row | None:
    return await primary_one(
        db,
        "SELECT w.email, w.email_verified_at, u.first_name"
        " FROM web_accounts w JOIN users u ON u.telegram_id = w.user_id"
        " WHERE w.user_id = ?",
        (user_id,),
    )


async def web_account_email_exists(tx: WriteSession, email: str) -> bool:
    rows = await tx.rows("SELECT 1 FROM web_accounts WHERE email = ?", (email,))
    return bool(rows)


async def web_account_next_legacy_id(tx: WriteSession) -> int:
    """Next synthetic (negative) ownership key; real Telegram ids are positive."""
    smallest = await tx.one("SELECT MIN(telegram_id) AS smallest FROM users")
    low = int(smallest["smallest"]) if smallest and smallest["smallest"] is not None else 0
    return min(0, low) - 1


async def web_account_insert(
    tx: WriteSession,
    *,
    legacy_id: int,
    email: str,
    password_hash: str,
    display_name: str,
    now: str,
) -> None:
    """Create the user, internal user, ('web', email) identity and account rows."""
    await tx.execute(
        "INSERT INTO users(telegram_id, joined_at, last_seen_at, first_name)"
        " VALUES (?, ?, ?, ?)",
        (legacy_id, now, now, display_name),
    )
    await tx.execute(
        "INSERT INTO internal_users(legacy_user_id, created_at) VALUES (?, ?)",
        (legacy_id, now),
    )
    await tx.execute(
        "INSERT INTO user_identities(user_id, provider, subject, created_at)"
        " SELECT id, 'web', ?, ? FROM internal_users WHERE legacy_user_id = ?",
        (email, now, legacy_id),
    )
    await tx.execute(
        "INSERT INTO web_accounts(user_id, email, password_hash,"
        " failed_attempts, created_at, updated_at) VALUES (?, ?, ?, 0, ?, ?)",
        (legacy_id, email, password_hash, now, now),
    )


async def web_account_password_and_lock(db: Any, email: str) -> Row | None:
    return await primary_one(
        db,
        "SELECT password_hash, locked_until FROM web_accounts WHERE email = ?",
        (email,),
    )


async def web_account_login_row(db: Any, email: str) -> Row | None:
    return await primary_one(
        db,
        "SELECT w.user_id, w.password_hash, w.failed_attempts, w.locked_until,"
        " w.email_verified_at, u.first_name, u.banned"
        " FROM web_accounts w JOIN users u ON u.telegram_id = w.user_id"
        " WHERE w.email = ?",
        (email,),
    )


async def web_account_lock_state(tx: WriteSession, user_id: int) -> Row | None:
    return await tx.one(
        "SELECT failed_attempts, locked_until FROM web_accounts WHERE user_id = ?",
        (user_id,),
    )


async def web_account_record_failure(
    tx: WriteSession, user_id: int, *, attempts: int, locked_until: str | None, now: str
) -> None:
    await tx.execute(
        "UPDATE web_accounts SET failed_attempts = ?, locked_until = ?, updated_at = ?"
        " WHERE user_id = ?",
        (attempts, locked_until, now, user_id),
    )


async def web_account_clear_failures(db: Any, user_id: int, now: str) -> None:
    await db._write(
        "UPDATE web_accounts SET failed_attempts = 0, locked_until = NULL, updated_at = ?"
        " WHERE user_id = ?",
        (now, user_id),
    )


async def web_account_set_password(
    db: Any, user_id: int, password_hash: str, now: str
) -> None:
    await db._write(
        "UPDATE web_accounts SET password_hash = ?, updated_at = ? WHERE user_id = ?",
        (password_hash, now, user_id),
    )


async def web_account_password_hash(db: Any, user_id: int) -> Row | None:
    return await primary_one(
        db, "SELECT password_hash FROM web_accounts WHERE user_id = ?", (user_id,)
    )


async def web_account_mark_verified(db: Any, user_id: int, now: str) -> None:
    await db._write(
        "UPDATE web_accounts SET email_verified_at = ?, updated_at = ?"
        " WHERE user_id = ? AND email_verified_at IS NULL",
        (now, now, user_id),
    )


async def web_account_user_id(db: Any, email: str) -> Row | None:
    return await primary_one(
        db, "SELECT user_id FROM web_accounts WHERE email = ?", (email,)
    )


# ------------------------------------------------------------ one-time codes
async def web_otp_latest_open_created(
    tx: WriteSession, purpose: str, identifier: str
) -> Row | None:
    return await tx.one(
        "SELECT created_at FROM web_otp_codes WHERE purpose = ? AND identifier = ?"
        " AND consumed_at IS NULL ORDER BY otp_id DESC LIMIT 1",
        (purpose, identifier),
    )


async def web_otp_recent_count(
    tx: WriteSession, purpose: str, identifier: str, window_start: str
) -> Row | None:
    return await tx.one(
        "SELECT COUNT(*) AS recent FROM web_otp_codes WHERE purpose = ?"
        " AND identifier = ? AND created_at >= ?",
        (purpose, identifier, window_start),
    )


async def web_otp_consume_open(
    tx: WriteSession, purpose: str, identifier: str, now: str
) -> None:
    await tx.execute(
        "UPDATE web_otp_codes SET consumed_at = ? WHERE purpose = ?"
        " AND identifier = ? AND consumed_at IS NULL",
        (now, purpose, identifier),
    )


async def web_otp_insert(
    tx: WriteSession,
    *,
    purpose: str,
    identifier: str,
    code_hash: str,
    created_at: str,
    expires_at: str,
) -> int:
    result = await tx.execute(
        "INSERT INTO web_otp_codes(purpose, identifier, code_hash, created_at,"
        " expires_at) VALUES (?, ?, ?, ?, ?)",
        (purpose, identifier, code_hash, created_at, expires_at),
    )
    return int(result.lastrowid or 0)


async def web_otp_cancel(db: Any, otp_id: int, now: str) -> None:
    await db._write(
        "UPDATE web_otp_codes SET consumed_at = ? WHERE otp_id = ? AND consumed_at IS NULL",
        (now, otp_id),
    )


async def web_otp_latest_open(db: Any, purpose: str, identifier: str) -> Row | None:
    return await primary_one(
        db,
        "SELECT otp_id, code_hash, expires_at, attempts FROM web_otp_codes"
        " WHERE purpose = ? AND identifier = ? AND consumed_at IS NULL"
        " ORDER BY otp_id DESC LIMIT 1",
        (purpose, identifier),
    )


async def web_otp_burn(db: Any, otp_id: int, now: str) -> None:
    await db._write(
        "UPDATE web_otp_codes SET consumed_at = ? WHERE otp_id = ?"
        " AND consumed_at IS NULL",
        (now, otp_id),
    )


async def web_otp_count_attempt(db: Any, otp_id: int, max_attempts: int) -> None:
    await db._write(
        "UPDATE web_otp_codes SET attempts = attempts + 1 WHERE otp_id = ?"
        " AND consumed_at IS NULL AND attempts < ?",
        (otp_id, max_attempts),
    )


async def web_otp_claim(tx: WriteSession, otp_id: int, now: str) -> bool:
    """Atomically consume one open code; ``False`` when another caller won."""
    result = await tx.execute(
        "UPDATE web_otp_codes SET consumed_at = ? WHERE otp_id = ?"
        " AND consumed_at IS NULL",
        (now, otp_id),
    )
    return result.rowcount == 1


async def web_otp_open_by_hash(db: Any, purpose: str, code_hash: str) -> Row | None:
    return await primary_one(
        db,
        "SELECT otp_id, identifier, expires_at FROM web_otp_codes"
        " WHERE purpose = ? AND code_hash = ? AND consumed_at IS NULL"
        " ORDER BY otp_id DESC LIMIT 1",
        (purpose, code_hash),
    )


# --------------------------------------------------------------------- roles
async def internal_user_role(db: Any, user_id: int) -> list[Row]:
    return await read_rows(
        db,
        "SELECT role FROM internal_users WHERE legacy_user_id = ?",
        (user_id,),
    )


async def internal_users_with_role(db: Any, role: str) -> list[Row]:
    return await read_rows(
        db,
        "SELECT legacy_user_id FROM internal_users WHERE role = ?",
        (role,),
    )


async def internal_user_set_role(
    tx: WriteSession, *, user_id: int, role: str, now: str
) -> None:
    await tx.execute(
        "INSERT INTO internal_users(legacy_user_id, created_at, role) "
        "VALUES (?, ?, ?) ON CONFLICT(legacy_user_id) DO UPDATE SET role = excluded.role",
        (user_id, now, role),
    )


async def audit_role_change(
    tx: WriteSession, *, actor_id: int, detail: str, subject_user: int, now: str
) -> None:
    await tx.execute(
        "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
        "VALUES (?, 'role_change', ?, ?, ?)",
        (actor_id, detail, subject_user, now),
    )
