"""Central exception → HTTP mapping for the Gamas web layer (Phase 7 B2).

Route handlers keep their own ``except`` clauses and their side effects
(metrics, logging, gateway bookkeeping), but every decision about *which
status line and which JSON payload* an exception maps to lives in the
single table below. Lookups walk each variant's rules in order, so the
first ``isinstance`` match wins exactly like the route's original
``except`` clause order (this matters where a class has two roots, e.g.
``InvalidJobPayloadError(JobQueueError, ValueError)`` is handled as a
``ValueError`` on the retry route).

Variants are the route surfaces (``jobs.create``, ``payments.open``, ...);
``decide`` raises ``LookupError`` for an unknown variant or an unmapped
exception, which is a programming error and must never reach a client
through this table.
"""

from __future__ import annotations

from typing import Any, Callable, Protocol, cast

from gamas.db_blog import BlogError
from gamas.db_core import InsufficientBalanceError, OpenPaymentError, UserBannedError
from gamas.db_jobs import JobNotFoundError, JobQueueError, QueueCapacityError
from gamas.http.wsgi import json_response
from gamas.credits import BOOKLET_GENERATION_CREDITS, seconds_to_credits, seconds_to_credits_ceil
from gamas.job_service import booklet_price_seconds
from gamas.payment_gateway import PaymentGatewayError
from gamas.asr.errors import AsrError
from gamas.web_auth import AuthError
from gamas.web_rbac import RbacError

#: ``(status line, JSON payload)`` — the two halves of every error response.
Decision = tuple[str, dict[str, Any]]
Resolver = Callable[[BaseException], Decision]
Rule = tuple[tuple[type[BaseException], ...], Resolver]


class _AdminError(Protocol):
    """Structural type of the admin dispatch exceptions."""

    status: int
    code: str

#: AuthError carries an HTTP status as an int; unknown statuses fall back to 400.
_AUTH_STATUS: dict[int, str] = {
    400: "400 Bad Request",
    401: "401 Unauthorized",
    403: "403 Forbidden",
    409: "409 Conflict",
    429: "429 Too Many Requests",
}

#: Admin dispatch status text; a status outside the map is a bug and raises
#: (the original code indexed the dict directly, so this does too).
_STATUS_TEXT: dict[int, str] = {
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    409: "Conflict",
    429: "Too Many Requests",
}


def _auth(exc: BaseException) -> Decision:
    auth = cast(AuthError, exc)
    return _AUTH_STATUS.get(auth.status, "400 Bad Request"), {"error": auth.code}


def _banned_403(exc: BaseException) -> Decision:
    return "403 Forbidden", {"error": "user_banned"}


def _balance_402_create(exc: BaseException) -> Decision:
    balance = cast(InsufficientBalanceError, exc)
    return "402 Payment Required", {
        "error": "insufficient_balance",
        "required_credits": seconds_to_credits_ceil(balance.required_seconds),
        "available_credits": seconds_to_credits(balance.available_seconds),
        "price_credits": BOOKLET_GENERATION_CREDITS,
        # Deprecated ledger-second mirrors (API_CONTRACT); prefer *_credits.
        "required_seconds": balance.required_seconds,
        "available_seconds": balance.available_seconds,
        "price_seconds": booklet_price_seconds(),
    }


def _balance_402_retry(exc: BaseException) -> Decision:
    return "402 Payment Required", {"error": "insufficient_balance"}


def _capacity_429_detail(exc: BaseException) -> Decision:
    return "429 Too Many Requests", {"error": "queue_capacity", "detail": str(exc)}


def _capacity_429(exc: BaseException) -> Decision:
    return "429 Too Many Requests", {"error": "queue_capacity"}


def _message_400(exc: BaseException) -> Decision:
    return "400 Bad Request", {"error": str(exc)}


def _notfound_404(exc: BaseException) -> Decision:
    return "404 Not Found", {"error": "job_not_found"}


def _retry_not_retryable_409(exc: BaseException) -> Decision:
    return "409 Conflict", {"error": "job_not_retryable"}


def _cancel_409_detail(exc: BaseException) -> Decision:
    return "409 Conflict", {"error": "job_not_cancellable", "detail": str(exc)}


def _open_payment_409(exc: BaseException) -> Decision:
    return "409 Conflict", {"error": "open_payment_exists", "open_plan_code": str(exc)}


def _plan_value_error(exc: BaseException) -> Decision:
    if str(exc) == "idempotency_key_plan_mismatch":
        return "409 Conflict", {"error": "idempotency_conflict"}
    if str(exc) == "invalid_resubmission":
        return "409 Conflict", {"error": "invalid_resubmission"}
    return "400 Bad Request", {"error": "invalid_plan"}


def _forbidden(exc: BaseException) -> Decision:
    return "403 Forbidden", {"error": "forbidden"}


def _gateway_request_failed(exc: BaseException) -> Decision:
    transient = cast(PaymentGatewayError, exc).transient
    status = "502 Bad Gateway" if transient else "400 Bad Request"
    return status, {"error": "gateway_request_failed"}


def _verification_failed_502(exc: BaseException) -> Decision:
    return "502 Bad Gateway", {"error": "verification_failed"}


def _callback_invalid(exc: BaseException) -> Decision:
    return "400 Bad Request", {"result": "invalid_callback"}


def _callback_verification_failed(exc: BaseException) -> Decision:
    return "502 Bad Gateway", {"result": "verification_failed"}


def _redemption_failed_500(exc: BaseException) -> Decision:
    return "500 Internal Server Error", {
        "error": "redemption_failed",
        "detail": "no points were deducted and no credit was granted",
    }


def _invalid_group_400(exc: BaseException) -> Decision:
    return "400 Bad Request", {"error": "invalid group"}


def _health_down_503(exc: BaseException) -> Decision:
    return "503 Service Unavailable", {"status": "error", "db": "down"}


def _invalid_payload_400(exc: BaseException) -> Decision:
    return "400 Bad Request", {"error": "invalid payload"}


_MEDIA_STATUS = {
    "upload_not_found": "404 Not Found",
    "upload_in_use": "409 Conflict",
    "upload_finalized": "409 Conflict",
    "provider_not_configured": "503 Service Unavailable",
    "storage_full": "507 Insufficient Storage",
}


def _media_error(exc: BaseException) -> Decision:
    code = cast("AsrError", exc).error_code
    return _MEDIA_STATUS.get(code, "400 Bad Request"), {"error": code}


_MEDIA_RULES: tuple[Rule, ...] = (
    ((AsrError,), _media_error),
    ((InsufficientBalanceError,), _balance_402_create),
    ((UserBannedError,), _banned_403),
    ((QueueCapacityError,), _capacity_429_detail),
    ((ValueError,), _message_400),
)


def _admin(exc: BaseException) -> Decision:
    err = cast("_AdminError", exc)
    return f"{err.status} {_STATUS_TEXT[err.status]}", {"error": err.code}


#: Route-surface → ordered ``(exception types, resolver)`` rules. The order
#: mirrors each route's original ``except`` clause order.
_TABLE: dict[str, tuple[Rule, ...]] = {
    "auth": (((AuthError,), _auth),),
    "media": _MEDIA_RULES,
    "jobs.create": (
        ((InsufficientBalanceError,), _balance_402_create),
        ((UserBannedError,), _banned_403),
        ((QueueCapacityError,), _capacity_429_detail),
        ((ValueError,), _message_400),
    ),
    "jobs.retry": (
        ((JobNotFoundError,), _notfound_404),
        ((InsufficientBalanceError,), _balance_402_retry),
        ((UserBannedError,), _banned_403),
        ((ValueError,), _retry_not_retryable_409),
        ((QueueCapacityError, JobQueueError), _capacity_429),
    ),
    "jobs.cancel": (
        ((JobNotFoundError,), _notfound_404),
        ((JobQueueError,), _cancel_409_detail),
    ),
    "payments.open": (
        ((UserBannedError,), _forbidden),
        ((OpenPaymentError,), _open_payment_409),
        ((ValueError,), _plan_value_error),
    ),
    "payments.request": (((PaymentGatewayError,), _gateway_request_failed),),
    "payments.verify": (((PaymentGatewayError, ValueError), _verification_failed_502),),
    "payments.callback": (
        ((PaymentGatewayError, ValueError), _callback_invalid),
        ((Exception,), _callback_verification_failed),
    ),
    "library.create": (((UserBannedError,), _banned_403),),
    "rewards.redeem": (
        ((UserBannedError,), _banned_403),
        ((Exception,), _redemption_failed_500),
    ),
    "review.questions": (((ValueError,), _invalid_group_400),),
    "health.deep": (((Exception,), _health_down_503),),
    "explore.payload": (((TypeError, ValueError), _invalid_payload_400),),
}


def _build_admin_rules() -> tuple[Rule, ...]:
    # ``gamas.web_admin`` imports this module, so its exception class is
    # imported lazily here to keep the import graph acyclic.
    from gamas.web_admin import _RouteError

    return (((_RouteError, BlogError, RbacError), _admin),)


def decide(variant: str, exc: BaseException) -> Decision:
    """Return ``(status line, payload)`` for ``exc`` under ``variant``."""
    rules = _TABLE.get(variant)
    if rules is None:
        if variant != "admin":
            raise LookupError(f"unknown error-mapping variant {variant!r}")
        rules = _build_admin_rules()
        _TABLE[variant] = rules
    for types, resolver in rules:
        if isinstance(exc, types):
            return resolver(exc)
    raise LookupError(f"no HTTP mapping for {type(exc).__name__!r} in variant {variant!r}")


def error_response(
    variant: str,
    exc: BaseException,
    start_response: Callable[..., Any],
    *,
    method: str = "GET",
    extra_headers: list[tuple[str, str]] | None = None,
) -> list[bytes]:
    """Build the JSON error response for ``exc`` via the central table."""
    status, payload = decide(variant, exc)
    return json_response(
        start_response, status, payload, method=method, extra_headers=extra_headers
    )
