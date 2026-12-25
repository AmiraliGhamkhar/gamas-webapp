"""Booklet editor routes: sections, questions, generation and export jobs.

Every handler resolves the acting user from the session and the repository
checks ownership on every statement, so another user's ids behave as missing
(404). Mutations are CSRF-checked by the private pipeline. Edits carry the
``version`` they were based on; a stale version is answered with ``409`` and
the current row, never applied. Generation and export run as durable jobs in
the worker; the price is computed here from the server tariff only.
"""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Any, Callable

from gamas.credits import QUESTION_GENERATION_CREDITS, seconds_to_credits, seconds_to_credits_ceil
from gamas.db_core import InsufficientBalanceError, UserBannedError
from gamas.db_editor import MAX_QUESTIONS_PER_PACK, QuestionLimitError
from gamas.db_jobs import (
    JOB_TYPE_BOOKLET_EXPORT,
    JOB_TYPE_QUESTION_GENERATION,
    JobQueueError,
)
from gamas.http.wsgi import json_response
from gamas.job_service import JobSubmissionService
from gamas.question_gen import (
    DIFFICULTIES,
    MAX_PER_TYPE,
    MAX_SOURCE_CHARS,
    MAX_TOTAL_QUESTIONS,
    QUESTION_PRICE_SECONDS,
    QUESTION_TYPES,
    GenerationRequest,
    QuestionInputError,
    check_source_size,
    parse_generation_request,
    price_seconds,
    validate_manual_question,
)

from ..context import RequestContext
from ..deps import AppDependencies
from ..helpers import job_payload, safe_int64
from ..router import Router

MAX_EDITOR_BODY_BYTES = 262_144
_ID = r"[0-9]{1,18}"
_STATUS = {400: "400 Bad Request", 402: "402 Payment Required", 403: "403 Forbidden",
           404: "404 Not Found", 409: "409 Conflict", 413: "413 Payload Too Large",
           429: "429 Too Many Requests"}
_INPUT_STATUS = {"source_too_large": 413, "unknown_section": 400, "no_source_sections": 400}


class _Reply(Exception):
    """Short-circuit a handler with a status and an error code."""

    def __init__(self, status: int, error: str, **extra: Any) -> None:
        super().__init__(error)
        self.status = status
        self.payload = {"error": error, **extra}


def _ids(ctx: RequestContext, *names: str) -> list[int]:
    values = [safe_int64(ctx.param(name)) for name in names]
    if any(value is None or value <= 0 for value in values):
        raise _Reply(404, "not_found")
    return [int(value) for value in values if value is not None]


def _body(ctx: RequestContext) -> dict[str, Any]:
    try:
        size = int(ctx.environ.get("CONTENT_LENGTH") or 0)
    except (TypeError, ValueError):
        size = 0
    if size > MAX_EDITOR_BODY_BYTES:
        raise _Reply(413, "payload_too_large")
    return ctx.body


def _version(body: dict[str, Any]) -> int:
    version = body.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise _Reply(400, "version_required")
    return version


def _respond(
    start_response: Callable, ctx: RequestContext, work: Callable[[], tuple[str, Any]]
) -> list[bytes]:
    try:
        status, payload = work()
    except _Reply as reply:
        return json_response(start_response, _STATUS[reply.status], reply.payload, method=ctx.method)
    except QuestionInputError as exc:
        status_code = _INPUT_STATUS.get(exc.code, 400)
        return json_response(start_response, _STATUS[status_code], {"error": exc.code}, method=ctx.method)
    return json_response(start_response, status, payload, method=ctx.method)


def _run(deps: AppDependencies, fn: Callable[[Any], Awaitable[Any]]) -> Any:
    return deps.run_db(fn)


def _public_section(row: dict[str, Any]) -> dict[str, Any]:
    return {key: row[key] for key in ("section_id", "position", "heading", "body_md", "version", "updated_at")}


def _limits() -> dict[str, Any]:
    return {
        "question_types": list(QUESTION_TYPES), "difficulties": list(DIFFICULTIES),
        "max_per_type": MAX_PER_TYPE, "max_total": MAX_TOTAL_QUESTIONS,
        "max_questions_per_booklet": MAX_QUESTIONS_PER_PACK,
        "max_source_chars": MAX_SOURCE_CHARS,
        "price_per_question_credits": QUESTION_GENERATION_CREDITS,
        # Deprecated ledger-second mirror (API_CONTRACT); prefer the credits field.
        "price_per_question_seconds": QUESTION_PRICE_SECONDS,
    }


# ----------------------------------------------------------------- reads


def _editor(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    def work() -> tuple[str, Any]:
        (pack_id,) = _ids(ctx, "pack_id")
        user_id = int(ctx.session.user_id)

        async def load(db: Any) -> dict[str, Any]:
            pack = await db.editor.owned_pack(user_id, pack_id)
            if pack is None:
                raise _Reply(404, "not_found")
            sections = await db.editor.ensure_sections(user_id, pack_id)
            if sections is None:
                raise _Reply(409, "booklet_not_editable")
            questions = await db.editor.list_questions(user_id, pack_id)
            return {
                "pack": {"pack_id": pack_id, "title": pack["title"], "status": pack["status"]},
                "sections": [_public_section(row) for row in sections],
                "questions": questions, "limits": _limits(),
            }

        return "200 OK", _run(deps, load)

    return _respond(start_response, ctx, work)


# -------------------------------------------------------------- sections


def _update_section(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    from gamas.booklet_editor import validate_section_edit

    def work() -> tuple[str, Any]:
        pack_id, section_id = _ids(ctx, "pack_id", "section_id")
        body = _body(ctx)
        heading, body_md = validate_section_edit(body.get("heading"), body.get("body_md"))
        version = _version(body)
        user_id = int(ctx.session.user_id)
        status, row = _run(deps, lambda db: db.editor.update_section(
            user_id, pack_id, section_id, heading=heading, body_md=body_md, expected_version=version,
        ))
        if status == "not_found" or row is None:
            raise _Reply(404, "not_found")
        if status == "conflict":
            raise _Reply(409, "version_conflict", current=_public_section(row))
        return "200 OK", {"section": _public_section(row)}

    return _respond(start_response, ctx, work)


# ------------------------------------------------------------- questions


def _section_ref(body: dict[str, Any]) -> int | None:
    value = body.get("section_id")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise _Reply(400, "unknown_section")
    return value


def _create_question(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    def work() -> tuple[str, Any]:
        (pack_id,) = _ids(ctx, "pack_id")
        body = _body(ctx)
        fields = validate_manual_question(body)
        section_id = _section_ref(body)
        user_id = int(ctx.session.user_id)

        async def create(db: Any) -> Any:
            try:
                return await db.editor.create_question(user_id, pack_id, fields, section_id=section_id)
            except QuestionLimitError as exc:
                raise _Reply(409, "question_limit") from exc
            except ValueError as exc:
                raise _Reply(400, "unknown_section") from exc

        row = _run(deps, create)
        if row is None:
            raise _Reply(404, "not_found")
        return "201 Created", {"question": row}

    return _respond(start_response, ctx, work)


def _update_question(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    def work() -> tuple[str, Any]:
        pack_id, question_id = _ids(ctx, "pack_id", "question_id")
        body = _body(ctx)
        fields = validate_manual_question(body)
        version = _version(body)
        user_id = int(ctx.session.user_id)
        keep = "section_id" not in body
        section_id = None if keep else _section_ref(body)

        async def update(db: Any) -> Any:
            try:
                return await db.editor.update_question(
                    user_id, pack_id, question_id, fields, expected_version=version,
                    section_id=section_id, keep_section=keep,
                )
            except ValueError as exc:
                raise _Reply(400, "unknown_section") from exc

        status, row = _run(deps, update)
        if status == "not_found" or row is None:
            raise _Reply(404, "not_found")
        if status == "conflict":
            raise _Reply(409, "version_conflict", current=row)
        return "200 OK", {"question": row}

    return _respond(start_response, ctx, work)


def _delete_question(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    def work() -> tuple[str, Any]:
        pack_id, question_id = _ids(ctx, "pack_id", "question_id")
        user_id = int(ctx.session.user_id)
        if not _run(deps, lambda db: db.editor.delete_question(user_id, pack_id, question_id)):
            raise _Reply(404, "not_found")
        return "200 OK", {"deleted": True, "question_id": question_id}

    return _respond(start_response, ctx, work)


def _reorder(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    def work() -> tuple[str, Any]:
        (pack_id,) = _ids(ctx, "pack_id")
        raw = _body(ctx).get("question_ids")
        if not isinstance(raw, list) or len(raw) > MAX_QUESTIONS_PER_PACK or not all(
            isinstance(item, int) and not isinstance(item, bool) for item in raw
        ):
            raise _Reply(400, "invalid_order")
        user_id = int(ctx.session.user_id)

        async def reorder(db: Any) -> Any:
            if await db.editor.owned_pack(user_id, pack_id) is None:
                raise _Reply(404, "not_found")
            return await db.editor.reorder_questions(user_id, pack_id, list(raw))

        questions = _run(deps, reorder)
        if questions is None:
            raise _Reply(409, "question_set_changed")
        return "200 OK", {"questions": questions}

    return _respond(start_response, ctx, work)


# ------------------------------------------------------------------- jobs


def _idempotency(body: dict[str, Any]) -> str | None:
    key = body.get("idempotency_key")
    if key is None:
        return None
    if not isinstance(key, str) or not 8 <= len(key) <= 128 or key.startswith("retry:"):
        raise _Reply(400, "invalid_idempotency_key")
    return key


async def _enqueue(
    db: Any, deps: AppDependencies, *, user_id: int, job_type: str, payload: dict[str, Any],
    price: int, idempotency_key: str | None, filename: str,
) -> Any:
    service = JobSubmissionService.from_settings(db, deps.settings)
    try:
        return await service.submit_job(
            user_id=user_id, job_type=job_type, payload=payload, source="web",
            idempotency_key=idempotency_key, create_submission=price > 0,
            submission_kind=job_type, submission_filename=filename,
            reserved_seconds=price,
        )
    except InsufficientBalanceError as exc:
        raise _Reply(402, "insufficient_balance",
                     required_credits=seconds_to_credits_ceil(exc.required_seconds),
                     available_credits=seconds_to_credits(exc.available_seconds),
                     price_credits=seconds_to_credits_ceil(price),
                     required_seconds=exc.required_seconds,
                     available_seconds=exc.available_seconds, price_seconds=price) from exc
    except UserBannedError as exc:
        raise _Reply(403, "user_banned") from exc
    except JobQueueError as exc:
        raise _Reply(429, "queue_capacity") from exc


async def _admit_generation(
    db: Any, deps: AppDependencies, user_id: int, request: GenerationRequest, key: str | None,
) -> dict[str, Any]:
    from gamas.question_jobs import select_sources

    sections = await db.editor.ensure_sections(user_id, request.pack_id)
    if sections is None:
        raise _Reply(404, "not_found")
    check_source_size(select_sources(sections, request.section_ids))
    adding = 0 if request.replace_question_id is not None else request.total
    if await db.editor.question_count(request.pack_id) + adding > MAX_QUESTIONS_PER_PACK:
        raise _Reply(409, "question_limit")
    price = price_seconds(request.total)
    result = await _enqueue(
        db, deps, user_id=user_id, job_type=JOB_TYPE_QUESTION_GENERATION,
        payload=request.to_payload(), price=price, idempotency_key=key,
        filename=f"questions-{request.pack_id}.json",
    )
    return {"job": job_payload(result.job), "deduplicated": bool(result.deduplicated),
            "price_credits": seconds_to_credits_ceil(price), "price_seconds": price}


def _generate(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    def work() -> tuple[str, Any]:
        (pack_id,) = _ids(ctx, "pack_id")
        body = _body(ctx)
        request = parse_generation_request(body, pack_id=pack_id)
        key = _idempotency(body)
        user_id = int(ctx.session.user_id)
        payload = _run(deps, lambda db: _admit_generation(db, deps, user_id, request, key))
        return ("200 OK" if payload["deduplicated"] else "201 Created"), payload

    return _respond(start_response, ctx, work)


def _regenerate(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    def work() -> tuple[str, Any]:
        pack_id, question_id = _ids(ctx, "pack_id", "question_id")
        body = _body(ctx)
        user_id = int(ctx.session.user_id)
        key = _idempotency(body)

        async def admit(db: Any) -> dict[str, Any]:
            current = await db.editor.question(user_id, pack_id, question_id)
            if current is None:
                raise _Reply(404, "not_found")
            base = parse_generation_request({
                "counts": {current["qtype"]: 1},
                "difficulty": body.get("difficulty", current["difficulty"]),
                "explanations": body.get("explanations", True),
                "section_ids": [current["section_id"]] if current["section_id"] else [],
            }, pack_id=pack_id)
            request = GenerationRequest(**{**base.__dict__, "replace_question_id": question_id})
            return await _admit_generation(db, deps, user_id, request, key)

        payload = _run(deps, admit)
        return ("200 OK" if payload["deduplicated"] else "201 Created"), payload

    return _respond(start_response, ctx, work)


def _export(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    from gamas.question_gen import validate_booklet_export_payload

    def work() -> tuple[str, Any]:
        (pack_id,) = _ids(ctx, "pack_id")
        body = _body(ctx)
        formats = body.get("output_formats", ["pdf", "docx"])
        try:
            payload = validate_booklet_export_payload({"pack_id": pack_id, "output_formats": formats})
        except ValueError as exc:
            raise _Reply(400, "invalid_output_formats") from exc
        key = _idempotency(body)
        user_id = int(ctx.session.user_id)

        async def admit(db: Any) -> dict[str, Any]:
            if await db.editor.ensure_sections(user_id, pack_id) is None:
                raise _Reply(404, "not_found")
            result = await _enqueue(
                db, deps, user_id=user_id, job_type=JOB_TYPE_BOOKLET_EXPORT, payload=payload,
                price=0, idempotency_key=key, filename=f"booklet-{pack_id}",
            )
            return {"job": job_payload(result.job), "deduplicated": bool(result.deduplicated)}

        result = _run(deps, admit)
        return ("200 OK" if result["deduplicated"] else "201 Created"), result

    return _respond(start_response, ctx, work)


def register(router: Router, deps: AppDependencies) -> None:
    base = "/api/v1/booklets/{pack_id}"
    pack = {"pack_id": _ID}
    both = {"pack_id": _ID, "question_id": _ID}
    router.add("GET", f"{base}/editor", _editor, name="editor.load", constraints=pack)
    router.add("PUT", f"{base}/sections/{{section_id}}", _update_section, name="editor.section",
               constraints={"pack_id": _ID, "section_id": _ID})
    router.add("POST", f"{base}/questions", _create_question, name="editor.question-create", constraints=pack)
    router.add("POST", f"{base}/questions/reorder", _reorder, name="editor.reorder", constraints=pack)
    router.add("POST", f"{base}/questions/generate", _generate, name="editor.generate", constraints=pack)
    router.add("PUT", f"{base}/questions/{{question_id}}", _update_question, name="editor.question-update",
               constraints=both)
    router.add("DELETE", f"{base}/questions/{{question_id}}", _delete_question, name="editor.question-delete",
               constraints=both)
    router.add("POST", f"{base}/questions/{{question_id}}/regenerate", _regenerate,
               name="editor.regenerate", constraints=both)
    router.add("POST", f"{base}/export", _export, name="editor.export", constraints=pack)
