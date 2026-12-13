"""Per-app services and the per-request context every handler receives."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from .. import payment_gateway, web_auth
from ..config import Settings
from ..db import Database
from ..db_broker import db_reuse_enabled, get_broker
from ..http_utils import _json_response, _query_params, _read_json_body
from .http import NOT_FOUND, SlidingWindowLimiter


async def with_db(cfg: Settings, fn: Callable[[Database], Awaitable[Any]]) -> Any:
    """Run ``fn`` against the configured database.

    One shared connection per data file per process (~5-8x request capacity);
    ``GAMAS_DB_REUSE=0`` restores the connect/close-per-request path, and
    ``:memory:`` databases can never be shared.
    """
    db_path = str(cfg.db_path)
    if db_reuse_enabled() and db_path not in {":memory:", ""}:
        return await get_broker().run(Path(db_path), fn)
    db = Database(cfg.db_path)
    await db.connect()
    try:
        return await fn(db)
    finally:
        await db.close()


@dataclass(eq=False)
class AppServices:
    """Everything one ``make_wsgi_app`` instance owns, built once per app.

    The limiters live here, so their budgets are per app (per worker), exactly
    as when they were closure variables of ``make_wsgi_app``.
    """

    settings: Settings | None
    settings_loader: Callable[[], Settings]
    dist_dir: Path
    root_spa: bool
    private_assets_dir: Path | None
    otp_sender: web_auth.OtpSender | None
    gateway: payment_gateway.PaymentGateway | None
    credential_limiter: SlidingWindowLimiter
    otp_limiter: SlidingWindowLimiter
    payment_limiter: SlidingWindowLimiter

    def get_settings(self) -> Settings:
        return self.settings if self.settings is not None else self.settings_loader()

    def assets_root(self, cfg: Settings) -> Path:
        if self.private_assets_dir is not None:
            return Path(self.private_assets_dir)
        return Path(cfg.temp_dir).parent / "private_assets"


@dataclass(eq=False)
class RequestContext:
    """One request: WSGI pair, routing result, resolved session and services."""

    environ: dict[str, Any]
    start_response: Callable
    services: AppServices
    method: str
    path: str
    match: re.Match[str] | None = None
    session: web_auth.Session | None = None
    _cfg: Settings | None = field(default=None, repr=False)
    _body: dict[str, Any] | None = field(default=None, repr=False)

    # ----------------------------------------------------------- resources
    @property
    def cfg(self) -> Settings:
        """Settings, resolved at most once per request."""
        if self._cfg is None:
            self._cfg = self.services.get_settings()
        return self._cfg

    @property
    def user_id(self) -> int:
        assert self.session is not None, "session-gated handler without a session"
        return self.session.user_id

    @property
    def gateway(self) -> payment_gateway.PaymentGateway | None:
        return self.services.gateway

    @property
    def otp_sender(self) -> web_auth.OtpSender | None:
        return self.services.otp_sender

    @property
    def remote_addr(self) -> str:
        return str(self.environ.get("REMOTE_ADDR") or "")

    @property
    def params(self) -> dict[str, str]:
        return _query_params(self.environ)

    @property
    def body(self) -> dict[str, Any]:
        """The JSON object body, read lazily on first use (``{}`` when absent)."""
        if self._body is None:
            self._body = _read_json_body(self.environ)
        return self._body

    def group(self, index: int) -> str:
        assert self.match is not None
        return self.match.group(index)

    def run(self, fn: Callable[[Database], Awaitable[Any]]) -> Any:
        """Run one database unit of work synchronously (WSGI is sync)."""
        return asyncio.run(with_db(self.cfg, fn))

    # ----------------------------------------------------------- responses
    def json(
        self,
        status: str,
        payload: Any,
        *,
        extra_headers: list[tuple[str, str]] | None = None,
        cache_control: str = "no-store",
    ) -> list[bytes]:
        """JSON response; a ``HEAD`` request gets the headers and an empty body."""
        return _json_response(
            self.start_response,
            status,
            payload,
            method=self.method,
            extra_headers=extra_headers,
            cache_control=cache_control,
        )

    def error(self, status: str, code: str) -> list[bytes]:
        return self.json(status, {"error": code})

    def not_found(self) -> list[bytes]:
        return self.json("404 Not Found", NOT_FOUND)
