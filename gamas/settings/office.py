"""The user-facing Free Office message/file and document-note workflows.

Parsed once from the environment by :meth:`OfficeSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

from dataclasses import dataclass

from .constants import DEFAULT_OFFICE_JOB_CONCURRENCY
from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin


@dataclass(frozen=True, slots=True)
class OfficeSettings(DomainFieldsMixin):
    """The user-facing Free Office message/file and document-note workflows."""

    office_enabled: bool
    office_max_input_bytes: int
    office_max_chars: int
    office_max_slides: int
    office_min_interval_seconds: float
    office_job_concurrency: int = DEFAULT_OFFICE_JOB_CONCURRENCY
    office_ai_concurrency: int = 3
    office_cost_seconds_per_page: int = 900

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> OfficeSettings:
        """Parse the office settings from the environment."""
        office_enabled = primitives.env_bool("OFFICE_ENABLED", True)
        office_max_input_bytes = (
            primitives.env_int(
                "OFFICE_MAX_INPUT_BYTES", 1_000_000, minimum=1024, maximum=50_000_000
            )
        )
        office_max_chars = (
            primitives.env_int(
                "OFFICE_MAX_CHARS", 100_000, minimum=200, maximum=1_000_000
            )
        )
        office_max_slides = (
            primitives.env_int(
                "OFFICE_MAX_SLIDES", 0, minimum=0, maximum=100_000
            )
        )
        office_min_interval_seconds = (
            primitives.env_float(
                "OFFICE_MIN_INTERVAL_SECONDS", 10.0, minimum=0.0, maximum=3600.0
            )
        )
        office_job_concurrency = (
            primitives.env_int(
                "OFFICE_JOB_CONCURRENCY",
                DEFAULT_OFFICE_JOB_CONCURRENCY,
                minimum=1,
                maximum=8,
            )
        )
        office_ai_concurrency = (
            primitives.env_int(
                "OFFICE_AI_CONCURRENCY", 3, minimum=1, maximum=16
            )
        )
        office_cost_seconds_per_page = (
            primitives.env_int(
                "OFFICE_COST_SECONDS_PER_PAGE", 900, minimum=0, maximum=86_400
            )
        )
        return cls(
            office_enabled=office_enabled,
            office_max_input_bytes=office_max_input_bytes,
            office_max_chars=office_max_chars,
            office_max_slides=office_max_slides,
            office_min_interval_seconds=office_min_interval_seconds,
            office_job_concurrency=office_job_concurrency,
            office_ai_concurrency=office_ai_concurrency,
            office_cost_seconds_per_page=office_cost_seconds_per_page,
        )
