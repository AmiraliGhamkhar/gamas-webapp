"""Cross-cutting request gates: sessions, CSRF and per-IP budgets.

The router calls these before a handler runs, so no handler re-implements
authentication. Each gate returns ``None`` to let the request through or the
finished error response.
"""

from __future__ import annotations

from typing import Any

from .. import web_auth
from .context import RequestContext
from .http import MUTATING_METHODS, clear_session_cookie, cookie_value, csrf_error

CREDENTIAL_LIMITER = "credential"
OTP_LIMITER = "otp"


def load_session(ctx: RequestContext) -> tuple[str, web_auth.Session | None]:
    """``(raw cookie, session)`` for the request's session cookie, if any."""
    raw = cookie_value(ctx.environ, web_auth.SESSION_COOKIE)
    if not raw:
        return raw, None
    return raw, ctx.run(lambda db: web_auth.load_session(db, raw))


def form_gate(ctx: RequestContext, limiter_name: str) -> Any:
    """Per-IP budget, then the anonymous double-submit CSRF pair.

    The budget is checked before any hashing or delivery work so a noisy
    client cannot make the process expensive; the durable per-account limits
    in :mod:`gamas.web_auth` still apply inside the handlers. Every
    state-changing auth call needs the CSRF pair, so a third-party page can
    never post a login or recovery form on behalf of a visiting browser.
    """
    services = ctx.services
    limiter = services.otp_limiter if limiter_name == OTP_LIMITER else services.credential_limiter
    if not limiter.allow(ctx.remote_addr):
        return ctx.error("429 Too Many Requests", "rate_limited")
    err = csrf_error(ctx.environ, None)
    if err:
        return ctx.error("403 Forbidden", err)
    return None


def require_session(ctx: RequestContext) -> Any:
    """Resolve the web session into ``ctx.session`` or answer 401/403.

    Every private API request is owned by an authenticated web session. User
    identity is never accepted from request data or a transport-specific
    header. Mutations also need the session-bound CSRF pair.
    """
    raw, session = load_session(ctx)
    if not raw:
        return ctx.error("401 Unauthorized", "authentication_required")
    if session is None:
        return ctx.json(
            "401 Unauthorized",
            {"error": "session_expired"},
            extra_headers=[clear_session_cookie(ctx.environ)],
        )
    ctx.session = session
    if ctx.method in MUTATING_METHODS:
        err = csrf_error(ctx.environ, session)
        if err:
            return ctx.error("403 Forbidden", err)
    return None
