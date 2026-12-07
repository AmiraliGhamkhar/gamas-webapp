"""Transport-neutral WSGI HTTP response and request parsing helpers."""

from __future__ import annotations

import json
from typing import Any, Callable
from urllib.parse import parse_qs

_SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("Permissions-Policy", "camera=(), geolocation=()"),
)


def _json_response(
    start_response: Callable,
    status: str,
    payload: Any,
    *,
    method: str = "GET",
    extra_headers: list[tuple[str, str]] | None = None,
    cache_control: str = "no-store",
) -> list[bytes]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Cache-Control", cache_control),
        *_SECURITY_HEADERS,
    ]
    if extra_headers:
        headers.extend(extra_headers)
    start_response(status, headers)
    return [b"" if method == "HEAD" else body]


def _query_params(environ: dict[str, Any]) -> dict[str, str]:
    """First value of every query-string parameter (empty for no query)."""
    raw = str(environ.get("QUERY_STRING") or "")
    if not raw:
        return {}
    return {key: values[0] for key, values in parse_qs(raw).items() if values}


def _paging(
    params: dict[str, str], *, default: int = 50, maximum: int = 200
) -> tuple[int, int]:
    """Clamped ``(limit, offset)`` from the query string; never raises."""
    try:
        limit = int(params.get("limit", default))
    except (TypeError, ValueError):
        limit = default
    try:
        offset = int(params.get("offset", 0))
    except (TypeError, ValueError):
        offset = 0
    return max(1, min(maximum, limit)), max(0, offset)


def _read_json_body(environ: dict[str, Any]) -> dict[str, Any]:
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    if length <= 0 or length > 1_048_576:
        return {}
    raw = environ["wsgi.input"].read(length)
    try:
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}
