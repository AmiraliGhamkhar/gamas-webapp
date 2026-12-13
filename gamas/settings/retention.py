"""Retention sweeps and the per-user delivered-artifact cap.

Parsed once from the environment by :meth:`RetentionSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

from dataclasses import dataclass

from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin


@dataclass(frozen=True, slots=True)
class RetentionSettings(DomainFieldsMixin):
    """Retention sweeps and the per-user delivered-artifact cap."""

    document_retention_days: int = 0
    learning_retention_days: int = 0
    audit_retention_days: int = 0
    holds_retention_days: int = 0
    library_max_items: int = 50

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> RetentionSettings:
        """Parse the retention settings from the environment."""
        document_retention_days = primitives.env_int("DOCUMENT_RETENTION_DAYS", 0, minimum=0, maximum=3650)
        learning_retention_days = primitives.env_int("LEARNING_RETENTION_DAYS", 0, minimum=0, maximum=3650)
        audit_retention_days = primitives.env_int("AUDIT_RETENTION_DAYS", 0, minimum=0, maximum=3650)
        holds_retention_days = primitives.env_int("HOLDS_RETENTION_DAYS", 0, minimum=0, maximum=3650)
        library_max_items = primitives.env_int("LIBRARY_MAX_ITEMS", 50, minimum=1, maximum=10_000)
        return cls(
            document_retention_days=document_retention_days,
            learning_retention_days=learning_retention_days,
            audit_retention_days=audit_retention_days,
            holds_retention_days=holds_retention_days,
            library_max_items=library_max_items,
        )
