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
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from gamas.config import Settings
from gamas.db import Database
from gamas.db_broker import db_reuse_enabled, get_broker

from .client_ip import TrustedProxies, resolve_client_ip, trusted_proxies_from_env
from .limiters import Limiter, build_editor_limiter, build_limiters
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
        self._guards: tuple[tuple[Limiter, Limiter, Limiter], TrustedProxies] | None = None
        self._guards_lock = threading.Lock()
        self._editor_limiter: Limiter | None = None

    def _request_guards(self) -> tuple[tuple[Limiter, Limiter, Limiter], TrustedProxies]:
        # Built on first use: resolving settings is what loads ``.env``, and
        # construction must stay free of it.
        with self._guards_lock:
            if self._guards is None:
                limiters = build_limiters(self.settings.db_path)
                self._guards = (limiters, trusted_proxies_from_env())
            return self._guards

    @property
    def credential_limiter(self) -> Limiter:
        return self._request_guards()[0][0]

    @property
    def otp_limiter(self) -> Limiter:
        return self._request_guards()[0][1]

    @property
    def payment_limiter(self) -> Limiter:
        return self._request_guards()[0][2]

    @property
    def editor_limiter(self) -> Limiter:
        """Per-user booklet editor write budget, built on first use."""
        with self._guards_lock:
            if self._editor_limiter is None:
                settings = self.settings
                self._editor_limiter = build_editor_limiter(
                    settings.db_path, int(getattr(settings, "editor_writes_per_minute", 120))
                )
            return self._editor_limiter

    def client_ip(self, environ: dict[str, Any]) -> str:
        """The address per-IP budgets are keyed on (see client_ip.py)."""
        return resolve_client_ip(environ, self._request_guards()[1])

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

    def _shared_db_path(self) -> Path | None:
        """The broker's key for this app, or ``None`` to connect per call."""
        db_path = str(self.settings.db_path)
        if db_reuse_enabled() and db_path not in {":memory:", ""}:
            return Path(db_path)
        return None

    async def _with_db(self, fn: Callable[[Database], Awaitable[Any]]) -> Any:
        # One shared connection per data file per process (~5-8x request
        # capacity); GAMAS_DB_REUSE=0 restores the connect/close-per-request
        # path, and :memory: databases can never be shared.
        shared = self._shared_db_path()
        if shared is not None:
            return await get_broker().run(shared, fn)
        db = Database(self.settings.db_path)
        await db.connect()
        try:
            return await fn(db)
        finally:
            await db.close()

    def run_db(self, fn: Callable[[Database], Awaitable[Any]]) -> Any:
        """Run ``fn(db)`` on the owner event loop and return its result."""
        shared = self._shared_db_path()
        if shared is not None:
            return get_broker().run_sync(shared, fn)
        return asyncio.run(self._with_db(fn))

    def run_db_read(self, fn: Callable[[Database], Awaitable[Any]]) -> Any:
        """Run a read-only ``fn(db)`` without blocking behind the write guard."""
        shared = self._shared_db_path()
        if shared is not None:
            return get_broker().run_read_sync(shared, fn)
        return asyncio.run(self._with_db(fn))


#: Pre-Phase-7 name: same class object, kept for existing imports/annotations.
AppDependencies = AppContext


def run_db(deps: AppContext, fn: Callable[[Database], Awaitable[Any]]) -> Any:
    """One helper for every route: run ``fn`` against the shared database."""
    return deps.run_db(fn)


def run_db_read(deps: AppContext, fn: Callable[[Database], Awaitable[Any]]) -> Any:
    """Run a read-only route callback without acquiring the write guard."""
    return deps.run_db_read(fn)
