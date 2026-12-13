"""Auth and the administrator allowlist.

Parsed once from the environment by :meth:`AuthSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

import re

import logging

from dataclasses import dataclass

from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin


logger = logging.getLogger("gamas.config")


def _parse_admin_ids(raw: str) -> frozenset[int]:
    """Parse ``ADMIN_IDS``: positive internal account IDs, joined by , or space."""
    ids: set[int] = set()
    for part in re.split(r"[,\s]+", raw):
        if not part:
            continue
        try:
            value = int(part)
        except ValueError:
            logger.warning("Ignoring non-numeric ADMIN_IDS entry: %r", part)
            continue
        if value > 0:
            ids.add(value)
    return frozenset(ids)



@dataclass(frozen=True, slots=True)
class AuthSettings(DomainFieldsMixin):
    """Auth and the administrator allowlist."""

    admin_ids: frozenset[int]

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> AuthSettings:
        """Parse the auth settings from the environment."""
        admin_ids = _parse_admin_ids(primitives.env("ADMIN_IDS"))
        return cls(
            admin_ids=admin_ids,
        )
