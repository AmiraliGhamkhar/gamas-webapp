"""LLM error hierarchy and provider error-envelope classification.

Every exception class keeps ``__module__ == "gamas.llm"``: the job worker
classifies retryable failures by that module name.
"""

from __future__ import annotations
from ..errors import GamasError

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import aiohttp

from ..http.provider_errors import read_error_body
from ..http.provider_errors import retry_after_seconds as _retry_after_seconds
from ..http.provider_errors import sanitize_error_text as _sanitize_error_text
from ._json import (
    _loads,
)


class LLMError(GamasError, RuntimeError):
    """Base class; the message is safe to show the user."""


class LLMTransientError(LLMError):
    """Network/rate-limit/server failure after the bounded retry budget."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: float | None = None,
        rate_limited: bool = False,
        may_have_completed: bool = False,
    ):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
        self.rate_limited = rate_limited
        self.may_have_completed = may_have_completed


class LLMAuthError(LLMError):
    """The provider rejected our credentials (no retry)."""


class LLMResponseError(LLMError):
    """The answer was malformed, blocked or empty."""


class LLMRequestError(LLMResponseError):
    """The provider rejected the request (retrying it with new content cannot help)."""


class LLMContextOverflowError(LLMRequestError):
    """The request was larger than the model's context window.

    Recoverable — but not by asking the same provider again with the same
    content: the caller splits the input at a safe boundary (or lets the next
    provider in the chain answer).
    """


class LLMOutputBudgetError(LLMRequestError):
    """The answer was cut off by the *output* budget, not by a broken model.

    Reasoning models spend thinking tokens out of the same ``max_tokens``
    budget, so a small budget can return an empty or half-finished answer.
    Re-sending the same request with the same budget produces the
    same truncation, so this is treated as permanent for the provider — the
    fix is a larger ``NOTE_MAX_OUTPUT_TOKENS``, or the next provider in the
    chain, never another identical attempt.
    """


#: Structured error codes/types that providers use to report an input/context
#: token limit failure (OpenRouter ``error.metadata.error_type``,
#: OpenAI-compatible gateways' ``error.code``/``error.type``).
CONTEXT_OVERFLOW_CODES = frozenset(
    {
        "CONTEXT_LENGTH_EXCEEDED",
        "TOKEN_LIMIT_EXCEEDED",
        "MAX_TOKENS_EXCEEDED",
        "STRING_TOO_LONG",
        "STRING_ABOVE_MAX_LENGTH",
        "PAYLOAD_TOO_LARGE",
        "PROMPT_TOO_LONG",
        "INPUT_TOO_LONG",
    }
)

#: Structured error codes/types that mark a failure as transient even when an
#: upstream gateway wraps it in an HTTP 200 in-body error envelope.
TRANSIENT_ERROR_CODES = frozenset(
    {
        "RATE_LIMIT_EXCEEDED",
        "RATE_LIMITED",
        "PROVIDER_UNAVAILABLE",
        "PROVIDER_OVERLOADED",
        "TIMEOUT",
        "SERVER",
        "SERVICE_UNAVAILABLE",
        "INTERNAL_ERROR",
        "DEADLINE_EXCEEDED",
        "UNAVAILABLE",
        "IN_FLIGHT_BUDGET_EXHAUSTED",
        "OPENROUTER_IN_FLIGHT_BUDGET",
    }
)

#: Provider wording for "the input is larger than my context window". Providers
#: are inconsistent here, so the classification is deliberately generous: it is
#: only used to choose between splitting the input and giving up on it.
CONTEXT_OVERFLOW_MARKERS = (
    "context length",
    "context_length",
    "context window",
    "maximum context",
    "max context",
    "input exceeds",
    "exceeds the maximum",
    "exceed the maximum",
    "exceeds the limit",
    "payload size exceeds",
    "too many tokens",
    "token limit",
    "token_limit_exceeded",
    "input token limit",
    "input_token_limit",
    "input is too long",
    "prompt is too long",
    "string_too_long",
    "reduce the length",
    "max_tokens is too large",
    "max_tokens_exceeded",
    "maximum tokens",
    "request too large",
    "context overflow",
    "context limit",
    # Gateways may answer an oversized body with HTTP 413 and the generic
    # wording "The request body or input is too large."
    "is too large",
    "input too large",
    "payload too large",
    "body too large",
)

_SECRET_TOKEN_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._\-]+|sk-nry-[A-Za-z0-9_\-]+|sk-or-v1-[A-Za-z0-9_\-]+|sk-[A-Za-z0-9_\-]{16,}|AIza[0-9A-Za-z_\-]{20,})",
    re.IGNORECASE,
)


def is_context_overflow(detail: str) -> bool:
    """True when a provider 400 describes an oversized input."""
    haystack = detail.lower()
    return any(marker in haystack for marker in CONTEXT_OVERFLOW_MARKERS)


def _redact_secrets(text: str, api_key: str | None) -> str:
    if not text:
        return text
    if api_key:
        clean_key = re.sub(r"^bearer\s+", "", api_key.strip(), flags=re.IGNORECASE).strip()
        for candidate in (api_key, clean_key):
            if candidate and candidate in text:
                text = text.replace(candidate, "***")
    return _SECRET_TOKEN_RE.sub("***", text)


#: Everything outside printable ASCII. A provider body is untrusted input: it
#: may echo the request, which here means a sentence of the lecture.
_NON_ASCII_RUN = re.compile(r"[^\x20-\x7e]+")


def _failure_detail(exc: BaseException, *, limit: int = 200) -> str:
    """A sanitized, bounded provider failure description for logs.

    The messages built by :func:`_error_from_payload` already carry HTTP status,
    structured error codes and the provider request id, with secrets redacted.
    Only that text is kept — never the request, the prompt or the completion.

    Length limits alone do not prove a provider error body is free of user
    content: a gateway can echo the sentence it rejected. The detail is therefore
    reduced to printable ASCII, which keeps every diagnostic field (status,
    ``type``/``code``, request id) and drops anything that could be lecture text.
    """
    text = _sanitize_error_text(str(exc), limit=limit) or type(exc).__name__
    text = _sanitize_error_text(_NON_ASCII_RUN.sub(" ", text), limit=limit)
    return text or type(exc).__name__


#: Correlation headers emitted by the gateways we support. AvalAI's exact
#: ``avalai-request-id`` is needed when an operator reconciles one completion's
#: cost in its User API; ``x-request-id`` remains the portable fallback used by
#: other OpenAI-compatible providers.
_REQUEST_ID_HEADERS = ("avalai-request-id", "x-request-id")


def _header_value(headers: Any, *names: str) -> str:
    """Get a non-blank HTTP header from real or tiny-test-double mappings.

    ``aiohttp.CIMultiDictProxy`` is case-insensitive, while the deliberately
    simple dictionaries in offline tests are not. Scan their items only after
    direct lookups so production stays on the efficient normal path.
    """
    if not headers:
        return ""
    getter = getattr(headers, "get", None)
    if callable(getter):
        for name in names:
            for spelling in (name, name.title(), name.upper()):
                try:
                    value = getter(spelling)
                except (AttributeError, TypeError):
                    value = None
                if isinstance(value, str) and value.strip():
                    return value
    items = getattr(headers, "items", None)
    if callable(items):
        wanted = {name.lower() for name in names}
        try:
            for key, value in items():
                if str(key).lower() in wanted and isinstance(value, str) and value.strip():
                    return value
        except (AttributeError, TypeError, ValueError):
            # Header diagnostics must never hide the response's real error.
            pass
    return ""


def _payload_request_id(payload: object) -> str:
    """Read the conventional request id in a gateway JSON envelope."""
    if not isinstance(payload, dict):
        return ""
    error = payload.get("error")
    if isinstance(error, dict):
        candidate = error.get("request_id")
        if isinstance(candidate, str) and candidate.strip():
            return candidate
    candidate = payload.get("request_id")
    return candidate if isinstance(candidate, str) and candidate.strip() else ""


def _response_request_id(
    headers: Any,
    *,
    payload: object = None,
    api_key: str | None = None,
) -> str:
    """Return a safe provider correlation id, preferring AvalAI's cost id.

    AvalAI documents ``avalai-request-id`` on every response and accepts that
    exact value for precise cost lookup. Prefer it even if an upstream model
    also puts its own id in the JSON body; otherwise retain the established
    body-id then ``x-request-id`` fallback for generic gateways.
    """
    request_id = _header_value(headers, _REQUEST_ID_HEADERS[0])
    if not request_id:
        request_id = _payload_request_id(payload)
    if not request_id:
        request_id = _header_value(headers, _REQUEST_ID_HEADERS[1])
    if not request_id:
        return ""
    return _redact_secrets(_sanitize_error_text(request_id, limit=80), api_key)


def _extract_raw_upstream_message(raw_value: object) -> str | None:
    """Extract a human-readable message from OpenRouter's ``error.metadata.raw``."""
    if isinstance(raw_value, dict):
        err = raw_value.get("error")
        if isinstance(err, dict) and isinstance(err.get("message"), str):
            return _sanitize_error_text(err["message"])
        if isinstance(raw_value.get("message"), str):
            return _sanitize_error_text(raw_value["message"])
        return None
    if isinstance(raw_value, str) and raw_value.strip():
        text = raw_value.strip()
        if text.startswith("{"):
            try:
                parsed = json.loads(text)
            except ValueError:
                return _sanitize_error_text(text)
            return _extract_raw_upstream_message(parsed) or _sanitize_error_text(text)
        return _sanitize_error_text(text)
    return None


def _scalar_markers(error: dict) -> list[str]:
    """Upper-cased ``status``/``code``/``type`` values of an error object."""
    markers: list[str] = []
    for field in ("status", "code", "type"):
        value = error.get(field)
        if isinstance(value, (str, int)) and not isinstance(value, bool):
            markers.append(str(value).upper())
    return markers


_GENERIC_DETAILS = ("provider returned error", "error", "unknown error")


def _parse_openrouter_metadata(
    metadata: dict, detail: str | None, markers: list[str]
) -> str | None:
    """OpenRouter ``error.metadata``: typed markers plus the upstream ``raw`` message."""
    for meta_field in ("error_type", "reason", "limit_source"):
        meta_val = metadata.get(meta_field)
        if isinstance(meta_val, str) and meta_val.strip():
            markers.append(meta_val.strip().upper())
    raw_msg = _extract_raw_upstream_message(metadata.get("raw"))
    if raw_msg and (not detail or detail.lower() in _GENERIC_DETAILS):
        return f"{detail}: {raw_msg}" if detail else raw_msg
    return detail


def _parse_google_details(
    details: list, detail: str | None, markers: list[str]
) -> str | None:
    """Google ``error.details[]``: ``reason`` markers and a fallback message."""
    for item in details:
        if not isinstance(item, dict):
            continue
        reason = item.get("reason")
        if isinstance(reason, str) and reason.strip():
            markers.append(reason.strip().upper())
        item_meta = item.get("metadata")
        if isinstance(item_meta, dict):
            meta_reason = item_meta.get("reason")
            if isinstance(meta_reason, str) and meta_reason.strip():
                markers.append(meta_reason.strip().upper())
        if not detail and isinstance(item.get("message"), str):
            detail = _sanitize_error_text(item["message"])
    return detail


def _parse_error_object(error: dict) -> tuple[str | None, list[str]]:
    """``(detail, markers)`` of a structured ``{"error": {...}}`` object."""
    detail: str | None = None
    message = error.get("message")
    if isinstance(message, str) and message.strip():
        detail = _sanitize_error_text(message)
    markers = _scalar_markers(error)
    metadata = error.get("metadata")
    if isinstance(metadata, dict):
        detail = _parse_openrouter_metadata(metadata, detail, markers)
    details = error.get("details")
    if isinstance(details, list):
        detail = _parse_google_details(details, detail, markers)
    return detail, markers


def _parse_error_envelope(payload: object) -> tuple[str | None, list[str]]:
    """``(detail, markers)`` from any supported provider error body shape."""
    if not isinstance(payload, dict):
        return None, []
    error = payload.get("error")
    if isinstance(error, dict):
        return _parse_error_object(error)
    if isinstance(error, str) and error.strip():
        return _sanitize_error_text(error), []
    return None, []


@dataclass(frozen=True, slots=True)
class _ErrorFacts:
    """Everything the classifier needs about one provider error response."""

    label: str
    status: int
    payload: object
    headers: Any
    detail: str | None
    codes: str
    suffix: str
    markers: frozenset[str]

    @property
    def lower_detail(self) -> str:
        return (self.detail or "").lower()

    def retry_after(self) -> float | None:
        return _retry_after_seconds(self.headers, self.payload)


def _error_facts(
    label: str, status: int, payload: object, headers: Any, api_key: str | None
) -> _ErrorFacts:
    # The provider's own correlation key. AvalAI's documented
    # ``avalai-request-id`` header takes precedence, because it is the id its
    # User API uses for exact cost reconciliation; a generic ``request_id``
    # field in an error envelope is used otherwise.
    request_id = _response_request_id(headers, payload=payload, api_key=api_key)
    detail, error_markers = _parse_error_envelope(payload)
    codes = ""
    if error_markers:
        codes = _sanitize_error_text(", ".join(dict.fromkeys(error_markers)), limit=80)
        detail = f"{detail} [{codes}]" if detail else codes
    if detail:
        detail = _redact_secrets(detail, api_key)
    if request_id:
        request_id = _redact_secrets(request_id, api_key)
    suffix = f": {detail}" if detail else ""
    if request_id:
        suffix = f"{suffix} [request_id={request_id}]"
    return _ErrorFacts(
        label=label, status=status, payload=payload, headers=headers, detail=detail,
        codes=codes, suffix=suffix, markers=frozenset(error_markers),
    )


_IN_FLIGHT_BUDGET_MARKERS = frozenset({"IN_FLIGHT_BUDGET_EXHAUSTED", "OPENROUTER_IN_FLIGHT_BUDGET"})
_MODERATION_MARKERS = frozenset({"CONTENT_POLICY_VIOLATION", "REFUSAL"})
_AUTH_MARKERS = frozenset(
    {
        "API_KEY_INVALID",
        "INVALID_API_KEY",
        "UNAUTHENTICATED",
        "PERMISSION_DENIED",
        "AUTHENTICATION",
        "PAYMENT_REQUIRED",
        "BILLING_DISABLED",
    }
)
_RATE_LIMIT_MARKERS = frozenset({"RATE_LIMITED", "RESOURCE_EXHAUSTED", "TOO_MANY_REQUESTS"})


def _in_flight_budget_error(facts: _ErrorFacts) -> LLMError | None:
    # OpenRouter documents HTTP 402 with limit_source="openrouter_in_flight_budget"
    # (reason="in_flight_budget_exhausted") as a transient concurrent reservation
    # cap accompanied by Retry-After, distinct from a depleted credit balance.
    if facts.status == 402 and facts.markers & _IN_FLIGHT_BUDGET_MARKERS:
        return LLMTransientError(
            f"{facts.label} موقتاً در دسترس نیست (HTTP {facts.status}){facts.suffix}",
            retry_after_seconds=facts.retry_after(),
            rate_limited=True,
        )
    return None


def _is_auth_failure(facts: _ErrorFacts) -> bool:
    # OpenRouter uses HTTP 403 with error_type="content_policy_violation" or
    # "refusal" for prompt moderation blocks; those are request rejections, not
    # broken credentials.
    is_moderation_403 = facts.status == 403 and bool(facts.markers & _MODERATION_MARKERS)
    lower_detail = facts.lower_detail
    return (
        (facts.status in (401, 402, 403) and not is_moderation_403)
        or bool(facts.markers & _AUTH_MARKERS)
        or (
            "FAILED_PRECONDITION" in facts.markers
            and any(w in lower_detail for w in ("billing", "free tier", "country", "key"))
        )
        or "api key not valid" in lower_detail
        or "invalid api key" in lower_detail
    )


def _auth_error(facts: _ErrorFacts) -> LLMError | None:
    if _is_auth_failure(facts):
        return LLMAuthError(
            f"{facts.label} اعتبارنامه را نپذیرفت (HTTP {facts.status}){facts.suffix}"
        )
    return None


def _context_overflow_error(facts: _ErrorFacts) -> LLMError | None:
    # HTTP 413 is an oversized body ("The request body or input is too large")
    # on every gateway, and OpenRouter/OpenAI-compatible gateways report typed
    # context/token limit codes in error.metadata.error_type / error.code.
    if (
        facts.status == 413
        or bool(facts.markers & CONTEXT_OVERFLOW_CODES)
        or (
            facts.status in (400, 422)
            and is_context_overflow(f"{facts.detail or ''} {facts.codes}")
        )
    ):
        return LLMContextOverflowError(
            f"{facts.label} متن ورودی را بزرگ‌تر از پنجرهٔ زمینهٔ خود دانست "
            f"(HTTP {facts.status}){facts.suffix}"
        )
    return None


def _transient_error(facts: _ErrorFacts) -> LLMError | None:
    status = facts.status
    transient_marker = bool(facts.markers & TRANSIENT_ERROR_CODES)
    if not (status in (408, 409, 425, 429, 499) or status >= 500 or transient_marker):
        return None
    is_rl = status == 429 or bool(facts.markers & _RATE_LIMIT_MARKERS)
    return LLMTransientError(
        f"{facts.label} موقتاً در دسترس نیست (HTTP {status}){facts.suffix}",
        retry_after_seconds=facts.retry_after(),
        rate_limited=is_rl,
        may_have_completed=(
            status in (408, 499) or status >= 500 or (not is_rl and transient_marker)
        ),
    )


#: Classification order: the first classifier that returns an error wins.
_ERROR_CLASSIFIERS: tuple[Callable[[_ErrorFacts], LLMError | None], ...] = (
    _in_flight_budget_error,
    _auth_error,
    _context_overflow_error,
    _transient_error,
)


def _error_from_payload(
    label: str,
    status: int,
    payload: object,
    headers: Any,
    api_key: str | None,
) -> LLMError:
    """Classify a provider error response into the :class:`LLMError` hierarchy."""
    facts = _error_facts(label, status, payload, headers, api_key)
    for classify in _ERROR_CLASSIFIERS:
        error = classify(facts)
        if error is not None:
            return error
    return LLMRequestError(f"{label} درخواست را رد کرد (HTTP {status}){facts.suffix}")


async def _error_from_response(
    label: str, response: aiohttp.ClientResponse, api_key: str | None
) -> LLMError:
    body = await read_error_body(response)
    payload: object = None
    try:
        payload = _loads(body)
    except (ValueError, TypeError):
        payload = None
    return _error_from_payload(
        label, response.status, payload, getattr(response, "headers", None), api_key
    )


def _infer_in_body_error_status(error_obj: object) -> int:
    """Infer an HTTP status from an OpenRouter/gateway HTTP-200 in-body error."""
    if isinstance(error_obj, dict):
        for field in ("code", "status"):
            raw = error_obj.get(field)
            if isinstance(raw, int) and not isinstance(raw, bool) and 400 <= raw <= 599:
                return raw
            if isinstance(raw, str) and raw.strip().isdigit():
                val = int(raw.strip())
                if 400 <= val <= 599:
                    return val
        metadata = error_obj.get("metadata")
        error_type = ""
        if isinstance(metadata, dict) and isinstance(metadata.get("error_type"), str):
            error_type = metadata["error_type"].strip().lower()
        elif isinstance(error_obj.get("type"), str):
            error_type = error_obj["type"].strip().lower()
        status_by_type = {
            "context_length_exceeded": 400,
            "max_tokens_exceeded": 400,
            "token_limit_exceeded": 400,
            "string_too_long": 400,
            "invalid_request": 400,
            "invalid_prompt": 400,
            "validation_error": 400,
            "authentication": 401,
            "unauthorized": 401,
            "payment_required": 402,
            "permission_denied": 403,
            "forbidden": 403,
            "content_policy_violation": 403,
            "refusal": 403,
            "not_found": 404,
            "timeout": 504,
            "precondition_failed": 412,
            "payload_too_large": 413,
            "unprocessable": 422,
            "rate_limit_exceeded": 429,
            "rate_limited": 429,
            "server": 500,
            "internal_error": 500,
            "unmapped": 500,
            "provider_unavailable": 502,
            "provider_overloaded": 503,
            "service_unavailable": 503,
        }
        if error_type in status_by_type:
            return status_by_type[error_type]
    return 502


def _has_error_content(error_obj: object) -> bool:
    if isinstance(error_obj, str):
        return bool(error_obj.strip())
    if isinstance(error_obj, dict):
        return any(val is not None and val != "" for val in error_obj.values())
    return False


def _raise_if_in_body_error(
    label: str,
    payload: dict,
    headers: Any,
    api_key: str | None,
) -> None:
    """Detect upstream errors delivered inside an HTTP 200 JSON body.

    OpenRouter documents two non-streaming HTTP 200 failure shapes when an
    upstream provider fails after OpenRouter has already sent ``200 OK``
    headers (https://openrouter.ai/docs/api_reference/errors-and-debugging):
    1. A top-level ``{"error": {...}}`` object instead of ``choices``.
    2. ``choices[0]`` carrying ``"finish_reason": "error"`` and/or a nested
       ``choices[0]["error"]`` object alongside partial ``message.content``.
    """
    top_error = payload.get("error")
    if _has_error_content(top_error):
        status = _infer_in_body_error_status(top_error)
        raise _error_from_payload(label, status, payload, headers, api_key)

    choices = payload.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        first = choices[0]
        choice_error = first.get("error")
        finish_reason = str(first.get("finish_reason") or "").strip().lower()
        native_reason = str(first.get("native_finish_reason") or "").strip().lower()
        if _has_error_content(choice_error):
            wrapped: dict[str, object] = {"error": choice_error}
            if "request_id" in payload:
                wrapped["request_id"] = payload["request_id"]
            status = _infer_in_body_error_status(choice_error)
            raise _error_from_payload(label, status, wrapped, headers, api_key)
        if finish_reason == "error" or native_reason == "error":
            raise LLMTransientError(
                f"{label} تولید پاسخ را به دلیل خطای بالادستی ناتمام گذاشت "
                "(finish_reason=error).",
                may_have_completed=True,
            )


class _TTFBTimeoutError(LLMTransientError):
    """First streaming bytes did not arrive inside NOTE_TTFB_TIMEOUT_SECONDS."""


# The job worker's retry classifier (``gamas.job_worker``) keys on
# ``type(exc).__module__ == "gamas.llm"``; keep the public module name stable
# now that the classes are defined in this submodule.
for _error_class in (
    LLMError,
    LLMTransientError,
    LLMAuthError,
    LLMResponseError,
    LLMRequestError,
    LLMContextOverflowError,
    LLMOutputBudgetError,
    _TTFBTimeoutError,
):
    _error_class.__module__ = "gamas.llm"
del _error_class
