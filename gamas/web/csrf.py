"""Double-submit CSRF check for state-changing browser requests."""

from __future__ import annotations

import hmac
from typing import Any

from gamas import web_auth

from .context import cookie_value


def csrf_error(environ: dict[str, Any], session: Any | None) -> str | None:
    """Return ``"csrf"`` when the check fails, else ``None``.

    The ``X-CSRF-Token`` header must equal the readable ``gamas_csrf`` cookie
    and hash to the authenticated session's stored ``csrf_hash``.
    """
    token = str(environ.get("HTTP_X_CSRF_TOKEN") or "")
    cookie = cookie_value(environ, web_auth.CSRF_COOKIE)
    if not token or not cookie or not hmac.compare_digest(token, cookie):
        return "csrf"
    if session is not None and not hmac.compare_digest(
        web_auth.token_digest(token), session.csrf_hash
    ):
        return "csrf"
    return None
