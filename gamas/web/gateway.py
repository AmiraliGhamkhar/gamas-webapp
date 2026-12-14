"""Gateway order verification/settling shared by the callback and verify routes.

The browser callback is authenticated via the per-order ``token`` + gateway
``Authority``/``trackId`` and verified server-to-server; browser callback
parameters are never trusted as proof of payment.
"""

from __future__ import annotations

import hmac
import logging
from typing import Any, cast

from gamas import payment_gateway

from .deps import AppDependencies

logger = logging.getLogger(__name__)


def _record_gateway_outcome(
    deps: AppDependencies,
    payment_id: int,
    *,
    new_status: str,
    reason: str,
    status_code: str,
) -> dict[str, Any]:
    return cast(
        "dict[str, Any]",
        deps.run_db(
            lambda db: db.record_gateway_verification_outcome(
                payment_id,
                new_status=new_status,
                reason=reason,
                status_code=status_code,
            )
        ),
    )


def session_redirect_url(
    row: dict[str, Any], gateway: Any
) -> str | None:
    """Best-effort redirect URL for an already-processing gateway session."""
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


def _verify_paid_path(
    deps: AppDependencies,
    order: dict[str, Any],
    payment_id: int,
    authority: str,
    expected_rial: int,
    verification: Any,
) -> tuple[dict[str, Any], bool, str] | None:
    """Settle a paid order; return None when the verification was not paid."""
    gateway = deps.pay_gateway
    if not (verification.is_paid and verification.ref_id):
        return None
    if (
        verification.verified_amount_rial is not None
        and int(verification.verified_amount_rial) != expected_rial
    ):
        updated = _record_gateway_outcome(
            deps,
            payment_id,
            new_status="failed",
            reason="gateway verified amount mismatch",
            status_code="amount_mismatch",
        )
        return updated, False, "amount_mismatch"
    settled, newly_credited = deps.run_db(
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


def _verify_failed_path(
    deps: AppDependencies,
    payment_id: int,
    verification: Any,
) -> tuple[dict[str, Any], bool, str]:
    """Map a failed/transient verification onto a durable outcome."""
    if verification.outcome == payment_gateway.VERIFIED_TRANSIENT_ERROR:
        updated = _record_gateway_outcome(
            deps,
            payment_id,
            new_status="verification_failed",
            reason=verification.detail or "gateway verification timeout",
            status_code=verification.provider_code or "timeout",
        )
        return updated, False, "verification_failed"
    if verification.outcome == payment_gateway.VERIFIED_AMOUNT_MISMATCH:
        updated = _record_gateway_outcome(
            deps,
            payment_id,
            new_status="failed",
            reason="gateway amount mismatch",
            status_code=verification.provider_code or "amount_mismatch",
        )
        return updated, False, "amount_mismatch"
    if verification.outcome == payment_gateway.VERIFIED_CANCELLED:
        updated = _record_gateway_outcome(
            deps,
            payment_id,
            new_status="cancelled",
            reason=verification.detail or "payment cancelled",
            status_code=verification.provider_code or "cancelled",
        )
        return updated, False, str(updated["status"])
    updated = _record_gateway_outcome(
        deps,
        payment_id,
        new_status="failed",
        reason=verification.detail or "gateway verification rejected",
        status_code=verification.provider_code or "failed",
    )
    return updated, False, str(updated["status"])


def verify_and_settle_gateway_order(
    deps: AppDependencies,
    order: dict[str, Any],
    *,
    callback_params: dict[str, str] | None = None,
) -> tuple[dict[str, Any], bool, str]:
    """Verify ``order`` server-to-server and persist the result.

    Returns ``(updated_order, newly_credited, result_code)`` where
    ``result_code`` is one of ``paid``, ``already_paid``, ``cancelled``,
    ``failed``, ``amount_mismatch``, ``verification_failed``, or ``expired``.
    """
    payment_id = int(order["payment_id"])
    current_status = str(order.get("status") or "")
    if current_status == "approved":
        return order, False, "already_paid"
    if current_status in {"failed", "cancelled", "expired"}:
        return order, False, current_status

    gateway = deps.pay_gateway
    if gateway is None or str(order.get("gateway_provider") or "") != gateway.slug:
        return order, False, "verification_failed"

    authority = str(order.get("gateway_authority") or "").strip()
    expected_rial = int(order.get("amount_rial") or 0)
    if not authority or expected_rial <= 0:
        if callback_params is None:
            # Never mutate an un-attached pending order on a plain status/verify poll.
            return order, False, str(order.get("status") or "pending")
        updated = _record_gateway_outcome(
            deps,
            payment_id,
            new_status="failed",
            reason="missing gateway authority or amount",
            status_code="missing_authority",
        )
        return updated, False, "failed"

    if callback_params is not None:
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
            updated = _record_gateway_outcome(
                deps,
                payment_id,
                new_status="cancelled",
                reason="cancelled or declined at gateway callback",
                status_code=parsed_cb.raw_status,
            )
            result_code = (
                "already_paid"
                if updated["status"] == "approved"
                else str(updated["status"])
            )
            return updated, False, result_code

    verification = gateway.verify_payment(
        order_id=payment_id,
        authority=authority,
        expected_amount_rial=expected_rial,
    )
    paid = _verify_paid_path(deps, order, payment_id, authority, expected_rial, verification)
    if paid is not None:
        return paid
    return _verify_failed_path(deps, payment_id, verification)
