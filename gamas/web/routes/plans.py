"""Public plan catalog — ``GET /api/v1/plans``.

The web pricing page shows real server prices without any credential.
"""

from __future__ import annotations

from typing import Any, Callable

from gamas.http.wsgi import json_response

from ..deps import AppDependencies
from ..router import Router


async def _plans(db: Any) -> dict[str, Any]:
    rows = await db.plans()
    return {
        "plans": [
            {
                "code": row["code"],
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
        ]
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
