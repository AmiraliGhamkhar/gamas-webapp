"""Request context and response helpers for the route layer.

A :class:`RequestContext` is built once per request and threaded through the
pipeline; no handler reads a module global. The response helpers are thin
wrappers around :mod:`gamas.http.wsgi` so the surface keeps a single JSON
protocol.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from typing import Any, Callable

from gamas.http.wsgi import SECURITY_HEADERS, json_response, query_params, read_json_body


def request_cookies(environ: dict[str, Any]) -> SimpleCookie:
    """Parse the Cookie header; a malformed header behaves as empty."""
    jar: SimpleCookie = SimpleCookie()
    try:
        jar.load(str(environ.get("HTTP_COOKIE") or ""))
    except Exception:  # noqa: BLE001 - a malformed Cookie header is just empty
        jar = SimpleCookie()
    return jar


def cookie_value(environ: dict[str, Any], name: str) -> str:
    morsel = request_cookies(environ).get(name)
    return morsel.value if morsel is not None else ""


def decode_path_info(raw: str) -> str:
    """Decode PEP 3333 latin-1-wrapped UTF-8 PATH_INFO (keeps plain Unicode intact)."""
    if not raw or raw.isascii():
        return raw or "/"
    try:
        raw_bytes = raw.encode("latin-1")
    except UnicodeEncodeError:
        return raw
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return raw


def session_cookie_flags(environ: dict[str, Any]) -> tuple[bool, str]:
    """``(secure, samesite)`` for cookies on this request's scheme."""
    forwarded = str(environ.get("HTTP_X_FORWARDED_PROTO") or "").split(",")[0]
    secure = (
        forwarded.strip().lower() == "https"
        or environ.get("wsgi.url_scheme") == "https"
    )
    return secure, "Lax"


def set_cookie(
    environ: dict[str, Any],
    name: str,
    value: str,
    *,
    http_only: bool,
    max_age: int | None,
) -> tuple[str, str]:
    secure, samesite = session_cookie_flags(environ)
    parts = [f"{name}={value}", "Path=/", f"SameSite={samesite}"]
    if http_only:
        parts.append("HttpOnly")
    if secure:
        parts.append("Secure")
    if max_age is not None:
        parts.append(f"Max-Age={max_age}")
    return ("Set-Cookie", "; ".join(parts))


@dataclass(frozen=True)
class RequestContext:
    """Everything a handler is allowed to know about one inbound request."""

    environ: dict[str, Any]
    method: str
    path: str
    params: dict[str, str] = field(default_factory=dict)
    session: Any = None  # web_auth.Session | None (set by the pipeline for private routes)
    user_id: int | None = None

    @classmethod
    def from_environ(cls, environ: dict[str, Any]) -> "RequestContext":
        raw = str(environ.get("PATH_INFO", "/") or "/")
        method = (environ.get("REQUEST_METHOD") or "GET").upper()
        return cls(
            environ=environ,
            method=method,
            path=decode_path_info(raw),
        )

    @property
    def query(self) -> dict[str, str]:
        return query_params(self.environ)

    _body_cache: dict[str, Any] | None = None

    @property
    def body(self) -> dict[str, Any]:
        # The WSGI body stream is consumed by the first read, so the parsed
        # body must be memoized for every subsequent access in the request.
        cached = self._body_cache
        if cached is None:
            cached = read_json_body(self.environ)
            object.__setattr__(self, "_body_cache", cached)
        return cached

    @property
    def client_ip(self) -> str:
        return str(self.environ.get("REMOTE_ADDR") or "")

    def param(self, name: str) -> str:
        return self.params.get(name, "")

    def cookie(self, name: str) -> str:
        return cookie_value(self.environ, name)

    def with_params(self, params: dict[str, str]) -> "RequestContext":
        from dataclasses import replace

        return replace(self, params=params)

    def with_session(self, session: Any) -> "RequestContext":
        from dataclasses import replace

        return replace(self, session=session, user_id=getattr(session, "user_id", None))


def redirect_response(
    start_response: Callable, location: str
) -> list[bytes]:
    """A 303 with the security headers, used for the payment callback."""
    start_response(
        "303 See Other",
        [
            ("Location", location),
            ("Content-Type", "text/plain; charset=utf-8"),
            ("Content-Length", "0"),
            ("Cache-Control", "no-store"),
            *SECURITY_HEADERS,
        ],
    )
    return [b""]


def error_response(
    start_response: Callable,
    status: str,
    error: str,
    *,
    method: str = "GET",
    extra_headers: list[tuple[str, str]] | None = None,
) -> list[bytes]:
    """The canonical error-to-JSON mapping used across every handler."""
    return json_response(
        start_response,
        status,
        {"error": error},
        method=method,
        extra_headers=extra_headers,
    )


def not_found(start_response: Callable, *, method: str = "GET") -> list[bytes]:
    return error_response(start_response, "404 Not Found", "not found", method=method)
