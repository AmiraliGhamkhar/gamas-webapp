"""The quiz/learning loop: pricing and generation concurrency.

Parsed once from the environment by :meth:`LearningSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

from dataclasses import dataclass

from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin


@dataclass(frozen=True, slots=True)
class LearningSettings(DomainFieldsMixin):
    """The quiz/learning loop: pricing and generation concurrency."""

    quiz_cost_seconds_per_question: int = 60
    quiz_max_active_hours: int = 6
    quiz_max_sessions_per_hour: int = 3
    learning_chunk_concurrency: int = 1
    learning_global_concurrency: int = 2
    learning_max_output_tokens: int = 8192

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> LearningSettings:
        """Parse the learning settings from the environment."""
        quiz_cost_seconds_per_question = (
            primitives.env_int(
                "QUIZ_COST_SECONDS_PER_QUESTION", 60, minimum=1, maximum=86_400
            )
        )
        quiz_max_active_hours = (
            primitives.env_int(
                "QUIZ_MAX_ACTIVE_HOURS", 6, minimum=1, maximum=168
            )
        )
        quiz_max_sessions_per_hour = (
            primitives.env_int(
                "QUIZ_MAX_SESSIONS_PER_HOUR", 3, minimum=1, maximum=100
            )
        )
        learning_chunk_concurrency = (
            primitives.env_int(
                "LEARNING_CHUNK_CONCURRENCY", 1, minimum=1, maximum=8
            )
        )
        learning_global_concurrency = (
            primitives.env_int(
                "LEARNING_GLOBAL_CONCURRENCY", 2, minimum=1, maximum=8
            )
        )
        learning_max_output_tokens = (
            primitives.env_int(
                "LEARNING_MAX_OUTPUT_TOKENS", 8192, minimum=256, maximum=32768
            )
        )
        return cls(
            quiz_cost_seconds_per_question=quiz_cost_seconds_per_question,
            quiz_max_active_hours=quiz_max_active_hours,
            quiz_max_sessions_per_hour=quiz_max_sessions_per_hour,
            learning_chunk_concurrency=learning_chunk_concurrency,
            learning_global_concurrency=learning_global_concurrency,
            learning_max_output_tokens=learning_max_output_tokens,
        )
