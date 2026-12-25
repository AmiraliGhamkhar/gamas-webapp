"""Admin console and operator-report reads, plus explore moderation.

Pure data access for :mod:`gamas.web_admin` and :mod:`gamas.jobs_report`.
Statements are the ones those modules used to issue inline. Admin list/count
reads use the query-only connection (``read_rows``) so reporting never stalls
behind writers; ``where`` fragments are built by the callers from fixed
column names with bound parameters, never from client text.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .persistence.errors import Row
from .persistence.session import WriteSession, primary_rows, read_rows


async def admin_blog_status_counts(db: Any) -> list[Row]:
    return await read_rows(
        db, "SELECT status, COUNT(*) FROM blog_articles GROUP BY status"
    )


async def admin_actor_display_name(db: Any, user_id: int) -> list[Row]:
    return await read_rows(
        db,
        "SELECT COALESCE(NULLIF(u.first_name, ''), NULLIF(w.email, '')) "
        "FROM users u LEFT JOIN web_accounts w ON w.user_id = u.telegram_id "
        "WHERE u.telegram_id = ?",
        (user_id,),
    )


async def admin_user_page(
    db: Any, where: str, params: Sequence[Any], limit: int, offset: int
) -> list[Row]:
    return await read_rows(
        db,
        "SELECT u.telegram_id, u.joined_at, u.last_seen_at, u.banned, "
        "u.is_unlimited, COALESCE(u.username, ''), COALESCE(u.first_name, ''), "
        "COALESCE(u.last_name, ''), COALESCE(w.email, ''), "
        "COALESCE(i.role, 'user'), COALESCE(b.available_seconds, 0) "
        "FROM users u "
        "LEFT JOIN web_accounts w ON w.user_id = u.telegram_id "
        "LEFT JOIN internal_users i ON i.legacy_user_id = u.telegram_id "
        "LEFT JOIN user_balances b ON b.user_id = u.telegram_id "
        f"WHERE {where} "
        "ORDER BY u.joined_at DESC, u.telegram_id DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    )


async def admin_user_total(db: Any, where: str, params: Sequence[Any]) -> list[Row]:
    return await read_rows(
        db,
        "SELECT COUNT(*) FROM users u "
        "LEFT JOIN web_accounts w ON w.user_id = u.telegram_id "
        f"WHERE {where}",
        params,
    )


async def admin_job_page(
    db: Any, where: str, params: Sequence[Any], limit: int, offset: int
) -> list[Row]:
    return await read_rows(
        db,
        "SELECT job_id, user_id, job_type, source, status, stage, progress, "
        "attempts, max_attempts, error_code, safe_error_message, created_at, "
        "started_at, finished_at FROM jobs "
        f"WHERE {where} ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    )


async def admin_job_total(db: Any, where: str, params: Sequence[Any]) -> list[Row]:
    return await read_rows(db, f"SELECT COUNT(*) FROM jobs WHERE {where}", params)


async def admin_payment_total(
    db: Any, where: str, params: Sequence[Any]
) -> list[Row]:
    return await read_rows(db, f"SELECT COUNT(*) FROM payments WHERE {where}", params)


async def admin_financial_event_total(
    db: Any, where: str, params: Sequence[Any]
) -> list[Row]:
    return await read_rows(
        db, f"SELECT COUNT(*) FROM financial_events WHERE {where}", params
    )


async def admin_audit_total(db: Any) -> list[Row]:
    return await read_rows(db, "SELECT COUNT(*) FROM audit")


async def admin_explore_pending(db: Any) -> list[Row]:
    return await primary_rows(
        db,
        """
        SELECT question_id, topic, difficulty, question_text, options_json,
               correct_index, explanation, status, created_at
        FROM explore_questions
        WHERE status = 'pending'
        ORDER BY question_id ASC LIMIT 50
        """,
    )


async def admin_explore_set_status(
    tx: WriteSession, question_id: int, status: str
) -> int:
    """Set one question's status; returns the number of rows changed."""
    result = await tx.execute(
        "UPDATE explore_questions SET status = ? WHERE question_id = ?",
        (status, question_id),
    )
    return result.rowcount


async def audit_explore_moderation(
    tx: WriteSession, *, actor_id: int, detail: str, now: str
) -> None:
    await tx.execute(
        "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
        "VALUES (?, 'explore_moderate', ?, NULL, ?)",
        (actor_id, detail, now),
    )


async def daily_submission_rows(db: Any, cutoff: str, end: str) -> list[Row]:
    """Submissions created in ``[cutoff, end)`` (UTC dates), newest first."""
    return await primary_rows(
        db,
        """
        SELECT created_at, status, kind, duration_seconds
        FROM submissions
        WHERE julianday(created_at) >= julianday(?)
          AND julianday(created_at) < julianday(?)
        ORDER BY created_at DESC
        """,
        (cutoff, end),
    )
