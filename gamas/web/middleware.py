"""The web middleware pipeline: session resolution, CSRF, and API gates.

This module owns the *order* of the security-critical checks (session before
CSRF, CSRF before the dispatcher) and nothing about the handlers themselves.
Each step is a small function so the ordering stays explicit and reviewable;
nothing is imported lazily inside the hot path.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from gamas import web_auth
from gamas.http.wsgi import json_response

from .context import cookie_value, set_cookie
from .deps import AppDependencies
from .csrf import csrf_error

_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

CSRF_REQUIRED = "csrf"


def mutating_method(method: str) -> bool:
    return method in _MUTATING_METHODS


@dataclass(frozen=True)
class SessionGate:
    """The result of resolving the private session for one request.

    Either ``session`` is the live session (and ``response`` is ``None``), or
    ``response`` is a ready-to-return error response (and ``session`` is
    ``None``).
    """

    session: Any | None
    response: list[bytes] | None


def session_cookies(
    environ: dict[str, Any], cookie_token: str, csrf_token: str
) -> list[tuple[str, str]]:
    max_age = web_auth.SESSION_TTL_DAYS * 86_400
    return [
        set_cookie(
            environ,
            web_auth.SESSION_COOKIE,
            cookie_token,
            http_only=True,
            max_age=max_age,
        ),
        set_cookie(
            environ,
            web_auth.CSRF_COOKIE,
            csrf_token,
            http_only=False,
            max_age=max_age,
        ),
    ]


def resolve_private_session(
    ctx: Any, deps: AppDependencies, start_response: Callable
) -> SessionGate:
    """Resolve the private session, or produce the exact 401 response to return.

    Ordering is a hard security property: an unauthenticated or expired
    request never dispatches into account/payment/job code, and the expired
    cookie is cleared so the browser stops resending it.
    """
    raw = cookie_value(ctx.environ, web_auth.SESSION_COOKIE)
    if not raw:
        return SessionGate(
            None,
            json_response(
                start_response,
                "401 Unauthorized",
                {"error": "authentication_required"},
                method=ctx.method,
            ),
        )
    session = deps.run_db(lambda db: web_auth.load_session(db, raw))
    if session is None:
        return SessionGate(
            None,
            json_response(
                start_response,
                "401 Unauthorized",
                {"error": "session_expired"},
                method=ctx.method,
                extra_headers=[
                    set_cookie(
                        ctx.environ,
                        web_auth.SESSION_COOKIE,
                        "",
                        http_only=True,
                        max_age=0,
                    )
                ],
            ),
        )
    return SessionGate(session, None)


def csrf_check(ctx: Any, session: Any) -> str | None:
    """The 403 error code for mutating requests, or ``None`` when clean."""
    if not mutating_method(ctx.method):
        return None
    return csrf_error(ctx.environ, session)


def unknown_api_path(path: str) -> bool:
    from . import paths

    return not paths.known_api_path(path)


def unknown_api_response(start_response: Callable, ctx_method: str) -> list[bytes]:
    return json_response(
        start_response, "404 Not Found", {"error": "not found"}, method=ctx_method
    )
