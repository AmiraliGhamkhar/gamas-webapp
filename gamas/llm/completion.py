"""One-route completion with bounded retries, plus the public completion API.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from ..config import NoteRoute, Settings, explicit_llm_selection, note_routes
from ..http.provider_errors import sanitize_error_text as _sanitize_error_text
from ..llm_profiles import (
    find_provider_profile,
    get_provider_profile,
    model_capacity,
    task_output_tokens,
    task_request_timeout,
)
from ..llm_quota import (
    estimate_tokens,
)
from ..metrics import METRICS
from .budget import (
    _estimated_budget,
)
from .dialects import (
    _build_get_request_for,
    _build_request_for,
    _endpoint,
    _gemini_model_id,
    _parse_response,
    request_payload_output_tokens,
)
from .errors import (
    LLMAuthError,
    LLMContextOverflowError,
    LLMError,
    LLMOutputBudgetError,
    LLMRequestError,
    LLMResponseError,
    LLMTransientError,
    _error_from_response,
    _raise_if_in_body_error,
    _TTFBTimeoutError,
)
from .json_output import (
    _parse_json_object,
)
from .request_adjustment import (
    MAX_COMPATIBILITY_ADJUSTMENTS,
    _adjust_rejected_request_param,
    stream_options_rejected,
    streaming_rejected,
)
from .routing import (
    LLM_AUTH_COOLDOWN_SECONDS,
    LLM_RATE_LIMIT_COOLDOWN_SECONDS,
    _dispatch_across_routes,
    _ordered_routes,
    _set_route_cooldown,
    _task_ordered_routes,
)
from .state import (
    _REQUEST_USAGE,
    _SAMPLING_TEMPERATURE,
    _WIRE_ATTEMPTS,
    _estimated_output_reserve,
)
from .streaming import (
    _complete_streaming_on_route,
)
from .telemetry import (
    _log_usage,
    _record_model_request,
)
from .transport import (
    LLM_CONNECT_TIMEOUT_SECONDS,
    LLM_REQUEST_TIMEOUT_SECONDS,
    _read_json_body,
    open_post,
)

logger = logging.getLogger("gamas.llm")


#: Bounded retries for transient LLM failures (5xx, 429, network).
MAX_TRANSIENT_RETRIES = 1

#: A provider can return an arbitrary ``Retry-After`` (including an HTTP-date
#: days ahead). Never let that remote hint keep a scarce note-provider lease
#: occupied indefinitely; the chain either retries within this cap or fails
#: over.
MAX_LLM_RETRY_AFTER_SECONDS = 60.0


async def _native_prompt_tokens(
    route: NoteRoute, session: aiohttp.ClientSession, headers: dict[str, str], wire: dict, ratio: float,
) -> int | None:
    """Google's documented countTokens accepts the corresponding GenerateContentRequest.

    Do not probe gateways/private proxies for undocumented counting endpoints.
    A failed count is advisory; the existing generation transport is unchanged.
    """
    host = urlsplit(route.base_url)
    profile = find_provider_profile(route.slug)
    count_host = profile.native_token_count_host if profile is not None else None
    if (route.style != "gemini" or count_host is None or host.scheme != "https"
            or host.netloc != count_host):
        return None
    model = "models/" + _gemini_model_id(route.model)
    started = time.perf_counter()
    category = "invalid_usage"
    exact = None
    try:
        async with session.post(
            _endpoint(route.base_url, model + ":countTokens"), headers=headers,
            json={"generateContentRequest": {"model": model, **wire}},
            timeout=aiohttp.ClientTimeout(total=3), allow_redirects=False,
        ) as response:
            if response.status == 200:
                response_body = await _read_json_body(response)
                count = response_body.get("totalTokens") if isinstance(response_body, dict) else None
                if type(count) is int and count > 0:
                    exact, category = count, ""
                    return count
            else:
                category = f"http_{response.status}"
            logger.info("native token count unavailable provider=%s status=%d", route.slug, response.status)
    except (aiohttp.ClientError, TimeoutError, ValueError, TypeError) as exc:
        category = type(exc).__name__
        logger.info("native token count unavailable provider=%s error=%s", route.slug, category)
    except BaseException as exc:
        category = type(exc).__name__
        raise
    finally:
        _record_model_request(route, kind="count_tokens", retries=0, started=started, error=category,
                              input_tokens=exact, output_tokens=None, estimated_output=None,
                              estimated_input=(estimate_tokens(json.dumps(wire, ensure_ascii=False), chars_per_token=ratio)
                                               if exact is None else None))
    return None


def _retry_delay_seconds(retry_after: float | None, attempt: int) -> float:
    """Return a finite, bounded delay for one transient LLM retry.

    The HTTP utility already parses recognised headers, but this final guard
    also protects direct test doubles and future provider adapters from a NaN,
    a negative value, or a very large retry hint. A missing/invalid hint uses
    capped exponential backoff.
    """
    fallback = min(2.0**attempt, MAX_LLM_RETRY_AFTER_SECONDS)
    if retry_after is None:
        return fallback
    try:
        candidate = float(retry_after)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(candidate):
        return fallback
    return min(MAX_LLM_RETRY_AFTER_SECONDS, max(0.0, candidate))


@dataclass
class _RouteAttempt:
    """Mutable state of one route's bounded attempt loop."""

    route: NoteRoute
    session: aiohttp.ClientSession
    settings: Settings
    url: str
    headers: dict[str, str]
    payload: dict
    system: str
    user: str
    ratio: float
    counted: int | None
    allow_streaming: bool
    include_stream_options: bool
    allow_json_object_fallback: bool
    timeout_seconds: float
    attempt: int = 0
    request_number: int = 0
    compatibility_adjustments: int = 0

    def streaming_active(self) -> bool:
        return (
            self.allow_streaming
            and float(getattr(self.settings, "note_ttfb_timeout", 0.0) or 0.0) > 0
            and self.route.style in ("openai", "gemini")
        )


#: Sentinel: the attempt loop should send the (possibly adjusted) request again.
_RETRY = object()


async def _check_adaptive_capacity(
    route: NoteRoute,
    session: aiohttp.ClientSession,
    settings: Settings,
    *,
    system: str,
    user: str,
    headers: dict[str, str],
    payload: dict,
    ratio: float,
) -> int | None:
    """Refuse a request over the model's input budget; return the native count.

    Skips the remote ``:countTokens`` round-trip when the conservative local
    estimate is well below 50% of the model's remaining input budget, reserving
    the extra HTTP call for prompts actually approaching the context limit.
    """
    capacity = model_capacity(route, settings)
    output = request_payload_output_tokens(payload) or settings.note_max_output_tokens
    remaining = _estimated_budget(settings, capacity, system, "", payload, output_tokens=output)
    estimated_user = estimate_tokens(user, chars_per_token=settings.llm_token_estimation_chars_per_token)
    if remaining > 0 and estimated_user <= remaining * 0.5:
        return None
    counted = await _native_prompt_tokens(route, session, headers, payload, ratio)
    if counted is None:
        oversized = estimated_user > remaining
    else:
        # Native count includes the submitted system/user instructions.
        # Still reserve the serialized framing/schema conservatively.
        oversized = counted > _estimated_budget(settings, capacity, "", "", payload, output_tokens=output)
    if oversized:
        raise LLMContextOverflowError("درخواست از بودجهٔ ورودی مدل بیشتر است.")
    return counted


async def _prepare_route_attempt(
    route: NoteRoute,
    session: aiohttp.ClientSession,
    settings: Settings,
    *,
    system: str,
    user: str,
    schema: dict | None,
    adaptive_capacity: bool,
) -> _RouteAttempt:
    """Build the provider request once; the stream variant derives from it."""
    url, headers, payload = _build_request_for(route, settings, system, user, schema=schema)
    ratio = settings.llm_token_estimation_chars_per_token
    counted = None
    if adaptive_capacity:
        counted = await _check_adaptive_capacity(
            route, session, settings, system=system, user=user,
            headers=headers, payload=payload, ratio=ratio,
        )
    profile = get_provider_profile(route.slug)
    model_profile = profile.model_profile_for(route)
    return _RouteAttempt(
        route=route, session=session, settings=settings, url=url, headers=headers,
        payload=payload, system=system, user=user, ratio=ratio, counted=counted,
        allow_streaming=model_profile.supports_streaming,
        include_stream_options=profile.supports_stream_options(route),
        allow_json_object_fallback=profile.supports_response_format(route),
        timeout_seconds=(
            float(getattr(route, "timeout_seconds", 0.0) or 0.0)
            or float(settings.note_request_timeout or 0)
            or LLM_REQUEST_TIMEOUT_SECONDS
        ),
    )


async def _post_and_parse(
    state: _RouteAttempt, started: float, requested_output_tokens: int | None
) -> str:
    """One non-streaming request: bounded JSON body, usage log, in-body errors, parse."""
    route = state.route
    ttfb_ms = 0.0
    elapsed_ms = 0.0
    async with open_post(
        state.session, state.url, headers=state.headers, payload=state.payload,
        timeout_seconds=state.timeout_seconds,
    ) as response:
        ttfb_ms = (time.perf_counter() - started) * 1000.0
        if response.status != 200:
            raise await _error_from_response(route.label, response, route.api_key or None)
        resp_headers = getattr(response, "headers", None)
        try:
            result = await _read_json_body(response)
        except (ValueError, TypeError) as exc:
            raise LLMResponseError("پاسخ سرویس تولید جزوه JSON معتبری نبود.") from exc
        elapsed_ms = (time.perf_counter() - started) * 1000.0
    if not isinstance(result, dict):
        raise LLMResponseError("پاسخ سرویس تولید جزوه یک شیء JSON نبود.")
    # Usage is logged even for an answer the parser then rejects or reports as
    # truncated: those are exactly the requests whose real token counts
    # calibrate the chunk budget.
    _log_usage(
        route, result, headers=resp_headers,
        ttfb_ms=ttfb_ms, elapsed_ms=elapsed_ms,
        requested_output_tokens=requested_output_tokens,
    )
    _raise_if_in_body_error(route.label, result, resp_headers, route.api_key or None)
    return _parse_response(result, route.style)


async def _send_once(
    state: _RouteAttempt,
    *,
    streaming_active: bool,
    requested_output_tokens: int | None,
    validate_response: Callable[[str], None] | None,
) -> str:
    """Send the current request once and record the attempt's telemetry."""
    route = state.route
    started = time.perf_counter()
    usage_scope = _REQUEST_USAGE.set(None)
    category = ""
    text = None
    try:
        if streaming_active:
            text = await _complete_streaming_on_route(
                route, state.session, state.settings, url=state.url, headers=state.headers,
                payload=state.payload, timeout_seconds=state.timeout_seconds,
                include_stream_options=state.include_stream_options,
            )
        else:
            text = await _post_and_parse(state, started, requested_output_tokens)
        if validate_response is not None:
            validate_response(text)
        return text
    except BaseException as exc:
        category = type(exc).__name__
        raise
    finally:
        _record_completion_attempt(state, started, category, text, usage_scope)


def _record_completion_attempt(
    state: _RouteAttempt, started: float, category: str, text: str | None, usage_scope: Any
) -> None:
    model, exact_input, exact_output = _REQUEST_USAGE.get() or ("", None, None)
    _REQUEST_USAGE.reset(usage_scope)
    counted, ratio = state.counted, state.ratio
    _record_model_request(
        state.route, kind="completion", retries=state.request_number - 1, started=started,
        error=category,
        input_tokens=exact_input if exact_input is not None else counted, output_tokens=exact_output,
        estimated_input=(estimate_tokens(json.dumps(state.payload, ensure_ascii=False), chars_per_token=ratio)
                         if exact_input is None and counted is None else None), model=model,
        estimated_output=estimate_tokens(text, chars_per_token=ratio) if text and exact_output is None else None,
    )


def _log_request_sending(state: _RouteAttempt, requested_output_tokens: int | None) -> None:
    route = state.route
    logger.info(
        "LLM request sending provider=%s model=%s style=%s attempt=%d system_chars=%d "
        "user_chars=%d requested_output_tokens=%s fields=%s",
        route.slug,
        route.model,
        route.style,
        state.request_number,
        len(state.system),
        len(state.user),
        requested_output_tokens if requested_output_tokens is not None else "-",
        ",".join(sorted(state.payload)),
    )


def _apply_compatibility_adjustment(state: _RouteAttempt, exc: LLMRequestError) -> bool:
    """Spend one unit of the bounded adjustment budget on a rejected field."""
    route = state.route
    adjustment = None
    if state.compatibility_adjustments < MAX_COMPATIBILITY_ADJUSTMENTS:
        adjustment = _adjust_rejected_request_param(
            state.payload,
            str(exc),
            allow_json_object_fallback=state.allow_json_object_fallback,
            provider_slug=route.slug,
        )
    if adjustment is not None:
        state.compatibility_adjustments += 1
        logger.info(
            "Adjusting rejected request parameter and retrying "
            "provider=%s adjustment=%s (%d/%d)",
            route.slug,
            adjustment,
            state.compatibility_adjustments,
            MAX_COMPATIBILITY_ADJUSTMENTS,
            extra={
                "event": "llm_provider_compatibility_retry",
                "provider_slug": route.slug,
                "model_id": _sanitize_error_text(route.model, limit=80),
                "adjustment": adjustment,
                "retry_number": state.compatibility_adjustments,
                "retry_limit": MAX_COMPATIBILITY_ADJUSTMENTS,
            },
        )
        return True
    if state.compatibility_adjustments >= MAX_COMPATIBILITY_ADJUSTMENTS:
        logger.warning(
            "Compatibility adjustment budget exhausted provider=%s; "
            "not retrying this request again",
            route.slug,
        )
    return False


def _adjust_after_rejection(
    state: _RouteAttempt, exc: LLMRequestError, *, streaming_active: bool
) -> bool:
    """True when the rejected request was adjusted and should be sent again."""
    if isinstance(exc, (LLMContextOverflowError, LLMOutputBudgetError)):
        return False
    err_lower = str(exc).lower()
    if streaming_active and state.include_stream_options and stream_options_rejected(err_lower):
        state.include_stream_options = False
        logger.info("Adjusting rejected stream_options and retrying provider=%s", state.route.slug)
        return True
    if streaming_active and streaming_rejected(err_lower):
        state.allow_streaming = False
        logger.info("Disabling unsupported streaming and retrying provider=%s", state.route.slug)
        return True
    return _apply_compatibility_adjustment(state, exc)


def _record_auth_failure(state: _RouteAttempt, exc: LLMAuthError) -> None:
    event = "quota_exhausted" if "HTTP 402" in str(exc) else "auth_error"
    METRICS.record_provider_event("llm", state.route.slug, event)
    _set_route_cooldown(state.session, state.route.slug, LLM_AUTH_COOLDOWN_SECONDS)


def _record_transient_metric(slug: str, exc: BaseException, *, is_rate_limit: bool) -> None:
    if isinstance(exc, (asyncio.TimeoutError, _TTFBTimeoutError)):
        METRICS.record_provider_event("llm", slug, "timeout")
    elif is_rate_limit:
        METRICS.record_provider_event("llm", slug, "rate_limit")
    elif isinstance(exc, aiohttp.ClientError):
        METRICS.record_provider_event("llm", slug, "connection_error")
    else:
        METRICS.record_provider_event("llm", slug, "server_error")


async def _rate_limit_decision(
    state: _RouteAttempt, retry_after: float | None, *, retry_safe_rate_limit: bool
) -> object:
    """``_RETRY`` after a bounded wait, or ``None`` to re-raise the rejection."""
    route = state.route
    if not retry_safe_rate_limit and retry_after != 0.0:
        cooldown = min(
            LLM_RATE_LIMIT_COOLDOWN_SECONDS,
            max(1.0, retry_after if retry_after is not None else 5.0),
        )
        _set_route_cooldown(state.session, route.slug, cooldown)
        logger.warning(
            "LLM provider rate-limited provider=%s cooldown_seconds=%.1f; "
            "failing over after an explicit rejection",
            route.slug,
            cooldown,
        )
        return None
    if state.attempt >= MAX_TRANSIENT_RETRIES:
        _set_route_cooldown(
            state.session,
            route.slug,
            min(LLM_RATE_LIMIT_COOLDOWN_SECONDS, max(1.0, retry_after or 5.0)),
        )
        return None
    state.attempt += 1
    METRICS.record_provider_event("llm", route.slug, "retry")
    delay = _retry_delay_seconds(retry_after, state.attempt)
    logger.warning(
        "LLM provider returned an explicit rate-limit rejection provider=%s "
        "retry=%d/%d delay=%.1fs",
        route.slug, state.attempt, MAX_TRANSIENT_RETRIES + 1, delay,
    )
    await asyncio.sleep(delay)
    return _RETRY


def _ambiguous_failure(exc: BaseException, timeout_seconds: float) -> LLMTransientError | None:
    """The error to raise after a possibly-completed failure (``None``: re-raise as is).

    A timeout, disconnected stream, or server error can happen after the
    provider accepted and generated the request. Retrying here or failing over
    could create duplicate completions; stop this chain.
    """
    if isinstance(exc, LLMTransientError) and exc.may_have_completed:
        return None
    if isinstance(exc, asyncio.TimeoutError):
        return LLMTransientError(
            f"سرویس تولید جزوه در مهلت {timeout_seconds:.0f} ثانیه‌ای پاسخ نداد؛ "
            "برای جلوگیری از تولید تکراری، مسیر جایگزین خودکار اجرا نشد "
            "(NOTE_REQUEST_TIMEOUT_SECONDS را افزایش دهید یا "
            "NOTE_MAX_OUTPUT_TOKENS را کم کنید).",
            may_have_completed=True,
        )
    if isinstance(exc, aiohttp.ClientError):
        return LLMTransientError(
            "پاسخ ارائه‌دهنده پس از ارسال درخواست قطع شد؛ برای جلوگیری از "
            "تولید تکراری، مسیر جایگزین خودکار اجرا نشد.",
            may_have_completed=True,
        )
    if isinstance(exc, LLMTransientError):
        return None
    return LLMTransientError(
        "سرویس تولید جزوه موقتاً در دسترس نبود.",
        may_have_completed=True,
    )


async def _transient_decision(
    state: _RouteAttempt, exc: BaseException, *, retry_safe_rate_limit: bool
) -> object:
    """``_RETRY``, ``None`` (re-raise ``exc``) or a replacement error to raise."""
    is_rate_limit = isinstance(exc, LLMTransientError) and exc.rate_limited
    retry_after = exc.retry_after_seconds if isinstance(exc, LLMTransientError) else None
    _record_transient_metric(state.route.slug, exc, is_rate_limit=is_rate_limit)
    if is_rate_limit:
        return await _rate_limit_decision(
            state, retry_after, retry_safe_rate_limit=retry_safe_rate_limit
        )
    return _ambiguous_failure(exc, state.timeout_seconds)


async def _complete_on_route(
    route: NoteRoute,
    session: aiohttp.ClientSession,
    settings: Settings,
    *,
    system: str,
    user: str,
    retry_safe_rate_limit: bool = True,
    schema: dict | None = None,
    adaptive_capacity: bool = False,
    validate_response: Callable[[str], None] | None = None,
) -> str:
    """One completion from one provider, with bounded safe-request adjustments.

    Ambiguous transport failures are never retried or failed over because the
    provider may already have generated an answer. Only explicit rate-limit
    rejections may be retried on the final route; compatibility adjustments are
    limited to explicit parameter rejections. The serial chain advances only
    after an unambiguous failure.
    """
    state = await _prepare_route_attempt(
        route, session, settings, system=system, user=user, schema=schema,
        adaptive_capacity=adaptive_capacity,
    )
    while True:
        state.request_number += 1
        _WIRE_ATTEMPTS.set(_WIRE_ATTEMPTS.get() + 1)
        # Read the budget from the payload: this is the value that really goes
        # on the wire after provider-specific clamping and per-call overrides.
        requested_output_tokens = request_payload_output_tokens(state.payload)
        _log_request_sending(state, requested_output_tokens)
        streaming_active = state.streaming_active()
        try:
            return await _send_once(
                state, streaming_active=streaming_active,
                requested_output_tokens=requested_output_tokens,
                validate_response=validate_response,
            )
        except LLMRequestError as exc:
            if _adjust_after_rejection(state, exc, streaming_active=streaming_active):
                continue
            raise
        except LLMAuthError as exc:
            _record_auth_failure(state, exc)
            raise
        except (LLMTransientError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
            decision = await _transient_decision(
                state, exc, retry_safe_rate_limit=retry_safe_rate_limit
            )
            if decision is _RETRY:
                continue
            if decision is None:
                raise
            raise decision from exc  # type: ignore[misc]


async def get_json(
    session: aiohttp.ClientSession,
    route: NoteRoute,
    target: str = "models",
    *,
    timeout_seconds: float = LLM_REQUEST_TIMEOUT_SECONDS,
) -> dict:
    """Execute one provider GET metadata request with bounded transient retries.

    Uses :func:`_build_get_request_for` for provider-specific URL/auth construction
    and :func:`_error_from_response` / :func:`_raise_if_in_body_error` for error
    classification and key redaction.
    """
    url, headers = _build_get_request_for(route, target)
    attempt = 0
    while True:
        started = time.perf_counter()
        try:
            async with session.get(
                url,
                headers=headers,
                timeout=aiohttp.ClientTimeout(
                    total=timeout_seconds,
                    sock_connect=LLM_CONNECT_TIMEOUT_SECONDS,
                ),
                allow_redirects=False,
            ) as response:
                ttfb_ms = (time.perf_counter() - started) * 1000.0
                if response.status != 200:
                    raise await _error_from_response(
                        route.label, response, route.api_key or None
                    )
                resp_headers = getattr(response, "headers", None)
                try:
                    result = await _read_json_body(response)
                except (ValueError, TypeError) as exc:
                    raise LLMResponseError(
                        "پاسخ سرویس تولید جزوه JSON معتبری نبود."
                    ) from exc
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                logger.debug(
                    "note provider GET timing provider=%s ttfb_ms=%.0f elapsed_ms=%.0f",
                    route.slug, ttfb_ms, elapsed_ms,
                )
            if not isinstance(result, dict):
                raise LLMResponseError("پاسخ سرویس تولید جزوه یک شیء JSON نبود.")
            _raise_if_in_body_error(
                route.label, result, resp_headers, route.api_key or None
            )
            return result
        except (LLMTransientError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
            if attempt >= MAX_TRANSIENT_RETRIES:
                if isinstance(exc, LLMTransientError):
                    raise
                raise LLMTransientError(
                    "سرویس تولید جزوه پس از چند تلاش در دسترس نبود."
                ) from exc
            attempt += 1
            retry_after = (
                exc.retry_after_seconds if isinstance(exc, LLMTransientError) else None
            )
            delay = _retry_delay_seconds(retry_after, attempt)
            logger.warning(
                "LLM GET transient failure provider=%s target=%s (attempt %d/%d; %s); retrying in %.1fs",
                route.slug, target, attempt, MAX_TRANSIENT_RETRIES + 1,
                type(exc).__name__, delay,
            )
            await asyncio.sleep(delay)


async def complete(
    session: aiohttp.ClientSession,
    settings: Settings,
    *,
    system: str,
    user: str,
    task: str = "",
) -> str:
    """Text completion through the configured provider chain and quota ledger."""
    configured_routes = note_routes(settings)
    routes = _task_ordered_routes(
        configured_routes, task, explicit=explicit_llm_selection(settings)
    )
    if not routes:
        raise LLMAuthError("هیچ ارائه‌دهندهٔ مجاز و دارای کلید پیکربندی نشده است.")

    async def _call(route: NoteRoute, is_last: bool) -> str:
        return await _complete_on_route(
            route,
            session,
            settings,
            system=system,
            user=user,
            retry_safe_rate_limit=is_last,
        )

    estimated_input = estimate_tokens(
        system + "\n" + user,
        chars_per_token=getattr(settings, "llm_token_estimation_chars_per_token", 2.0),
    )
    output_reserve = _estimated_output_reserve(
        estimated_input, max(1, int(settings.note_max_output_tokens))
    )
    return await _dispatch_across_routes(
        routes, session, settings, _call,
        reservation_tokens=estimated_input + output_reserve,
        task=task,
        estimated_input_tokens=estimated_input,
        reserved_output_tokens=output_reserve,
    )


async def _complete_json_on_route(
    route: NoteRoute,
    session: aiohttp.ClientSession,
    settings: Settings,
    *,
    system: str,
    user: str,
    retry_safe_rate_limit: bool,
    schema: dict | None = None,
    strict_json: bool = False,
    adaptive_capacity: bool = False,
    validate_payload: Callable[[dict], Any] | None = None,
) -> dict:
    """Validate JSON (and optional domain payload) inside the recorded attempt."""
    parsed = None

    def parse(text: str) -> None:
        nonlocal parsed
        candidate = _parse_json_object(text, strict=strict_json)
        if validate_payload is not None:
            try:
                validate_payload(candidate)
            except LLMError:
                raise
            except Exception as exc:
                raise LLMResponseError(str(exc)) from exc
        parsed = candidate

    raw = await _complete_on_route(
        route, session, settings, system=system, user=user,
        retry_safe_rate_limit=retry_safe_rate_limit, schema=schema, adaptive_capacity=adaptive_capacity,
        validate_response=parse,
    )
    if parsed is not None:
        return parsed
    candidate = _parse_json_object(raw, strict=strict_json)
    if validate_payload is not None:
        try:
            validate_payload(candidate)
        except LLMError:
            raise
        except Exception as exc:
            raise LLMResponseError(str(exc)) from exc
    return candidate


async def complete_json(
    session: aiohttp.ClientSession,
    settings: Settings,
    *,
    system: str,
    user: str,
    schema: dict | None = None,
    prefer_provider: str = "",
    max_output_tokens: int | None = None,
    wait_for_capacity: bool = True,
    task: str = "",
    sampling_temperature: float | None = None,
    strict_json: bool = False,
    adaptive_capacity: bool = False,
    validate_payload: Callable[[dict], Any] | None = None,
) -> dict:
    """A completion parsed as strict JSON, with bounded per-provider recovery.

    Each route gets one JSON attempt; malformed/truncated output moves to the
    next eligible provider instead of repeating a costly generation. Transport
    retries and request-parameter compatibility adjustments remain bounded.
    Task policy overrides preferences, and OpenRouter is always the last route.
    Callers decide how to degrade after the eligible chain is exhausted.
    ``strict_json`` requires the entire response to be a JSON object with
    unique keys, rather than extracting an object from surrounding text.
    """
    pool_owner = settings
    if max_output_tokens is not None and max_output_tokens <= 0:
        raise ValueError("max_output_tokens must be positive")
    requested_output = task_output_tokens(settings, task, max_output_tokens)
    if requested_output != settings.note_max_output_tokens:
        settings = replace(settings, note_max_output_tokens=requested_output)
    requested_timeout = task_request_timeout(settings, task)
    if requested_timeout and requested_timeout != getattr(settings, "note_request_timeout", None):
        settings = replace(settings, note_request_timeout=requested_timeout)
    configured_routes = note_routes(settings)
    routes = _ordered_routes(
        configured_routes, prefer_provider, task=task,
        explicit=explicit_llm_selection(settings),
    )
    if not routes:
        raise LLMAuthError(
            "هیچ ارائه‌دهندهٔ مجاز و دارای کلید پیکربندی نشده است "
            "(LLM_PROVIDER / GEMINI_API_KEY / AVALAI_API_KEY / OPENROUTER_API_KEY / "
            "OPENAI_COMPAT_BASE_URL)."
        )

    async def _call_json(route: NoteRoute, is_last: bool) -> dict:
        return await _complete_json_on_route(
            route,
            session,
            settings,
            system=system,
            user=user,
            retry_safe_rate_limit=is_last,
            schema=schema,
            strict_json=strict_json,
            adaptive_capacity=adaptive_capacity,
            validate_payload=validate_payload,
        )

    estimated_input = estimate_tokens(
        system + "\n" + user,
        chars_per_token=getattr(settings, "llm_token_estimation_chars_per_token", 2.0),
    )
    max_route_output = min(
        max(get_provider_profile(route.slug).clamp_output_tokens(route, requested_output, settings) for route in routes),
        max(1, int(getattr(settings, "note_context_tokens", settings.note_max_output_tokens))),
    )
    output_reserve = _estimated_output_reserve(estimated_input, max_route_output)
    token = None
    if sampling_temperature is not None:
        token = _SAMPLING_TEMPERATURE.set(min(2.0, max(0.0, float(sampling_temperature))))
    try:
        return await _dispatch_across_routes(
            routes, session, settings, _call_json,
            pool_owner=pool_owner, wait_for_capacity=wait_for_capacity,
            reservation_tokens=estimated_input + output_reserve,
            task=task or "UNSPECIFIED",
            estimated_input_tokens=estimated_input,
            reserved_output_tokens=output_reserve,
            preserve_budget_failure=adaptive_capacity,
        )
    finally:
        if token is not None:
            _SAMPLING_TEMPERATURE.reset(token)
