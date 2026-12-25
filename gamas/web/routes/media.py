"""Any-input upload (audio, video, documents, decks), booklet admission, source preview.

The upload kind is decided by the server from the file name and confirmed from
the bytes at commit; ``/media/transcribe`` admits a booklet job for every kind.

Status, cancel and retry are the ordinary ``/api/v1/jobs`` routes. Responses
never name a provider or expose a storage path.
"""

from __future__ import annotations

from typing import Any, Callable

from gamas.asr.errors import AsrError
from gamas.asr.service import MediaTranscriptionService
from gamas.db_core import InsufficientBalanceError, UserBannedError
from gamas.db_jobs import JOB_TYPE_MEDIA_TRANSCRIPTION, QueueCapacityError
from gamas.http.wsgi import json_response

from ..context import RequestContext
from ..deps import AppDependencies
from ..errors import error_response
from ..helpers import job_payload
from ..router import Router

_HANDLED = (AsrError, InsufficientBalanceError, UserBannedError, QueueCapacityError, ValueError)


def _reply(
    ctx: RequestContext,
    deps: AppDependencies,
    start_response: Callable,
    action: Callable[[MediaTranscriptionService], Any],
    status: str = "200 OK",
) -> list[bytes]:
    async def _run(db: Any) -> Any:
        return await action(MediaTranscriptionService(db, deps.settings))

    try:
        payload = deps.run_db(_run)
    except _HANDLED as exc:
        return error_response("media", exc, start_response, method=ctx.method)
    return json_response(start_response, status, payload, method=ctx.method)


def _bad(ctx: RequestContext, start_response: Callable, code: str, status: str = "400 Bad Request") -> list[bytes]:
    return json_response(start_response, status, {"error": code}, method=ctx.method)


def _info(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    async def action(service: MediaTranscriptionService) -> Any:
        return service.capabilities()

    return _reply(ctx, deps, start_response, action)


def _create(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    body = ctx.body
    filename, mime_type, total = body.get("filename"), body.get("mime_type", ""), body.get("total_bytes")
    if not isinstance(filename, str) or not isinstance(mime_type, str) or type(total) is not int:
        return _bad(ctx, start_response, "invalid_payload")
    user_id = int(ctx.session.user_id)

    async def action(service: MediaTranscriptionService) -> Any:
        record = await service.create_upload_session(
            user_id=user_id, filename=filename, mime_type=mime_type, total_bytes=total
        )
        return {key: record[key] for key in ("upload_id", "chunk_size", "chunk_count")}

    return _reply(ctx, deps, start_response, action, "201 Created")


def _chunk(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    try:
        length = int(ctx.environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    if length > max(1024 * 1024, deps.settings.asr_chunk_size_bytes):
        return _bad(ctx, start_response, "chunk_too_large", "413 Payload Too Large")
    data = ctx.environ["wsgi.input"].read(length) if length > 0 else b""
    user_id, upload_id = int(ctx.session.user_id), ctx.param("upload_id")
    index = int(ctx.param("index"))

    async def action(service: MediaTranscriptionService) -> Any:
        record = await service.append_chunk(user_id, upload_id, index, data)
        return {"received_bytes": record["received_bytes"]}

    return _reply(ctx, deps, start_response, action)


def _commit(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id, upload_id = int(ctx.session.user_id), ctx.param("upload_id")

    async def action(service: MediaTranscriptionService) -> Any:
        record = await service.commit_upload(user_id, upload_id)
        return {"upload_id": upload_id, "status": record["status"], "kind": record["media_type"]}

    return _reply(ctx, deps, start_response, action)


def _abandon(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id, upload_id = int(ctx.session.user_id), ctx.param("upload_id")

    async def action(service: MediaTranscriptionService) -> Any:
        await service.abandon_upload(user_id, upload_id)
        return {"ok": True}

    return _reply(ctx, deps, start_response, action)


def _transcribe(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    body = ctx.body
    upload_id = body.get("upload_id")
    language, title = body.get("language", "fa"), body.get("title", "")
    formats = body.get("output_formats", ["pdf"])
    if (
        not isinstance(upload_id, str)
        or not isinstance(language, str)
        or not isinstance(title, str)
        or not isinstance(formats, list)
        or not all(isinstance(item, str) for item in formats)
    ):
        return _bad(ctx, start_response, "invalid_payload")
    user_id = int(ctx.session.user_id)

    async def action(service: MediaTranscriptionService) -> Any:
        result = await service.submit(
            user_id=user_id,
            upload_id=upload_id,
            language=language,
            title=title,
            output_formats=formats,
            # Only an explicit JSON ``true`` is consent.
            external_consent=body.get("external_consent") is True,
        )
        return {"job": job_payload(result.job), "deduplicated": bool(result.deduplicated)}

    return _reply(ctx, deps, start_response, action)


def _transcript(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id, job_id = int(ctx.session.user_id), ctx.param("job_id")

    async def _run(db: Any) -> str | None:
        job = await db.jobs.get(job_id, user_id=user_id)
        if job is None or job.job_type != JOB_TYPE_MEDIA_TRANSCRIPTION or job.submission_id is None:
            return None
        row = await db.transcription(job.submission_id)
        return str(row["text"]) if row and row.get("text") else None

    text = deps.run_db(_run)
    if text is None:
        return _bad(ctx, start_response, "transcript_not_ready", "404 Not Found")
    return json_response(start_response, "200 OK", {"text": text}, method=ctx.method)


def register(router: Router, deps: AppDependencies) -> None:
    upload = {"upload_id": r"[A-Za-z0-9]{1,64}"}
    base = "/api/v1/media/uploads"
    router.add("GET", "/api/v1/media/info", _info, name="media.info")
    router.add("POST", base, _create, name="media.create-session")
    router.add(
        "PUT", base + "/{upload_id}/chunks/{index}", _chunk, name="media.chunk",
        constraints={**upload, "index": r"[0-9]{1,9}"},
    )
    router.add("POST", base + "/{upload_id}/commit", _commit, name="media.commit", constraints=upload)
    router.add("POST", base + "/{upload_id}/abandon", _abandon, name="media.abandon", constraints=upload)
    router.add("POST", "/api/v1/media/transcribe", _transcribe, name="media.transcribe")
    router.add(
        "GET", "/api/v1/media/jobs/{job_id}/transcript", _transcript, name="media.transcript",
        constraints={"job_id": r"[A-Za-z0-9-]{1,64}"},
    )
