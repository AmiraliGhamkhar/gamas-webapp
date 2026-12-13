"""Durable-job routes: admission, listing, retry, cancel, detail.

Admission is atomic and server-priced: the browser may not supply prices or
ownership — those are always resolved server-side.
"""

from __future__ import annotations

from typing import Any, Callable

from gamas.db_core import InsufficientBalanceError, UserBannedError
from gamas.db_jobs import (
    ACTIVE_DURABLE_STATUSES,
    JobNotFoundError,
    JobQueueError,
    QueueCapacityError,
)
from gamas.http.wsgi import json_response, paging
from gamas.job_service import JobSubmissionService, booklet_price_seconds
from gamas.metrics import METRICS

from ..context import RequestContext
from ..deps import AppDependencies
from ..helpers import job_payload
from ..router import Router


def _list(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    params = ctx.query
    limit, offset = paging(params, default=25, maximum=100)
    raw_statuses = str(params.get("status") or "").strip()
    requested = (
        {s.strip().lower() for s in raw_statuses.split(",") if s.strip()}
        if raw_statuses
        else set()
    )
    if requested - ACTIVE_DURABLE_STATUSES - {"completed", "failed", "cancelled"}:
        return json_response(
            start_response,
            "400 Bad Request",
            {"error": "unknown status filter"},
            method=ctx.method,
        )

    user_id = int(ctx.session.user_id)

    async def _payload(db: Any) -> dict[str, Any]:
        rows = await db.jobs.list_for_user(
            user_id,
            statuses=requested or None,
            limit=limit,
            offset=offset,
        )
        return {
            "jobs": [job_payload(r) for r in rows],
            "limit": limit,
            "offset": offset,
        }

    return json_response(start_response, "200 OK", deps.run_db(_payload))


def _admission_error(body: dict[str, Any]) -> tuple[str, str] | None:
    """Return ``(status, error)`` when the payload is invalid, else None."""
    raw_text = body.get("raw_text")
    if not isinstance(raw_text, str) or not raw_text.strip():
        return "400 Bad Request", "raw_text is required"
    # Prices, credits, ownership and identity are all server-side:
    # ``billed_seconds``/``user_id`` in the body are ignored.
    idem_raw = body.get("idempotency_key")
    if idem_raw is not None and not isinstance(idem_raw, str):
        return "400 Bad Request", "idempotency_key must be a string"
    for field in ("title", "file_name", "language", "note_mode"):
        if field in body and not isinstance(body[field], str):
            return "400 Bad Request", f"{field} must be a string"
    if isinstance(idem_raw, str) and idem_raw.strip().startswith("retry:"):
        return "400 Bad Request", "reserved_idempotency_key"
    output_formats = body.get("output_formats", ["pdf"])
    if not isinstance(output_formats, list) or not all(isinstance(item, str) for item in output_formats):
        return "400 Bad Request", "output_formats must be a list of strings"
    return None


def _admit_text_booklet(
    deps: AppDependencies, body: dict[str, Any], user_id: int
) -> Any:
    cfg = deps.settings

    async def _admit(db: Any) -> Any:
        await db.ensure_user(user_id)
        service = JobSubmissionService.from_settings(
            db,
            cfg,
            text_storage_dir=cfg.db_path.parent / "job_inputs",
        )
        return await service.submit_text_booklet(
            user_id=user_id,
            raw_text=body["raw_text"],
            title=str(body.get("title") or ""),
            file_name=(str(body["file_name"]) if body.get("file_name") else None),
            language=str(body.get("language") or "auto"),
            note_mode=str(body.get("note_mode") or ""),
            output_formats=[str(item) for item in body.get("output_formats", ["pdf"])],
            idempotency_key=body.get("idempotency_key"),
            source="web",
        )

    return deps.run_db(_admit)


def _create(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    try:
        body_size = int(ctx.environ.get("CONTENT_LENGTH") or 0)
    except (TypeError, ValueError):
        body_size = 0
    if body_size > 1_048_576:
        return json_response(start_response, "413 Payload Too Large", {"error": "payload_too_large"})
    body = ctx.body
    invalid = _admission_error(body)
    if invalid is not None:
        return json_response(
            start_response, invalid[0], {"error": invalid[1]}, method=ctx.method
        )
    user_id = int(ctx.session.user_id)

    try:
        result = _admit_text_booklet(deps, body, user_id)
    except InsufficientBalanceError as exc:
        METRICS.record_job_rejected()
        return json_response(
            start_response,
            "402 Payment Required",
            {
                "error": "insufficient_balance",
                "required_seconds": exc.required_seconds,
                "available_seconds": exc.available_seconds,
                "price_seconds": booklet_price_seconds(),
            },
            method=ctx.method,
        )
    except UserBannedError:
        METRICS.record_job_rejected()
        return json_response(
            start_response, "403 Forbidden", {"error": "user_banned"}, method=ctx.method
        )
    except QueueCapacityError as exc:
        METRICS.record_job_rejected()
        return json_response(
            start_response,
            "429 Too Many Requests",
            {"error": "queue_capacity", "detail": str(exc)},
            method=ctx.method,
        )
    except ValueError as exc:
        return json_response(
            start_response,
            "400 Bad Request",
            {"error": str(exc)},
            method=ctx.method,
        )

    # ``deduplicated`` is reported so a retried request is observably the same job.
    payload = {
        "job": job_payload(result.job),
        "deduplicated": bool(result.deduplicated),
        "price_seconds": booklet_price_seconds(),
    }
    return json_response(
        start_response,
        "200 OK" if result.deduplicated else "201 Created",
        payload,
        method=ctx.method,
    )


def _retry(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    cfg = deps.settings
    requested_job = ctx.param("job_id")

    async def _run(db: Any) -> Any:
        return await JobSubmissionService.from_settings(
            db,
            cfg,
            text_storage_dir=cfg.db_path.parent / "job_inputs",
        ).retry_text_booklet(requested_job, user_id=user_id)

    try:
        result = deps.run_db(_run)
    except JobNotFoundError:
        return json_response(start_response, "404 Not Found", {"error": "job_not_found"})
    except InsufficientBalanceError:
        return json_response(start_response, "402 Payment Required", {"error": "insufficient_balance"})
    except UserBannedError:
        return json_response(start_response, "403 Forbidden", {"error": "user_banned"})
    except ValueError:
        return json_response(start_response, "409 Conflict", {"error": "job_not_retryable"})
    except (QueueCapacityError, JobQueueError):
        return json_response(start_response, "429 Too Many Requests", {"error": "queue_capacity"})
    return json_response(
        start_response,
        "200 OK" if result.deduplicated else "201 Created",
        {
            "job": job_payload(result.job),
            "deduplicated": result.deduplicated,
            "price_seconds": booklet_price_seconds(),
        },
    )


def _cancel(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    job_id = ctx.param("job_id") or str(ctx.body.get("job_id") or "").strip()
    if not job_id:
        return json_response(
            start_response,
            "400 Bad Request",
            {"error": "job_id is required"},
            method=ctx.method,
        )

    async def _run(db: Any) -> Any:
        # Owner-scoped in SQL: another account's job is "not found", and
        # cancelling releases the reservation exactly once.
        return await db.jobs.cancel(
            job_id,
            user_id=user_id,
            close_submission=True,
            reason_code="cancelled_by_user",
        )

    try:
        record = deps.run_db(_run)
    except JobNotFoundError:
        return json_response(
            start_response, "404 Not Found", {"error": "job_not_found"}, method=ctx.method
        )
    except JobQueueError as exc:
        return json_response(
            start_response,
            "409 Conflict",
            {"error": "job_not_cancellable", "detail": str(exc)},
            method=ctx.method,
        )
    return json_response(
        start_response, "200 OK", {"job": job_payload(record)}, method=ctx.method
    )


def _detail(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    requested_job = ctx.param("job_id")

    async def _run(db: Any) -> Any:
        return await db.jobs.get(requested_job, user_id=user_id)

    record = deps.run_db(_run)
    if record is None:
        return json_response(
            start_response, "404 Not Found", {"error": "job_not_found"}
        )
    return json_response(
        start_response, "200 OK", {"job": job_payload(record)}
    )


def _cancel_body(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    """``/api/v1/jobs/cancel`` — job_id comes from the body."""
    return _cancel(ctx, deps, start_response)


def register(router: Router, deps: AppDependencies) -> None:
    router.add(
        ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"),
        "/api/v1/jobs",
        _list_or_create,
        name="jobs.dispatch",
    )
    router.add(
        "POST",
        "/api/v1/jobs/{job_id}/retry",
        _retry,
        name="jobs.retry",
        constraints={"job_id": r"[A-Za-z0-9-]{1,64}"},
    )
    router.add(
        "POST",
        "/api/v1/jobs/cancel",
        _cancel_body,
        name="jobs.cancel-body",
    )
    router.add(
        "POST",
        "/api/v1/jobs/{job_id}/cancel",
        _cancel,
        name="jobs.cancel",
        constraints={"job_id": r"[A-Za-z0-9-]{1,64}"},
    )
    router.add(
        "GET",
        "/api/v1/jobs/{job_id}",
        _detail,
        name="jobs.detail",
        constraints={"job_id": r"[A-Za-z0-9-]{1,64}"},
    )


def _list_or_create(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    if ctx.method == "GET":
        return _list(ctx, deps, start_response)
    if ctx.method != "POST":
        return json_response(
            start_response,
            "405 Method Not Allowed",
            {"error": "method not allowed"},
            method=ctx.method,
        )
    return _create(ctx, deps, start_response)
