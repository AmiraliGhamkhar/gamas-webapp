"""Shared pure helpers for the web route layer.

These functions are transport-neutral: they never touch the database, the
broker, or module globals. Everything the handlers need from the environment
(settings, clock, the gateway) reaches them through :class:`gamas.web.deps.AppDependencies`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from gamas import payment_gateway
from gamas.config import Settings
from gamas.credits import seconds_to_credits, seconds_to_credits_ceil

_INT64_MIN = -(1 << 63)
_INT64_MAX = (1 << 63) - 1


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def safe_int64(raw: str) -> int | None:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value < _INT64_MIN or value > _INT64_MAX:
        return None
    return value


def safe_filename(name: str) -> str:
    """A download name that can never break the header or the path."""
    import re

    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", name or "").strip("._")
    return cleaned or "file"


_COMPLETED_RESULT_KEYS = (
    "pack_id", "asset_ids", "submission_id", "title",
    "question_ids", "requested", "generated", "quality",
    "export_no", "formats", "pruned_exports",
    # What document/deck ingestion could not read (see gamas.ingest_warnings).
    "skipped_image_pages", "source_warnings",
)
_FAILED_RESULT_KEYS = ("quality",)


def job_payload(record: Any) -> dict[str, Any]:
    """Client-safe projection of a durable job (no payload internals, no ids).

    The stored payload may contain inline document text, so only the fields a
    UI needs are exposed. Billing state is included because it is what makes a
    charge explainable to its owner.
    """
    from gamas.job_service import can_retry_booklet

    # Whitelist Web navigation references; never return provider/path internals.
    # A failed job exposes only its generation-quality counters (when stored).
    result: dict[str, Any] | None = None
    if record.status == "completed":
        raw = record.parsed_result_reference()
        if isinstance(raw, dict):
            result = {k: raw[k] for k in _COMPLETED_RESULT_KEYS if k in raw}
    elif record.status == "failed":
        raw = record.parsed_result_reference()
        if isinstance(raw, dict):
            result = {k: raw[k] for k in _FAILED_RESULT_KEYS if k in raw} or None
    return {
        "result_reference": result,
        "can_retry": can_retry_booklet(record),
        "started_at": record.started_at,
        "job_id": record.job_id,
        "job_type": record.job_type,
        "status": record.status,
        "stage": record.stage,
        "progress": int(record.progress),
        "progress_message": record.progress_message,
        "attempts": int(record.attempts),
        "max_attempts": int(record.max_attempts),
        "error_code": record.error_code,
        "safe_error_message": record.safe_error_message,
        "submission_id": record.submission_id,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
        "finished_at": record.finished_at,
        "reserved_credits": seconds_to_credits_ceil(int(record.reserved_seconds or 0)),
        "reserved_seconds": int(record.reserved_seconds or 0),
        "billing_status": record.billing_status,
    }


def sanitize_asset(asset: dict[str, Any]) -> dict[str, Any]:
    return {
        "asset_id": asset["asset_id"],
        "pack_id": asset["pack_id"],
        "kind": asset["kind"],
        "title": asset["title"],
        "mime_type": asset["mime_type"],
        "byte_size": asset["byte_size"],
        "sha256": asset["sha256"],
        "created_at": asset["created_at"],
    }


def sanitize_payment(row: dict[str, Any]) -> dict[str, Any]:
    """Client-safe payment record; callback tokens, receipt paths and hashes stay server-only."""
    raw_amount = row.get("amount_toman")
    if raw_amount is None:
        raw_amount = row.get("purchased_price")
    amount_toman = int(raw_amount or 0)
    channel = str(row.get("payment_channel") or "manual")
    status = str(row["status"])
    manual = channel == "manual"
    has_receipt = bool(row.get("receipt_path")) or bool(row.get("receipt_submitted_at"))
    return {
        "payment_id": int(row["payment_id"]),
        "plan_code": str(row["plan_code"]),
        "status": status,
        "created_at": row["created_at"],
        "amount_toman": amount_toman,
        # Rial is always derived from the frozen Toman snapshot (1 Toman = 10 Rial).
        "amount_rial": amount_toman * 10,
        "purchased_credits": (
            seconds_to_credits(int(row["purchased_seconds"]))
            if row.get("purchased_seconds") is not None
            else None
        ),
        "purchased_seconds": row.get("purchased_seconds"),
        "purchased_validity_days": row.get("purchased_validity_days"),
        "payment_channel": channel,
        "gateway_provider": row.get("gateway_provider"),
        "gateway_ref_id": row.get("gateway_ref_id"),
        "verified_at": row.get("verified_at"),
        "expires_at": row.get("expires_at"),
        "reviewed_at": row.get("reviewed_at") if manual else None,
        # Only a reviewer's rejection reason is shown; gateway diagnostics stay server-side.
        "review_reason": row.get("review_reason") if manual and status == "rejected" else None,
        "has_receipt": has_receipt if manual else False,
        "receipt_submitted_at": row.get("receipt_submitted_at") if manual else None,
        "receipt_reference": row.get("receipt_reference") if manual else None,
        "receipt_card_last4": row.get("receipt_card_last4") if manual else None,
        "receipt_paid_at": row.get("receipt_paid_at") if manual else None,
        "resubmission_of": row.get("resubmission_of") if manual else None,
        "can_cancel": (
            (channel == "gateway" and status in {"pending", "processing"})
            or (manual and status in {"awaiting_payment", "pending"} and not has_receipt)
        ),
        "can_verify": (
            channel == "gateway"
            and status in {"processing", "verification_failed"}
            and bool(row.get("gateway_authority"))
        ),
        "can_upload_receipt": manual and status in {"awaiting_payment", "pending"} and not has_receipt,
        "can_resubmit": manual and status == "rejected",
    }


def public_origin(environ: dict[str, Any]) -> str:
    configured = payment_gateway.payment_callback_base_url()
    if configured:
        return configured
    forwarded_proto = str(environ.get("HTTP_X_FORWARDED_PROTO") or "").split(",")[0].strip().lower()
    scheme = forwarded_proto if forwarded_proto in {"http", "https"} else str(environ.get("wsgi.url_scheme") or "http")
    host = str(environ.get("HTTP_HOST") or "").strip()
    if not host or any(ch in host for ch in "/\\ \r\n\t@"):
        server_name = str(environ.get("SERVER_NAME") or "localhost")
        server_port = str(environ.get("SERVER_PORT") or "")
        host = f"{server_name}:{server_port}" if server_port and server_port not in {"80", "443"} else server_name
    return f"{scheme}://{host}"


def wallet_return_url(payment_id: int | None, result_code: str) -> str:
    from urllib.parse import urlencode

    params: dict[str, str] = {"payment_result": result_code}
    if payment_id is not None and payment_id > 0:
        params["payment_id"] = str(int(payment_id))
    return f"/app/wallet?{urlencode(params)}"


def assets_root(settings: Settings, private_assets_dir: Any) -> Any:
    from pathlib import Path

    if private_assets_dir is not None:
        return Path(private_assets_dir)
    return Path(settings.temp_dir).parent / "private_assets"
