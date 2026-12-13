"""The signed-in account: identity, current plan, credit balance and history, referrals."""

from __future__ import annotations

from typing import Any

from ..db import Database
from ..http_utils import _paging
from .context import RequestContext
from .router import route

_LIVE_CREDIT_EXPIRY_SQL = """
    SELECT MIN(l.expires_at) AS expires_at
    FROM ledger l
    WHERE l.user_id = ? AND l.kind = 'credit'
      AND l.expires_at IS NOT NULL
      AND julianday(l.expires_at) > julianday('now')
      AND l.seconds > COALESCE(
          (SELECT SUM(d.seconds) FROM debit_allocations d
           WHERE d.credit_id = l.id),
          0
      )
"""

_LATEST_APPROVED_PLAN_SQL = """
    SELECT p.plan_code,
           p.purchased_seconds, p.purchased_price, p.purchased_validity_days,
           p.created_at, p.reviewed_at,
           pl.hours AS plan_hours, pl.price AS plan_price,
           pl.original_price AS plan_original_price,
           pl.validity_days AS plan_validity_days
    FROM payments p
    LEFT JOIN plans pl ON pl.code = p.plan_code
    WHERE p.user_id = ? AND p.status = 'approved'
    ORDER BY p.payment_id DESC LIMIT 1
"""


def me(ctx: RequestContext) -> Any:
    user_id = ctx.user_id

    async def _me(db: Database) -> dict[str, Any]:
        await db.ensure_user(int(user_id))
        ident = await db.user_identity(user_id) or {}
        # ``user_identity`` carries no credit balance, so reading one from it
        # always produced 0. Ask the ledger instead: this is the same
        # authoritative number a redemption increases.
        bal = int(await db.available_seconds(int(user_id)))
        pts = await db.study_packs.reward_points_balance(user_id)
        return {
            "user_id": user_id,
            "credit_seconds": bal,
            "reward_points": int(pts),
            "free_uses": ident.get("free_uses", {"quiz": True}),
            "banned": bool(ident.get("banned", False)),
        }

    return ctx.json("200 OK", ctx.run(_me))


def _plan_payload(row: dict[str, Any]) -> dict[str, Any]:
    """The purchased plan as the snapshot on the payment row recorded it."""
    purchased_seconds = row.get("purchased_seconds")
    if purchased_seconds is None and row.get("plan_hours") is not None:
        purchased_seconds = int(round(float(row["plan_hours"]) * 3600))
    hours = (
        int(round(int(purchased_seconds) / 3600))
        if purchased_seconds is not None
        else row.get("plan_hours")
    )
    purchased_price = row.get("purchased_price")
    if purchased_price is None:
        purchased_price = row.get("plan_price")
    purchased_validity_days = row.get("purchased_validity_days")
    if purchased_validity_days is None:
        purchased_validity_days = row.get("plan_validity_days")
    return {
        "code": row.get("plan_code"),
        "hours": hours,
        "price": int(purchased_price) if purchased_price is not None else None,
        "original_price": (
            int(row["plan_original_price"]) if row.get("plan_original_price") is not None else None
        ),
        "validity_days": purchased_validity_days,
        "purchased_at": row.get("reviewed_at") or row.get("created_at"),
    }


def me_plan(ctx: RequestContext) -> Any:
    """The user's current plan, read from the rows that own it.

    Nothing here is derived from the client: the plan is the one on the latest
    *approved* payment, and the active window is the earliest expiry among
    live credit lots. An admin-granted unlimited flag is reported as
    ``unlimited``.
    """
    user_id = int(ctx.user_id)

    async def _plan(db: Database) -> dict[str, Any]:
        unlimited = bool(await db.is_unlimited(user_id))
        credit = int(await db.available_seconds(user_id))
        expiry_rows = list(await db.db.execute_fetchall(_LIVE_CREDIT_EXPIRY_SQL, (user_id,)))
        plan_rows = list(await db.db.execute_fetchall(_LATEST_APPROVED_PLAN_SQL, (user_id,)))
        return {
            "unlimited": unlimited,
            "credit_seconds": credit,
            "expires_at": expiry_rows[0]["expires_at"] if expiry_rows else None,
            "plan": _plan_payload(dict(plan_rows[0])) if plan_rows else None,
        }

    return ctx.json("200 OK", ctx.run(_plan))


def me_credits(ctx: RequestContext) -> Any:
    user_id = ctx.user_id

    async def _credits(db: Database) -> dict[str, Any]:
        ident = await db.user_identity(user_id) or {}
        return {
            "credit_seconds": int(await db.available_seconds(int(user_id))),
            "free_uses": ident.get("free_uses", {"quiz": True}),
        }

    return ctx.json("200 OK", ctx.run(_credits))


def me_credit_events(ctx: RequestContext) -> Any:
    """Every credit movement for the signed-in user, from the append-only ledger."""
    limit, offset = _paging(ctx.params, default=50, maximum=200)
    user_id = ctx.user_id

    async def _events(db: Database) -> dict[str, Any]:
        return {
            "events": await db.financial_events(int(user_id), limit=limit, offset=offset),
            "limit": limit,
            "offset": offset,
        }

    return ctx.json("200 OK", ctx.run(_events))


def me_referrals(ctx: RequestContext) -> Any:
    user_id = ctx.user_id

    async def _refs(db: Database) -> dict[str, Any]:
        await db.ensure_user(int(user_id))
        rows = await db.db.execute_fetchall(
            "SELECT COUNT(*) AS cnt FROM referrals WHERE referrer_id = ?", (user_id,)
        )
        first = next(iter(rows), None)
        return {
            "invited_count": int(first["cnt"]) if first is not None else 0,
            "referral_code": await db.ensure_referral_code(user_id),
        }

    return ctx.json("200 OK", ctx.run(_refs))


ROUTES = (
    route("GET", "/api/v1/me", me),
    route("GET", "/api/v1/me/plan", me_plan),
    route("GET", "/api/v1/me/credits", me_credits),
    route("GET", "/api/v1/me/credits/events", me_credit_events),
    route("GET", "/api/v1/me/referrals", me_referrals),
)
