"""Public composition entry point for the Gamas web surface.

``make_wsgi_app`` is the single production entry point. The real work lives in
the :mod:`gamas.web` package; this module only preserves the historic import
surface (``make_wsgi_app``, ``from_web_env``, ``_env_file_stamp``,
``_env_settings_cache``, the per-IP budget constants and the security-header
helpers) that the deployment and the test suite import or patch.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Callable

from dotenv import dotenv_values

from . import payment_gateway, web_auth
from .config import PROJECT_DIR, Settings, from_web_env

# Re-exports: tests patch these names on this module, so the production path
# must go through the functions below and never a private alias.
from .web.deps import AppDependencies, AppContext
from .web.app import build_app
from .web.security_headers import (
    HSTS_VALUE,
    CSP_CONNECT_SRC_ENV,
    CSP_IMG_SRC_ENV,
    SPA_CONTENT_SECURITY_POLICY,
    apply_security_headers,
    spa_content_security_policy,
    with_security_headers,
)

__all__ = [
    "AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE",
    "AUTH_OTP_POSTS_PER_IP_PER_MINUTE",
    "HSTS_VALUE",
    "SPA_CONTENT_SECURITY_POLICY",
    "AppDependencies",
    "AppContext",
    "apply_security_headers",
    "from_web_env",
    "make_wsgi_app",
    "with_security_headers",
]

logger = logging.getLogger(__name__)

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
    """``from_web_env()`` once per process; re-parsed only when ``.env`` changes.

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


from .web.limiters import (  # noqa: E402
    AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE,
    AUTH_OTP_POSTS_PER_IP_PER_MINUTE,
)


def _spa_policy_from_env() -> str:
    """CSP including operator origins from the process environment or ``.env``."""
    values: dict[str, str | None] = {}
    for candidate in (PROJECT_DIR / ".env", Path.cwd() / ".env"):
        if candidate.is_file():
            values.update(dotenv_values(candidate))
            break
    values.update(os.environ)  # process variables override .env, as elsewhere
    return spa_content_security_policy(
        connect_src=values.get(CSP_CONNECT_SRC_ENV) or "",
        img_src=values.get(CSP_IMG_SRC_ENV) or "",
    )


def make_wsgi_app(
    settings: Settings | None = None,
    *,
    web_dist: Path | None = None,
    private_assets_dir: Path | None = None,
    root_spa: bool = False,
    otp_sender: web_auth.OtpSender | None = None,
    gateway: payment_gateway.PaymentGateway | None = None,
) -> Callable:
    """Create a WSGI callable for ``/api/*``, ``/api/v1/*``, and the Gamas Web SPA.

    ``web_dist`` is the built web SPA directory; ``None`` defaults to
    ``<repo>/web/dist``. ``otp_sender`` is the one-time-code delivery channel
    for web verification and recovery. ``None`` defers to
    :func:`web_auth.otp_sender_from_env`; with nothing configured, the
    dependent flows are refused honestly (``503``) instead of pretending a
    message was sent. ``gateway`` is the online payment gateway adapter;
    ``None`` defers to :func:`payment_gateway.payment_gateway_from_env`.
    """
    dist_dir = (
        Path(web_dist)
        if web_dist is not None
        else Path(__file__).resolve().parent.parent / "web" / "dist"
    )
    otp_delivery = (
        otp_sender if otp_sender is not None else web_auth.otp_sender_from_env()
    )
    pay_gateway = (
        gateway
        if gateway is not None
        else payment_gateway.payment_gateway_from_env()
    )

    # The explicit per-app context: owns the clients (OTP sender, payment
    # gateway), the limiter pools and the gzip cache. ``_cached_env_settings``
    # stays module-level so tests can reset/patch it; the context calls it
    # through ``settings_resolver``.
    context = AppContext(
        settings=settings,
        web_dist=dist_dir,
        private_assets_dir=private_assets_dir,
        root_spa=root_spa,
        otp_delivery=otp_delivery,
        pay_gateway=pay_gateway,
        settings_resolver=_cached_env_settings,
    )
    return with_security_headers(build_app(context), policy=_spa_policy_from_env())
