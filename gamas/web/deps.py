"""AppContext — the per-app dependency container (Phase 7 Part C).

Built once per ``make_wsgi_app`` call in the composition root and owned by
the WSGI app it returns. It owns the per-app objects: the OTP and payment
gateway clients, the three rate-limiter pools and the gzip static-asset
cache. Handlers receive this object; no handler reads a module-level
global.

``AppDependencies`` is the pre-Phase-7 name kept as a module-level alias
(``AppContext`` is the same class object), so existing imports,
annotations and test references keep working unchanged.

Process-scoped state deliberately stays outside the context behind its
existing module-level accessors and reset hooks: ``METRICS``, the
``db_broker``, the capacity/LLM-cooldown registries, the dummy OTP-code
hash in ``web_auth`` and the env-settings cache in ``webapp_api`` (which
tests reset and patch directly; ``web.settings.get_settings`` is a thin
shim delegating to it).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from gamas.config import Settings
from gamas.db import Database
from gamas.db_broker import db_reuse_enabled, get_broker

from .limiters import (
    AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE,
    AUTH_OTP_POSTS_PER_IP_PER_MINUTE,
    PAYMENT_POSTS_PER_IP_PER_MINUTE,
    SlidingWindowLimiter,
)
from .settings import get_settings as _resolve_settings

_DEFAULT_SETTINGS = lambda: _resolve_settings(None)  # noqa: E731


class AppContext:
    """Per-app clients, pools and caches wired into the WSGI stack."""

    def __init__(
        self,
        *,
        settings: Settings | None,
        web_dist: Path,
        private_assets_dir: Path | None,
        root_spa: bool,
        otp_delivery: Any,
        pay_gateway: Any,
        gzip_cache: dict[tuple[str, int, int], bytes] | None = None,
        clock: Callable[[], datetime] | None = None,
        settings_resolver: Callable[[], Settings] | None = None,
    ) -> None:
        self._explicit_settings = settings
        self._settings_resolver = settings_resolver
        self.web_dist = web_dist
        self.private_assets_dir = private_assets_dir
        self.root_spa = root_spa
        self._otp_delivery = otp_delivery
        self._pay_gateway = pay_gateway
        self.gzip_cache = gzip_cache if gzip_cache is not None else {}
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.credential_limiter = SlidingWindowLimiter(
            AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE, 60.0
        )
        self.otp_limiter = SlidingWindowLimiter(
            AUTH_OTP_POSTS_PER_IP_PER_MINUTE, 60.0
        )
        self.payment_limiter = SlidingWindowLimiter(
            PAYMENT_POSTS_PER_IP_PER_MINUTE, 60.0
        )

    @property
    def settings(self) -> Settings:
        if self._explicit_settings is not None:
            return self._explicit_settings
        # The production composition root passes the webapp_api-local
        # resolver so tests patching it there keep working; everything else
        # falls back to the module default.
        resolver = self._settings_resolver if self._settings_resolver is not None else _DEFAULT_SETTINGS
        return resolver()

    @property
    def otp_delivery(self) -> Any:
        return self._otp_delivery

    @property
    def pay_gateway(self) -> Any:
        return self._pay_gateway

    def clock(self) -> datetime:
        return self._clock()

    async def _with_db(self, fn: Callable[[Database], Awaitable[Any]]) -> Any:
        # One shared connection per data file per process (~5-8x request
        # capacity); GAMAS_DB_REUSE=0 restores the connect/close-per-request
        # path, and :memory: databases can never be shared.
        cfg = self.settings
        db_path = str(cfg.db_path)
        if db_reuse_enabled() and db_path not in {":memory:", ""}:
            return await get_broker().run(Path(db_path), fn)
        db = Database(cfg.db_path)
        await db.connect()
        try:
            return await fn(db)
        finally:
            await db.close()

    def run_db(self, fn: Callable[[Database], Awaitable[Any]]) -> Any:
        """Run ``fn(db)`` on the owner event loop and return its result."""
        return asyncio.run(self._with_db(fn))


#: Pre-Phase-7 name: same class object, kept for existing imports/annotations.
AppDependencies = AppContext


def run_db(deps: AppContext, fn: Callable[[Database], Awaitable[Any]]) -> Any:
    """One helper for every route: run ``fn`` against the shared database."""
    return deps.run_db(fn)
