"""Account reads: /me, /me/plan, /me/credits, /me/credits/events, /me/referrals."""

from __future__ import annotations

from typing import Any, Callable

from gamas.credits import seconds_to_credits
from gamas.http.wsgi import json_response, paging

from ..context import RequestContext
from ..deps import AppDependencies
from ..router import Router


def _me(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)

    async def _payload(db: Any) -> dict[str, Any]:
        await db.ensure_user(user_id)
        ident = await db.user_identity(user_id) or {}
        # ``user_identity`` carries no credit balance, so reading one from it
        # always produced 0. Ask the ledger instead: this is the same
        # authoritative number a redemption increases.
        bal = int(await db.available_seconds(user_id))
        pts = await db.study_packs.reward_points_balance(user_id)
        return {
            "user_id": user_id,
            "credits": seconds_to_credits(bal),
            "credit_seconds": bal,
            "reward_points": int(pts),
            "free_uses": ident.get("free_uses", {"quiz": True}),
            "banned": bool(ident.get("banned", False)),
        }

    return json_response(start_response, "200 OK", deps.run_db(_payload))


def _plan(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    """The user's current plan, read from the rows that own it.

    Nothing here is derived from the client: the plan is the one on the latest
    *approved* payment, and the active window is the earliest expiry among
    live credit lots. An admin-granted unlimited flag is reported as ``unlimited``.
    """
    user_id = int(ctx.session.user_id)

    async def _payload(db: Any) -> dict[str, Any]:
        unlimited = bool(await db.is_unlimited(user_id))
        credit = int(await db.available_seconds(user_id))
        expires_at = await db.active_credit_expiry(user_id)
        plan = await db.current_plan(user_id)
        return {
            "unlimited": unlimited,
            "credits": seconds_to_credits(credit),
            "credit_seconds": credit,
            "expires_at": expires_at,
            "plan": plan,
        }

    return json_response(start_response, "200 OK", deps.run_db(_payload))


def _credits(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)

    async def _payload(db: Any) -> dict[str, Any]:
        ident = await db.user_identity(user_id) or {}
        balance = int(await db.available_seconds(user_id))
        return {
            "credits": seconds_to_credits(balance),
            "credit_seconds": balance,
            "free_uses": ident.get("free_uses", {"quiz": True}),
        }

    return json_response(start_response, "200 OK", deps.run_db(_payload))


def _credit_events(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    # Every credit movement for the signed-in user, straight from the
    # append-only ledger (never from a client-supplied id).
    user_id = int(ctx.session.user_id)
    params = ctx.query
    limit, offset = paging(params, default=50, maximum=200)

    async def _payload(db: Any) -> dict[str, Any]:
        return {
            "events": await db.financial_events(user_id, limit=limit, offset=offset),
            "limit": limit,
            "offset": offset,
        }

    return json_response(start_response, "200 OK", deps.run_db(_payload))


def _referrals(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)

    async def _payload(db: Any) -> dict[str, Any]:
        await db.ensure_user(user_id)
        summary = await db.referral_summary(user_id)
        return {
            "invited_count": int(summary["invited"]),
            "referral_code": await db.ensure_referral_code(user_id),
        }

    return json_response(start_response, "200 OK", deps.run_db(_payload))


def register(router: Router, deps: AppDependencies) -> None:
    router.add("GET", "/api/v1/me", _me, name="account.me")
    router.add("GET", "/api/v1/me/plan", _plan, name="account.plan")
    router.add("GET", "/api/v1/me/credits", _credits, name="account.credits")
    router.add("GET", "/api/v1/me/credits/events", _credit_events, name="account.credits.events")
    router.add("GET", "/api/v1/me/referrals", _referrals, name="account.referrals")
