"""Explore feed (impressions, engagement, answers) and the reward-points wallet."""

from __future__ import annotations

import logging
from typing import Any, cast

from ..db import Database
from ..db_core import UserBannedError
from ..explore_recommender import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, recommend_explore_page
from ..explore_sources import row_source_payload
from ..rewards import REWARD_CATALOG
from .context import RequestContext
from .http import utc_now_iso
from .router import route

logger = logging.getLogger("gamas.webapp_api")

_INVALID = "invalid payload"


# --------------------------------------------------------------------- feed
def explore_feed(ctx: RequestContext) -> Any:
    """Cursor-paginated continuous feed.

    ``limit`` is clamped by the recommender (1..MAX_PAGE_SIZE); ``cursor`` is
    the opaque token from the previous page. A missing cursor starts a session.
    """
    params = ctx.params
    try:
        want = int(params.get("limit") or DEFAULT_PAGE_SIZE)
    except (TypeError, ValueError):
        want = DEFAULT_PAGE_SIZE
    limit = max(1, min(MAX_PAGE_SIZE, want))
    cursor_token = str(params.get("cursor") or "")
    user_id = ctx.user_id

    async def _feed(db: Database) -> dict[str, Any]:
        page = await recommend_explore_page(db, user_id, limit=limit, cursor=cursor_token)
        return page.as_payload()

    return ctx.json("200 OK", ctx.run(_feed))


def _dwell_ms(raw_dwell: Any) -> int | None:
    """Non-negative-or-not integer dwell time; ``None`` for a bool/float/garbage value."""
    if isinstance(raw_dwell, (bool, float)):
        return None
    try:
        return int(raw_dwell or 0)
    except (TypeError, ValueError):
        return None


def _engagement_signal(dwell_ms: int, source_opened: bool) -> int:
    signal = 2 if dwell_ms > 8000 else (1 if dwell_ms < 3000 else 0)
    if source_opened and signal < 2:
        signal = 2
    return signal


def explore_impression(ctx: RequestContext) -> Any:
    body = ctx.body
    impression_qid = body.get("question_id")
    # "source_opened" is a real interest signal from the scroll feed: the user
    # expanded the academic citation. It is recorded with a read-level signal
    # so it strengthens the topic affinity without ever awarding points.
    source_opened = bool(body.get("source_opened"))
    dwell_ms = _dwell_ms(body.get("dwell_ms"))
    if dwell_ms is None:
        return ctx.error("400 Bad Request", _INVALID)
    if isinstance(impression_qid, bool) or not isinstance(impression_qid, int) or dwell_ms < 0:
        return ctx.error("400 Bad Request", _INVALID)
    signal = _engagement_signal(dwell_ms, source_opened)
    user_id = ctx.user_id

    async def _imp(db: Database) -> bool:
        async with db._transaction():
            exists = await db.db.execute_fetchall(
                "SELECT 1 FROM explore_questions WHERE question_id = ? AND status = 'approved'",
                (impression_qid,),
            )
            if not exists:
                return False
            await db.db.execute(
                """
                INSERT INTO explore_impressions(user_id, question_id, shown_at, dwell_ms, signal)
                VALUES(?, ?, ?, ?, ?)
                """,
                (user_id, impression_qid, utc_now_iso(), dwell_ms, signal),
            )
        return True

    if not ctx.run(_imp):
        return ctx.not_found()
    return ctx.json("200 OK", {"recorded": True})


def _valid_choice(qid: Any, chosen: Any) -> bool:
    return not (
        isinstance(qid, bool)
        or not isinstance(qid, int)
        or isinstance(chosen, bool)
        or not isinstance(chosen, int)
        or chosen < 0
        or chosen > 3
    )


async def _record_answer(
    db: Database, user_id: int, qid: int, chosen: int, dwell_ms: int
) -> dict[str, Any] | None:
    rows = await db.db.execute_fetchall(
        """
        SELECT correct_index, explanation, source_type,
               source_title, source_author, source_institution,
               source_url, source_year, source_page_or_section,
               evidence_level
        FROM explore_questions
        WHERE question_id = ? AND status = 'approved'
        """,
        (qid,),
    )
    first = next(iter(rows), None)
    if first is None:
        return None
    correct_idx = int(first["correct_index"])
    is_correct = 1 if chosen == correct_idx else 0
    now = utc_now_iso()
    points_awarded = 0
    async with db._transaction():
        await db.db.execute(
            """
            INSERT INTO explore_impressions(user_id, question_id, shown_at, dwell_ms, signal, is_correct)
            VALUES(?, ?, ?, ?, 3, ?)
            """,
            (user_id, qid, now, max(0, dwell_ms), is_correct),
        )
        if is_correct:
            cur = await db.db.execute(
                """
                INSERT OR IGNORE INTO reward_points_ledger(user_id, delta, reason, ref_id, created_at)
                VALUES(?, 10, 'explore_correct_answer', ?, ?)
                """,
                (user_id, f"explore_q:{qid}", now),
            )
            if cur.rowcount > 0:
                points_awarded = 10
    # The citation travels with the answer result too, so a card answered
    # before its feed payload was enriched still renders its source panel
    # without a second round-trip.
    source = row_source_payload(dict(first))
    return {
        "is_correct": bool(is_correct),
        "correct_index": correct_idx,
        "explanation": first["explanation"] or "",
        "points_awarded": points_awarded,
        "source": source,
        "verified": source is not None,
    }


def explore_answer(ctx: RequestContext) -> Any:
    body = ctx.body
    qid = body.get("question_id")
    chosen = body.get("chosen_index")
    dwell_ms = _dwell_ms(body.get("dwell_ms"))
    if dwell_ms is None or not _valid_choice(qid, chosen):
        return ctx.error("400 Bad Request", _INVALID)
    user_id = ctx.user_id
    checked_qid = cast(int, qid)  # validated by _valid_choice
    checked_choice = cast(int, chosen)
    checked_dwell: int = dwell_ms
    res = ctx.run(lambda db: _record_answer(db, user_id, checked_qid, checked_choice, checked_dwell))
    if res is None:
        return ctx.not_found()
    return ctx.json("200 OK", res)


# ------------------------------------------------------------------ rewards
def rewards_balance(ctx: RequestContext) -> Any:
    user_id = ctx.user_id

    async def _balance(db: Database) -> dict[str, Any]:
        pts = await db.study_packs.reward_points_balance(user_id)
        hist_rows = await db.db.execute_fetchall(
            """
            SELECT entry_id, delta, reason, ref_id, created_at
            FROM reward_points_ledger
            WHERE user_id = ?
            ORDER BY entry_id DESC LIMIT 50
            """,
            (user_id,),
        )
        return {"balance": int(pts), "history": [dict(r) for r in hist_rows]}

    return ctx.json("200 OK", ctx.run(_balance))


def rewards_catalog(ctx: RequestContext) -> Any:
    return ctx.json("200 OK", {"catalog": [c for c in REWARD_CATALOG if c.get("enabled", True)]})


def _redeem_refusal(ctx: RequestContext, result: dict[str, Any]) -> Any:
    error = str(result.get("error") or "")
    if error in {"unknown_reward", "reward_expired"}:
        return ctx.error("400 Bad Request", "invalid or disabled reward_code")
    if error == "usage_limit":
        return ctx.error("400 Bad Request", "usage limit reached")
    if error == "insufficient_points":
        return ctx.json(
            "400 Bad Request",
            {"error": "insufficient points", "balance": int(result.get("reward_points") or 0)},
        )
    logger.warning("reward redeem returned unexpected error=%s user=%s", error, ctx.user_id)
    return ctx.json(
        "400 Bad Request",
        {"error": "redemption_not_completed", "detail": error or "unknown_error"},
    )


def rewards_redeem(ctx: RequestContext) -> Any:
    body = ctx.body
    code = str(body.get("reward_code") or "").strip()
    client_key = body.get("idempotency_key")
    if client_key is None:
        client_key = ctx.environ.get("HTTP_IDEMPOTENCY_KEY")
    if client_key is not None and not isinstance(client_key, str):
        return ctx.error("400 Bad Request", "idempotency_key must be a string")
    user_id = ctx.user_id

    async def _redeem(db: Database) -> dict[str, Any]:
        if await db.is_banned(int(user_id)):
            raise UserBannedError("account is banned")
        # The catalog, the rules, the debit and the credit grant all live in
        # one transaction owned by the repository; the handler only translates
        # the outcome. Client-supplied balances are never read, and nothing is
        # reported as granted until the transaction that wrote the credit lot
        # has committed.
        result = await db.rewards.redeem(user_id, code, idempotency_key=client_key)
        result["available_seconds"] = int(await db.available_seconds(int(user_id)))
        return result

    try:
        result = ctx.run(_redeem)
    except UserBannedError:
        return ctx.error("403 Forbidden", "user_banned")
    except Exception:  # noqa: BLE001 - the transaction rolled back
        # Nothing was committed: no points were spent and no credit was
        # granted, so this is the only honest answer.
        return ctx.json(
            "500 Internal Server Error",
            {
                "error": "redemption_failed",
                "detail": "no points were deducted and no credit was granted",
            },
        )
    if not result.get("ok"):
        return _redeem_refusal(ctx, result)
    return ctx.json(
        "200 OK",
        {
            "balance": int(result["reward_points"]),
            "credit_seconds_granted": int(result["credit_seconds_granted"]),
            "credited": bool(result.get("credited")),
            "reward_code": str(result["reward_code"]),
            "redemption_id": int(result["redemption_id"]),
            "ledger_id": result.get("ledger_id"),
            "available_seconds": int(result.get("available_seconds") or 0),
            "idempotent": bool(result.get("idempotent")),
        },
    )


ROUTES = (
    route("GET", "/api/v1/explore/feed", explore_feed),
    route("POST", "/api/v1/explore/impressions", explore_impression),
    route("POST", "/api/v1/explore/engagement", explore_impression),
    route("POST", "/api/v1/explore/answers", explore_answer),
    route("GET", "/api/v1/rewards/balance", rewards_balance),
    route("GET", "/api/v1/rewards/catalog", rewards_catalog),
    route("POST", "/api/v1/rewards/redeem", rewards_redeem),
)
