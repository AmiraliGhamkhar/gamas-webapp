"""Payment routes: list/open orders, payment detail, cancel/verify, receipts.

All amounts and statuses are server-side; the browser may only send a
``plan_code``, the checkout ``method`` (``gateway`` or ``card``) and an
optional idempotency key — never a price. Card-to-card orders and their
receipt uploads live in :mod:`.card_payments`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, cast
from urllib.parse import urlencode

from gamas import payment_gateway, web_auth
from gamas.credits import format_credits_number, seconds_to_credits
from gamas.db_core import OpenPaymentError, UserBannedError
from gamas.http.wsgi import json_response

from ..context import RequestContext
from ..deps import AppDependencies
from ..errors import decide, error_response
from ..gateway import session_redirect_url, verify_and_settle_gateway_order
from ..helpers import public_origin, sanitize_payment, safe_int64
from ..router import Router
from .card_payments import (
    card_transfer_details,
    checkout_methods,
    create_card_order,
    upload_receipt,
)


def _list(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    methods = checkout_methods(deps)
    gateway = deps.pay_gateway if "gateway" in methods else None
    card_transfer = card_transfer_details(deps.settings) if "card" in methods else None

    async def _payload(db: Any) -> dict[str, Any]:
        await db.expire_stale_gateway_payments(user_id=user_id)
        rows = await db.payment_history_paginated(user_id, limit=50, offset=0)
        return {
            "payments": [sanitize_payment(dict(r)) for r in rows],
            "methods": list(methods),
            "gateway_enabled": gateway is not None,
            "gateway_provider": gateway.slug if gateway is not None else None,
            "gateway_sandbox": bool(gateway.is_sandbox) if gateway is not None else False,
            "card_enabled": card_transfer is not None,
            "card_transfer": card_transfer,
            "receipt_max_bytes": int(deps.settings.max_payment_receipt_bytes),
        }

    return json_response(start_response, "200 OK", deps.run_db(_payload))


def _open_gateway_order(deps: AppDependencies, user_id: int, plan_code: str, idem_key: str | None) -> tuple[dict[str, Any], bool, str]:
    async def _open(db: Any) -> tuple[dict[str, Any], bool, str]:
        await db.ensure_user(user_id)
        ident = await db.user_identity(user_id) or {}
        if ident.get("banned"):
            raise UserBannedError("account is banned")
        order_row, reused = await db.create_gateway_order(
            user_id,
            plan_code,
            provider=deps.pay_gateway.slug,
            idempotency_key=idem_key,
        )
        web_user = await web_auth.web_user_payload(
            db, user_id, admin_ids=deps.settings.admin_ids
        )
        email = str(web_user["email"]) if web_user and web_user.get("email") else ""
        return order_row, reused, email

    return cast("tuple[dict[str, Any], bool, str]", deps.run_db(_open))


def _validate_create_body(
    body: dict[str, Any],
) -> tuple[str, str, tuple[str, str | None] | None]:
    """Return ``(error, status, None)`` – or ``("", "", (plan_code, idem_key))``."""
    method = body.get("method", "gateway")
    if method not in ("gateway", "card"):
        return "invalid_method", "400 Bad Request", None
    forbidden = {"price", "amount", "amount_toman", "amount_rial", "seconds", "hours", "credits"}
    if any(field in body for field in forbidden):
        return "client_price_forbidden", "400 Bad Request", None
    plan_code = str(body.get("plan_code") or "").strip()
    if not plan_code or len(plan_code) > 64 or not re.fullmatch(r"[A-Za-z0-9_.-]+", plan_code):
        return "invalid_plan", "400 Bad Request", None
    idem_key = body.get("idempotency_key")
    if idem_key is not None and (not isinstance(idem_key, str) or len(idem_key.strip()) > 128):
        return "invalid_idempotency_key", "400 Bad Request", None
    return "", "", (plan_code, idem_key)


@dataclass(frozen=True)
class _OrderError:
    """An order-opening failure the caller answers instead of continuing."""

    status: str
    payload: dict[str, Any]


def _open_order_or_error(
    deps: AppDependencies,
    user_id: int,
    plan_code: str,
    idem_key: str | None,
) -> tuple[dict[str, Any], bool, str] | _OrderError:
    """Open (or reuse) a gateway order.

    Returns ``(order_row, reused, buyer_email)`` on success, or an
    :class:`_OrderError` when the caller must respond to the error instead of
    continuing.
    """
    try:
        return _open_gateway_order(deps, user_id, plan_code, idem_key)
    except (UserBannedError, OpenPaymentError, ValueError) as exc:
        status, payload = decide("payments.open", exc)
        return _OrderError(status, payload)


def _build_and_attach_session(
    ctx: RequestContext,
    deps: AppDependencies,
    gateway: Any,
    order_row: dict[str, Any],
    reused: bool,
    buyer_email: str,
    start_response: Callable,
) -> list[bytes]:
    payment_id = int(order_row["payment_id"])
    amount_rial = int(order_row["amount_rial"])
    cb_token = str(order_row["callback_token"])
    callback_url = (
        f"{public_origin(ctx.environ)}/api/v1/payments/callback?"
        f"{urlencode({'token': cb_token})}"
    )
    pack = format_credits_number(seconds_to_credits(int(order_row["purchased_seconds"])))
    description = f"خرید بستهٔ {pack} اعتباری گاماس — سفارش #{payment_id}"

    try:
        gw_session = gateway.request_payment(
            order_id=payment_id,
            amount_rial=amount_rial,
            callback_url=callback_url,
            description=description,
            email=buyer_email or None,
        )
    except payment_gateway.PaymentGatewayError as exc:
        # Bind the values before the closure: ``exc`` is unbound once the
        # except block ends, so the lambda must not reference it directly.
        err_reason = str(exc)
        err_code = exc.provider_code or exc.code
        deps.run_db(
            lambda db: db.fail_gateway_order_init(
                payment_id,
                reason=err_reason,
                status_code=err_code,
            )
        )
        return error_response("payments.request", exc, start_response)

    attached = deps.run_db(
        lambda db: db.attach_gateway_session(
            payment_id,
            provider=gw_session.provider,
            authority=gw_session.authority,
            fee_rial=gw_session.fee_rial,
        )
    )
    return json_response(
        start_response,
        "201 Created" if not reused else "200 OK",
        {
            "payment": sanitize_payment(attached),
            "redirect_url": gw_session.redirect_url,
            "reused": bool(reused),
        },
    )


def _create(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    gateway = deps.pay_gateway

    # Strict anti-tampering guard: browser must NEVER send amount, price,
    # credits, or hours; only plan_code (+ idempotency_key).
    error, status, validated = _validate_create_body(ctx.body)
    if error or validated is None:
        return json_response(start_response, status, {"error": error})
    plan_code, idem_key = validated
    if ctx.body.get("method") == "card":
        return create_card_order(ctx, deps, start_response, plan_code, idem_key)

    if gateway is None or "gateway" not in checkout_methods(deps):
        return json_response(
            start_response,
            "503 Service Unavailable",
            {"error": "payment_gateway_unavailable"},
        )
    if not deps.payment_limiter.allow(f"pay:{user_id}"):
        return json_response(start_response, "429 Too Many Requests", {"error": "rate_limited"})

    opened = _open_order_or_error(deps, user_id, plan_code, idem_key)
    if isinstance(opened, _OrderError):
        return json_response(start_response, opened.status, opened.payload)
    order_row, reused, buyer_email = opened

    existing_redirect = session_redirect_url(order_row, gateway)
    if reused and (existing_redirect is not None or order_row["status"] != "pending"):
        return json_response(
            start_response,
            "200 OK",
            {
                "payment": sanitize_payment(order_row),
                "redirect_url": existing_redirect,
                "reused": True,
            },
        )

    return _build_and_attach_session(ctx, deps, gateway, order_row, reused, buyer_email, start_response)


def _detail(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    requested_pid = safe_int64(ctx.param("payment_id"))
    if requested_pid is None:
        return json_response(start_response, "404 Not Found", {"error": "not found"})

    async def _payload(db: Any) -> tuple[dict[str, Any] | None, int]:
        await db.expire_stale_gateway_payments(user_id=user_id)
        row = await db.user_payment(user_id, requested_pid)
        bal = int(await db.available_seconds(user_id))
        return row, bal

    pay_row, credit_bal = deps.run_db(_payload)
    if pay_row is None:
        return json_response(start_response, "404 Not Found", {"error": "not found"})
    return json_response(
        start_response,
        "200 OK",
        {
            "payment": sanitize_payment(pay_row),
            "credits": seconds_to_credits(credit_bal),
            "credit_seconds": credit_bal,
        },
    )


def _verify_action(
    ctx: RequestContext, deps: AppDependencies, start_response: Callable, requested_pid: int
) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    pay_row = deps.run_db(lambda db: db.user_payment(user_id, requested_pid))
    if pay_row is None:
        return json_response(start_response, "404 Not Found", {"error": "not found"})

    # action == "verify" (delayed callback / manual inquiry recovery)
    if str(pay_row.get("payment_channel") or "manual") != "gateway":
        return json_response(
            start_response,
            "400 Bad Request",
            {"error": "not_gateway_payment"},
        )
    if deps.pay_gateway is None:
        return json_response(
            start_response,
            "503 Service Unavailable",
            {"error": "payment_gateway_unavailable"},
        )
    try:
        settled_row, newly_credited, result_code = verify_and_settle_gateway_order(
            deps, pay_row, callback_params=None
        )
    except (payment_gateway.PaymentGatewayError, ValueError) as exc:
        return error_response("payments.verify", exc, start_response)
    credit_bal = deps.run_db(lambda db: db.available_seconds(user_id))
    return json_response(
        start_response,
        "200 OK",
        {
            "payment": sanitize_payment(settled_row),
            "result": result_code,
            "credited": newly_credited,
            "credits": seconds_to_credits(int(credit_bal)),
            "credit_seconds": int(credit_bal),
        },
    )


def _action(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    requested_pid = safe_int64(ctx.param("payment_id"))
    if requested_pid is None:
        return json_response(start_response, "404 Not Found", {"error": "not found"})
    action = ctx.param("action")
    if action == "verify" and not deps.payment_limiter.allow(f"pay_verify:{user_id}"):
        return json_response(
            start_response,
            "429 Too Many Requests",
            {"error": "rate_limited"},
        )

    if action == "cancel":
        pay_row = deps.run_db(lambda db: db.user_payment(user_id, requested_pid))
        if pay_row is None:
            return json_response(start_response, "404 Not Found", {"error": "not found"})
        if str(pay_row.get("payment_channel") or "manual") == "manual":
            cancelled = deps.run_db(lambda db: db.cancel_payment(requested_pid, user_id))
        else:
            cancelled = deps.run_db(
                lambda db: db.cancel_gateway_payment(requested_pid, user_id)
            )
        if not cancelled:
            return json_response(
                start_response,
                "409 Conflict",
                {"error": "payment_not_cancellable"},
            )
        refreshed = deps.run_db(
            lambda db: db.user_payment(user_id, requested_pid)
        )
        return json_response(
            start_response,
            "200 OK",
            {"payment": sanitize_payment(refreshed or pay_row)},
        )
    return _verify_action(ctx, deps, start_response, requested_pid)


def register(router: Router, deps: AppDependencies) -> None:
    router.add("GET", "/api/v1/me/payments", _list, name="payments.list")
    router.add("POST", "/api/v1/me/payments", _create, name="payments.create")
    router.add(
        "GET",
        "/api/v1/me/payments/{payment_id}",
        _detail,
        name="payments.detail",
        constraints={"payment_id": r"\d+"},
    )
    router.add(
        "POST",
        "/api/v1/me/payments/{payment_id}/{action}",
        _action,
        name="payments.action",
        constraints={"payment_id": r"\d+", "action": r"cancel|verify"},
    )
    router.add(
        "POST",
        "/api/v1/me/payments/{payment_id}/receipt",
        upload_receipt,
        name="payments.receipt",
        constraints={"payment_id": r"\d+"},
    )
