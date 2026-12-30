"""Booklet editor routes: sections, questions, generation and export jobs.

Every handler resolves the acting user from the session and the repository
checks ownership on every statement, so another user's ids behave as missing
(404). Mutations are CSRF-checked by the private pipeline. Edits carry the
``version`` they were based on; a stale version is answered with ``409`` and
the current row, never applied. Generation and export run as durable jobs in
the worker; the price is computed here from the server tariff only.

Every write route (``POST``/``PUT``/``DELETE``) spends one unit of the
acting user's editor budget (``EDITOR_WRITES_PER_MINUTE``); over budget is
answered ``429 {"error": "rate_limited", "retry_after"}`` with ``Retry-After``.
"""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Any, Callable

from gamas.credits import QUESTION_GENERATION_CREDITS, seconds_to_credits, seconds_to_credits_ceil
from gamas.db_core import InsufficientBalanceError, UserBannedError
from gamas.booklet_editor import (
    MAX_BODY_CHARS,
    MAX_HEADING_CHARS,
    MAX_SECTIONS_PER_PACK,
    MAX_TABLE_CELL_CHARS,
    MAX_TABLE_COLUMNS,
    MAX_TABLE_ROWS,
    MAX_TABLES_PER_SECTION,
    section_tables,
)
from gamas.db_editor import (
    MAX_QUESTIONS_PER_PACK,
    LastSectionError,
    QuestionLimitError,
    SectionLimitError,
)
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
    public = {key: row[key] for key in ("section_id", "position", "heading", "body_md", "version", "updated_at")}
    public["tables"] = section_tables(str(row.get("extra_json") or "{}"))
    return public


def _limits() -> dict[str, Any]:
    return {
        "question_types": list(QUESTION_TYPES), "difficulties": list(DIFFICULTIES),
        "max_per_type": MAX_PER_TYPE, "max_total": MAX_TOTAL_QUESTIONS,
        "max_questions_per_booklet": MAX_QUESTIONS_PER_PACK,
        "max_source_chars": MAX_SOURCE_CHARS,
        "max_sections": MAX_SECTIONS_PER_PACK, "max_heading_chars": MAX_HEADING_CHARS,
        "max_body_chars": MAX_BODY_CHARS, "max_tables_per_section": MAX_TABLES_PER_SECTION,
        "max_table_columns": MAX_TABLE_COLUMNS, "max_table_rows": MAX_TABLE_ROWS,
        "max_table_cell_chars": MAX_TABLE_CELL_CHARS,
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


async def _section_extra(db: Any, user_id: int, pack_id: int, section_id: int, tables: Any) -> str | None:
    """New ``extra_json`` carrying the edited tables, or ``None`` to keep it."""
    from gamas.booklet_editor import with_tables

    if tables is None:
        return None
    rows = [row for row in await db.editor.list_sections(user_id, pack_id) if row["section_id"] == section_id]
    if not rows:
        raise _Reply(404, "not_found")
    return with_tables(str(rows[0]["extra_json"]), tables)


def _update_section(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    from gamas.booklet_editor import validate_section_edit, validate_tables

    def work() -> tuple[str, Any]:
        pack_id, section_id = _ids(ctx, "pack_id", "section_id")
        body = _body(ctx)
        heading, body_md = validate_section_edit(body.get("heading"), body.get("body_md"))
        tables = validate_tables(body["tables"]) if "tables" in body else None
        version = _version(body)
        user_id = int(ctx.session.user_id)

        async def update(db: Any) -> Any:
            extra = await _section_extra(db, user_id, pack_id, section_id, tables)
            return await db.editor.update_section(
                user_id, pack_id, section_id, heading=heading, body_md=body_md,
                expected_version=version, extra_json=extra,
            )

        status, row = _run(deps, update)
        if status == "not_found" or row is None:
            raise _Reply(404, "not_found")
        if status == "conflict":
            raise _Reply(409, "version_conflict", current=_public_section(row))
        return "200 OK", {"section": _public_section(row)}

    return _respond(start_response, ctx, work)


def _create_section(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    from gamas.booklet_editor import validate_section_edit

    def work() -> tuple[str, Any]:
        (pack_id,) = _ids(ctx, "pack_id")
        body = _body(ctx)
        heading, body_md = validate_section_edit(body.get("heading"), body.get("body_md", ""))
        after = body.get("after_section_id")
        if after is not None and (isinstance(after, bool) or not isinstance(after, int) or after <= 0):
            raise _Reply(400, "unknown_section")
        user_id = int(ctx.session.user_id)

        async def create(db: Any) -> Any:
            if await db.editor.ensure_sections(user_id, pack_id) is None:
                raise _Reply(404, "not_found")
            try:
                row = await db.editor.create_section(
                    user_id, pack_id, heading=heading, body_md=body_md, after_section_id=after,
                )
            except SectionLimitError as exc:
                raise _Reply(409, "section_limit") from exc
            if row is None:
                raise _Reply(400, "unknown_section")
            return {"section": _public_section(row),
                    "sections": [_public_section(item) for item in await db.editor.list_sections(user_id, pack_id)]}

        return "201 Created", _run(deps, create)

    return _respond(start_response, ctx, work)


def _query_version(ctx: RequestContext) -> int:
    raw = ctx.query.get("version", "")
    if not raw.isdigit() or len(raw) > 18 or int(raw) < 1:
        raise _Reply(400, "version_required")
    return int(raw)


def _delete_section(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    def work() -> tuple[str, Any]:
        pack_id, section_id = _ids(ctx, "pack_id", "section_id")
        version = _query_version(ctx)
        user_id = int(ctx.session.user_id)

        async def delete(db: Any) -> Any:
            try:
                return await db.editor.delete_section(user_id, pack_id, section_id, expected_version=version)
            except LastSectionError as exc:
                raise _Reply(409, "last_section") from exc

        status, row, detached = _run(deps, delete)
        if status == "not_found" or row is None:
            raise _Reply(404, "not_found")
        if status == "conflict":
            raise _Reply(409, "version_conflict", current=_public_section(row))
        return "200 OK", {"deleted": True, "section_id": section_id, "detached_questions": detached}

    return _respond(start_response, ctx, work)


def _reorder_sections(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    def work() -> tuple[str, Any]:
        (pack_id,) = _ids(ctx, "pack_id")
        raw = _body(ctx).get("section_ids")
        if not isinstance(raw, list) or not raw or len(raw) > MAX_SECTIONS_PER_PACK or not all(
            isinstance(item, int) and not isinstance(item, bool) for item in raw
        ):
            raise _Reply(400, "invalid_order")
        user_id = int(ctx.session.user_id)

        async def reorder(db: Any) -> Any:
            if await db.editor.owned_pack(user_id, pack_id) is None:
                raise _Reply(404, "not_found")
            return await db.editor.reorder_sections(user_id, pack_id, list(raw))

        sections = _run(deps, reorder)
        if sections is None:
            raise _Reply(409, "section_set_changed")
        return "200 OK", {"sections": [_public_section(row) for row in sections]}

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
        raw_payload: dict[str, Any] = {"pack_id": pack_id, "output_formats": formats}
        if "variant" in body and body["variant"] is not None:
            raw_payload["variant"] = body["variant"]
        try:
            payload = validate_booklet_export_payload(raw_payload)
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


def _exports(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    def work() -> tuple[str, Any]:
        (pack_id,) = _ids(ctx, "pack_id")
        user_id = int(ctx.session.user_id)

        async def load(db: Any) -> Any:
            if await db.editor.owned_pack(user_id, pack_id) is None:
                raise _Reply(404, "not_found")
            return await db.booklet_exports.list_exports(user_id, pack_id)

        exports = _run(deps, load)
        keep = int(getattr(deps.settings, "booklet_export_keep", 5))
        return "200 OK", {"exports": exports, "latest": exports[0] if exports else None, "keep": keep}

    return _respond(start_response, ctx, work)


def _export_download(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    from .library import _serve_asset

    try:
        pack_id, export_id = _ids(ctx, "pack_id", "export_id")
    except _Reply:
        return _serve_asset(start_response, None)
    user_id = int(ctx.session.user_id)
    row = _run(deps, lambda db: db.booklet_exports.export_file(user_id, pack_id, export_id))
    if row is None:
        return _serve_asset(start_response, None)
    return _serve_asset(start_response, (row["content"], row["content_type"], row["filename"]))


def _limited(handler: Callable[..., list[bytes]]) -> Callable[..., list[bytes]]:
    """Charge one editor write to the acting user; ``429`` + ``Retry-After`` when spent."""

    def guarded(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
        key = f"editor:{int(ctx.session.user_id)}"
        limiter = deps.editor_limiter
        if not limiter.allow(key):
            wait = limiter.retry_after(key)
            return json_response(
                start_response, _STATUS[429], {"error": "rate_limited", "retry_after": wait},
                method=ctx.method, extra_headers=[("Retry-After", str(wait))],
            )
        return handler(ctx, deps, start_response)

    guarded.__name__ = getattr(handler, "__name__", "guarded")
    return guarded




# ----------------------------------------------------------------- studio


def _load_assembled_notes(notes_json: str | None, sections: list[dict[str, Any]], questions: list[dict[str, Any]]) -> Any:
    if not notes_json:
        return None
    from gamas.booklet_editor import export_notes
    try:
        return export_notes(notes_json, sections, questions)
    except ValueError:
        return None


def _studio(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    from gamas.notes_summary import build_summary_notes, extract_highlights, parse_transcript_segments
    from gamas.session_ask import QUICK_PROMPTS
    from ..helpers import sanitize_asset

    def work() -> tuple[str, Any]:
        (pack_id,) = _ids(ctx, "pack_id")
        user_id = int(ctx.session.user_id)

        async def load(db: Any) -> dict[str, Any]:
            pack = await db.editor.owned_pack(user_id, pack_id)
            if pack is None:
                raise _Reply(404, "not_found")
            sections = await db.editor.ensure_sections(user_id, pack_id) or []
            questions = await db.editor.list_questions(user_id, pack_id)
            notes_json = await db.editor.booklet_notes_json(user_id, pack_id)
            transcript_row = await db.editor.booklet_transcript(user_id, pack_id) or {
                "text": "", "updated_at": None, "editable": False,
            }
            assets = await db.study_packs.study_pack_assets(user_id, pack_id)
            notes = _load_assembled_notes(notes_json, sections, questions)
            summary_notes = build_summary_notes(notes) if notes is not None else None
            text = str(transcript_row.get("text") or "")
            return {
                "pack": {"pack_id": pack_id, "title": pack["title"], "status": pack["status"]},
                "booklet": notes.to_payload() if notes is not None else None,
                "summary_booklet": summary_notes.to_payload() if summary_notes is not None else None,
                "highlights": extract_highlights(notes) if notes is not None else [],
                "transcript": {
                    "text": text,
                    "segments": parse_transcript_segments(text),
                    "editable": bool(transcript_row.get("editable")),
                    "updated_at": transcript_row.get("updated_at"),
                },
                "sections": [_public_section(row) for row in sections],
                "questions": questions,
                "assets": [sanitize_asset(a) for a in assets],
                "limits": _limits(),
                "quick_prompts": list(QUICK_PROMPTS),
            }

        return "200 OK", _run(deps, load)

    return _respond(start_response, ctx, work)


def _update_transcript(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    from gamas.notes_summary import parse_transcript_segments

    def work() -> tuple[str, Any]:
        (pack_id,) = _ids(ctx, "pack_id")
        body = _body(ctx)
        raw_text = body.get("text")
        if not isinstance(raw_text, str) or "\x00" in raw_text:
            raise _Reply(400, "invalid_transcript")
        if len(raw_text) > 500_000:
            raise _Reply(413, "payload_too_large")
        clean = raw_text.replace("\r\n", "\n").strip()
        user_id = int(ctx.session.user_id)

        async def save(db: Any) -> dict[str, Any]:
            updated = await db.editor.update_transcript(user_id, pack_id, clean)
            if updated is None:
                raise _Reply(404, "not_found")
            return {
                "text": updated["text"],
                "segments": parse_transcript_segments(updated["text"]),
                "editable": True,
                "updated_at": updated["updated_at"],
            }

        return "200 OK", _run(deps, save)

    return _respond(start_response, ctx, work)


def _ask_session(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    from gamas.session_ask import answer_session_question

    def work() -> tuple[str, Any]:
        (pack_id,) = _ids(ctx, "pack_id")
        body = _body(ctx)
        question = body.get("question")
        if not isinstance(question, str) or not question.strip():
            raise _Reply(400, "question_required")
        if len(question) > 1000:
            raise _Reply(400, "question_too_long")
        user_id = int(ctx.session.user_id)

        async def run_ask(db: Any) -> dict[str, Any]:
            pack = await db.editor.owned_pack(user_id, pack_id)
            if pack is None:
                raise _Reply(404, "not_found")
            sections = await db.editor.ensure_sections(user_id, pack_id) or []
            questions = await db.editor.list_questions(user_id, pack_id)
            notes_json = await db.editor.booklet_notes_json(user_id, pack_id)
            transcript_row = await db.editor.booklet_transcript(user_id, pack_id) or {"text": ""}
            notes = _load_assembled_notes(notes_json, sections, questions)
            return answer_session_question(
                question.strip(),
                notes=notes,
                transcript=str(transcript_row.get("text") or ""),
            )

        return "200 OK", _run(deps, run_ask)

    return _respond(start_response, ctx, work)


def _studio_download(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    from gamas.booklet_output import render_booklet_file
    from gamas.docx_export import DocumentMeta
    from gamas.notes_summary import build_summary_notes
    from .library import _serve_asset

    try:
        (pack_id,) = _ids(ctx, "pack_id")
    except _Reply:
        return _serve_asset(start_response, None)

    fmt = str(ctx.query.get("format") or "pdf").strip().lower()
    variant = str(ctx.query.get("variant") or "full").strip().lower()
    if fmt not in ("pdf", "docx", "txt") or variant not in ("full", "summary"):
        return json_response(start_response, "400 Bad Request", {"error": "invalid_download_params"})

    user_id = int(ctx.session.user_id)

    async def build(db: Any) -> tuple[bytes, str, str] | None:
        pack = await db.editor.owned_pack(user_id, pack_id)
        if pack is None:
            return None
        title = str(pack["title"] or f"booklet-{pack_id}")
        if fmt == "txt":
            tr = await db.editor.booklet_transcript(user_id, pack_id)
            text = str((tr or {}).get("text") or "")
            if not text:
                return None
            return text.encode("utf-8"), "text/plain; charset=utf-8", f"متن_کلاس_{title}.txt"
        sections = await db.editor.ensure_sections(user_id, pack_id) or []
        questions = await db.editor.list_questions(user_id, pack_id)
        notes_json = await db.editor.booklet_notes_json(user_id, pack_id)
        notes = _load_assembled_notes(notes_json, sections, questions)
        if notes is None:
            return None
        if variant == "summary":
            notes = build_summary_notes(notes)
        ref = f"GMS-{int(pack['submission_id'])}" if pack.get("submission_id") else f"GMS-{pack_id}"
        meta = DocumentMeta(reference=ref, source_name=title)
        engine = getattr(deps.settings, "note_pdf_engine", "typst")
        _kind, mime, filename, content = await render_booklet_file(notes, fmt, meta=meta, pdf_engine=engine)
        if variant == "summary" and not filename.startswith("خلاصه_"):
            filename = f"خلاصه_{filename}"
        return content, mime, filename

    resolved = _run(deps, build)
    return _serve_asset(start_response, resolved)


def register(router: Router, deps: AppDependencies) -> None:
    base = "/api/v1/booklets/{pack_id}"
    pack = {"pack_id": _ID}
    both = {"pack_id": _ID, "question_id": _ID}
    section = {"pack_id": _ID, "section_id": _ID}
    router.add("GET", f"{base}/editor", _editor, name="editor.load", constraints=pack)
    router.add("POST", f"{base}/sections", _limited(_create_section), name="editor.section-create",
               constraints=pack)
    router.add("POST", f"{base}/sections/reorder", _limited(_reorder_sections), name="editor.section-reorder",
               constraints=pack)
    router.add("PUT", f"{base}/sections/{{section_id}}", _limited(_update_section), name="editor.section",
               constraints=section)
    router.add("DELETE", f"{base}/sections/{{section_id}}", _limited(_delete_section),
               name="editor.section-delete", constraints=section)
    router.add("POST", f"{base}/questions", _limited(_create_question), name="editor.question-create",
               constraints=pack)
    router.add("POST", f"{base}/questions/reorder", _limited(_reorder), name="editor.reorder", constraints=pack)
    router.add("POST", f"{base}/questions/generate", _limited(_generate), name="editor.generate",
               constraints=pack)
    router.add("PUT", f"{base}/questions/{{question_id}}", _limited(_update_question),
               name="editor.question-update", constraints=both)
    router.add("DELETE", f"{base}/questions/{{question_id}}", _limited(_delete_question),
               name="editor.question-delete", constraints=both)
    router.add("POST", f"{base}/questions/{{question_id}}/regenerate", _limited(_regenerate),
               name="editor.regenerate", constraints=both)
    router.add("POST", f"{base}/export", _limited(_export), name="editor.export", constraints=pack)
    router.add("GET", f"{base}/exports", _exports, name="editor.exports", constraints=pack)
    router.add("GET", f"{base}/exports/{{export_id}}/download", _export_download,
               name="editor.export-download", constraints={"pack_id": _ID, "export_id": _ID})
    router.add("GET", f"{base}/studio", _studio, name="editor.studio", constraints=pack)
    router.add("PUT", f"{base}/transcript", _limited(_update_transcript), name="editor.transcript", constraints=pack)
    router.add("POST", f"{base}/ask", _limited(_ask_session), name="editor.ask", constraints=pack)
    router.add("GET", f"{base}/download", _studio_download, name="editor.studio-download", constraints=pack)
