"""Route ordering, capacity reservation, failover and per-route cooldowns.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from ..booklet.telemetry import record_wire
from ..capacity import (
    CapacityOverloadError,
    LoopCooldownRegistry,
    pool_for,
    reset_pools,
)
from ..config import APPROVED_LLM_PROVIDERS, NoteRoute, Settings
from ..http.provider_errors import sanitize_error_text as _sanitize_error_text
from ..llm_quota import (
    ProviderBudget,
    QuotaUnavailable,
)
from ..llm_quota import finish as finish_quota
from ..llm_quota import reserve as reserve_quota
from ..llm_quota import retry_after_seconds as quota_retry_after
from ..metrics import METRICS
from .errors import (
    LLMAuthError,
    LLMContextOverflowError,
    LLMError,
    LLMOutputBudgetError,
    LLMTransientError,
    _failure_detail,
)
from .state import (
    _ACTUAL_USAGE_TOKENS,
    _REQUEST_STAGE,
    _T,
    _WIRE_ATTEMPTS,
)

logger = logging.getLogger("gamas.llm")


#: Loop- and session-scoped route cooldown map so concurrent requests sharing
#: a client session immediately bypass a rate-limited/depleted primary without
#: colliding across separate sessions or test cases.
_LLM_COOLDOWNS = LoopCooldownRegistry(clock=lambda: time.monotonic())

LLM_RATE_LIMIT_COOLDOWN_SECONDS = 15.0
LLM_AUTH_COOLDOWN_SECONDS = 60.0


def _set_route_cooldown(session: object, slug: str, seconds: float) -> None:
    _LLM_COOLDOWNS.set(session, slug, seconds)


def _route_cooldown_remaining(session: object, slug: str) -> float:
    return _LLM_COOLDOWNS.remaining(session, slug)


def reset_cooldowns() -> None:
    """Clear LLM route cooldowns and local capacity pools."""
    _LLM_COOLDOWNS.clear()
    reset_pools()


def route_max_in_flight(index: int, settings: Settings) -> int:
    """Local concurrency limit for route position *index* (0 = primary)."""
    if index <= 0:
        return max(1, int(getattr(settings, "llm_primary_max_in_flight", 4)))
    return max(1, int(getattr(settings, "llm_fallback_max_in_flight", 4)))


async def _run_with_lease(
    route: NoteRoute,
    lease: Any,
    fn: Callable[[], Awaitable[_T]],
) -> _T:
    METRICS.record_provider_acquire("llm", route.slug)
    ok = False
    cancelled = False
    try:
        result = await fn()
        ok = True
        return result
    except asyncio.CancelledError:
        cancelled = True
        raise
    finally:
        held = lease.release()
        METRICS.record_provider_release(
            "llm", route.slug, elapsed_seconds=held, ok=ok, cancelled=cancelled
        )


def _provider_budget(settings: Settings, route: NoteRoute, route_index: int = 0) -> ProviderBudget:
    slug = route.slug
    provider_concurrency = max(
        1, int(getattr(settings, f"{slug}_max_in_flight", route_max_in_flight(route_index, settings)) or 1)
    )
    return ProviderBudget(
        rpm=max(0, int(getattr(settings, f"{slug}_rpm_limit", 0) or 0)),
        tpm=max(0, int(getattr(settings, f"{slug}_tpm_limit", 0) or 0)),
        rpd=max(0, int(getattr(settings, f"{slug}_rpd_limit", 0) or 0)),
        max_in_flight=min(provider_concurrency, route_max_in_flight(route_index, settings)),
    )


async def _dispatch_across_routes(
    routes: tuple[NoteRoute, ...],
    session: object,
    settings: Settings,
    call_route: Callable[[NoteRoute, bool], Awaitable[_T]],
    *,
    pool_owner: object | None = None,
    wait_for_capacity: bool = True,
    reservation_tokens: int = 0,
    task: str = "",
    estimated_input_tokens: int = 0,
    reserved_output_tokens: int = 0,
    preserve_budget_failure: bool = False,
) -> _T:
    """Execute *call_route* across *routes* with non-blocking capacity reservation."""
    pool = pool_for("llm", pool_owner if pool_owner is not None else settings)
    failures: list[LLMError] = []
    descriptions: list[str] = []
    indexed_routes: list[tuple[int, NoteRoute]] = list(enumerate(routes))
    # Wait for the same effective capacity that the shared ledger enforces.
    # A wider local pool turns ordinary same-process contention into quota
    # denial and unnecessary fallback instead of waiting for an existing lease.
    budgets = tuple(_provider_budget(settings, route, index) for index, route in indexed_routes)
    previous_failed_slug: str | None = None
    wait_timeout = float(getattr(settings, "llm_slot_wait_timeout", 30.0)) if wait_for_capacity else 0.0
    rpm_waited_slugs: set[str] = set()

    while indexed_routes:
        # Uncooled routes lead; cooled routes stay as last-resort fallbacks so
        # single-provider deployments still get their bounded attempt.
        ordered = sorted(
            indexed_routes,
            key=lambda item: (
                1 if _route_cooldown_remaining(session, item[1].slug) > 0 else 0,
                item[0],
            ),
        )
        candidates = [
            (route.slug, budgets[orig_idx].max_in_flight)
            for orig_idx, route in ordered
        ]
        try:
            acquired = await pool.acquire_any(
                candidates,
                timeout=wait_timeout,
                max_waiters=max(16, sum(lim for _, lim in candidates) * 8),
            )
        except CapacityOverloadError as exc:
            raise LLMTransientError(str(exc)) from exc

        if acquired is None:
            if not wait_for_capacity:
                METRICS.record_learning_capacity_denial()
            raise LLMTransientError(
                "ظرفیت هم‌زمان سرویس تولید جزوه تکمیل است؛ لطفاً چند لحظه بعد دوباره تلاش کنید."
            )

        chosen_slug, lease, _waited = acquired
        picked_pos = next(
            pos for pos, (_idx, r) in enumerate(ordered) if r.slug == chosen_slug
        )
        orig_idx, route = ordered[picked_pos]
        indexed_routes = [
            item for item in indexed_routes if item[1].slug != chosen_slug
        ]
        if picked_pos > 0:
            for _b_idx, bypassed_route in ordered[:picked_pos]:
                METRICS.record_provider_event("llm", bypassed_route.slug, "overflow_skip")
                METRICS.record_failover("llm", bypassed_route.slug, chosen_slug)
                logger.info(
                    "LLM route %s saturated (%d/%d in flight); overflowing "
                    "immediately without wait to %s",
                    bypassed_route.slug,
                    pool.in_flight(bypassed_route.slug),
                    budgets[_b_idx].max_in_flight,
                    chosen_slug,
                )
        elif previous_failed_slug is not None:
            METRICS.record_failover("llm", previous_failed_slug, chosen_slug)

        is_last_route = len(indexed_routes) == 0
        try:
            reservation = await asyncio.to_thread(
                reserve_quota,
                str(settings.db_path),
                route.slug,
                budgets[orig_idx],
                max(1, int(reservation_tokens)),
                2,  # reserve one bounded retry as well as the initial dispatch
            )
        except QuotaUnavailable as exc:
            # When this is the last eligible route and the denial is a short
            # minute-window RPM/TPM burst, wait boundedly once instead of
            # immediately dropping to deterministic fallback.
            if (
                is_last_route
                and wait_for_capacity
                and wait_timeout > 0
                and route.slug not in rpm_waited_slugs
                and ("RPM" in str(exc) or "TPM" in str(exc))
            ):
                delay = await asyncio.to_thread(
                    quota_retry_after,
                    str(settings.db_path),
                    route.slug,
                    budgets[orig_idx],
                    tokens=max(1, int(reservation_tokens)),
                    attempts=2,
                )
                max_rpm_wait = min(wait_timeout, 15.0)
                if delay is not None and 0 < delay <= max_rpm_wait:
                    rpm_waited_slugs.add(route.slug)
                    lease.release()
                    logger.info(
                        "LLM quota minute window full on last route provider=%s; waiting %.2fs",
                        route.slug,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    indexed_routes.append((orig_idx, route))
                    continue
            # A ledger denial is a real provider attempt: record it like any
            # other failed dispatch so the provider's success rate and error
            # counters reflect that the route is exhausted, instead of the
            # provider looking idle-but-healthy.
            METRICS.record_provider_acquire("llm", route.slug)
            held = lease.release()
            METRICS.record_provider_release(
                "llm", route.slug, elapsed_seconds=held, ok=False
            )
            quota_error = LLMTransientError(
                "پیکربندی سهمیهٔ سرویس تکمیل است؛ مسیر پشتیبان بررسی می‌شود."
            )
            failures.append(quota_error)
            descriptions.append(f"{route.label}: quota unavailable")
            METRICS.record_provider_event("llm", route.slug, "quota_exhausted")
            logger.info("LLM quota denied provider=%s category=%s", route.slug, str(exc).split()[1] if len(str(exc).split()) > 1 else "budget")
            previous_failed_slug = route.slug
            continue
        except Exception as exc:
            METRICS.record_provider_acquire("llm", route.slug)
            held = lease.release()
            METRICS.record_provider_release(
                "llm", route.slug, elapsed_seconds=held, ok=False
            )
            raise LLMTransientError("امکان رزرو امن سهمیهٔ LLM وجود نداشت.") from exc

        async def _reserved_call(r=route, last=is_last_route, hold=reservation):
            succeeded = False
            failure_category = ""
            circuit_failure: bool | None = None
            started = time.perf_counter()
            usage_token = _ACTUAL_USAGE_TOKENS.set(None)
            wire_token = _WIRE_ATTEMPTS.set(0)
            stage_scope = _REQUEST_STAGE.set(_sanitize_error_text(task or "UNSPECIFIED", limit=48).upper())
            try:
                result = await call_route(r, last)
                succeeded = True
                return result
            except BaseException as exc:
                failure_category = type(exc).__name__
                circuit_failure = isinstance(exc, (LLMTransientError, LLMAuthError))
                raise
            finally:
                actual_tokens = _ACTUAL_USAGE_TOKENS.get()
                wire_attempts = max(1, _WIRE_ATTEMPTS.get())
                _ACTUAL_USAGE_TOKENS.reset(usage_token)
                _WIRE_ATTEMPTS.reset(wire_token)
                record_wire(_REQUEST_STAGE.get(), wire_attempts)
                _REQUEST_STAGE.reset(stage_scope)
                await asyncio.to_thread(
                    finish_quota, hold, actual_tokens=actual_tokens, succeeded=succeeded,
                    circuit_failure=circuit_failure, attempts_used=wire_attempts,
                )
                METRICS.record_llm_operation(
                    task=task,
                    provider=r.slug,
                    model=r.model,
                    success=succeeded,
                    failure_category=failure_category,
                    estimated_input_tokens=estimated_input_tokens,
                    reserved_output_tokens=reserved_output_tokens,
                    actual_total_tokens=actual_tokens,
                    duration_seconds=time.perf_counter() - started,
                )

        try:
            result = await _run_with_lease(route, lease, _reserved_call)
        except LLMError as exc:
            if isinstance(exc, LLMTransientError) and exc.may_have_completed:
                logger.error(
                    "LLM route outcome is ambiguous; stopping failover to avoid duplicate generation "
                    "provider=%s task=%s",
                    route.slug, task,
                )
                raise
            previous_failed_slug = route.slug
            failures.append(exc)
            descriptions.append(f"{route.label}: {type(exc).__name__}")
            logger.warning(
                "note provider failed; trying the next one provider=%s error=%s "
                "detail=%s",
                route.slug, type(exc).__name__, _failure_detail(exc),
            )
            continue
        if failures:
            logger.info(
                "note generation succeeded after %d provider failure(s) provider=%s",
                len(failures), route.slug,
            )
        return result

    if len(descriptions) > 1:
        logger.error(
            "every configured note provider failed task=%s categories=%s: %s | detail=%s",
            (task or "UNSPECIFIED").strip().upper(),
            ",".join(type(failure).__name__ for failure in failures),
            " | ".join(descriptions),
            " | ".join(_failure_detail(failure) for failure in failures),
        )
    failure = failures[0]
    if preserve_budget_failure:
        failure = next((issue for issue in failures if isinstance(issue, (LLMContextOverflowError, LLMOutputBudgetError))), failure)
    raise type(failure)("؛ ".join(descriptions))


TASK_PROVIDER_ORDER = {
    "BOOKLET_PLAN": ("avalai", "gemini", "openrouter"),
    "BOOKLET_GENERATION": ("avalai", "gemini", "openrouter"),
    "BOOKLET_REPAIR": ("avalai", "gemini", "openrouter"),
    "BOOKLET_VERIFY": ("avalai", "gemini", "openrouter"),
    "BOOKLET_COMPILE": ("avalai", "gemini", "openrouter"),
    "BOOKLET_REVIEW_PLAN": ("avalai", "gemini", "openrouter"),
    "KEY_POINTS": ("gemini", "avalai", "openrouter"),
    "COMPACT_NOTES": ("gemini", "avalai", "openrouter"),
    "QUIZ_GENERATION": ("gemini", "avalai", "openrouter"),
    "QUIZ_20": ("avalai", "gemini", "openrouter"),
    "QUIZ_DIFFICULT": ("avalai", "gemini", "openrouter"),
    "OFFICE_TABLE_GENERATION": ("gemini", "avalai", "openrouter"),
    "OFFICE_SLIDE_PLANNING": ("gemini", "avalai", "openrouter"),
    "OFFICE_DOCUMENT_GENERATION": ("gemini", "avalai", "openrouter"),
}


def _task_ordered_routes(routes: tuple[NoteRoute, ...], task: str) -> tuple[NoteRoute, ...]:
    """Enforce the allowlist and task priorities; OpenRouter is always last."""
    by_slug = {route.slug: route for route in routes if route.slug in APPROVED_LLM_PROVIDERS}
    order = TASK_PROVIDER_ORDER.get((task or "").strip().upper())
    if order:
        return tuple(by_slug[slug] for slug in order if slug in by_slug)
    return tuple(route for slug, route in by_slug.items() if slug != "openrouter") + (
        (by_slug["openrouter"],) if "openrouter" in by_slug else ()
    )


def _ordered_routes(
    routes: tuple[NoteRoute, ...], prefer: str, *, task: str = ""
) -> tuple[NoteRoute, ...]:
    """A preference may reorder ordinary primaries, never task policy/fallback."""
    routes = _task_ordered_routes(routes, task)
    if (task or "").strip().upper() in TASK_PROVIDER_ORDER:
        return routes
    slug = (prefer or "").strip().lower()
    if slug not in APPROVED_LLM_PROVIDERS or slug == "openrouter":
        return routes
    return tuple(route for route in routes if route.slug == slug) + tuple(
        route for route in routes if route.slug != slug
    )
