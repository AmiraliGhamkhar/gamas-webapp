"""The one mixin every domain dataclass inherits.

Kept in its own module so the domain modules do not import
:mod:`gamas.settings.domains` (which imports them): the mixin holds only the
``from_settings`` copier, while ``DOMAINS`` and the ``settings.<domain>``
accessors live in :mod:`gamas.settings.domains`.
"""

from __future__ import annotations

from dataclasses import fields
from typing import Any, Self


class DomainFieldsMixin:
    """Build a domain view from any object exposing the same attributes."""

    @classmethod
    def from_settings(cls, source: Any, aliases: dict[str, str] | None = None) -> Self:
        """Copy this domain's attributes off ``source``.

        ``aliases`` maps a domain attribute to the historical flat attribute it
        mirrors. Every other attribute is copied verbatim, so a view can never
        disagree with the flat ``Settings`` value it came from.
        """
        aliases = aliases or {}
        values = {}
        for item in fields(cls):  # type: ignore[arg-type]
            values[item.name] = getattr(source, aliases.get(item.name, item.name))
        return cls(**values)
