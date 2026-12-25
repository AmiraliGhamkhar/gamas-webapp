"""Public plan catalog — ``GET /api/v1/plans``.

The web pricing page shows real server prices without any credential.
"""

from __future__ import annotations

from typing import Any, Callable

from gamas.billing import plan_row_seconds
from gamas.credits import (
    BOOKLET_GENERATION_CREDITS,
    EXPORT_CREDITS,
    QUESTION_GENERATION_CREDITS,
    seconds_to_credits,
)
from gamas.http.wsgi import json_response

from ..deps import AppDependencies
from ..router import Router


async def _plans(db: Any) -> dict[str, Any]:
    rows = await db.plans()
    return {
        "plans": [
            {
                "code": row["code"],
                "credits": seconds_to_credits(
                    plan_row_seconds(row.get("credits"), row["hours"])
                ),
                # Deprecated (API_CONTRACT): a pack is sized in credits.
                "hours": row["hours"],
                "price": int(row["price"]),
                "original_price": (
                    int(row["original_price"])
                    if row.get("original_price") is not None
                    else None
                ),
                "validity_days": row.get("validity_days"),
            }
            for row in rows
            if int(row["price"]) > 0
        ],
        # What operations cost, in credits (server tariffs; never client-set).
        "tariffs": {
            "booklet_credits": BOOKLET_GENERATION_CREDITS,
            "question_credits": QUESTION_GENERATION_CREDITS,
            "export_credits": EXPORT_CREDITS,
        },
    }


def _list(ctx: Any, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    return json_response(
        start_response,
        "200 OK",
        deps.run_db(_plans),
        method=ctx.method,
    )


def register(router: Router, deps: AppDependencies) -> None:
    router.add(("GET", "HEAD"), "/api/v1/plans", _list, name="plans.list")
