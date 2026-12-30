"""Shared provider health/cooldown view.

Both the request handler (WSGI) and the durable worker consult this store, so a
provider that just failed is temporarily deprioritized everywhere. The durable
record lives in ``asr_provider_health``; an in-process cache keeps selection
cheap and lets a single process react to its own recent failure without a read.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .db import AsrRepository


class ProviderHealthStore:
    """Process-local cache over the durable health table."""

    def __init__(self, repo: AsrRepository, *, cooldown_seconds: float = 120.0) -> None:
        self._repo = repo
        self._cooldown_seconds = float(cooldown_seconds)
        # provider -> datetime of last in-process failure
        self._recent_failure: dict[str, datetime] = {}

    async def is_available(self, provider: str, *, now: datetime | None = None) -> bool:
        """External providers are unavailable during their local cooldown."""
        now = now or datetime.now()
        recent = self._recent_failure.get(provider)
        if recent is not None and (now - recent).total_seconds() < self._cooldown_seconds:
            return False
        record = await self._repo.health_record(provider)
        if bool(record.get("healthy", 1)):
            return True
        last_err = record.get("last_error_at")
        if not last_err:
            return False
        try:
            err_dt = datetime.fromisoformat(str(last_err))
            ref_now = now if err_dt.tzinfo is None else now.astimezone(err_dt.tzinfo)
            return (ref_now - err_dt).total_seconds() >= self._cooldown_seconds
        except (TypeError, ValueError):
            return False

    async def note_success(self, provider: str) -> None:
        self._recent_failure.pop(provider, None)
        await self._repo.record_provider_success(provider)

    async def note_failure(self, provider: str, *, error_code: str | None = None) -> None:
        self._recent_failure[provider] = datetime.now()
        await self._repo.record_provider_failure(provider, error_code=error_code)

    async def snapshot(self) -> dict[str, dict[str, Any]]:
        return await self._repo.all_health()
