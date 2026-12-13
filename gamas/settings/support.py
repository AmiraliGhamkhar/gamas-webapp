"""Per-user support-ticket admission.

Parsed once from the environment by :meth:`SupportSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

from dataclasses import dataclass

from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin


@dataclass(frozen=True, slots=True)
class SupportSettings(DomainFieldsMixin):
    """Per-user support-ticket admission."""

    support_max_open_tickets: int = 3
    support_ticket_cooldown_seconds: int = 600

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> SupportSettings:
        """Parse the support settings from the environment."""
        support_max_open_tickets = primitives.env_int("SUPPORT_MAX_OPEN_TICKETS", 3, minimum=1, maximum=1000)
        support_ticket_cooldown_seconds = (
            primitives.env_int(
                "SUPPORT_TICKET_COOLDOWN_SECONDS", 600, minimum=0, maximum=86400
            )
        )
        return cls(
            support_max_open_tickets=support_max_open_tickets,
            support_ticket_cooldown_seconds=support_ticket_cooldown_seconds,
        )
