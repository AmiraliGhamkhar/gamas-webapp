"""The Gamas Web API route table, assembled from the per-domain modules.

Order matters only inside a domain (first match wins, and a handler may fall
through with ``None``); domains never share a path. Every non-``/api/`` path
goes to the static SPA fallback.
"""

from __future__ import annotations

from . import account, admin, auth, blog, explore, health, jobs, library, payments, review, static
from .router import Route, Router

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

ROUTER = Router(ROUTES, fallback=static.serve_spa, form_prefix=auth.AUTH_PREFIX)
