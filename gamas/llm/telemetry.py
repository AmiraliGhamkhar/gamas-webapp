"""Content-free request/usage telemetry for LLM calls.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from ..booklet.telemetry import record_provider_tokens
from ..config import NoteRoute
from ..http.provider_errors import sanitize_error_text as _sanitize_error_text
from .dialects import (
    _usage_detail_counts,
    _usage_summary,
)
from .errors import (
    _response_request_id,
)
from .state import (
    _ACTUAL_USAGE_TOKENS,
    _REQUEST_STAGE,
    _REQUEST_USAGE,
)

logger = logging.getLogger("gamas.llm")


def _record_model_request(
    route: NoteRoute, *, kind: str, retries: int, started: float, error: str,
    input_tokens: int | None, output_tokens: int | None,
    estimated_input: int | None, estimated_output: int | None, model: str = "",
) -> None:
    """Operational telemetry only; never executes or modifies a ledger entry."""
    model = model or route.model
    if route.api_key:
        model = model.replace(route.api_key, "[redacted]")
    logger.info(
        "llm request stage=%s kind=%s provider=%s model=%s retries=%d duration_ms=%.1f error=%s "
        "input_tokens=%s output_tokens=%s estimated_input_tokens=%s estimated_output_tokens=%s",
        _REQUEST_STAGE.get(), kind, route.slug, _sanitize_error_text(model, limit=100), retries,
        (time.perf_counter() - started) * 1000, error or "none", input_tokens, output_tokens,
        estimated_input if input_tokens is None else None, estimated_output if output_tokens is None else None,
    )


def _log_usage(
    route: NoteRoute,
    payload: dict,
    *,
    headers: Any = None,
    ttfb_ms: float = 0.0,
    elapsed_ms: float = 0.0,
    requested_output_tokens: int | None = None,
) -> None:
    """Log one completed request's token usage and safe correlation id.

    ``output_tokens`` is the provider's *actual* completion usage; the optional
    ``requested_output_tokens`` is the budget we sent. Keeping them separate is
    what makes a truncated answer diagnosable without guessing from ``.env``.
    AvalAI's ``avalai-request-id`` response header is logged as ``request_id``
    so the operator can ask its User API for that request's exact cost. Neither
    the completion content nor a credential is logged.
    """
    model, input_tokens, output_tokens, total_tokens = _usage_summary(payload, route.style)
    cached_tokens, reasoning_tokens = _usage_detail_counts(payload, route.style)
    _ACTUAL_USAGE_TOKENS.set(total_tokens)
    _REQUEST_USAGE.set((model, input_tokens, output_tokens))
    # Best-effort job telemetry: a broken counter must never fail the request.
    record_provider_tokens(input_tokens, output_tokens)
    request_id = _response_request_id(headers, payload=payload, api_key=route.api_key)

    def shown(value: int | None) -> str:
        return str(value) if value is not None else "-"

    logger.info(
        "note provider usage provider=%s request_id=%s model=%s requested_output_tokens=%s "
        "input_tokens=%s cached_tokens=%s output_tokens=%s reasoning_tokens=%s "
        "total_tokens=%s ttfb_ms=%.0f elapsed_ms=%.0f",
        route.slug,
        request_id or "-",
        # The served-model string is provider-controlled: collapse any
        # whitespace (including newlines) so it can never forge a log line.
        _sanitize_error_text(model or route.model, limit=80),
        shown(requested_output_tokens),
        shown(input_tokens),
        shown(cached_tokens),
        shown(output_tokens),
        shown(reasoning_tokens),
        shown(total_tokens),
        ttfb_ms,
        elapsed_ms,
    )
