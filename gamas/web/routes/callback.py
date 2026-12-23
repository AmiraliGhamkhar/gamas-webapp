"""Payment gateway browser callback (GET redirect from the IPG).

Authenticated via the per-order ``token`` + gateway ``Authority``/``trackId``
and verified server-to-server; never returns sensitive account/order fields
directly to unauthenticated callers — redirects to /app/wallet.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from gamas import payment_gateway
from gamas.http.wsgi import json_response

from ..context import redirect_response
from ..deps import AppDependencies
from ..errors import decide
from ..gateway import verify_and_settle_gateway_order
from ..helpers import wallet_return_url
from ..router import Router

logger = logging.getLogger(__name__)


def _callback(ctx: Any, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    if not deps.payment_limiter.allow(f"cb:{deps.client_ip(ctx.environ)}"):
        return json_response(
            start_response,
            "429 Too Many Requests",
            {"error": "rate_limited"},
        )
    params = ctx.query
    token = str(params.get("token") or "").strip()
    wants_json = str(params.get("format") or "").strip().lower() == "json"

    def _cb_finish(
        payment_id: int | None, result_code: str, http_status: str = "200 OK"
    ) -> list[bytes]:
        if wants_json:
            return json_response(
                start_response,
                http_status,
                {"ok": result_code in {"paid", "already_paid"}, "result": result_code},
            )
        return redirect_response(
            start_response, wallet_return_url(payment_id, result_code)
        )

    if deps.pay_gateway is None or not token or len(token) > 128:
        return _cb_finish(None, "invalid_callback", "400 Bad Request")

    order = deps.run_db(
        lambda db: db.gateway_payment_by_callback_token(token)
    )
    if order is None:
        return _cb_finish(None, "invalid_callback", "400 Bad Request")

    payment_id = int(order["payment_id"])
    try:
        _, _, result_code = verify_and_settle_gateway_order(
            deps, order, callback_params=params
        )
    except (payment_gateway.PaymentGatewayError, ValueError) as exc:
        logger.warning(
            "gateway callback rejected payment_id=%s err=%s", payment_id, exc
        )
        status, payload = decide("payments.callback", exc)
        return _cb_finish(payment_id, str(payload["result"]), status)
    except Exception as exc:  # noqa: BLE001
        logger.exception(
            "unexpected error verifying gateway callback payment_id=%s",
            payment_id,
        )
        status, payload = decide("payments.callback", exc)
        return _cb_finish(payment_id, str(payload["result"]), status)
    return _cb_finish(payment_id, result_code)


def register(router: Router, deps: AppDependencies) -> None:
    router.add("GET", "/api/v1/payments/callback", _callback, name="payments.callback")
