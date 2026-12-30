"""Card-to-card (کارت به کارت) checkout: order, destination card, receipt upload.

The browser chooses a plan; the server freezes the price, shows the
destination card and the exact amount, and later accepts one receipt image
plus optional payer metadata. Credit is issued only by an admin's receipt
review (:meth:`gamas.db.Database.review_payment`), never by this module.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from gamas.db_core import OpenPaymentError, UserBannedError
from gamas.http.multipart import MultipartError, parse_multipart
from gamas.http.wsgi import json_response
from gamas.receipt_files import discard_receipt, store_receipt_upload

from ..context import RequestContext
from ..deps import AppDependencies
from ..errors import decide
from ..helpers import safe_int64, sanitize_payment

logger = logging.getLogger("gamas.web.card_payments")

#: Bytes a multipart envelope (boundaries, headers, small text fields) may add.
MULTIPART_OVERHEAD_BYTES = 64 * 1024
RECEIPT_MIME_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
#: How far a payer clock may run ahead, and how old a reported transfer may be.
PAID_AT_FUTURE_SKEW = timedelta(minutes=10)
PAID_AT_MAX_AGE = timedelta(days=30)

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_REFERENCE_RE = re.compile(r"[0-9A-Za-z-]{4,40}")


# ------------------------------------------------------------------ settings
def card_configured(settings: Any) -> bool:
    number = str(getattr(settings, "payment_card_number", "") or "")
    holder = str(getattr(settings, "payment_card_holder", "") or "").strip()
    return len(number) == 16 and number.isdigit() and bool(holder)


def checkout_methods(deps: AppDependencies) -> tuple[str, ...]:
    """The methods this deployment can actually offer right now, in order."""
    settings = deps.settings
    configured = tuple(getattr(settings, "payment_methods", ("gateway", "card")))
    available: list[str] = []
    if "gateway" in configured and deps.pay_gateway is not None:
        available.append("gateway")
    if "card" in configured and card_configured(settings):
        available.append("card")
    return tuple(available)


def card_transfer_details(settings: Any) -> dict[str, Any]:
    """Destination details shown to the payer; all values come from settings."""
    return {
        "card_number": str(settings.payment_card_number),
        "card_holder": str(settings.payment_card_holder).strip(),
        "bank_name": (str(settings.payment_bank_name or "").strip() or None),
        "sheba": (str(getattr(settings, "payment_sheba", "") or "") or None),
    }


# ---------------------------------------------------------------- open order
def create_card_order(
    ctx: RequestContext,
    deps: AppDependencies,
    start_response: Callable,
    plan_code: str,
    idem_key: str | None,
) -> list[bytes]:
    """``POST /api/v1/me/payments`` with ``method: "card"``."""
    user_id = int(ctx.session.user_id)
    if "card" not in checkout_methods(deps):
        return json_response(start_response, "503 Service Unavailable", {"error": "card_payment_unavailable"})
    raw_resubmit = ctx.body.get("resubmit_of")
    resubmit_of: int | None = None
    if raw_resubmit is not None:
        resubmit_of = safe_int64(str(raw_resubmit)) if not isinstance(raw_resubmit, bool) else None
        if resubmit_of is None:
            return json_response(start_response, "400 Bad Request", {"error": "invalid_resubmission"})
    if not deps.payment_limiter.allow(f"pay:{user_id}"):
        return json_response(start_response, "429 Too Many Requests", {"error": "rate_limited"})

    async def _open(db: Any) -> tuple[dict[str, Any], bool]:
        await db.ensure_user(user_id)
        ident = await db.user_identity(user_id) or {}
        if ident.get("banned"):
            raise UserBannedError("account is banned")
        opened: tuple[dict[str, Any], bool] = await db.create_card_order(
            user_id, plan_code, idempotency_key=idem_key, resubmission_of=resubmit_of
        )
        return opened

    try:
        order_row, reused = deps.run_db(_open)
    except (UserBannedError, OpenPaymentError, ValueError) as exc:
        status, payload = decide("payments.open", exc)
        return json_response(start_response, status, payload)
    return json_response(
        start_response,
        "200 OK" if reused else "201 Created",
        {
            "payment": sanitize_payment(order_row),
            "card_transfer": card_transfer_details(deps.settings),
            "redirect_url": None,
            "reused": bool(reused),
        },
    )


# ------------------------------------------------------------ receipt fields
def _clean_reference(raw: str | None) -> tuple[str | None, str | None]:
    value = re.sub(r"\s+", "", (raw or "").translate(_DIGITS))
    if not value:
        return None, None
    if not _REFERENCE_RE.fullmatch(value):
        return None, "invalid_reference"
    return value, None


def _clean_last4(raw: str | None) -> tuple[str | None, str | None]:
    value = re.sub(r"\s+", "", (raw or "").translate(_DIGITS))
    if not value:
        return None, None
    if not re.fullmatch(r"\d{4}", value):
        return None, "invalid_card_last4"
    return value, None


def _clean_paid_at(raw: str | None, now: datetime) -> tuple[str | None, str | None]:
    value = (raw or "").strip().translate(_DIGITS)
    if not value:
        return None, None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None, "invalid_paid_at"
    if parsed.tzinfo is None:
        return None, "invalid_paid_at"
    parsed = parsed.astimezone(timezone.utc)
    if parsed > now + PAID_AT_FUTURE_SKEW or parsed < now - PAID_AT_MAX_AGE:
        return None, "invalid_paid_at"
    return parsed.isoformat(timespec="seconds"), None


def parse_receipt_fields(fields: dict[str, str], now: datetime) -> tuple[dict[str, str | None], str | None]:
    """Normalize the optional payer metadata; ``(values, error_code)``."""
    reference, error = _clean_reference(fields.get("reference"))
    if error:
        return {}, error
    last4, error = _clean_last4(fields.get("card_last4"))
    if error:
        return {}, error
    paid_at, error = _clean_paid_at(fields.get("paid_at"), now)
    if error:
        return {}, error
    return {"reference": reference, "card_last4": last4, "paid_at": paid_at}, None


# ------------------------------------------------------------ receipt upload
def _bad(start_response: Callable, status: str, code: str) -> list[bytes]:
    return json_response(start_response, status, {"error": code})


def _read_upload(ctx: RequestContext, max_bytes: int) -> tuple[bytes | None, str | None, str]:
    """The bounded request body, or ``(None, error, status)``."""
    content_type = str(ctx.environ.get("CONTENT_TYPE") or "")
    if not content_type.lower().startswith("multipart/form-data"):
        return None, "unsupported_media_type", "415 Unsupported Media Type"
    try:
        length = int(ctx.environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    if length <= 0:
        return None, "receipt_required", "400 Bad Request"
    if length > max_bytes + MULTIPART_OVERHEAD_BYTES:
        return None, "receipt_too_large", "413 Payload Too Large"
    body = ctx.environ["wsgi.input"].read(length)
    if len(body) != length:
        return None, "incomplete_upload", "400 Bad Request"
    return body, None, ""


def _receipt_file(content_type: str, body: bytes, max_bytes: int) -> tuple[bytes | None, dict[str, str], str | None, str]:
    try:
        form = parse_multipart(content_type, body)
    except MultipartError:
        return None, {}, "invalid_upload", "400 Bad Request"
    part = form.files.get("receipt")
    if part is None or not part[2]:
        return None, {}, "receipt_required", "400 Bad Request"
    if part[1] not in RECEIPT_MIME_TYPES:
        return None, {}, "unsupported_receipt_type", "415 Unsupported Media Type"
    if len(part[2]) > max_bytes:
        return None, {}, "receipt_too_large", "413 Payload Too Large"
    return part[2], form.fields, None, ""


def _owner_order_state(deps: AppDependencies, user_id: int, payment_id: int) -> str | None:
    """``None`` when not the owner's order; otherwise an error code or ``""``."""
    async def _check(db: Any) -> tuple[dict[str, Any] | None, bool]:
        ident = await db.user_identity(user_id) or {}
        if ident.get("banned"):
            return None, True
        return await db.user_payment(user_id, payment_id), False

    row, banned = deps.run_db(_check)
    if banned:
        return "account_banned"
    if row is None:
        return None
    if str(row.get("payment_channel") or "manual") != "manual":
        return "not_card_payment"
    if str(row.get("status")) not in {"awaiting_payment", "pending"} or row.get("receipt_path"):
        return "receipt_not_accepted"
    return ""


def upload_receipt(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    """``POST /api/v1/me/payments/{id}/receipt`` (multipart, field ``receipt``)."""
    user_id = int(ctx.session.user_id)
    payment_id = safe_int64(ctx.param("payment_id"))
    if payment_id is None:
        return _bad(start_response, "404 Not Found", "not found")
    state = _owner_order_state(deps, user_id, payment_id)
    if state is None:
        return _bad(start_response, "404 Not Found", "not found")
    if state == "account_banned":
        return _bad(start_response, "403 Forbidden", state)
    if state:
        return _bad(start_response, "409 Conflict", state)
    if not deps.payment_limiter.allow(f"pay_receipt:{user_id}"):
        return _bad(start_response, "429 Too Many Requests", "rate_limited")
    max_bytes = int(deps.settings.max_payment_receipt_bytes)
    body, error, status = _read_upload(ctx, max_bytes)
    if body is None:
        return _bad(start_response, status, error or "invalid_upload")
    data, fields, error, status = _receipt_file(str(ctx.environ.get("CONTENT_TYPE") or ""), body, max_bytes)
    if data is None:
        return _bad(start_response, status, error or "invalid_upload")
    values, error = parse_receipt_fields(fields, deps.clock())
    if error:
        return _bad(start_response, "400 Bad Request", error)
    return _store_and_submit(deps, start_response, user_id, payment_id, data, values)


def _store_and_submit(
    deps: AppDependencies,
    start_response: Callable,
    user_id: int,
    payment_id: int,
    data: bytes,
    values: dict[str, str | None],
) -> list[bytes]:
    settings = deps.settings
    stored = store_receipt_upload(
        settings.receipt_dir, payment_id, data, max_bytes=int(settings.max_payment_receipt_bytes)
    )
    if stored is None:
        return _bad(start_response, "400 Bad Request", "invalid_receipt_image")
    path, digest = stored

    async def _submit(db: Any) -> dict[str, Any]:
        submitted: dict[str, Any] = await db.submit_card_receipt(
            payment_id,
            user_id,
            receipt_path=str(path),
            receipt_hash=digest,
            reference=values.get("reference"),
            card_last4=values.get("card_last4"),
            paid_at=values.get("paid_at"),
        )
        return submitted

    try:
        row = deps.run_db(_submit)
    except ValueError as exc:
        discard_receipt(path)
        code = "duplicate_receipt" if str(exc) == "duplicate_receipt" else "receipt_not_accepted"
        return _bad(start_response, "409 Conflict", code)
    except Exception:
        discard_receipt(path)
        raise
    logger.info("card receipt submitted payment_id=%s user_id=%s", payment_id, user_id)
    return json_response(start_response, "200 OK", {"payment": sanitize_payment(row)})
