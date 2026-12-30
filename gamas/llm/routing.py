"""Route ordering, capacity reservation, failover and per-route cooldowns.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, NoReturn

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
from ..llm_profiles import find_provider_profile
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


@dataclass
class _Dispatch:
    """State of one failover walk across the eligible routes."""

    session: object
    settings: Settings
    pool: Any
    budgets: tuple[ProviderBudget, ...]
    indexed_routes: list[tuple[int, NoteRoute]]
    wait_for_capacity: bool
    wait_timeout: float
    reservation_tokens: int
    task: str
    failures: list[LLMError] = field(default_factory=list)
    descriptions: list[str] = field(default_factory=list)
    previous_failed_slug: str | None = None
    rpm_waited_slugs: set[str] = field(default_factory=set)

    def ordered_routes(self) -> list[tuple[int, NoteRoute]]:
        # Uncooled routes lead; cooled routes stay as last-resort fallbacks so
        # single-provider deployments still get their bounded attempt.
        return sorted(
            self.indexed_routes,
            key=lambda item: (
                1 if _route_cooldown_remaining(self.session, item[1].slug) > 0 else 0,
                item[0],
            ),
        )

    def record_failure(self, route: NoteRoute, error: LLMError, description: str) -> None:
        self.failures.append(error)
        self.descriptions.append(f"{route.label}: {description}")
        self.previous_failed_slug = route.slug


async def _acquire_route(
    state: _Dispatch, ordered: list[tuple[int, NoteRoute]]
) -> tuple[int, NoteRoute, Any]:
    """Lease the first route with free capacity (non-blocking overflow to later ones)."""
    candidates = [
        (route.slug, state.budgets[orig_idx].max_in_flight)
        for orig_idx, route in ordered
    ]
    try:
        acquired = await state.pool.acquire_any(
            candidates,
            timeout=state.wait_timeout,
            max_waiters=max(16, sum(lim for _, lim in candidates) * 8),
        )
    except CapacityOverloadError as exc:
        raise LLMTransientError(str(exc)) from exc

    if acquired is None:
        if not state.wait_for_capacity:
            METRICS.record_learning_capacity_denial()
        raise LLMTransientError(
            "ظرفیت هم‌زمان سرویس تولید جزوه تکمیل است؛ لطفاً چند لحظه بعد دوباره تلاش کنید."
        )

    chosen_slug, lease, _waited = acquired
    picked_pos = next(
        pos for pos, (_idx, r) in enumerate(ordered) if r.slug == chosen_slug
    )
    orig_idx, route = ordered[picked_pos]
    state.indexed_routes = [
        item for item in state.indexed_routes if item[0] != orig_idx
    ]
    _record_route_choice(state, ordered, picked_pos, chosen_slug)
    return orig_idx, route, lease


def _record_route_choice(
    state: _Dispatch, ordered: list[tuple[int, NoteRoute]], picked_pos: int, chosen_slug: str
) -> None:
    if picked_pos > 0:
        for _b_idx, bypassed_route in ordered[:picked_pos]:
            METRICS.record_provider_event("llm", bypassed_route.slug, "overflow_skip")
            METRICS.record_failover("llm", bypassed_route.slug, chosen_slug)
            logger.info(
                "LLM route %s saturated (%d/%d in flight); overflowing "
                "immediately without wait to %s",
                bypassed_route.slug,
                state.pool.in_flight(bypassed_route.slug),
                state.budgets[_b_idx].max_in_flight,
                chosen_slug,
            )
    elif state.previous_failed_slug is not None:
        METRICS.record_failover("llm", state.previous_failed_slug, chosen_slug)


def _release_failed_reservation(route: NoteRoute, lease: Any) -> None:
    # A ledger denial is a real provider attempt: record it like any other
    # failed dispatch so the provider's success rate and error counters reflect
    # that the route is exhausted, instead of the provider looking idle.
    METRICS.record_provider_acquire("llm", route.slug)
    held = lease.release()
    METRICS.record_provider_release("llm", route.slug, elapsed_seconds=held, ok=False)


async def _wait_for_minute_window(
    state: _Dispatch,
    orig_idx: int,
    route: NoteRoute,
    lease: Any,
    exc: QuotaUnavailable,
    *,
    is_last_route: bool,
) -> bool:
    """On the last route, wait once for a short RPM/TPM window; True if re-queued."""
    if not (
        is_last_route
        and state.wait_for_capacity
        and state.wait_timeout > 0
        and route.slug not in state.rpm_waited_slugs
        and ("RPM" in str(exc) or "TPM" in str(exc))
    ):
        return False
    delay = await asyncio.to_thread(
        quota_retry_after,
        str(state.settings.db_path),
        route.slug,
        state.budgets[orig_idx],
        tokens=max(1, int(state.reservation_tokens)),
        attempts=2,
    )
    max_rpm_wait = min(state.wait_timeout, 15.0)
    if delay is None or not 0 < delay <= max_rpm_wait:
        return False
    state.rpm_waited_slugs.add(route.slug)
    lease.release()
    logger.info(
        "LLM quota minute window full on last route provider=%s; waiting %.2fs",
        route.slug,
        delay,
    )
    await asyncio.sleep(delay)
    state.indexed_routes.append((orig_idx, route))
    return True


async def _reserve_quota(
    state: _Dispatch, orig_idx: int, route: NoteRoute, lease: Any, *, is_last_route: bool
) -> Any | None:
    """Reserve the shared quota ledger for this route; ``None`` moves on."""
    try:
        return await asyncio.to_thread(
            reserve_quota,
            str(state.settings.db_path),
            route.slug,
            state.budgets[orig_idx],
            max(1, int(state.reservation_tokens)),
            2,  # reserve one bounded retry as well as the initial dispatch
        )
    except QuotaUnavailable as exc:
        # When this is the last eligible route and the denial is a short
        # minute-window RPM/TPM burst, wait boundedly once instead of
        # immediately dropping to deterministic fallback.
        if await _wait_for_minute_window(
            state, orig_idx, route, lease, exc, is_last_route=is_last_route
        ):
            return None
        _release_failed_reservation(route, lease)
        state.record_failure(
            route,
            LLMTransientError("پیکربندی سهمیهٔ سرویس تکمیل است؛ مسیر پشتیبان بررسی می‌شود."),
            "quota unavailable",
        )
        METRICS.record_provider_event("llm", route.slug, "quota_exhausted")
        words = str(exc).split()
        logger.info(
            "LLM quota denied provider=%s category=%s",
            route.slug, words[1] if len(words) > 1 else "budget",
        )
        return None
    except Exception as exc:
        _release_failed_reservation(route, lease)
        raise LLMTransientError("امکان رزرو امن سهمیهٔ LLM وجود نداشت.") from exc


def _reserved_call(
    call_route: Callable[[NoteRoute, bool], Awaitable[_T]],
    route: NoteRoute,
    is_last_route: bool,
    hold: Any,
    *,
    task: str,
    estimated_input_tokens: int,
    reserved_output_tokens: int,
) -> Callable[[], Awaitable[_T]]:
    """Run one route call inside its quota hold, settling usage and telemetry."""

    async def run() -> _T:
        succeeded = False
        failure_category = ""
        circuit_failure: bool | None = None
        started = time.perf_counter()
        usage_token = _ACTUAL_USAGE_TOKENS.set(None)
        wire_token = _WIRE_ATTEMPTS.set(0)
        stage_scope = _REQUEST_STAGE.set(_sanitize_error_text(task or "UNSPECIFIED", limit=48).upper())
        try:
            result = await call_route(route, is_last_route)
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
            await asyncio.shield(asyncio.to_thread(
                finish_quota, hold, actual_tokens=actual_tokens, succeeded=succeeded,
                circuit_failure=circuit_failure, attempts_used=wire_attempts,
            ))
            METRICS.record_llm_operation(
                task=task,
                provider=route.slug,
                model=route.model,
                success=succeeded,
                failure_category=failure_category,
                estimated_input_tokens=estimated_input_tokens,
                reserved_output_tokens=reserved_output_tokens,
                actual_total_tokens=actual_tokens,
                duration_seconds=time.perf_counter() - started,
            )

    return run


def _raise_all_routes_failed(state: _Dispatch, *, preserve_budget_failure: bool) -> NoReturn:
    failures, descriptions = state.failures, state.descriptions
    if len(descriptions) > 1:
        logger.error(
            "every configured note provider failed task=%s categories=%s: %s | detail=%s",
            (state.task or "UNSPECIFIED").strip().upper(),
            ",".join(type(failure).__name__ for failure in failures),
            " | ".join(descriptions),
            " | ".join(_failure_detail(failure) for failure in failures),
        )
    failure = failures[0]
    if preserve_budget_failure:
        failure = next(
            (
                issue for issue in failures
                if isinstance(issue, (LLMContextOverflowError, LLMOutputBudgetError))
            ),
            failure,
        )
    raise type(failure)("؛ ".join(descriptions))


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
    indexed_routes: list[tuple[int, NoteRoute]] = list(enumerate(routes))
    state = _Dispatch(
        session=session,
        settings=settings,
        pool=pool_for("llm", pool_owner if pool_owner is not None else settings),
        # Wait for the same effective capacity that the shared ledger enforces.
        # A wider local pool turns ordinary same-process contention into quota
        # denial and unnecessary fallback instead of waiting for an existing lease.
        budgets=tuple(_provider_budget(settings, route, index) for index, route in indexed_routes),
        indexed_routes=indexed_routes,
        wait_for_capacity=wait_for_capacity,
        wait_timeout=(
            float(getattr(settings, "llm_slot_wait_timeout", 30.0)) if wait_for_capacity else 0.0
        ),
        reservation_tokens=reservation_tokens,
        task=task,
    )

    while state.indexed_routes:
        orig_idx, route, lease = await _acquire_route(state, state.ordered_routes())
        is_last_route = len(state.indexed_routes) == 0
        reservation = await _reserve_quota(
            state, orig_idx, route, lease, is_last_route=is_last_route
        )
        if reservation is None:
            continue
        call = _reserved_call(
            call_route, route, is_last_route, reservation, task=task,
            estimated_input_tokens=estimated_input_tokens,
            reserved_output_tokens=reserved_output_tokens,
        )
        try:
            result = await _run_with_lease(route, lease, call)
        except LLMError as exc:
            if isinstance(exc, LLMTransientError) and exc.may_have_completed:
                logger.error(
                    "LLM route outcome is ambiguous; stopping failover to avoid duplicate generation "
                    "provider=%s task=%s",
                    route.slug, task,
                )
                raise
            state.record_failure(route, exc, type(exc).__name__)
            logger.warning(
                "note provider failed; trying the next one provider=%s error=%s "
                "detail=%s",
                route.slug, type(exc).__name__, _failure_detail(exc),
            )
            continue
        if state.failures:
            logger.info(
                "note generation succeeded after %d provider failure(s) provider=%s",
                len(state.failures), route.slug,
            )
        return result

    _raise_all_routes_failed(state, preserve_budget_failure=preserve_budget_failure)


_BOOKLET_ORDER = ("avalai", "gemini", "openai_compatible", "openrouter")
_LIGHT_ORDER = ("gemini", "avalai", "openai_compatible", "openrouter")

#: Task priorities for the ``NOTE_PROVIDERS`` policy mode. The generic
#: ``openai_compatible`` gateway sits after the hosted primaries and before the
#: OpenRouter last resort. An explicit ``LLM_PROVIDER`` bypasses this table.
TASK_PROVIDER_ORDER = {
    "BOOKLET_PLAN": _BOOKLET_ORDER,
    "BOOKLET_GENERATION": _BOOKLET_ORDER,
    "BOOKLET_REPAIR": _BOOKLET_ORDER,
    "BOOKLET_VERIFY": _BOOKLET_ORDER,
    "BOOKLET_COMPILE": _BOOKLET_ORDER,
    "BOOKLET_REVIEW_PLAN": _BOOKLET_ORDER,
    "KEY_POINTS": _LIGHT_ORDER,
    "COMPACT_NOTES": _LIGHT_ORDER,
    "QUIZ_GENERATION": _LIGHT_ORDER,
    "QUESTION_GENERATION": _LIGHT_ORDER,
    "QUIZ_20": _BOOKLET_ORDER,
    "QUIZ_DIFFICULT": _BOOKLET_ORDER,
    "OFFICE_TABLE_GENERATION": _LIGHT_ORDER,
    "OFFICE_SLIDE_PLANNING": _LIGHT_ORDER,
    "OFFICE_DOCUMENT_GENERATION": _LIGHT_ORDER,
}


def _is_last_resort(slug: str) -> bool:
    """Profile policy: OpenRouter (``last_resort_route``) is never a primary."""
    profile = find_provider_profile(slug)
    return profile is not None and profile.last_resort_route


def _task_ordered_routes(
    routes: tuple[NoteRoute, ...], task: str, *, explicit: bool = False
) -> tuple[NoteRoute, ...]:
    """Enforce the allowlist and task priorities; OpenRouter is always last.

    ``explicit`` (an ``LLM_PROVIDER`` selection) keeps the configured order
    exactly, for every task: the operator chose the primary and its fallbacks.
    """
    by_slug = {route.slug: route for route in routes if route.slug in APPROVED_LLM_PROVIDERS}
    if explicit:
        return tuple(by_slug.values())
    order = TASK_PROVIDER_ORDER.get((task or "").strip().upper())
    if order:
        return tuple(by_slug[slug] for slug in order if slug in by_slug)
    return tuple(route for slug, route in by_slug.items() if not _is_last_resort(slug)) + tuple(
        route for slug, route in by_slug.items() if _is_last_resort(slug)
    )


def _ordered_routes(
    routes: tuple[NoteRoute, ...], prefer: str, *, task: str = "", explicit: bool = False
) -> tuple[NoteRoute, ...]:
    """A preference may reorder ordinary primaries, never task policy/fallback.

    An explicit ``LLM_PROVIDER`` order is never reordered by a preference.
    """
    routes = _task_ordered_routes(routes, task, explicit=explicit)
    if explicit or (task or "").strip().upper() in TASK_PROVIDER_ORDER:
        return routes
    slug = (prefer or "").strip().lower()
    if slug not in APPROVED_LLM_PROVIDERS or _is_last_resort(slug):
        return routes
    return tuple(route for route in routes if route.slug == slug) + tuple(
        route for route in routes if route.slug != slug
    )
