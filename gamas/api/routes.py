"""The Gamas Web API route table, assembled from the per-domain modules.

Order matters only inside a domain (first match wins, and a handler may fall
through with ``None``); domains never share a path.
"""

from __future__ import annotations

from typing import Any

from . import account, admin, auth, blog, explore, health, jobs, library, payments, review
from .context import RequestContext
from .router import Route, Router


def _no_fallback(ctx: RequestContext) -> Any:
    return ctx.not_found()


ROUTES: tuple[Route, ...] = (
    *health.ROUTES,
    *blog.ROUTES,
    *library.ROUTES,
    *review.ROUTES,
    *explore.ROUTES,
    *jobs.ROUTES,
    *admin.ROUTES,
    *payments.ROUTES,
    *auth.ROUTES,
    *account.ROUTES,
)

ROUTER = Router(ROUTES, fallback=_no_fallback, form_prefix=auth.AUTH_PREFIX)
