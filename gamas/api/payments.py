"""Billing: public plan catalog, gateway orders, the IPG callback and wallet payments.

Prices, credits and identity are server-side only. The browser callback is
never trusted as proof of payment: every order is verified server-to-server
with the configured gateway before anything is credited.
"""

from __future__ import annotations

import hmac
import logging
import re
from typing import Any
from urllib.parse import urlencode

from .. import payment_gateway, web_auth
from ..db import Database
from ..db_core import OpenPaymentError, UserBannedError
from .context import RequestContext
from .http import public_origin, redirect_response, safe_int64
from .router import PUBLIC, route

logger = logging.getLogger("gamas.webapp_api")

Settlement = tuple[dict[str, Any], bool, str]

#: Fields a browser must never send when opening an order (anti-tampering).
_CLIENT_PRICE_FIELDS = frozenset({"price", "amount", "amount_toman", "amount_rial", "seconds", "hours", "credits"})
_PLAN_CODE_RE = re.compile(r"[A-Za-z0-9_.-]+")


def sanitize_payment(row: dict[str, Any]) -> dict[str, Any]:
    """Client-safe payment record; callback tokens and raw hashes stay server-only."""
    raw_amount = row.get("amount_toman")
    if raw_amount is None:
        raw_amount = row.get("purchased_price")
    channel = str(row.get("payment_channel") or "manual")
    status = str(row.get("status"))
    return {
        "payment_id": int(row["payment_id"]),
        "plan_code": str(row["plan_code"]),
        "status": str(row["status"]),
        "created_at": row["created_at"],
        "amount_toman": int(raw_amount or 0),
        "purchased_seconds": row.get("purchased_seconds"),
        "purchased_validity_days": row.get("purchased_validity_days"),
        "payment_channel": channel,
        "gateway_provider": row.get("gateway_provider"),
        "gateway_ref_id": row.get("gateway_ref_id"),
        "verified_at": row.get("verified_at"),
        "expires_at": row.get("expires_at"),
        "can_cancel": channel == "gateway" and status in {"pending", "processing"},
        "can_verify": (
            channel == "gateway"
            and status in {"processing", "verification_failed"}
            and bool(row.get("gateway_authority"))
        ),
    }


def wallet_return_url(payment_id: int | None, result_code: str) -> str:
    params: dict[str, str] = {"payment_result": result_code}
    if payment_id is not None and payment_id > 0:
        params["payment_id"] = str(int(payment_id))
    return f"/app/wallet?{urlencode(params)}"


# ------------------------------------------------------------ public catalog
async def _plans(db: Database) -> dict[str, Any]:
    rows = await db.plans()
    return {
        "plans": [
            {
                "code": row["code"],
                "hours": row["hours"],
                "price": int(row["price"]),
                "original_price": (
                    int(row["original_price"]) if row.get("original_price") is not None else None
                ),
                "validity_days": row.get("validity_days"),
            }
            for row in rows
            if int(row["price"]) > 0
        ]
    }


def list_plans(ctx: RequestContext) -> Any:
    """``GET /api/v1/plans``: public catalog so the pricing page shows real server prices."""
    return ctx.json("200 OK", ctx.run(_plans))


# ------------------------------------------------- server-side verification
def _record_outcome(
    ctx: RequestContext, payment_id: int, new_status: str, reason: str, status_code: str
) -> dict[str, Any]:
    result: dict[str, Any] = ctx.run(
        lambda db: db.record_gateway_verification_outcome(
            payment_id, new_status=new_status, reason=reason, status_code=status_code
        )
    )
    return result


def _check_callback(
    ctx: RequestContext,
    gateway: payment_gateway.PaymentGateway,
    payment_id: int,
    authority: str,
    callback_params: dict[str, str],
) -> Settlement | None:
    """Reject a callback that does not belong to the order; settle a cancel."""
    parsed_cb = gateway.parse_callback(callback_params)
    if not hmac.compare_digest(parsed_cb.authority, authority):
        raise payment_gateway.PaymentGatewayError(
            "authority_mismatch", "callback authority does not match order"
        )
    if parsed_cb.order_id is not None and parsed_cb.order_id != str(payment_id):
        raise payment_gateway.PaymentGatewayError(
            "order_mismatch", "callback orderId does not match order"
        )
    if parsed_cb.cancelled and not parsed_cb.claimed_ok:
        updated = _record_outcome(
            ctx, payment_id, "cancelled", "cancelled or declined at gateway callback", parsed_cb.raw_status
        )
        code = "already_paid" if updated["status"] == "approved" else str(updated["status"])
        return updated, False, code
    return None


def _settle_paid(
    ctx: RequestContext,
    gateway: payment_gateway.PaymentGateway,
    payment_id: int,
    authority: str,
    expected_rial: int,
    verification: Any,
) -> Settlement:
    if (
        verification.verified_amount_rial is not None
        and int(verification.verified_amount_rial) != expected_rial
    ):
        updated = _record_outcome(
            ctx, payment_id, "failed", "gateway verified amount mismatch", "amount_mismatch"
        )
        return updated, False, "amount_mismatch"
    settled, newly_credited = ctx.run(
        lambda db: db.settle_gateway_payment_verified(
            payment_id,
            provider=gateway.slug,
            authority=authority,
            ref_id=str(verification.ref_id),
            expected_amount_rial=expected_rial,
            card_pan=verification.card_pan,
            card_hash=verification.card_hash,
            fee_rial=verification.fee_rial,
            status_code=verification.provider_code or "100",
        )
    )
    return settled, newly_credited, ("paid" if newly_credited else "already_paid")


def _settle_unpaid(ctx: RequestContext, payment_id: int, verification: Any) -> Settlement:
    detail = verification.detail
    code = verification.provider_code
    if verification.outcome == payment_gateway.VERIFIED_TRANSIENT_ERROR:
        updated = _record_outcome(
            ctx, payment_id, "verification_failed",
            detail or "gateway verification timeout", code or "timeout",
        )
        return updated, False, "verification_failed"
    if verification.outcome == payment_gateway.VERIFIED_AMOUNT_MISMATCH:
        updated = _record_outcome(
            ctx, payment_id, "failed", "gateway amount mismatch", code or "amount_mismatch"
        )
        return updated, False, "amount_mismatch"
    if verification.outcome == payment_gateway.VERIFIED_CANCELLED:
        updated = _record_outcome(
            ctx, payment_id, "cancelled", detail or "payment cancelled", code or "cancelled"
        )
        return updated, False, str(updated["status"])
    updated = _record_outcome(
        ctx, payment_id, "failed", detail or "gateway verification rejected", code or "failed"
    )
    return updated, False, str(updated["status"])


def verify_and_settle(
    ctx: RequestContext,
    order: dict[str, Any],
    *,
    callback_params: dict[str, str] | None = None,
) -> Settlement:
    """Verify ``order`` server-to-server with the gateway and persist the result.

    Returns ``(updated_order, newly_credited, result_code)`` where
    ``result_code`` is one of ``paid``, ``already_paid``, ``cancelled``,
    ``failed``, ``amount_mismatch``, ``verification_failed``, or ``expired``.
    Browser callback parameters are never trusted as proof of payment.
    """
    payment_id = int(order["payment_id"])
    current_status = str(order.get("status") or "")
    if current_status == "approved":
        return order, False, "already_paid"
    if current_status in {"failed", "cancelled", "expired"}:
        return order, False, current_status
    gateway = ctx.gateway
    if gateway is None or str(order.get("gateway_provider") or "") != gateway.slug:
        return order, False, "verification_failed"

    authority = str(order.get("gateway_authority") or "").strip()
    expected_rial = int(order.get("amount_rial") or 0)
    if not authority or expected_rial <= 0:
        if callback_params is None:
            # Never mutate an un-attached pending order on a plain status/verify poll.
            return order, False, str(order.get("status") or "pending")
        updated = _record_outcome(
            ctx, payment_id, "failed", "missing gateway authority or amount", "missing_authority"
        )
        return updated, False, "failed"

    if callback_params is not None:
        early = _check_callback(ctx, gateway, payment_id, authority, callback_params)
        if early is not None:
            return early

    verification = gateway.verify_payment(
        order_id=payment_id, authority=authority, expected_amount_rial=expected_rial
    )
    if verification.is_paid and verification.ref_id:
        return _settle_paid(ctx, gateway, payment_id, authority, expected_rial, verification)
    return _settle_unpaid(ctx, payment_id, verification)


# ------------------------------------------------------------- IPG callback
def payment_callback(ctx: RequestContext) -> Any:
    """Gateway browser callback (GET redirect from the IPG).

    Authenticated via the per-order ``token`` plus the gateway
    ``Authority``/``trackId`` and verified server-to-server; never returns
    account/order fields to the unauthenticated caller — it redirects to
    ``/app/wallet`` (or answers a tiny JSON with ``format=json``).
    """
    if not ctx.services.payment_limiter.allow(f"cb:{ctx.remote_addr}"):
        return ctx.error("429 Too Many Requests", "rate_limited")
    params = ctx.params
    token = str(params.get("token") or "").strip()
    wants_json = str(params.get("format") or "").strip().lower() == "json"

    def finish(payment_id: int | None, result_code: str, http_status: str = "200 OK") -> list[bytes]:
        if wants_json:
            return ctx.json(
                http_status, {"ok": result_code in {"paid", "already_paid"}, "result": result_code}
            )
        return redirect_response(ctx.start_response, wallet_return_url(payment_id, result_code))

    if ctx.gateway is None or not token or len(token) > 128:
        return finish(None, "invalid_callback", "400 Bad Request")
    order = ctx.run(lambda db: db.gateway_payment_by_callback_token(token))
    if order is None:
        return finish(None, "invalid_callback", "400 Bad Request")

    payment_id = int(order["payment_id"])
    try:
        _, _, result_code = verify_and_settle(ctx, order, callback_params=params)
    except (payment_gateway.PaymentGatewayError, ValueError) as exc:
        logger.warning("gateway callback rejected payment_id=%s err=%s", payment_id, exc)
        return finish(payment_id, "invalid_callback", "400 Bad Request")
    except Exception:  # noqa: BLE001
        logger.exception("unexpected error verifying gateway callback payment_id=%s", payment_id)
        return finish(payment_id, "verification_failed", "502 Bad Gateway")
    return finish(payment_id, result_code)


# ---------------------------------------------------------- wallet payments
def list_payments(ctx: RequestContext) -> Any:
    user_id = ctx.user_id
    gateway = ctx.gateway

    async def _pays(db: Database) -> dict[str, Any]:
        await db.expire_stale_gateway_payments(user_id=int(user_id))
        rows = await db.payment_history_paginated(int(user_id), limit=50, offset=0)
        return {
            "payments": [sanitize_payment(dict(r)) for r in rows],
            "gateway_enabled": gateway is not None,
            "gateway_provider": gateway.slug if gateway is not None else None,
            "gateway_sandbox": bool(gateway.is_sandbox) if gateway is not None else False,
        }

    return ctx.json("200 OK", ctx.run(_pays))


def _order_request_error(ctx: RequestContext, body: dict[str, Any]) -> Any:
    # Strict anti-tampering guard: the browser must NEVER send amount, price,
    # credits, or hours; only plan_code (+ idempotency_key).
    if any(field in body for field in _CLIENT_PRICE_FIELDS):
        return ctx.error("400 Bad Request", "client_price_forbidden")
    plan_code = str(body.get("plan_code") or "").strip()
    if not plan_code or len(plan_code) > 64 or not _PLAN_CODE_RE.fullmatch(plan_code):
        return ctx.error("400 Bad Request", "invalid_plan")
    idem_key = body.get("idempotency_key")
    if idem_key is not None and (not isinstance(idem_key, str) or len(idem_key.strip()) > 128):
        return ctx.error("400 Bad Request", "invalid_idempotency_key")
    if ctx.gateway is None:
        return ctx.error("503 Service Unavailable", "payment_gateway_unavailable")
    if not ctx.services.payment_limiter.allow(f"pay:{ctx.user_id}"):
        return ctx.error("429 Too Many Requests", "rate_limited")
    return None


def _open_order(
    ctx: RequestContext, gateway: payment_gateway.PaymentGateway, plan_code: str, idem_key: Any
) -> tuple[dict[str, Any], bool, str]:
    user_id = ctx.user_id
    cfg = ctx.cfg

    async def _open(db: Database) -> tuple[dict[str, Any], bool, str]:
        await db.ensure_user(int(user_id))
        ident = await db.user_identity(int(user_id)) or {}
        if ident.get("banned"):
            raise UserBannedError("account is banned")
        order_row, reused = await db.create_gateway_order(
            int(user_id), plan_code, provider=gateway.slug, idempotency_key=idem_key
        )
        web_user = await web_auth.web_user_payload(db, int(user_id), admin_ids=cfg.admin_ids)
        email = str(web_user["email"]) if web_user and web_user.get("email") else ""
        return order_row, reused, email

    result: tuple[dict[str, Any], bool, str] = ctx.run(_open)
    return result


def _open_order_refusal(ctx: RequestContext, exc: Exception) -> Any:
    if isinstance(exc, UserBannedError):
        return ctx.error("403 Forbidden", "forbidden")
    if isinstance(exc, OpenPaymentError):
        return ctx.json("409 Conflict", {"error": "open_payment_exists", "open_plan_code": str(exc)})
    code = "idempotency_conflict" if str(exc) == "idempotency_key_plan_mismatch" else "invalid_plan"
    return ctx.error("409 Conflict" if code == "idempotency_conflict" else "400 Bad Request", code)


def session_redirect_url(gateway: payment_gateway.PaymentGateway, row: dict[str, Any]) -> str | None:
    """The redirect of an order whose gateway session is already open."""
    auth = str(row.get("gateway_authority") or "").strip()
    if not auth or row.get("status") != "processing":
        return None
    if isinstance(gateway, payment_gateway.ZarinpalPaymentGateway):
        return f"{gateway.startpay_base_url}/{auth}"
    if isinstance(gateway, payment_gateway.ZibalPaymentGateway):
        return f"{gateway.base_url}/start/{auth}"
    if isinstance(gateway, payment_gateway.SandboxMockPaymentGateway):
        return gateway.redirect_url_for(auth)
    return None


def _start_gateway_session(
    ctx: RequestContext,
    gateway: payment_gateway.PaymentGateway,
    order_row: dict[str, Any],
    buyer_email: str,
    reused: bool,
) -> Any:
    payment_id = int(order_row["payment_id"])
    callback_url = (
        f"{public_origin(ctx.environ)}/api/v1/payments/callback?"
        f"{urlencode({'token': str(order_row['callback_token'])})}"
    )
    hours_num = round(int(order_row["purchased_seconds"]) / 3600)
    description = f"خرید بسته {hours_num} ساعته گاماس — سفارش #{payment_id}"
    try:
        gw_session = gateway.request_payment(
            order_id=payment_id,
            amount_rial=int(order_row["amount_rial"]),
            callback_url=callback_url,
            description=description,
            email=buyer_email or None,
        )
    except payment_gateway.PaymentGatewayError as exc:
        err_reason = str(exc)
        err_code = exc.provider_code or exc.code
        ctx.run(
            lambda db: db.fail_gateway_order_init(payment_id, reason=err_reason, status_code=err_code)
        )
        return ctx.error("502 Bad Gateway" if exc.transient else "400 Bad Request", "gateway_request_failed")
    attached = ctx.run(
        lambda db: db.attach_gateway_session(
            payment_id,
            provider=gw_session.provider,
            authority=gw_session.authority,
            fee_rial=gw_session.fee_rial,
        )
    )
    return ctx.json(
        "201 Created" if not reused else "200 OK",
        {
            "payment": sanitize_payment(attached),
            "redirect_url": gw_session.redirect_url,
            "reused": bool(reused),
        },
    )


def create_payment(ctx: RequestContext) -> Any:
    body = ctx.body
    invalid = _order_request_error(ctx, body)
    if invalid is not None:
        return invalid
    gateway = ctx.gateway
    assert gateway is not None  # checked by _order_request_error
    plan_code = str(body.get("plan_code") or "").strip()
    try:
        order_row, reused, buyer_email = _open_order(ctx, gateway, plan_code, body.get("idempotency_key"))
    except (UserBannedError, OpenPaymentError, ValueError) as exc:
        return _open_order_refusal(ctx, exc)
    existing_redirect = session_redirect_url(gateway, order_row)
    if reused and (existing_redirect is not None or order_row["status"] != "pending"):
        return ctx.json(
            "200 OK",
            {"payment": sanitize_payment(order_row), "redirect_url": existing_redirect, "reused": True},
        )
    return _start_gateway_session(ctx, gateway, order_row, buyer_email, reused)


def get_payment(ctx: RequestContext) -> Any:
    requested_pid = safe_int64(ctx.group(1))
    if requested_pid is None:
        return ctx.not_found()
    user_id = ctx.user_id
    pid: int = requested_pid

    async def _get_pay(db: Database) -> tuple[dict[str, Any] | None, int]:
        await db.expire_stale_gateway_payments(user_id=int(user_id))
        row = await db.user_payment(int(user_id), pid)
        bal = int(await db.available_seconds(int(user_id)))
        return row, bal

    pay_row, credit_bal = ctx.run(_get_pay)
    if pay_row is None:
        return ctx.not_found()
    return ctx.json("200 OK", {"payment": sanitize_payment(pay_row), "credit_seconds": credit_bal})


def _cancel_payment(ctx: RequestContext, pid: int, pay_row: dict[str, Any]) -> Any:
    user_id = ctx.user_id
    if not ctx.run(lambda db: db.cancel_gateway_payment(pid, int(user_id))):
        return ctx.error("409 Conflict", "payment_not_cancellable")
    refreshed = ctx.run(lambda db: db.user_payment(int(user_id), pid))
    return ctx.json("200 OK", {"payment": sanitize_payment(refreshed or pay_row)})


def _verify_payment(ctx: RequestContext, pay_row: dict[str, Any]) -> Any:
    """Delayed-callback / manual-inquiry recovery for a gateway order."""
    if str(pay_row.get("payment_channel") or "manual") != "gateway":
        return ctx.error("400 Bad Request", "not_gateway_payment")
    if ctx.gateway is None:
        return ctx.error("503 Service Unavailable", "payment_gateway_unavailable")
    try:
        settled_row, newly_credited, result_code = verify_and_settle(ctx, pay_row, callback_params=None)
    except (payment_gateway.PaymentGatewayError, ValueError):
        return ctx.error("502 Bad Gateway", "verification_failed")
    user_id = ctx.user_id
    credit_bal = ctx.run(lambda db: db.available_seconds(int(user_id)))
    return ctx.json(
        "200 OK",
        {
            "payment": sanitize_payment(settled_row),
            "result": result_code,
            "credited": newly_credited,
            "credit_seconds": int(credit_bal),
        },
    )


def payment_action(ctx: RequestContext) -> Any:
    requested_pid = safe_int64(ctx.group(1))
    if requested_pid is None:
        return ctx.not_found()
    pid: int = requested_pid
    action = ctx.group(2)
    user_id = ctx.user_id
    if action == "verify" and not ctx.services.payment_limiter.allow(f"pay_verify:{user_id}"):
        return ctx.error("429 Too Many Requests", "rate_limited")
    pay_row = ctx.run(lambda db: db.user_payment(int(user_id), pid))
    if pay_row is None:
        return ctx.not_found()
    if action == "cancel":
        return _cancel_payment(ctx, pid, pay_row)
    return _verify_payment(ctx, pay_row)


ROUTES = (
    route("GET HEAD", "/api/v1/plans", list_plans, auth=PUBLIC),
    # GET only: HEAD falls through to the session gate (401 signed out).
    route("GET", "/api/v1/payments/callback", payment_callback, auth=PUBLIC),
    route("GET", "/api/v1/me/payments", list_payments),
    route("POST", "/api/v1/me/payments", create_payment),
    route("GET", r"^/api/v1/me/payments/(\d+)$", get_payment),
    route("POST", r"^/api/v1/me/payments/(\d+)/(cancel|verify)$", payment_action),
)
