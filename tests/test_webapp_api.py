"""Small WSGI test client and web session helpers shared by web API integration tests."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

from gamas import web_auth
from gamas.db import Database


def _call_wsgi(app, method: str, path: str, *, headers: dict[str, str] | None = None, body: bytes = b""):
    status_holder: list[str] = []

    def start_response(status, _headers, _exc=None):
        status_holder.append(status)

    # A route may carry a query string (pagination, group filters): WSGI splits
    # it into QUERY_STRING, so the helper must too instead of matching "?" as
    # part of PATH_INFO.
    path_only, _, query = path.partition("?")
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path_only,
        "QUERY_STRING": query,
        "CONTENT_LENGTH": str(len(body)),
        "wsgi.input": io.BytesIO(body),
    }
    for k, v in (headers or {}).items():
        environ[f"HTTP_{k.upper().replace('-', '_')}"] = v
    chunks = b"".join(app(environ, start_response))
    return status_holder[0], chunks


async def create_web_session_headers(
    db: Database, user_id: int, first_name: str = "User"
) -> dict[str, str]:
    """Ensure user exists and mint valid web session + CSRF headers for WSGI tests."""
    await db.ensure_user(int(user_id), first_name)
    token, csrf, _session = await web_auth.create_session(db, int(user_id))
    return {
        "Cookie": f"{web_auth.SESSION_COOKIE}={token}; {web_auth.CSRF_COOKIE}={csrf}",
        web_auth.CSRF_HEADER: csrf,
    }


def create_web_session_headers_sync(
    db_path: Path, user_id: int, first_name: str = "User"
) -> dict[str, str]:
    """Synchronous wrapper for minting web session headers against ``db_path``."""

    async def _mint() -> dict[str, str]:
        db = Database(db_path)
        await db.connect()
        try:
            return await create_web_session_headers(db, user_id, first_name)
        finally:
            await db.close()

    return asyncio.run(_mint())
