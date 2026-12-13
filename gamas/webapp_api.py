"""Stdlib WSGI JSON API & static Gamas Web SPA handler for cPanel Passenger.

This module is the composition root of the HTTP layer and nothing more:

* the routes live in :mod:`gamas.api`, one module per domain, assembled into
  the :data:`gamas.api.routes.ROUTER` table (``(methods, pattern, auth,
  handler)`` rows, the same shape as ``web_admin._ROUTES``);
* cross-cutting request plumbing is in :mod:`gamas.api.http` (cookies, CSRF,
  limiters, ranges, gzip) and :mod:`gamas.api.gates` (session/CSRF/budget
  gates);
* :func:`make_wsgi_app` builds the per-app :class:`~gamas.api.context.AppServices`,
  wraps each request in a :class:`~gamas.api.context.RequestContext`, hands it
  to the router and keeps :func:`with_security_headers` as the outermost layer.

The process-wide settings cache stays here (tests patch it by name), and the
names other code imports from this module are re-exported below.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

from . import payment_gateway, web_auth
from .api.context import AppServices, RequestContext
from .api.http import (
    AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE,
    AUTH_OTP_POSTS_PER_IP_PER_MINUTE,
    PAYMENT_POSTS_PER_KEY_PER_MINUTE,
    SlidingWindowLimiter,
    decode_path_info,
)
from .api.routes import ROUTER
from .api.security import (
    HSTS_VALUE,
    SPA_CONTENT_SECURITY_POLICY,
    apply_security_headers,
    with_security_headers,
)
from .config import PROJECT_DIR, Settings, from_web_env

__all__ = [
    "AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE",
    "AUTH_OTP_POSTS_PER_IP_PER_MINUTE",
    "HSTS_VALUE",
    "SPA_CONTENT_SECURITY_POLICY",
    "apply_security_headers",
    "make_wsgi_app",
    "with_security_headers",
]

logger = logging.getLogger(__name__)

# Every API path the router declares. An ``/api/`` path outside these is a
# 404 before authentication, never the SPA. Both are derived from the route
# table, so adding a route is the only way to add a known path; the
# route-contract tests require a snapshot row for each.
_API_PATHS = ROUTER.literal_paths
_API_PATH_PATTERNS = ROUTER.patterns


def _known_api_path(path: str) -> bool:
    return ROUTER.is_known(path)


# --------------------------------------------------------------- settings cache
_env_settings_cache: tuple[tuple[Any, ...], Settings] | None = None


def _env_file_stamp() -> tuple[Any, ...]:
    """Cheap staleness key for the ``.env`` files ``from_env`` would load."""
    stamp: list[Any] = []
    for candidate in (PROJECT_DIR / ".env", Path.cwd() / ".env"):
        try:
            stat = candidate.stat()
        except OSError:
            stamp.append(None)
        else:
            stamp.append((stat.st_mtime_ns, stat.st_size))
    return tuple(stamp)


def _cached_env_settings() -> Settings:
    """``from_env()`` once per process; re-parsed only when ``.env`` changes.

    Production calls ``make_wsgi_app()`` without explicit settings, and parsing
    ~100 environment variables on every request cost ~0.4 ms for a result that
    only changes when the deployment file changes.
    """
    global _env_settings_cache
    key = _env_file_stamp()
    if _env_settings_cache is not None and _env_settings_cache[0] == key:
        return _env_settings_cache[1]
    settings = from_web_env()
    _env_settings_cache = (key, settings)
    return settings


# ------------------------------------------------------------------ composer
def make_wsgi_app(
    settings: Settings | None = None,
    *,
    web_dist: Path | None = None,
    miniapp_dist: Path | None = None,
    private_assets_dir: Path | None = None,
    root_spa: bool = False,
    otp_sender: web_auth.OtpSender | None = None,
    gateway: payment_gateway.PaymentGateway | None = None,
) -> Callable:
    """Create a WSGI callable for ``/api/*``, ``/api/v1/*``, and the Gamas Web SPA.

    ``otp_sender`` is the one-time-code delivery channel for web verification
    and recovery. ``None`` defers to :func:`web_auth.otp_sender_from_env`; with
    nothing configured, the dependent flows are refused honestly (``503``)
    instead of pretending a message was sent.
    ``gateway`` is the online payment gateway adapter; ``None`` defers to
    :func:`payment_gateway.payment_gateway_from_env`.
    """
    resolved_dist = web_dist if web_dist is not None else miniapp_dist
    dist_dir = (
        Path(resolved_dist)
        if resolved_dist is not None
        else Path(__file__).resolve().parent.parent / "web" / "dist"
    )
    services = AppServices(
        settings=settings,
        settings_loader=_cached_env_settings,
        dist_dir=dist_dir,
        root_spa=root_spa,
        private_assets_dir=private_assets_dir,
        otp_sender=otp_sender if otp_sender is not None else web_auth.otp_sender_from_env(),
        gateway=gateway if gateway is not None else payment_gateway.payment_gateway_from_env(),
        # Per-app (per-worker) IP budgets for auth & payment POSTs.
        credential_limiter=SlidingWindowLimiter(AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE, 60.0),
        otp_limiter=SlidingWindowLimiter(AUTH_OTP_POSTS_PER_IP_PER_MINUTE, 60.0),
        payment_limiter=SlidingWindowLimiter(PAYMENT_POSTS_PER_KEY_PER_MINUTE, 60.0),
    )

    def app(environ: dict[str, Any], start_response: Callable) -> Any:
        path = decode_path_info(str(environ.get("PATH_INFO", "/") or "/"))
        method = (environ.get("REQUEST_METHOD") or "GET").upper()
        return ROUTER.dispatch(RequestContext(environ, start_response, services, method, path))

    return with_security_headers(app)
