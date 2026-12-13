"""Request/response primitives shared by every ``gamas.api`` handler.

Pure helpers only: cookies, CSRF, per-IP budgets, byte ranges, gzip and small
response builders. Nothing here touches the database or knows about routes.
"""

from __future__ import annotations

import gzip
import hmac
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any, Callable

from .. import payment_gateway, web_auth
from ..http_utils import _SECURITY_HEADERS

NOT_FOUND: dict[str, str] = {"error": "not found"}
MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

_INT64_MIN = -(1 << 63)
_INT64_MAX = (1 << 63) - 1
STREAM_CHUNK_BYTES = 65_536
STREAM_THRESHOLD_BYTES = 262_144
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def safe_int64(raw: str) -> int | None:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value < _INT64_MIN or value > _INT64_MAX:
        return None
    return value


def safe_filename(name: str) -> str:
    """A download name that can never break the header or the path."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", name or "").strip("._")
    return cleaned or "file"


def decode_path_info(raw: str) -> str:
    """Decode PEP 3333 latin-1-wrapped UTF-8 PATH_INFO (keeps plain Unicode intact)."""
    if not raw or raw.isascii():
        return raw or "/"
    try:
        raw_bytes = raw.encode("latin-1")
    except UnicodeEncodeError:
        # Caller (e.g. direct WSGI test harness) already passed decoded Unicode.
        return raw
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return raw


# ------------------------------------------------------------------ ranges
def parse_byte_range(header: str, total: int) -> tuple[int, int] | str | None:
    """Parse one HTTP ``Range: bytes=...`` header.

    Returns ``(start, end)`` (inclusive), ``"invalid"`` when the range cannot
    be satisfied (416), or ``None`` when no single byte range was requested.
    """
    spec = header.strip()
    if not spec or "," in spec:
        return None
    match = _RANGE_RE.fullmatch(spec)
    if match is None:
        return None
    if total <= 0:
        return "invalid"
    start_s, end_s = match.group(1), match.group(2)
    if not start_s and not end_s:
        return "invalid"
    if not start_s:
        suffix = int(end_s)
        if suffix <= 0:
            return "invalid"
        return max(0, total - suffix), total - 1
    start = int(start_s)
    if start >= total:
        return "invalid"
    end = total - 1 if not end_s else min(int(end_s), total - 1)
    if end < start:
        return "invalid"
    return start, end


def stream_file_range(path: Path, start: int, length: int) -> Any:
    """Yield *length* bytes from *path* starting at *start* in bounded chunks."""
    with path.open("rb") as handle:
        if start:
            handle.seek(start)
        remaining = length
        while remaining > 0:
            chunk = handle.read(min(STREAM_CHUNK_BYTES, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


# ---------------------------------------------------------------- responses
def redirect_response(start_response: Callable, location: str) -> list[bytes]:
    headers = [
        ("Location", location),
        ("Content-Type", "text/plain; charset=utf-8"),
        ("Content-Length", "0"),
        ("Cache-Control", "no-store"),
        *_SECURITY_HEADERS,
    ]
    start_response("303 See Other", headers)
    return [b""]


def public_origin(environ: dict[str, Any]) -> str:
    configured = payment_gateway.payment_callback_base_url()
    if configured:
        return configured
    forwarded_proto = str(environ.get("HTTP_X_FORWARDED_PROTO") or "").split(",")[0].strip().lower()
    scheme = forwarded_proto if forwarded_proto in {"http", "https"} else str(environ.get("wsgi.url_scheme") or "http")
    host = str(environ.get("HTTP_HOST") or "").strip()
    if not host or any(ch in host for ch in "/\\ \r\n\t@"):
        server_name = str(environ.get("SERVER_NAME") or "localhost")
        server_port = str(environ.get("SERVER_PORT") or "")
        host = f"{server_name}:{server_port}" if server_port and server_port not in {"80", "443"} else server_name
    return f"{scheme}://{host}"


# ------------------------------------------------------------------ cookies
def request_cookies(environ: dict[str, Any]) -> SimpleCookie:
    jar: SimpleCookie = SimpleCookie()
    try:
        jar.load(str(environ.get("HTTP_COOKIE") or ""))
    except Exception:  # noqa: BLE001 - a malformed Cookie header is just empty
        jar = SimpleCookie()
    return jar


def cookie_value(environ: dict[str, Any], name: str) -> str:
    morsel = request_cookies(environ).get(name)
    return morsel.value if morsel is not None else ""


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


def csrf_cookie(environ: dict[str, Any], token: str) -> tuple[str, str]:
    """The readable CSRF cookie, valid for a full session lifetime."""
    return set_cookie(
        environ,
        web_auth.CSRF_COOKIE,
        token,
        http_only=False,
        max_age=web_auth.SESSION_TTL_DAYS * 86_400,
    )


def clear_session_cookie(environ: dict[str, Any]) -> tuple[str, str]:
    return set_cookie(environ, web_auth.SESSION_COOKIE, "", http_only=True, max_age=0)


def session_cookies(
    environ: dict[str, Any], cookie_token: str, csrf_token: str
) -> list[tuple[str, str]]:
    max_age = web_auth.SESSION_TTL_DAYS * 86_400
    return [
        set_cookie(environ, web_auth.SESSION_COOKIE, cookie_token, http_only=True, max_age=max_age),
        set_cookie(environ, web_auth.CSRF_COOKIE, csrf_token, http_only=False, max_age=max_age),
    ]


def csrf_error(
    environ: dict[str, Any], session: web_auth.Session | None
) -> str | None:
    """Double-submit CSRF check for state-changing browser requests.

    The ``X-CSRF-Token`` header must equal the readable ``gamas_csrf`` cookie
    and hash to the authenticated session's stored ``csrf_hash``.
    """
    token = str(environ.get("HTTP_X_CSRF_TOKEN") or "")
    cookie = cookie_value(environ, web_auth.CSRF_COOKIE)
    if not token or not cookie or not hmac.compare_digest(token, cookie):
        return "csrf"
    if session is not None and not hmac.compare_digest(
        web_auth.token_digest(token), session.csrf_hash
    ):
        return "csrf"
    return None


# ------------------------------------------------------------- rate limits
#: Per-IP sliding-window budgets for auth POSTs. The persistent per-account
#: protections in :mod:`gamas.web_auth` are the durable defense; these
#: bound credential probing and OTP email floods from one client.
AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE = 30
AUTH_OTP_POSTS_PER_IP_PER_MINUTE = 20
PAYMENT_POSTS_PER_KEY_PER_MINUTE = 20


class SlidingWindowLimiter:
    """Best-effort, in-memory per-key request budget (monotonic clock).

    One instance lives inside each WSGI app, so it is scoped to a worker
    process: a multi-process deployment gets the budget per process. Keys are
    pruned once they go idle, so an open proxy range cannot grow it forever.
    """

    def __init__(self, limit: int, window_seconds: float) -> None:
        self._limit = int(limit)
        self._window = float(window_seconds)
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self._window:
                hits.popleft()
            if len(self._hits) > 1024:
                for stale in [
                    k
                    for k, v in self._hits.items()
                    if k != key and (not v or now - v[-1] >= self._window)
                ]:
                    del self._hits[stale]
            if len(hits) >= self._limit:
                return False
            hits.append(now)
            return True


# --------------------------------------------------------------------- gzip
COMPRESSIBLE_SUFFIXES = {
    ".js",
    ".mjs",
    ".css",
    ".html",
    ".json",
    ".map",
    ".svg",
    ".txt",
    ".xml",
}
GZIP_MIN_BYTES = 1024
_GZIP_CACHE_MAX = 32
_gzip_cache: dict[tuple[str, int, int], bytes] = {}


def accepts_gzip(accept_encoding: str) -> bool:
    """True when the client explicitly allows ``gzip`` (q>0)."""
    for part in accept_encoding.lower().split(","):
        token, _, params = part.strip().partition(";")
        if token != "gzip":
            continue
        for param in params.split(";"):
            key, _, value = param.partition("=")
            if key.strip() == "q":
                try:
                    return float(value.strip() or "1") > 0
                except ValueError:
                    return True
        return True
    return False


def gzip_bytes(data: bytes, cache_key: tuple[str, int, int]) -> bytes:
    """Compress once per (file, mtime, size); the dist is immutable per deploy."""
    cached = _gzip_cache.get(cache_key)
    if cached is not None:
        return cached
    compressed = gzip.compress(data, compresslevel=6)
    if len(_gzip_cache) >= _GZIP_CACHE_MAX:
        _gzip_cache.clear()
    _gzip_cache[cache_key] = compressed
    return compressed
