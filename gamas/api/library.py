"""Study-pack library: list/create packs, pack detail/delete, assets, downloads."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

from ..config import Settings
from ..db import Database
from ..db_core import UserBannedError
from ..http_utils import _SECURITY_HEADERS, _json_response, _paging
from ..study_storage import resolve_private_asset
from .context import RequestContext
from .http import NOT_FOUND, safe_filename, safe_int64
from .router import route

Resolved = tuple[bytes, str, str]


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


# ------------------------------------------------------------ asset sources
def _read_file_asset(assets_root: Path, asset: dict[str, Any], mime: str) -> Resolved | None:
    try:
        path = resolve_private_asset(assets_root, str(asset["storage_path"]))
    except ValueError:
        return None
    if not path.is_file():
        return None
    return path.read_bytes(), mime, path.name


async def _read_artifact(db: Database, user_id: int, ref: str, mime: str) -> Resolved | None:
    submission_part, _, kind = ref.partition(":")
    if not submission_part.isdigit() or not kind:
        return None
    row = await db.binary_artifact(int(submission_part), int(user_id), kind)
    if row is None:
        return None
    return (
        bytes(row.get("content") or b""),
        str(row.get("content_type") or mime),
        str(row.get("filename") or kind),
    )


async def _read_transcription(db: Database, user_id: int, ref: str, mime: str) -> Resolved | None:
    if not ref.isdigit():
        return None
    submission = await db.submission(int(ref))
    if submission is None or int(submission.user_id) != int(user_id):
        return None
    row = await db.transcription(int(ref))
    text = str((row or {}).get("text") or "")
    return text.encode("utf-8"), mime, f"transcript-{ref}.txt"


async def _read_document_text(db: Database, user_id: int, ref: str, mime: str) -> Resolved | None:
    if not ref.isdigit():
        return None
    document = await db.document_get(int(user_id), int(ref))
    if document is None:
        return None
    return str(document.get("text") or "").encode("utf-8"), mime, f"document-{ref}.txt"


async def _read_library_blob(db: Database, user_id: int, ref: str, mime: str) -> Resolved | None:
    if not ref.isdigit():
        return None
    blob = await db.library_file_blob(int(user_id), int(ref))
    if blob is None:
        return None
    return (
        bytes(blob.get("content") or b""),
        str(blob.get("content_type") or mime),
        str(blob.get("filename") or f"file-{ref}"),
    )


_REFERENCE_READERS: dict[str, Callable[..., Any]] = {
    "artifact": _read_artifact,
    "transcription": _read_transcription,
    "document_text": _read_document_text,
    "library_blob": _read_library_blob,
}


async def read_asset(
    db: Database, user_id: int, assets_root: Path, asset: dict[str, Any]
) -> Resolved | None:
    """Resolve one asset to ``(bytes, content_type, filename)``.

    A pack asset is a *reference*: the bytes stay in the store that already
    owns them (transcription, submission artifact, document text or library
    blob), so nothing is copied and every source keeps a single owner. The
    owning row's ``user_id`` is re-checked here so a reference can never be
    used to read another account's content.
    """
    source_kind = str(asset.get("source_kind") or "file")
    mime = str(asset.get("mime_type") or "application/octet-stream")
    if source_kind == "file":
        return _read_file_asset(assets_root, asset, mime)
    reader = _REFERENCE_READERS.get(source_kind)
    if reader is None:
        return None
    result: Resolved | None = await reader(db, user_id, str(asset.get("source_ref") or ""), mime)
    return result


def serve_asset(start_response: Callable, resolved: Resolved | None) -> list[bytes]:
    if resolved is None:
        return _json_response(start_response, "404 Not Found", NOT_FOUND)
    data, mime, filename = resolved
    start_response(
        "200 OK",
        [
            ("Content-Type", mime),
            ("Content-Length", str(len(data))),
            (
                "Content-Disposition",
                "attachment; "
                f'filename="{safe_filename(filename)}"; '
                f"filename*=UTF-8''{quote(filename or safe_filename(filename), safe='')}",
            ),
            ("Cache-Control", "private, no-store"),
            *_SECURITY_HEADERS,
        ],
    )
    return [data]


# ------------------------------------------------------------------ handlers
def list_packs(ctx: RequestContext) -> Any:
    limit, offset = _paging(ctx.params, default=50, maximum=200)
    user_id = ctx.user_id

    async def _list(db: Database) -> dict[str, Any]:
        packs = await db.study_packs.study_pack_list(user_id, limit=limit, offset=offset)
        return {
            "packs": packs,
            "limit": limit,
            "offset": offset,
            "total": await db.study_packs.study_pack_count(user_id),
        }

    return ctx.json("200 OK", ctx.run(_list))


def create_pack(ctx: RequestContext) -> Any:
    body = ctx.body
    title = str(body.get("title") or "").strip()
    if not title:
        return ctx.error("400 Bad Request", "title is required")
    source_type = str(body.get("source_type") or "upload")[:40]
    user_id = ctx.user_id

    async def _create(db: Database) -> dict[str, Any]:
        await db.ensure_user(int(user_id))
        if await db.is_banned(int(user_id)):
            raise UserBannedError("account is banned")
        pack_id = await db.study_packs.study_pack_create(user_id, title, source_type=source_type)
        pack = await db.study_packs.study_pack_get(user_id, pack_id)
        return {"pack": pack}

    try:
        created_pack = ctx.run(_create)
    except UserBannedError:
        return ctx.error("403 Forbidden", "user_banned")
    return ctx.json("201 Created", created_pack)


def _pack_detail(ctx: RequestContext, pack_id: int) -> Any:
    user_id = ctx.user_id

    async def _get(db: Database) -> dict[str, Any] | None:
        pack = await db.study_packs.study_pack_get(user_id, pack_id)
        if pack is None:
            return None
        assets = await db.study_packs.study_pack_assets(user_id, pack_id)
        return {
            "pack": pack,
            "assets": [sanitize_asset(a) for a in assets],
            # Review is the pack's own questions; the count lets the detail
            # screen offer Review only when it exists.
            "question_count": await db.review.review_question_count(user_id, pack_id),
        }

    res = ctx.run(_get)
    if res is None:
        return ctx.not_found()
    return ctx.json("200 OK", res)


def _pack_delete(ctx: RequestContext, pack_id: int) -> Any:
    user_id = ctx.user_id
    if not ctx.run(lambda db: db.study_packs.study_pack_delete(user_id, pack_id)):
        return ctx.not_found()
    return ctx.json("200 OK", {"deleted": True, "pack_id": pack_id})


def pack_item(ctx: RequestContext) -> Any:
    """Any method on ``/library/<id>``: GET detail, DELETE, otherwise fall through.

    An id outside int64 is a 404 for every method, answered with a body even
    to ``HEAD`` (the pre-router behaviour, kept byte for byte).
    """
    pack_id = safe_int64(ctx.group(1))
    if pack_id is None:
        return _json_response(ctx.start_response, "404 Not Found", NOT_FOUND)
    if ctx.method == "GET":
        return _pack_detail(ctx, pack_id)
    if ctx.method == "DELETE":
        return _pack_delete(ctx, pack_id)
    return None


def pack_assets(ctx: RequestContext) -> Any:
    pack_id = safe_int64(ctx.group(1))
    if pack_id is None:
        return ctx.not_found()
    user_id = ctx.user_id

    async def _list_assets(db: Database) -> list[dict[str, Any]] | None:
        if await db.study_packs.study_pack_get(user_id, pack_id) is None:
            return None
        assets = await db.study_packs.study_pack_assets(user_id, pack_id)
        return [sanitize_asset(a) for a in assets]

    res = ctx.run(_list_assets)
    if res is None:
        return ctx.not_found()
    return ctx.json("200 OK", {"assets": res})


def _resolve_download(ctx: RequestContext, cfg: Settings, asset: dict[str, Any] | None) -> Resolved | None:
    if asset is None:
        return None
    assets_root = ctx.services.assets_root(cfg)
    if str(asset.get("source_kind") or "file") == "file":
        # Plain files are read without a database round-trip.
        return _read_file_asset(
            assets_root, asset, str(asset.get("mime_type") or "application/octet-stream")
        )
    user_id = ctx.user_id
    result: Resolved | None = ctx.run(lambda db: read_asset(db, user_id, assets_root, asset))
    return result


def download_asset(ctx: RequestContext) -> Any:
    pack_id = safe_int64(ctx.group(1))
    asset_id = safe_int64(ctx.group(2))
    if pack_id is None or asset_id is None:
        return ctx.not_found()
    user_id = ctx.user_id

    async def _get_asset(db: Database) -> dict[str, Any] | None:
        asset = await db.study_packs.study_asset_get(user_id, asset_id)
        if asset is None or int(asset["pack_id"]) != pack_id:
            return None
        return asset

    asset = ctx.run(_get_asset)
    return serve_asset(ctx.start_response, _resolve_download(ctx, ctx.cfg, asset))


V1_LIB_PACK_RE = r"^/api/v1/library/(\d+)$"
V1_LIB_ASSETS_RE = r"^/api/v1/library/(\d+)/assets$"
V1_LIB_DL_RE = r"^/api/v1/library/(\d+)/download/(\d+)$"

ROUTES = (
    route("GET", "/api/v1/library", list_packs),
    route("POST", "/api/v1/library", create_pack),
    route("*", V1_LIB_PACK_RE, pack_item),
    route("GET", V1_LIB_ASSETS_RE, pack_assets),
    route("GET", V1_LIB_DL_RE, download_asset),
)
