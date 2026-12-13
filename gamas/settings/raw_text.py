"""The raw ``.txt`` fallback when delivery of the primary artifact fails.

Parsed once from the environment by :meth:`RawTextSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

from dataclasses import dataclass

from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin
from .resolvers import resolve_raw_text_profile


@dataclass(frozen=True, slots=True)
class RawTextSettings(DomainFieldsMixin):
    """The raw ``.txt`` fallback when delivery of the primary artifact fails."""

    raw_text_profile: str
    raw_fallback_file_chars: int
    raw_fallback_max_files: int

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> RawTextSettings:
        """Parse the raw text settings from the environment."""
        raw_text_profile = resolve_raw_text_profile(primitives.env("RAW_TEXT_PROFILE"))
        raw_fallback_file_chars = (
            primitives.env_int(
                "RAW_FALLBACK_FILE_CHARS", 100_000, minimum=1_000, maximum=400_000
            )
        )
        raw_fallback_max_files = (
            primitives.env_int(
                "RAW_FALLBACK_MAX_FILES", 8, minimum=1, maximum=20
            )
        )
        return cls(
            raw_text_profile=raw_text_profile,
            raw_fallback_file_chars=raw_fallback_file_chars,
            raw_fallback_max_files=raw_fallback_max_files,
        )
