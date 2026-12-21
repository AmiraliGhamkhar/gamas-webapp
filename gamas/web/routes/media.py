"""Server-side media transcription routes: resumable upload + job submission.

These routes own the *upload lifecycle* and *admission* only. Transcription and
provider selection happen in the durable worker (``gamas.asr.jobs``), so a web
request never performs transcription and never picks a provider.

Disclosure (product req. 7): media is always uploaded to the Gamas server; when
an external provider is selected the UI must obtain explicit consent before this
endpoint will admit the job. The provider decision is always server-side.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from gamas.asr.db import AsrRepository
from gamas.asr.errors import (
    AsrError,
    ConsentRequiredError,
    ProviderNotConfiguredError,
)
from gamas.asr.service import MediaTranscriptionService
from gamas.asr.storage import MediaStorageError
from gamas.http.wsgi import json_response
from gamas.web.context import RequestContext
from gamas.web.deps import AppDependencies
from gamas.web.errors import error_response

from ..router import Router


class _BodyTooLarge(Exception):
    pass


def _read_raw_body(environ: dict[str, Any], *, max_bytes: int) -> bytes:
    """Read the raw request body, capped at *max_bytes* (chunk-sized)."""
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except (TypeError, ValueError):
        length = 0
    if length <= 0:
        return b""
    if length > max_bytes:
        # Drain so the client connection closes cleanly, then refuse.
        try:
            environ["wsgi.input"].read(length)
        except Exception:
            pass
        raise _BodyTooLarge()
    return environ["wsgi.input"].read(length)


def _svc(db: Any, deps: AppDependencies) -> MediaTranscriptionService:
    return MediaTranscriptionService(db, deps.settings)


# -- upload session -------------------------------------------------------
def _create_session(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    body = ctx.body
    filename = body.get("filename")
    mime_type = body.get("mime_type")
    if not isinstance(filename, str) or not filename.strip():
        return json_response(
            start_response, "400 Bad Request",
            {"error": "filename is required"}, method=ctx.method,
        )
    if not isinstance(mime_type, str) or not mime_type.strip():
        return json_response(
            start_response, "400 Bad Request",
            {"error": "mime_type is required"}, method=ctx.method,
        )
    filename = filename.strip()
    mime_type = mime_type.strip()
    media_type = str(body.get("media_type") or "audio").strip().lower()
    try:
        total_bytes = int(body.get("total_bytes") or 0)
    except (TypeError, ValueError):
        total_bytes = 0
    chunk_size = int(body.get("chunk_size")) if body.get("chunk_size") else None
    chunk_count = int(body.get("chunk_count")) if body.get("chunk_count") else None
    content_sha256 = body.get("content_sha256")

    async def _run(db: Any) -> dict[str, Any]:
        svc = _svc(db, deps)
        return await svc.create_upload_session(
            user_id=user_id,
            filename=str(filename) if filename else None,
            mime_type=str(mime_type) if mime_type else None,
            media_type=media_type,
            total_bytes=total_bytes,
            chunk_size=chunk_size,
            chunk_count=chunk_count,
            content_sha256=str(content_sha256) if content_sha256 else None,
        )

    try:
        record = deps.run_db(_run)
    except (AsrError, MediaStorageError, ValueError) as exc:
        return error_response("media.create", exc, start_response, method=ctx.method)
    return json_response(
        start_response,
        "201 Created",
        {
            "upload_id": record["upload_id"],
            "chunk_size": record["chunk_size"],
            "chunk_count": record["chunk_count"],
            "total_bytes": record["total_bytes"],
            "media_type": record["media_type"],
            "status": record["status"],
        },
        method=ctx.method,
    )


# -- chunk upload ----------------------------------------------------------
def _upload_chunk(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    upload_id = ctx.param("upload_id")
    try:
        index = int(ctx.param("index"))
    except (TypeError, ValueError):
        return json_response(
            start_response, "400 Bad Request", {"error": "invalid chunk index"},
            method=ctx.method,
        )
    try:
        data = _read_raw_body(ctx.environ, max_bytes=deps.settings.asr_chunk_size_bytes)
    except _BodyTooLarge:
        return json_response(
            start_response, "413 Payload Too Large", {"error": "chunk_too_large"},
            method=ctx.method,
        )
    if not data:
        return json_response(
            start_response, "400 Bad Request", {"error": "empty chunk"},
            method=ctx.method,
        )

    async def _run(db: Any) -> dict[str, Any]:
        svc = _svc(db, deps)
        return await svc.append_chunk(user_id, upload_id, index, data)

    try:
        record = deps.run_db(_run)
    except (AsrError, MediaStorageError) as exc:
        return error_response("media.chunk", exc, start_response, method=ctx.method)
    return json_response(
        start_response,
        "200 OK",
        {
            "upload_id": upload_id,
            "index": index,
            "received_bytes": record["received_bytes"],
            "status": record["status"],
        },
        method=ctx.method,
    )


# -- commit ----------------------------------------------------------------
def _commit(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    upload_id = ctx.param("upload_id")
    body = ctx.body
    try:
        total_chunks = int(body.get("total_chunks") or 0)
    except (TypeError, ValueError):
        total_chunks = 0
    if total_chunks <= 0:
        return json_response(
            start_response, "400 Bad Request", {"error": "total_chunks required"},
            method=ctx.method,
        )
    expected_size = int(body["expected_size"]) if body.get("expected_size") else None
    expected_sha256 = body.get("expected_sha256")

    async def _run(db: Any) -> dict[str, Any]:
        svc = _svc(db, deps)
        return await svc.commit_upload(
            user_id,
            upload_id,
            total_chunks=total_chunks,
            expected_size=expected_size,
            expected_sha256=str(expected_sha256) if expected_sha256 else None,
        )

    try:
        record = deps.run_db(_run)
    except (AsrError, MediaStorageError, ValueError) as exc:
        return error_response("media.commit", exc, start_response, method=ctx.method)
    return json_response(
        start_response,
        "200 OK",
        {
            "upload_id": upload_id,
            "status": record["status"],
            "storage_path": record["storage_path"],
            "received_bytes": record["received_bytes"],
        },
        method=ctx.method,
    )


# -- abandon ---------------------------------------------------------------
def _abandon(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    upload_id = ctx.param("upload_id")

    async def _run(db: Any) -> dict[str, Any]:
        svc = _svc(db, deps)
        await svc.abandon_upload(user_id, upload_id)
        return {"ok": True}

    try:
        result = deps.run_db(_run)
    except (AsrError, MediaStorageError, ValueError) as exc:
        return error_response("media.abandon", exc, start_response, method=ctx.method)
    return json_response(start_response, "200 OK", result, method=ctx.method)


# -- submit transcription job ---------------------------------------------
def _transcribe(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    body = ctx.body
    upload_id = body.get("upload_id")
    if not isinstance(upload_id, str) or not upload_id.strip():
        return json_response(
            start_response, "400 Bad Request", {"error": "upload_id required"},
            method=ctx.method,
        )
    language = str(body.get("language") or "fa")
    title = str(body.get("title") or "")
    file_name = str(body.get("file_name") or "")
    output_formats = body.get("output_formats") or ["pdf"]
    if not isinstance(output_formats, list) or not all(isinstance(f, str) for f in output_formats):
        return json_response(
            start_response, "400 Bad Request", {"error": "output_formats must be a list"},
            method=ctx.method,
        )
    consent = body.get("consent") or {}
    if not isinstance(consent, dict):
        consent = {}
    delete_original = bool(body.get("delete_original"))

    async def _run(db: Any) -> dict[str, Any]:
        svc = _svc(db, deps)
        payload = await svc.validate_submission(
            user_id=user_id,
            upload_id=upload_id,
            language=language,
            consent=consent,
            title=title,
            file_name=file_name,
            output_formats=[str(f) for f in output_formats],
            delete_original=delete_original,
        )
        return await svc.submit(
            user_id=user_id,
            upload_id=upload_id,
            payload=payload,
            consent=consent,
        )

    try:
        result = deps.run_db(_run)
    except ConsentRequiredError as exc:
        return error_response("media.transcribe", exc, start_response, method=ctx.method)
    except (ProviderNotConfiguredError, AsrError, MediaStorageError, ValueError) as exc:
        return error_response("media.transcribe", exc, start_response, method=ctx.method)
    return json_response(
        start_response,
        "201 Created",
        {
            "submission_id": result["submission_id"],
            "job_id": result["job_id"],
            "disclosure": (
                "فایلٔ شما به سرور گاماس ارسال و در آنجا پردازش می‌شود؛ در صورت انتخاب "
                "ارائه‌دهندهٔ خارجی، تنها با رضایت صریح شما منتقل خواهد شد."
            ),
        },
        method=ctx.method,
    )


# -- job status ------------------------------------------------------------
def _job_status(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    try:
        submission_id = int(ctx.param("submission_id"))
    except (TypeError, ValueError):
        return json_response(
            start_response, "400 Bad Request", {"error": "invalid submission_id"},
            method=ctx.method,
        )

    async def _run(db: Any) -> dict[str, Any] | None:
        sub = await db.submission(submission_id)
        if sub is None or sub.user_id != user_id:
            return None
        repo = AsrRepository(db)
        attempts = await repo.attempts_for_submission(submission_id)
        consent = await repo.get_consent(submission_id)
        return {
            "submission_id": submission_id,
            "status": sub.status,
            "error": getattr(sub, "error", None),
            "provider": getattr(sub, "stt_provider", None),
            "language": getattr(sub, "stt_language", None),
            "attempts": attempts,
            "consent_external_transfer": bool(consent and consent.get("external_transfer")),
            "created_at": getattr(sub, "created_at", None),
        }

    record = deps.run_db(_run)
    if record is None:
        return json_response(
            start_response, "404 Not Found", {"error": "submission not found"},
            method=ctx.method,
        )
    return json_response(start_response, "200 OK", record, method=ctx.method)


# -- list uploads ----------------------------------------------------------
def _list_uploads(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)

    async def _run(db: Any) -> list[dict[str, Any]]:
        repo = AsrRepository(db)
        return await repo.list_user_uploads(user_id)

    rows = deps.run_db(_run)
    return json_response(
        start_response, "200 OK", {"uploads": rows}, method=ctx.method
    )


# -- server media config/disclosure ----------------------------------------
def _info(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    cfg = deps.settings
    providers = list(cfg.asr_providers)
    external = [p for p in providers if p in ("deepgram", "speechmatics")]
    return json_response(
        start_response,
        "200 OK",
        {
            "providers": providers,
            "external_providers": external,
            "external_transfer_enabled": cfg.asr_allow_external_transfer,
            "consent_required": cfg.asr_consent_required,
            "max_file_size_bytes": cfg.asr_max_file_size_bytes,
            "max_media_duration_seconds": cfg.max_media_duration_seconds,
            "chunk_size_bytes": cfg.asr_chunk_size_bytes,
            "disclosure": (
                "فایلٔ شما به سرور گاماس ارسال می‌شود و روی همان سرور رونویسی می‌گردد؛ "
                "انتقال به ارائه‌دهندهٔ خارجی فقط با رضایت صریح شما انجام می‌شود."
            ),
        },
        method=ctx.method,
    )


def register(router: Router, deps: AppDependencies) -> None:
    router.add(
        "POST",
        "/api/v1/media/uploads",
        _create_session,
        name="media.create-session",
    )
    router.add(
        "PUT",
        "/api/v1/media/uploads/{upload_id}/chunks/{index}",
        _upload_chunk,
        name="media.chunk",
        constraints={"upload_id": r"[A-Za-z0-9-]{1,64}", "index": r"[0-9]{1,9}"},
    )
    router.add(
        "POST",
        "/api/v1/media/uploads/{upload_id}/commit",
        _commit,
        name="media.commit",
        constraints={"upload_id": r"[A-Za-z0-9-]{1,64}"},
    )
    router.add(
        "POST",
        "/api/v1/media/uploads/{upload_id}/abandon",
        _abandon,
        name="media.abandon",
        constraints={"upload_id": r"[A-Za-z0-9-]{1,64}"},
    )
    router.add(
        "POST",
        "/api/v1/media/transcribe",
        _transcribe,
        name="media.transcribe",
    )
    router.add(
        "GET",
        "/api/v1/media/jobs/{submission_id}",
        _job_status,
        name="media.job-status",
        constraints={"submission_id": r"[0-9]{1,12}"},
    )
    router.add(
        "GET",
        "/api/v1/media/uploads",
        _list_uploads,
        name="media.list-uploads",
    )
    router.add(
        "GET",
        "/api/v1/media/info",
        _info,
        name="media.info",
    )
