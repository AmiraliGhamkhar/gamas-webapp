"""Study Pack routes: list/create packs, assets, downloads.

A pack asset is a *reference*: bytes stay in the store that owns them (artifact,
transcription, document text, or library blob), so nothing is copied and every
source keeps a single owner. Ownership of the referenced row is re-checked on
every request so a reference can never be used to read another account's content.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, cast
from urllib.parse import quote

from gamas.db_core import UserBannedError
from gamas.http.wsgi import SECURITY_HEADERS, json_response, paging
from gamas.study_storage import resolve_private_asset

from ..context import RequestContext
from ..deps import AppDependencies
from ..errors import error_response
from ..helpers import sanitize_asset, safe_int64, safe_filename
from ..router import Router


def _assets_root(deps: AppDependencies) -> Path:
    if deps.private_assets_dir is not None:
        return Path(deps.private_assets_dir)
    return Path(deps.settings.temp_dir).parent / "private_assets"


def _serve_asset(
    start_response: Callable, resolved: tuple[bytes, str, str] | None
) -> list[bytes]:
    if resolved is None:
        return json_response(
            start_response, "404 Not Found", {"error": "not found"}
        )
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
            *SECURITY_HEADERS,
        ],
    )
    return [data]


async def _read_asset(
    db: Any,
    user_id: int,
    deps: AppDependencies,
    asset: dict[str, Any],
) -> tuple[bytes, str, str] | None:
    """Resolve one reference asset to ``(bytes, content_type, filename)``."""
    source_kind = str(asset.get("source_kind") or "file")
    ref = str(asset.get("source_ref") or "")
    mime = str(asset.get("mime_type") or "application/octet-stream")
    if source_kind == "file":
        try:
            path = resolve_private_asset(_assets_root(deps), str(asset["storage_path"]))
        except ValueError:
            return None
        if not path.is_file():
            return None
        return path.read_bytes(), mime, path.name
    if source_kind == "artifact":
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
    if source_kind == "transcription":
        if not ref.isdigit():
            return None
        submission = await db.submission(int(ref))
        if submission is None or int(submission.user_id) != int(user_id):
            return None
        row = await db.transcription(int(ref))
        text = str((row or {}).get("text") or "")
        return text.encode("utf-8"), mime, f"transcript-{ref}.txt"
    if source_kind == "document_text":
        if not ref.isdigit():
            return None
        document = await db.document_get(int(user_id), int(ref))
        if document is None:
            return None
        return (
            str(document.get("text") or "").encode("utf-8"),
            mime,
            f"document-{ref}.txt",
        )
    if source_kind == "library_blob":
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
    return None


def _list(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    params = ctx.query
    limit, offset = paging(params, default=50, maximum=200)

    async def _payload(db: Any) -> dict[str, Any]:
        packs = await db.study_packs.study_pack_list(user_id, limit=limit, offset=offset)
        return {
            "packs": packs,
            "limit": limit,
            "offset": offset,
            "total": await db.study_packs.study_pack_count(user_id),
        }

    return json_response(start_response, "200 OK", deps.run_db(_payload))


def _create(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    body = ctx.body
    title = str(body.get("title") or "").strip()
    if not title:
        return json_response(
            start_response,
            "400 Bad Request",
            {"error": "title is required"},
        )
    source_type = str(body.get("source_type") or "upload")[:40]
    user_id = int(ctx.session.user_id)

    async def _payload(db: Any) -> dict[str, Any]:
        await db.ensure_user(user_id)
        if await db.is_banned(user_id):
            raise UserBannedError("account is banned")
        pack_id = await db.study_packs.study_pack_create(user_id, title, source_type=source_type)
        pack = await db.study_packs.study_pack_get(user_id, pack_id)
        return {"pack": pack}

    try:
        created_pack = deps.run_db(_payload)
    except UserBannedError as exc:
        return error_response("library.create", exc, start_response)
    return json_response(start_response, "201 Created", created_pack)


def _detail(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    pack_id = safe_int64(ctx.param("pack_id"))
    if pack_id is None:
        return json_response(start_response, "404 Not Found", {"error": "not found"})
    if ctx.method == "GET":
        async def _payload(db: Any) -> dict[str, Any] | None:
            pack = await db.study_packs.study_pack_get(user_id, pack_id)
            if pack is None:
                return None
            assets = await db.study_packs.study_pack_assets(user_id, pack_id)
            return {
                "pack": pack,
                "assets": [sanitize_asset(a) for a in assets],
                # Review is the pack's own questions; the count lets the
                # detail screen offer Review only when it exists.
                "question_count": await db.review.review_question_count(user_id, pack_id),
            }

        res = deps.run_db(_payload)
        if res is None:
            return json_response(start_response, "404 Not Found", {"error": "not found"})
        return json_response(start_response, "200 OK", res)
    if ctx.method == "DELETE":
        async def _delete(db: Any) -> bool:
            return cast(
                bool, await db.study_packs.study_pack_delete(user_id, pack_id)
            )

        if not deps.run_db(_delete):
            return json_response(start_response, "404 Not Found", {"error": "not found"})
        return json_response(
            start_response, "200 OK", {"deleted": True, "pack_id": pack_id}
        )
    return json_response(start_response, "404 Not Found", {"error": "not found"})


def _assets(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    if ctx.method != "GET":
        return json_response(start_response, "404 Not Found", {"error": "not found"})
    user_id = int(ctx.session.user_id)
    pack_id = safe_int64(ctx.param("pack_id"))
    if pack_id is None:
        return json_response(start_response, "404 Not Found", {"error": "not found"})

    async def _payload(db: Any) -> list[dict[str, Any]] | None:
        if await db.study_packs.study_pack_get(user_id, pack_id) is None:
            return None
        assets = await db.study_packs.study_pack_assets(user_id, pack_id)
        return [sanitize_asset(a) for a in assets]

    res = deps.run_db(_payload)
    if res is None:
        return json_response(start_response, "404 Not Found", {"error": "not found"})
    return json_response(start_response, "200 OK", {"assets": res})


def _download(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    if ctx.method != "GET":
        return json_response(start_response, "404 Not Found", {"error": "not found"})
    user_id = int(ctx.session.user_id)
    pack_id = safe_int64(ctx.param("pack_id"))
    asset_id = safe_int64(ctx.param("asset_id"))
    if pack_id is None or asset_id is None:
        return json_response(start_response, "404 Not Found", {"error": "not found"})

    async def _get_asset(db: Any) -> dict[str, Any] | None:
        asset = await db.study_packs.study_asset_get(user_id, asset_id)
        if asset is None or int(asset["pack_id"]) != pack_id:
            return None
        return cast("dict[str, Any] | None", asset)

    asset = deps.run_db(_get_asset)
    if asset is None:
        resolved = None
    elif str(asset.get("source_kind") or "file") == "file":
        try:
            file_path = resolve_private_asset(_assets_root(deps), str(asset["storage_path"]))
        except ValueError:
            resolved = None
        else:
            resolved = (
                (
                    file_path.read_bytes(),
                    str(asset.get("mime_type") or "application/octet-stream"),
                    file_path.name,
                )
                if file_path.is_file()
                else None
            )
    else:
        resolved = deps.run_db(lambda db: _read_asset(db, user_id, deps, asset))
    return _serve_asset(start_response, resolved)


def register(router: Router, deps: AppDependencies) -> None:
    router.add("GET", "/api/v1/library", _list, name="library.list")
    router.add("POST", "/api/v1/library", _create, name="library.create")
    router.add(
        ("GET", "DELETE"),
        "/api/v1/library/{pack_id}",
        _detail,
        name="library.detail",
        constraints={"pack_id": r"\d+"},
    )
    router.add(
        "GET",
        "/api/v1/library/{pack_id}/assets",
        _assets,
        name="library.assets",
        constraints={"pack_id": r"\d+"},
    )
    router.add(
        "GET",
        "/api/v1/library/{pack_id}/download/{asset_id}",
        _download,
        name="library.download",
        constraints={"pack_id": r"\d+", "asset_id": r"\d+"},
    )
