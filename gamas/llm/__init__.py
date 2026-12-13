"""The single LLM client for note generation: ordered providers, bounded retries.

``NOTE_PROVIDERS`` *is* the failover policy (``avalai,gemini,openrouter`` is
the shipped project default — AvalAI first, then each further approved
provider only when it is listed *and* has its own credential; a deployment can
narrow it, e.g. ``gemini,openrouter``). For every route the
client builds that provider's own request
(base URL, authentication, model, supported parameters), parses its own response
shape, retries only transient failures — a bounded budget per provider — and
then moves to the next eligible provider. Nothing is retried forever and a
permanent 4xx is never re-sent unchanged.

Everything the note pipeline needs is :func:`complete` (plain text) and
:func:`complete_json` (strict JSON, one deterministic retry, then failover).

Two size failures are told apart because only one of them is fixed by asking
again with less input: :class:`LLMContextOverflowError` (the *input* was too
big — HTTP 413, or a 400 that says so) makes the caller split the transcript,
while :class:`LLMOutputBudgetError` (the *answer* was cut off by
``max_tokens``) makes the caller raise ``NOTE_MAX_OUTPUT_TOKENS`` instead.

Package layout (Phase 3 split of the former ``gamas/llm.py``):

* :mod:`.errors` — error hierarchy and provider error-envelope parsing
* :mod:`.transport` — bounded HTTP body/stream reads and timeouts
* :mod:`.dialects` — provider wire formats (request building, response parsing)
* :mod:`.request_adjustment` — bounded rejected-parameter adjustments
* :mod:`.routing` — route ordering, capacity reservation, failover, cooldowns
* :mod:`.completion` / :mod:`.streaming` — one-route completion (plain/SSE)
* :mod:`.budget`, :mod:`.json_output`, :mod:`.redaction`, :mod:`.telemetry`,
  :mod:`.state` — supporting pieces

Every name the former module exposed is re-exported here, so
``from gamas.llm import X`` keeps working. Patch a name where it is *used*
(for example ``gamas.llm.completion._retry_delay_seconds``), not here.
"""

from __future__ import annotations

from ..booklet.telemetry import record_provider_tokens, record_wire
from ..capacity import CapacityOverloadError, LoopCooldownRegistry, pool_for, reset_pools
from ..config import APPROVED_LLM_PROVIDERS, NoteRoute, Settings, note_routes
from ..http.provider_errors import read_error_body
from ..http.provider_errors import retry_after_seconds as _retry_after_seconds
from ..http.provider_errors import sanitize_error_text as _sanitize_error_text
from ..llm_profiles import (
    ModelCapacity,
    fold_system_into_user,
    get_provider_profile,
    model_capacity,
    task_output_tokens,
    to_gemini_response_format_schema,
)
from ..llm_quota import (
    ProviderBudget,
    QuotaUnavailable,
    estimate_tokens,
)
from ..llm_quota import finish as finish_quota
from ..llm_quota import reserve as reserve_quota
from ..llm_quota import retry_after_seconds as quota_retry_after
from ..logging_config import collect_configured_secrets
from ..metrics import METRICS
from ..protocols import LLMProviderDialect
from . import (
    budget,
    completion,
    dialects,
    errors,
    json_output,
    redaction,
    request_adjustment,
    routing,
    state,
    streaming,
    telemetry,
    transport,
)
from ._json import (
    _loads,
    _orjson,
)
from .budget import (
    ChunkBudget,
    _capacity_parts,
    _chunk_budget_for_payload,
    _estimated_budget,
    booklet_input_budget,
    build_chunk_budget,
)
from .completion import (
    MAX_LLM_RETRY_AFTER_SECONDS,
    MAX_TRANSIENT_RETRIES,
    _complete_json_on_route,
    _complete_on_route,
    _native_prompt_tokens,
    _retry_delay_seconds,
    complete,
    complete_json,
    get_json,
)
from .dialects import (
    _DEFAULT_DIALECT,
    DIALECTS,
    GEMINI_BLOCKED_FINISH_REASONS,
    GEMINI_COMPLETE_FINISH_REASONS,
    GEMINI_MALFORMED_FINISH_REASONS,
    OPENAI_BLOCKED_FINISH_REASONS,
    OPENAI_COMPLETE_FINISH_REASONS,
    GeminiDialect,
    OpenAIDialect,
    _build_get_request_for,
    _build_request,
    _build_request_for,
    _clean_api_key,
    _endpoint,
    _gemini_model_id,
    _gemini_response_format_schema,
    _openrouter_model_path,
    _parse_response,
    _usage_count,
    _usage_detail_counts,
    _usage_summary,
    get_dialect,
    register_llm_dialect,
    request_payload_output_tokens,
)
from .errors import (
    _NON_ASCII_RUN,
    _REQUEST_ID_HEADERS,
    _SECRET_TOKEN_RE,
    CONTEXT_OVERFLOW_CODES,
    CONTEXT_OVERFLOW_MARKERS,
    TRANSIENT_ERROR_CODES,
    LLMAuthError,
    LLMContextOverflowError,
    LLMError,
    LLMOutputBudgetError,
    LLMRequestError,
    LLMResponseError,
    LLMTransientError,
    _error_from_payload,
    _error_from_response,
    _extract_raw_upstream_message,
    _failure_detail,
    _has_error_content,
    _header_value,
    _infer_in_body_error_status,
    _payload_request_id,
    _raise_if_in_body_error,
    _redact_secrets,
    _response_request_id,
    _TTFBTimeoutError,
    is_context_overflow,
)
from .json_output import (
    _JSON_FENCE_RE,
    _ORPHAN_THINK_END_RE,
    _PAYLOAD_KEYS,
    _THINK_TAG_RE,
    _balanced_object_end,
    _first_duplicate_key,
    _is_payload_object,
    _parse_json_object,
    extract_json_object,
)
from .redaction import (
    _CONNECTION_STRING_RE,
    _CREDENTIAL_VALUE_MIN_CHARS,
    _PROMPT_CREDENTIAL_ASSIGNMENT_RE,
    _PROMPT_SECRET_ENV_NAME_RE,
    _PROMPT_SECRET_TOKEN_RE,
    _looks_like_credential_value,
    _prompt_secret_values,
    _sanitize_prompt_text,
)
from .request_adjustment import (
    _OUTPUT_CAP_ERROR_RE,
    MAX_COMPATIBILITY_ADJUSTMENTS,
    _adjust_rejected_request_param,
    _is_gemini_invalid_argument,
)
from .routing import (
    _LLM_COOLDOWNS,
    LLM_AUTH_COOLDOWN_SECONDS,
    LLM_RATE_LIMIT_COOLDOWN_SECONDS,
    TASK_PROVIDER_ORDER,
    _dispatch_across_routes,
    _ordered_routes,
    _provider_budget,
    _route_cooldown_remaining,
    _run_with_lease,
    _set_route_cooldown,
    _task_ordered_routes,
    reset_cooldowns,
    route_max_in_flight,
)
from .state import (
    _ACTUAL_USAGE_TOKENS,
    _REQUEST_STAGE,
    _REQUEST_USAGE,
    _SAMPLING_TEMPERATURE,
    _T,
    _WIRE_ATTEMPTS,
    NOTE_TEMPERATURE,
    _estimated_output_reserve,
    _sampling_temperature,
)
from .streaming import (
    _UNPARSED_SSE,
    _complete_streaming_on_route,
    _gemini_sse_url,
    _parse_sse_line,
    _stream_text,
)
from .telemetry import (
    _log_usage,
    _record_model_request,
)
from .transport import (
    LLM_CONNECT_TIMEOUT_SECONDS,
    LLM_REQUEST_TIMEOUT_SECONDS,
    MAX_LLM_RESPONSE_BYTES,
    _read_bounded_body,
    _read_json_body,
)

__all__ = [
    "APPROVED_LLM_PROVIDERS",
    "CONTEXT_OVERFLOW_CODES",
    "CONTEXT_OVERFLOW_MARKERS",
    "CapacityOverloadError",
    "ChunkBudget",
    "DIALECTS",
    "GEMINI_BLOCKED_FINISH_REASONS",
    "GEMINI_COMPLETE_FINISH_REASONS",
    "GEMINI_MALFORMED_FINISH_REASONS",
    "GeminiDialect",
    "LLMAuthError",
    "LLMContextOverflowError",
    "LLMError",
    "LLMOutputBudgetError",
    "LLMProviderDialect",
    "LLMRequestError",
    "LLMResponseError",
    "LLMTransientError",
    "LLM_AUTH_COOLDOWN_SECONDS",
    "LLM_CONNECT_TIMEOUT_SECONDS",
    "LLM_RATE_LIMIT_COOLDOWN_SECONDS",
    "LLM_REQUEST_TIMEOUT_SECONDS",
    "LoopCooldownRegistry",
    "MAX_COMPATIBILITY_ADJUSTMENTS",
    "MAX_LLM_RESPONSE_BYTES",
    "MAX_LLM_RETRY_AFTER_SECONDS",
    "MAX_TRANSIENT_RETRIES",
    "METRICS",
    "ModelCapacity",
    "NOTE_TEMPERATURE",
    "NoteRoute",
    "OPENAI_BLOCKED_FINISH_REASONS",
    "OPENAI_COMPLETE_FINISH_REASONS",
    "OpenAIDialect",
    "ProviderBudget",
    "QuotaUnavailable",
    "Settings",
    "TASK_PROVIDER_ORDER",
    "TRANSIENT_ERROR_CODES",
    "_ACTUAL_USAGE_TOKENS",
    "_CONNECTION_STRING_RE",
    "_CREDENTIAL_VALUE_MIN_CHARS",
    "_DEFAULT_DIALECT",
    "_JSON_FENCE_RE",
    "_LLM_COOLDOWNS",
    "_NON_ASCII_RUN",
    "_ORPHAN_THINK_END_RE",
    "_OUTPUT_CAP_ERROR_RE",
    "_PAYLOAD_KEYS",
    "_PROMPT_CREDENTIAL_ASSIGNMENT_RE",
    "_PROMPT_SECRET_ENV_NAME_RE",
    "_PROMPT_SECRET_TOKEN_RE",
    "_REQUEST_ID_HEADERS",
    "_REQUEST_STAGE",
    "_REQUEST_USAGE",
    "_SAMPLING_TEMPERATURE",
    "_SECRET_TOKEN_RE",
    "_T",
    "_THINK_TAG_RE",
    "_TTFBTimeoutError",
    "_UNPARSED_SSE",
    "_WIRE_ATTEMPTS",
    "_adjust_rejected_request_param",
    "_balanced_object_end",
    "_build_get_request_for",
    "_build_request",
    "_build_request_for",
    "_capacity_parts",
    "_chunk_budget_for_payload",
    "_clean_api_key",
    "_complete_json_on_route",
    "_complete_on_route",
    "_complete_streaming_on_route",
    "_dispatch_across_routes",
    "_endpoint",
    "_error_from_payload",
    "_error_from_response",
    "_estimated_budget",
    "_estimated_output_reserve",
    "_extract_raw_upstream_message",
    "_failure_detail",
    "_first_duplicate_key",
    "_gemini_model_id",
    "_gemini_response_format_schema",
    "_gemini_sse_url",
    "_has_error_content",
    "_header_value",
    "_infer_in_body_error_status",
    "_is_gemini_invalid_argument",
    "_is_payload_object",
    "_loads",
    "_log_usage",
    "_looks_like_credential_value",
    "_native_prompt_tokens",
    "_openrouter_model_path",
    "_ordered_routes",
    "_orjson",
    "_parse_json_object",
    "_parse_response",
    "_parse_sse_line",
    "_payload_request_id",
    "_prompt_secret_values",
    "_provider_budget",
    "_raise_if_in_body_error",
    "_read_bounded_body",
    "_read_json_body",
    "_record_model_request",
    "_redact_secrets",
    "_response_request_id",
    "_retry_after_seconds",
    "_retry_delay_seconds",
    "_route_cooldown_remaining",
    "_run_with_lease",
    "_sampling_temperature",
    "_sanitize_error_text",
    "_sanitize_prompt_text",
    "_set_route_cooldown",
    "_stream_text",
    "_task_ordered_routes",
    "_usage_count",
    "_usage_detail_counts",
    "_usage_summary",
    "booklet_input_budget",
    "budget",
    "build_chunk_budget",
    "collect_configured_secrets",
    "complete",
    "complete_json",
    "completion",
    "dialects",
    "errors",
    "estimate_tokens",
    "extract_json_object",
    "finish_quota",
    "fold_system_into_user",
    "get_dialect",
    "get_json",
    "get_provider_profile",
    "is_context_overflow",
    "json_output",
    "model_capacity",
    "note_routes",
    "pool_for",
    "quota_retry_after",
    "read_error_body",
    "record_provider_tokens",
    "record_wire",
    "redaction",
    "register_llm_dialect",
    "request_adjustment",
    "request_payload_output_tokens",
    "reserve_quota",
    "reset_cooldowns",
    "reset_pools",
    "route_max_in_flight",
    "routing",
    "state",
    "streaming",
    "task_output_tokens",
    "telemetry",
    "to_gemini_response_format_schema",
    "transport",
]
