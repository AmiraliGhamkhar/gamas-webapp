"""The quiz/learning loop and the booklet question generator.

Parsed once from the environment by :meth:`LearningSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

from dataclasses import dataclass
import math

from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin


@dataclass(frozen=True, slots=True)
class LearningSettings(DomainFieldsMixin):
    """The quiz/learning loop and the booklet question generator."""

    quiz_cost_seconds_per_question: int = 60
    quiz_max_active_hours: int = 6
    quiz_max_sessions_per_hour: int = 3
    learning_chunk_concurrency: int = 1
    learning_global_concurrency: int = 2
    learning_max_output_tokens: int = 8192
    #: ``QUESTION_GENERATION`` task: output-token ceiling of one round and
    #: per-request deadline (``0`` uses ``NOTE_REQUEST_TIMEOUT_SECONDS``).
    question_max_output_tokens: int = 8192
    question_request_timeout: float = 0.0
    #: Grounding shares in ``(0, 1]``; validated by the configuration check,
    #: never clamped, so a typo (``85``) refuses startup instead of silently
    #: changing what is accepted.
    question_evidence_match: float = 0.85
    question_answer_overlap: float = 0.6
    #: Booklet editor: versioned exports kept per pack (older ones are
    #: pruned) and the per-user budget of editor write requests per minute.
    booklet_export_keep: int = 5
    editor_writes_per_minute: int = 120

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
        question_max_output_tokens = primitives.env_int(
            "QUESTION_MAX_OUTPUT_TOKENS", 8192, minimum=256, maximum=32768
        )
        question_request_timeout = primitives.env_float(
            "QUESTION_REQUEST_TIMEOUT_SECONDS", 0.0, minimum=0.0, maximum=3600.0
        )
        question_evidence_match = primitives.env_float(
            "QUESTION_EVIDENCE_MATCH", 0.85, minimum=-math.inf
        )
        question_answer_overlap = primitives.env_float(
            "QUESTION_ANSWER_OVERLAP", 0.6, minimum=-math.inf
        )
        booklet_export_keep = primitives.env_int(
            "BOOKLET_EXPORT_KEEP", 5, minimum=1, maximum=50
        )
        editor_writes_per_minute = primitives.env_int(
            "EDITOR_WRITES_PER_MINUTE", 120, minimum=1, maximum=1000
        )
        return cls(
            quiz_cost_seconds_per_question=quiz_cost_seconds_per_question,
            quiz_max_active_hours=quiz_max_active_hours,
            quiz_max_sessions_per_hour=quiz_max_sessions_per_hour,
            learning_chunk_concurrency=learning_chunk_concurrency,
            learning_global_concurrency=learning_global_concurrency,
            learning_max_output_tokens=learning_max_output_tokens,
            question_max_output_tokens=question_max_output_tokens,
            question_request_timeout=question_request_timeout,
            question_evidence_match=question_evidence_match,
            question_answer_overlap=question_answer_overlap,
            booklet_export_keep=booklet_export_keep,
            editor_writes_per_minute=editor_writes_per_minute,
        )
