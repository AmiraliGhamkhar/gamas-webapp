"""Health probes: shallow and deep.

The shallow probe (``/api/health``) stays cheap and stable for load balancers;
the deep probe (``/api/v1/healthz``) is the one uptime monitors should use
because it actually reaches the database.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from gamas.http.wsgi import json_response

from .. import helpers
from ..deps import AppDependencies
from ..router import Router

logger = logging.getLogger(__name__)


async def _healthz(db: Any) -> dict[str, Any]:
    await db.ping()
    return {
        "status": "ok",
        "db": "ok",
        "time": helpers.utc_now_iso(),
    }


def _shallow(ctx: Any, _deps: AppDependencies, start_response: Callable) -> list[bytes]:
    return json_response(
        start_response, "200 OK", {"status": "ok"}, method=ctx.method
    )


def _deep(ctx: Any, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    try:
        payload = deps.run_db(_healthz)
        return json_response(start_response, "200 OK", payload, method=ctx.method)
    except Exception:
        logger.warning("healthz database check failed", exc_info=True)
        return json_response(
            start_response,
            "503 Service Unavailable",
            {"status": "error", "db": "down"},
            method=ctx.method,
        )


def register(router: Router, deps: AppDependencies) -> None:
    router.add(("GET", "HEAD"), "/api/health", _shallow, name="health.shallow")
    router.add(("GET", "HEAD"), "/api/v1/health", _shallow, name="health.shallow")
    router.add(("GET", "HEAD"), "/api/v1/healthz", _deep, name="health.deep")
