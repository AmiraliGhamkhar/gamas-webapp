"""Stdlib WSGI JSON API & static Gamas Web SPA handler for cPanel Passenger.

The routes themselves live in :mod:`gamas.api` (one module per domain, wired
into :data:`gamas.api.routes.ROUTER`); this module composes them into the WSGI
callable and keeps the process-wide settings cache.
"""

from __future__ import annotations

import logging
import mimetypes
import re
from pathlib import Path
from typing import Any, Callable

from . import payment_gateway, web_auth
from .api.context import AppServices, RequestContext
from .api.http import (
    AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE,
    AUTH_OTP_POSTS_PER_IP_PER_MINUTE,
    COMPRESSIBLE_SUFFIXES as _COMPRESSIBLE_SUFFIXES,
    GZIP_MIN_BYTES as _GZIP_MIN_BYTES,
    PAYMENT_POSTS_PER_KEY_PER_MINUTE,
    STREAM_THRESHOLD_BYTES as _STREAM_THRESHOLD_BYTES,
    SlidingWindowLimiter as _SlidingWindowLimiter,
    accepts_gzip as _accepts_gzip,
    decode_path_info as _decode_path_info,
    gzip_bytes as _gzip_bytes,
    parse_byte_range as _parse_byte_range,
    stream_file_range as _stream_file_range,
)
from .api.routes import ROUTER
from .api.security import (
    HSTS_VALUE,
    SPA_CONTENT_SECURITY_POLICY,
    apply_security_headers,
    with_security_headers,
)
from .config import PROJECT_DIR, Settings, from_web_env
from .http_utils import _SECURITY_HEADERS, _json_response

__all__ = [
    "AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE",
    "AUTH_OTP_POSTS_PER_IP_PER_MINUTE",
    "HSTS_VALUE",
    "SPA_CONTENT_SECURITY_POLICY",
    "apply_security_headers",
    "make_wsgi_app",
    "with_security_headers",
]

logger = logging.getLogger(__name__)


# Match paths before authentication so an unknown API path never falls through
# to the SPA and is consistently 404. Keep in sync with the handlers below.
_API_PATHS = ROUTER.literal_paths
_API_PATH_PATTERNS = ROUTER.patterns


def _known_api_path(path: str) -> bool:
    return (
        path in _API_PATHS
        or any(pattern.fullmatch(path) for pattern in _API_PATH_PATTERNS)
    )


# --------------------------------------------------------------- settings cache
_env_settings_cache: tuple[tuple[Any, ...], Settings] | None = None


def _env_file_stamp() -> tuple[Any, ...]:
    """Cheap staleness key for the ``.env`` files ``from_env`` would load."""
    stamp: list[Any] = []
    for candidate in (PROJECT_DIR / ".env", Path.cwd() / ".env"):
        try:
            stat = candidate.stat()
        except OSError:
            stamp.append(None)
        else:
            stamp.append((stat.st_mtime_ns, stat.st_size))
    return tuple(stamp)


def _cached_env_settings() -> Settings:
    """``from_env()`` once per process; re-parsed only when ``.env`` changes.

    Production calls ``make_wsgi_app()`` without explicit settings, and parsing
    ~100 environment variables on every request cost ~0.4 ms for a result that
    only changes when the deployment file changes.
    """
    global _env_settings_cache
    key = _env_file_stamp()
    if _env_settings_cache is not None and _env_settings_cache[0] == key:
        return _env_settings_cache[1]
    settings = from_web_env()
    _env_settings_cache = (key, settings)
    return settings



def make_wsgi_app(
    settings: Settings | None = None,
    *,
    web_dist: Path | None = None,
    miniapp_dist: Path | None = None,
    private_assets_dir: Path | None = None,
    root_spa: bool = False,
    otp_sender: web_auth.OtpSender | None = None,
    gateway: payment_gateway.PaymentGateway | None = None,
) -> Callable:
    """Create a WSGI callable for ``/api/*``, ``/api/v1/*``, and the Gamas Web SPA.

    ``otp_sender`` is the one-time-code delivery channel for web verification
    and recovery. ``None`` defers to :func:`web_auth.otp_sender_from_env`; with
    nothing configured, the dependent flows are refused honestly (``503``)
    instead of pretending a message was sent.
    ``gateway`` is the online payment gateway adapter; ``None`` defers to
    :func:`payment_gateway.payment_gateway_from_env`.
    """
    resolved_dist = web_dist if web_dist is not None else miniapp_dist
    dist_dir = (
        Path(resolved_dist)
        if resolved_dist is not None
        else Path(__file__).resolve().parent.parent / "web" / "dist"
    )
    otp_delivery = (
        otp_sender if otp_sender is not None else web_auth.otp_sender_from_env()
    )
    pay_gateway = (
        gateway
        if gateway is not None
        else payment_gateway.payment_gateway_from_env()
    )
    # Per-app (per-worker) IP budgets for auth & payment POSTs.
    _credential_limiter = _SlidingWindowLimiter(
        AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE, 60.0
    )
    _otp_limiter = _SlidingWindowLimiter(AUTH_OTP_POSTS_PER_IP_PER_MINUTE, 60.0)
    _payment_limiter = _SlidingWindowLimiter(PAYMENT_POSTS_PER_KEY_PER_MINUTE, 60.0)

    services = AppServices(
        settings=settings,
        settings_loader=_cached_env_settings,
        dist_dir=dist_dir,
        root_spa=root_spa,
        private_assets_dir=private_assets_dir,
        otp_sender=otp_delivery,
        gateway=pay_gateway,
        credential_limiter=_credential_limiter,
        otp_limiter=_otp_limiter,
        payment_limiter=_payment_limiter,
    )

    def app(environ: dict[str, Any], start_response: Callable) -> Any:
        path = _decode_path_info(str(environ.get("PATH_INFO", "/") or "/"))
        method = (environ.get("REQUEST_METHOD") or "GET").upper()
        if path.startswith("/api/"):
            ctx = RequestContext(environ, start_response, services, method, path)
            return ROUTER.dispatch(ctx)

        # Keep the legacy /app mount by default. Production may mount the
        # built frontend at the domain root, outside the API namespace.
        if root_spa or path == "/app" or path.startswith("/app/"):
            if method not in {"GET", "HEAD"} or path == "/api" or path.startswith("/api/"):
                return _json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
            rel = path.lstrip("/") if root_spa else path[len("/app"):].lstrip("/")
            parts = rel.split("/") if rel else []
            # Never serve dotfiles, path traversal or Windows-style separators.
            if any(part.startswith(".") for part in parts) or "\\" in rel or "\x00" in rel:
                return _json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
            if dist_dir.is_dir():
                candidate = (
                    (dist_dir / rel).resolve()
                    if rel
                    else (dist_dir / "index.html").resolve()
                )
                spa_fallback = False
                if not candidate.is_relative_to(dist_dir.resolve()):
                    return _json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
                if not candidate.is_file():
                    # A missing *file* request must 404 — a <script> or <img>
                    # request must never receive the HTML shell. Only
                    # extension-less view paths fall back to the SPA entry.
                    if Path(rel).suffix:
                        return _json_response(
                            start_response,
                            "404 Not Found",
                            {"error": "not found"},
                            method=method,
                        )
                    candidate = (dist_dir / "index.html").resolve()
                    spa_fallback = True
                if candidate.is_file():
                    # Only expected frontend file types may be published, even
                    # if a database, log or receipt is accidentally in dist.
                    allowed = {".html", ".js", ".mjs", ".css", ".json", ".webmanifest",
                               ".svg", ".png", ".jpg", ".jpeg", ".webp", ".ico",
                               ".woff", ".woff2", ".ttf", ".txt", ".xml", ".map",
                               # Local TinyASR assets (fetch_tinyasr_assets.py): public
                               # GPL binaries the browser fetches once into OPFS/IndexedDB.
                               ".wasm", ".tzf", ".gz"}
                    if candidate.suffix.lower() not in allowed or (candidate.suffix.lower() == ".txt" and rel != "robots.txt"):
                        return _json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
                    ctype, _ = mimetypes.guess_type(str(candidate))
                    if candidate.suffix.lower() == ".webmanifest":
                        ctype = "application/manifest+json"
                    if not ctype:
                        ctype = {
                            ".js": "text/javascript; charset=utf-8",
                            ".mjs": "text/javascript; charset=utf-8",
                            ".css": "text/css; charset=utf-8",
                            ".html": "text/html; charset=utf-8",
                            ".json": "application/json; charset=utf-8",
                            ".svg": "image/svg+xml",
                            ".png": "image/png",
                            ".jpg": "image/jpeg",
                            ".jpeg": "image/jpeg",
                            ".webp": "image/webp",
                            ".ico": "image/x-icon",
                            ".woff": "font/woff",
                            ".woff2": "font/woff2",
                            ".ttf": "font/ttf",
                            ".map": "application/json; charset=utf-8",
                            ".wasm": "application/wasm",
                            ".tzf": "application/octet-stream",
                            ".gz": "application/gzip",
                        }.get(candidate.suffix.lower())
                    # index.html must be revalidated so deploys take effect;
                    # Vite-hashed assets under /assets/ are immutable.
                    if spa_fallback or candidate.name in {"index.html", "sw.js", "service-worker.js", "manifest.webmanifest"}:
                        cache_control = "no-store"
                    elif rel.startswith("assets/") and re.search(r"-[A-Za-z0-9_-]{8,}\.", candidate.name):
                        cache_control = "public, max-age=31536000, immutable"
                    else:
                        cache_control = "public, max-age=3600"

                    range_header = str(environ.get("HTTP_RANGE") or "").strip()
                    stat = candidate.stat()
                    total_size = stat.st_size
                    # Check byte-range requests before gzip negotiation so
                    # resumable TinyASR model/WASM downloads get honest 206 slices
                    # without buffering 30+ MB in RAM.
                    if range_header:
                        parsed_range = _parse_byte_range(range_header, total_size)
                        if parsed_range == "invalid":
                            start_response(
                                "416 Range Not Satisfiable",
                                [
                                    ("Content-Range", f"bytes */{total_size}"),
                                    ("Accept-Ranges", "bytes"),
                                    ("Content-Length", "0"),
                                    *_SECURITY_HEADERS,
                                ],
                            )
                            return [b""]
                        if isinstance(parsed_range, tuple):
                            start_pos, end_pos = parsed_range
                            slice_len = end_pos - start_pos + 1
                            headers = [
                                ("Content-Type", ctype or "application/octet-stream"),
                                ("Content-Length", str(slice_len)),
                                ("Content-Range", f"bytes {start_pos}-{end_pos}/{total_size}"),
                                ("Accept-Ranges", "bytes"),
                                ("Cache-Control", cache_control),
                                ("Vary", "Accept-Encoding"),
                                *_SECURITY_HEADERS,
                            ]
                            start_response("206 Partial Content", headers)
                            if method == "HEAD":
                                return [b""]
                            return _stream_file_range(candidate, start_pos, slice_len)

                    # Precompressed or on-the-fly gzip for text assets: check
                    # precompressed ``.gz`` sibling BEFORE reading the raw file.
                    encoding: str | None = None
                    serve_path = candidate
                    data: bytes | None = None
                    if _accepts_gzip(str(environ.get("HTTP_ACCEPT_ENCODING") or "")):
                        gz_sibling = candidate.with_name(candidate.name + ".gz")
                        if gz_sibling.is_file() and gz_sibling.resolve().is_relative_to(dist_dir.resolve()):
                            serve_path = gz_sibling
                            total_size = gz_sibling.stat().st_size
                            encoding = "gzip"
                        elif (
                            candidate.suffix.lower() in _COMPRESSIBLE_SUFFIXES
                            and total_size >= _GZIP_MIN_BYTES
                        ):
                            raw_data = candidate.read_bytes()
                            data = _gzip_bytes(
                                raw_data,
                                (str(candidate), stat.st_mtime_ns, stat.st_size),
                            )
                            total_size = len(data)
                            encoding = "gzip"
                    headers = [
                        ("Content-Type", ctype or "application/octet-stream"),
                        ("Content-Length", str(total_size)),
                        ("Accept-Ranges", "bytes"),
                        ("Cache-Control", cache_control),
                        ("Vary", "Accept-Encoding"),
                        *_SECURITY_HEADERS,
                    ]
                    if encoding is not None:
                        headers.append(("Content-Encoding", encoding))
                    start_response("200 OK", headers)
                    if method == "HEAD":
                        return [b""]
                    if data is not None:
                        return [data]
                    if total_size > _STREAM_THRESHOLD_BYTES:
                        return _stream_file_range(serve_path, 0, total_size)
                    return [serve_path.read_bytes()]
            # A deployed Python app without a built frontend should fail clearly,
            # not with a misleading JSON 404 from the API router.
            return _json_response(
                start_response,
                "503 Service Unavailable",
                {
                    "error": "web_not_built",
                    "detail": "web/dist is missing; build Gamas Web and upload web/dist.",
                },
                method=method,
            )

        return _json_response(
            start_response, "404 Not Found", {"error": "not found"}, method=method
        )

    return with_security_headers(app)
