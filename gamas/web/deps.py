"""AppDependencies — the per-app shared services a request handler may use.

Built once per ``make_wsgi_app`` call in the composition root. Handlers receive
this object; no handler reads a module-level global.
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


class AppDependencies:
    """Shared services wired into the WSGI middleware stack."""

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
    ) -> None:
        self._explicit_settings = settings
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
        return _resolve_settings(self._explicit_settings)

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


def run_db(deps: AppDependencies, fn: Callable[[Database], Awaitable[Any]]) -> Any:
    """One helper for every route: run ``fn`` against the shared database."""
    return deps.run_db(fn)
