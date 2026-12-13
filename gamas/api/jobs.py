"""Durable booklet jobs: list, atomic server-priced admission, retry, cancel, detail."""

from __future__ import annotations

from typing import Any

from ..db import Database
from ..db_core import InsufficientBalanceError, UserBannedError
from ..db_jobs import ACTIVE_DURABLE_STATUSES, JobNotFoundError, JobQueueError, QueueCapacityError
from ..http_utils import _paging
from ..job_service import JobSubmissionService, booklet_price_seconds
from ..metrics import METRICS
from .context import RequestContext
from .router import route

_MAX_ADMISSION_BYTES = 1_048_576
_TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})


def job_payload(record: Any) -> dict[str, Any]:
    """Client-safe projection of a durable job (no payload internals, no ids).

    The stored payload may contain inline document text, so only the fields a
    UI needs are exposed. Billing state is included because it is what makes a
    charge explainable to its owner.
    """
    from ..job_service import can_retry_booklet

    result = record.parsed_result_reference() if record.status == "completed" else None
    # Whitelist Web navigation references; never return provider/path internals.
    result = ({k: result[k] for k in ("pack_id", "asset_ids", "submission_id", "title")
               if k in result} if isinstance(result, dict) else None)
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
        "reserved_seconds": int(record.reserved_seconds or 0),
        "billing_status": record.billing_status,
    }


def _submission_service(db: Database, ctx: RequestContext) -> JobSubmissionService:
    cfg = ctx.cfg
    return JobSubmissionService.from_settings(db, cfg, text_storage_dir=cfg.db_path.parent / "job_inputs")


def _admitted(ctx: RequestContext, result: Any) -> Any:
    """``deduplicated`` is reported so a retried request is observably the same job."""
    return ctx.json(
        "200 OK" if result.deduplicated else "201 Created",
        {
            "job": job_payload(result.job),
            "deduplicated": bool(result.deduplicated),
            "price_seconds": booklet_price_seconds(),
        },
    )


# --------------------------------------------------------------------- list
def list_jobs(ctx: RequestContext) -> Any:
    params = ctx.params
    limit, offset = _paging(params, default=25, maximum=100)
    raw_statuses = str(params.get("status") or "").strip()
    requested = {s.strip().lower() for s in raw_statuses.split(",") if s.strip()} if raw_statuses else set()
    if requested - ACTIVE_DURABLE_STATUSES - _TERMINAL_STATUSES:
        return ctx.error("400 Bad Request", "unknown status filter")
    user_id = ctx.user_id

    async def _jobs(db: Database) -> dict[str, Any]:
        rows = await db.jobs.list_for_user(
            int(user_id), statuses=requested or None, limit=limit, offset=offset
        )
        return {"jobs": [job_payload(r) for r in rows], "limit": limit, "offset": offset}

    return ctx.json("200 OK", ctx.run(_jobs))


def jobs_method_not_allowed(ctx: RequestContext) -> Any:
    return ctx.error("405 Method Not Allowed", "method not allowed")


# ---------------------------------------------------------------- admission
def _admission_error(ctx: RequestContext, body: dict[str, Any]) -> Any:
    """The first validation failure of an admission body, or ``None``.

    Prices, credits, ownership and identity are all server-side:
    ``billed_seconds``/``user_id`` in the body are ignored.
    """
    raw_text = body.get("raw_text")
    if not isinstance(raw_text, str) or not raw_text.strip():
        return ctx.error("400 Bad Request", "raw_text is required")
    idem_raw = body.get("idempotency_key")
    if idem_raw is not None and not isinstance(idem_raw, str):
        return ctx.error("400 Bad Request", "idempotency_key must be a string")
    for field in ("title", "file_name", "language", "note_mode"):
        if field in body and not isinstance(body[field], str):
            return ctx.error("400 Bad Request", f"{field} must be a string")
    if isinstance(idem_raw, str) and idem_raw.strip().startswith("retry:"):
        return ctx.error("400 Bad Request", "reserved_idempotency_key")
    output_formats = body.get("output_formats", ["pdf"])
    if not isinstance(output_formats, list) or not all(isinstance(item, str) for item in output_formats):
        return ctx.error("400 Bad Request", "output_formats must be a list of strings")
    return None


def _admission_refusal(ctx: RequestContext, exc: Exception) -> Any:
    if isinstance(exc, InsufficientBalanceError):
        METRICS.record_job_rejected()
        return ctx.json(
            "402 Payment Required",
            {
                "error": "insufficient_balance",
                "required_seconds": exc.required_seconds,
                "available_seconds": exc.available_seconds,
                "price_seconds": booklet_price_seconds(),
            },
        )
    if isinstance(exc, UserBannedError):
        METRICS.record_job_rejected()
        return ctx.error("403 Forbidden", "user_banned")
    if isinstance(exc, QueueCapacityError):
        METRICS.record_job_rejected()
        return ctx.json("429 Too Many Requests", {"error": "queue_capacity", "detail": str(exc)})
    return ctx.error("400 Bad Request", str(exc))


def admit_job(ctx: RequestContext) -> Any:
    try:
        body_size = int(ctx.environ.get("CONTENT_LENGTH") or 0)
    except (TypeError, ValueError):
        body_size = 0
    if body_size > _MAX_ADMISSION_BYTES:
        return ctx.error("413 Payload Too Large", "payload_too_large")
    body = ctx.body
    invalid = _admission_error(ctx, body)
    if invalid is not None:
        return invalid
    user_id = ctx.user_id

    async def _admit(db: Database) -> Any:
        await db.ensure_user(int(user_id))
        return await _submission_service(db, ctx).submit_text_booklet(
            user_id=int(user_id),
            raw_text=body["raw_text"],
            title=str(body.get("title") or ""),
            file_name=(str(body["file_name"]) if body.get("file_name") else None),
            language=str(body.get("language") or "auto"),
            note_mode=str(body.get("note_mode") or ""),
            output_formats=[str(item) for item in body.get("output_formats", ["pdf"])],
            idempotency_key=body.get("idempotency_key"),
            source="web",
        )

    try:
        result = ctx.run(_admit)
    except (InsufficientBalanceError, UserBannedError, QueueCapacityError, ValueError) as exc:
        return _admission_refusal(ctx, exc)
    return _admitted(ctx, result)


# ------------------------------------------------------------ retry / cancel
def retry_job(ctx: RequestContext) -> Any:
    job_id = ctx.group(1)
    user_id = ctx.user_id

    async def _retry(db: Database) -> Any:
        return await _submission_service(db, ctx).retry_text_booklet(job_id, user_id=int(user_id))

    try:
        result = ctx.run(_retry)
    except JobNotFoundError:
        return ctx.error("404 Not Found", "job_not_found")
    except InsufficientBalanceError:
        return ctx.error("402 Payment Required", "insufficient_balance")
    except UserBannedError:
        return ctx.error("403 Forbidden", "user_banned")
    except ValueError:
        return ctx.error("409 Conflict", "job_not_retryable")
    except (QueueCapacityError, JobQueueError):
        return ctx.error("429 Too Many Requests", "queue_capacity")
    return ctx.json(
        "200 OK" if result.deduplicated else "201 Created",
        {
            "job": job_payload(result.job),
            "deduplicated": result.deduplicated,
            "price_seconds": booklet_price_seconds(),
        },
    )


def cancel_job(ctx: RequestContext) -> Any:
    """``POST /jobs/<id>/cancel`` or ``POST /jobs/cancel`` with ``job_id`` in the body."""
    body = ctx.body
    job_id = ctx.group(1) if ctx.match is not None and ctx.match.groups() else str(body.get("job_id") or "").strip()
    if not job_id:
        return ctx.error("400 Bad Request", "job_id is required")
    user_id = ctx.user_id

    async def _cancel(db: Database) -> Any:
        # Owner-scoped in SQL: another account's job is "not found", and
        # cancelling releases the reservation exactly once.
        return await db.jobs.cancel(
            job_id, user_id=int(user_id), close_submission=True, reason_code="cancelled_by_user"
        )

    try:
        record = ctx.run(_cancel)
    except JobNotFoundError:
        return ctx.error("404 Not Found", "job_not_found")
    except JobQueueError as exc:
        return ctx.json("409 Conflict", {"error": "job_not_cancellable", "detail": str(exc)})
    return ctx.json("200 OK", {"job": job_payload(record)})


def get_job(ctx: RequestContext) -> Any:
    requested_job = ctx.group(1)
    user_id = ctx.user_id
    record = ctx.run(lambda db: db.jobs.get(requested_job, user_id=int(user_id)))
    if record is None:
        return ctx.error("404 Not Found", "job_not_found")
    return ctx.json("200 OK", {"job": job_payload(record)})


_JOB_ID = r"([A-Za-z0-9-]{1,64})"

ROUTES = (
    route("GET", "/api/v1/jobs", list_jobs),
    route("POST", "/api/v1/jobs", admit_job),
    route("*", "/api/v1/jobs", jobs_method_not_allowed),
    route("POST", rf"^/api/v1/jobs/{_JOB_ID}/retry$", retry_job),
    route("POST", "/api/v1/jobs/cancel", cancel_job),
    route("POST", rf"^/api/v1/jobs/{_JOB_ID}/cancel$", cancel_job),
    route("GET", rf"^/api/v1/jobs/{_JOB_ID}$", get_job),
)
