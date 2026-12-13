"""Per-request context and sampling state shared across the LLM client modules.
"""

from __future__ import annotations

import contextvars
from typing import TypeVar

#: Sampling hint for structured note generation. Low, because the note task is
#: extraction and organisation, not creative writing.
NOTE_TEMPERATURE = 0.2

_T = TypeVar("_T")
_REQUEST_STAGE: contextvars.ContextVar[str] = contextvars.ContextVar("gamas_llm_stage", default="UNSPECIFIED")
_REQUEST_USAGE: contextvars.ContextVar[tuple[str, int | None, int | None] | None] = contextvars.ContextVar(
    "gamas_llm_request_usage", default=None,
)
_ACTUAL_USAGE_TOKENS: contextvars.ContextVar[int | None] = contextvars.ContextVar(
    "gamas_llm_actual_usage_tokens", default=None
)
_WIRE_ATTEMPTS: contextvars.ContextVar[int] = contextvars.ContextVar(
    "gamas_llm_wire_attempts", default=0
)


def _estimated_output_reserve(estimated_input: int, max_route_output: int) -> int:
    """Realistic TPM output reserve for local quota accounting.

    The API request still carries the full ``max_output_tokens`` ceiling (e.g.
    65,536) so completions never truncate, while local TPM holds avoid locking
    65K tokens per 20K-char packed unit before actual usage is reconciled.
    """
    cap = max(1, int(max_route_output))
    if cap <= 16_384:
        return cap
    return min(cap, max(16_384, int(max(1, int(estimated_input)) * 1.5)))
#: Per-call sampling control. Context-local storage keeps concurrent map calls
#: independent while allowing command-driven repair to be more deterministic
#: than generation without creating a second provider client.
_SAMPLING_TEMPERATURE: contextvars.ContextVar[float] = contextvars.ContextVar(
    "gamas_llm_sampling_temperature", default=NOTE_TEMPERATURE
)


def _sampling_temperature() -> float:
    """Return a bounded provider-safe sampling temperature for this request."""
    return min(2.0, max(0.0, float(_SAMPLING_TEMPERATURE.get())))
