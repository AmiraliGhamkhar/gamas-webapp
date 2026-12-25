"""Rewards routes: balance/history, catalog, redeem.

The catalog, the rules, the debit and the credit grant all live in one
transaction owned by the repository; the handler only translates the outcome.
Client-supplied balances are never read, and nothing is reported as granted
until the transaction that wrote the credit lot has committed.
"""

from __future__ import annotations

from typing import Any, Callable, cast

import logging

from gamas.credits import seconds_to_credits
from gamas.db_core import UserBannedError
from gamas.http.wsgi import json_response
from gamas.rewards import REWARD_CATALOG as _REWARD_CATALOG

from ..context import RequestContext
from ..deps import AppDependencies
from ..errors import error_response
from ..router import Router

logger = logging.getLogger(__name__)


def _balance(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)

    async def _payload(db: Any) -> dict[str, Any]:
        pts = await db.study_packs.reward_points_balance(user_id)
        hist_rows = await db.rewards.history(user_id, limit=50)
        return {"balance": int(pts), "history": hist_rows}

    return json_response(start_response, "200 OK", deps.run_db(_payload))


def _catalog(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    return json_response(
        start_response,
        "200 OK",
        {
            "catalog": [
                {**c, "credits": seconds_to_credits(int(c.get("credit_seconds") or 0))}
                for c in _REWARD_CATALOG
                if c.get("enabled", True)
            ]
        },
    )


def _redeem(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    body = ctx.body
    code = str(body.get("reward_code") or "").strip()
    client_key = body.get("idempotency_key")
    if client_key is None:
        client_key = ctx.environ.get("HTTP_IDEMPOTENCY_KEY")
    if client_key is not None and not isinstance(client_key, str):
        return json_response(
            start_response,
            "400 Bad Request",
            {"error": "idempotency_key must be a string"},
        )

    async def _run(db: Any) -> dict[str, Any]:
        if await db.is_banned(int(user_id)):
            raise UserBannedError("account is banned")
        result = await db.rewards.redeem(user_id, code, idempotency_key=client_key)
        result["available_seconds"] = int(await db.available_seconds(int(user_id)))
        return cast("dict[str, Any]", result)

    try:
        result = deps.run_db(_run)
    except UserBannedError as exc:
        return error_response("rewards.redeem", exc, start_response)
    except Exception as exc:  # noqa: BLE001
        # Nothing was committed: no points were spent and no credit was granted,
        # so this is the only honest answer (the table carries that detail).
        return error_response("rewards.redeem", exc, start_response)
    if not result.get("ok"):
        error = str(result.get("error") or "")
        if error in {"unknown_reward", "reward_expired"}:
            return json_response(
                start_response,
                "400 Bad Request",
                {"error": "invalid or disabled reward_code"},
            )
        if error == "usage_limit":
            return json_response(
                start_response,
                "400 Bad Request",
                {"error": "usage limit reached"},
            )
        if error == "insufficient_points":
            return json_response(
                start_response,
                "400 Bad Request",
                {
                    "error": "insufficient points",
                    "balance": int(result.get("reward_points") or 0),
                },
            )
        logger.warning("reward redeem returned unexpected error=%s user=%s", error, user_id)
        return json_response(
            start_response,
            "400 Bad Request",
            {
                "error": "redemption_not_completed",
                "detail": error or "unknown_error",
            },
        )

    payload = {
        "balance": int(result["reward_points"]),
        "credits_granted": seconds_to_credits(int(result["credit_seconds_granted"])),
        "credit_seconds_granted": int(result["credit_seconds_granted"]),
        "credited": bool(result.get("credited")),
        "reward_code": str(result["reward_code"]),
        "redemption_id": int(result["redemption_id"]),
        "ledger_id": result.get("ledger_id"),
        "available_credits": seconds_to_credits(int(result.get("available_seconds") or 0)),
        "available_seconds": int(result.get("available_seconds") or 0),
        "idempotent": bool(result.get("idempotent")),
    }
    return json_response(start_response, "200 OK", payload)


def register(router: Router, deps: AppDependencies) -> None:
    router.add("GET", "/api/v1/rewards/balance", _balance, name="rewards.balance")
    router.add("GET", "/api/v1/rewards/catalog", _catalog, name="rewards.catalog")
    router.add("POST", "/api/v1/rewards/redeem", _redeem, name="rewards.redeem")
