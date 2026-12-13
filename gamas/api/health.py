"""Health endpoints: a cheap liveness probe and a database-backed deep check."""

from __future__ import annotations

import logging
from typing import Any

from ..db import Database
from .context import RequestContext
from .http import utc_now_iso
from .router import PUBLIC, route

logger = logging.getLogger("gamas.webapp_api")


def health(ctx: RequestContext) -> Any:
    return ctx.json("200 OK", {"status": "ok"})


async def _healthz(db: Database) -> dict[str, Any]:
    await db.db.execute_fetchall("SELECT 1")
    return {"status": "ok", "db": "ok", "time": utc_now_iso()}


def healthz(ctx: RequestContext) -> Any:
    """Deep health for uptime monitors.

    The shallow ``/api/health`` must stay cheap and stable, so database
    reachability lives here. Settings resolution is inside the guarded block,
    as before: any failure is an honest ``503``.
    """
    try:
        payload = ctx.run(_healthz)
        return ctx.json("200 OK", payload)
    except Exception:
        logger.warning("healthz database check failed", exc_info=True)
        return ctx.json("503 Service Unavailable", {"status": "error", "db": "down"})


ROUTES = (
    route("GET HEAD", "/api/health", health, auth=PUBLIC),
    route("GET HEAD", "/api/v1/health", health, auth=PUBLIC),
    route("GET HEAD", "/api/v1/healthz", healthz, auth=PUBLIC),
)
