"""Small WSGI test client helpers shared by web API integration tests."""

from __future__ import annotations

import io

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
