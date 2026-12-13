"""Static Gamas Web SPA serving: the router's fallback for every non-``/api/`` path.

The built frontend is served from the legacy ``/app`` mount by default, or at
the domain root with ``root_spa=True``. Only expected frontend file types are
published, missing *files* are honest 404s (a ``<script>`` must never receive
the HTML shell), byte ranges are answered with streamed ``206`` slices and text
assets are gzip-negotiated (precompressed ``.gz`` sibling first).
"""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path
from typing import Any

from ..http_utils import _SECURITY_HEADERS
from .context import RequestContext
from .http import (
    COMPRESSIBLE_SUFFIXES,
    GZIP_MIN_BYTES,
    STREAM_THRESHOLD_BYTES,
    accepts_gzip,
    gzip_bytes,
    parse_byte_range,
    stream_file_range,
)

#: Only expected frontend file types may be published, even if a database,
#: log or receipt is accidentally in dist.
_ALLOWED_SUFFIXES = frozenset({
    ".html", ".js", ".mjs", ".css", ".json", ".webmanifest",
    ".svg", ".png", ".jpg", ".jpeg", ".webp", ".ico",
    ".woff", ".woff2", ".ttf", ".txt", ".xml", ".map",
    # Local TinyASR assets (fetch_tinyasr_assets.py): public GPL binaries the
    # browser fetches once into OPFS/IndexedDB.
    ".wasm", ".tzf", ".gz",
})
_FALLBACK_CONTENT_TYPES = {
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
}
_REVALIDATED_NAMES = frozenset({"index.html", "sw.js", "service-worker.js", "manifest.webmanifest"})
_HASHED_ASSET_RE = re.compile(r"-[A-Za-z0-9_-]{8,}\.")


def _content_type(candidate: Path) -> str | None:
    ctype, _ = mimetypes.guess_type(str(candidate))
    if candidate.suffix.lower() == ".webmanifest":
        ctype = "application/manifest+json"
    if not ctype:
        ctype = _FALLBACK_CONTENT_TYPES.get(candidate.suffix.lower())
    return ctype


def _cache_control(rel: str, candidate: Path, spa_fallback: bool) -> str:
    """index.html must be revalidated so deploys take effect; hashed assets are immutable."""
    if spa_fallback or candidate.name in _REVALIDATED_NAMES:
        return "no-store"
    if rel.startswith("assets/") and _HASHED_ASSET_RE.search(candidate.name):
        return "public, max-age=31536000, immutable"
    return "public, max-age=3600"


def _resolve_candidate(dist_dir: Path, rel: str) -> tuple[Path, bool] | None:
    """``(file, is_spa_fallback)`` for a request path, or ``None`` for a 404."""
    candidate = (dist_dir / rel).resolve() if rel else (dist_dir / "index.html").resolve()
    if not candidate.is_relative_to(dist_dir.resolve()):
        return None
    if candidate.is_file():
        return candidate, False
    # A missing *file* request must 404; only extension-less view paths fall
    # back to the SPA entry.
    if Path(rel).suffix:
        return None
    return (dist_dir / "index.html").resolve(), True


def _range_response(
    ctx: RequestContext, candidate: Path, range_header: str, total_size: int, ctype: str | None, cache_control: str
) -> Any:
    """A 416/206 answer for a byte-range request, or ``None`` to serve it whole."""
    parsed_range = parse_byte_range(range_header, total_size)
    if parsed_range == "invalid":
        ctx.start_response(
            "416 Range Not Satisfiable",
            [
                ("Content-Range", f"bytes */{total_size}"),
                ("Accept-Ranges", "bytes"),
                ("Content-Length", "0"),
                *_SECURITY_HEADERS,
            ],
        )
        return [b""]
    if not isinstance(parsed_range, tuple):
        return None
    start_pos, end_pos = parsed_range
    slice_len = end_pos - start_pos + 1
    ctx.start_response(
        "206 Partial Content",
        [
            ("Content-Type", ctype or "application/octet-stream"),
            ("Content-Length", str(slice_len)),
            ("Content-Range", f"bytes {start_pos}-{end_pos}/{total_size}"),
            ("Accept-Ranges", "bytes"),
            ("Cache-Control", cache_control),
            ("Vary", "Accept-Encoding"),
            *_SECURITY_HEADERS,
        ],
    )
    if ctx.method == "HEAD":
        return [b""]
    return stream_file_range(candidate, start_pos, slice_len)


def _full_response(
    ctx: RequestContext, dist_dir: Path, candidate: Path, ctype: str | None, cache_control: str
) -> Any:
    """200 with gzip negotiation: a precompressed ``.gz`` sibling is checked first."""
    stat = candidate.stat()
    total_size = stat.st_size
    encoding: str | None = None
    serve_path = candidate
    data: bytes | None = None
    if accepts_gzip(str(ctx.environ.get("HTTP_ACCEPT_ENCODING") or "")):
        gz_sibling = candidate.with_name(candidate.name + ".gz")
        if gz_sibling.is_file() and gz_sibling.resolve().is_relative_to(dist_dir.resolve()):
            serve_path = gz_sibling
            total_size = gz_sibling.stat().st_size
            encoding = "gzip"
        elif candidate.suffix.lower() in COMPRESSIBLE_SUFFIXES and total_size >= GZIP_MIN_BYTES:
            data = gzip_bytes(candidate.read_bytes(), (str(candidate), stat.st_mtime_ns, stat.st_size))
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
    ctx.start_response("200 OK", headers)
    if ctx.method == "HEAD":
        return [b""]
    if data is not None:
        return [data]
    if total_size > STREAM_THRESHOLD_BYTES:
        return stream_file_range(serve_path, 0, total_size)
    return [serve_path.read_bytes()]


def _serve_file(ctx: RequestContext, dist_dir: Path, rel: str) -> Any:
    resolved = _resolve_candidate(dist_dir, rel)
    if resolved is None:
        return ctx.not_found()
    candidate, spa_fallback = resolved
    if not candidate.is_file():
        return None
    suffix = candidate.suffix.lower()
    if suffix not in _ALLOWED_SUFFIXES or (suffix == ".txt" and rel != "robots.txt"):
        return ctx.not_found()
    ctype = _content_type(candidate)
    cache_control = _cache_control(rel, candidate, spa_fallback)
    # Byte ranges are checked before gzip negotiation so resumable TinyASR
    # model/WASM downloads get honest 206 slices without buffering 30+ MB.
    range_header = str(ctx.environ.get("HTTP_RANGE") or "").strip()
    if range_header:
        ranged = _range_response(ctx, candidate, range_header, candidate.stat().st_size, ctype, cache_control)
        if ranged is not None:
            return ranged
    return _full_response(ctx, dist_dir, candidate, ctype, cache_control)


def serve_spa(ctx: RequestContext) -> Any:
    """Serve the SPA mount, or the final JSON 404 for any other path."""
    services = ctx.services
    path = ctx.path
    root_spa = services.root_spa
    if not (root_spa or path == "/app" or path.startswith("/app/")):
        return ctx.not_found()
    if ctx.method not in {"GET", "HEAD"} or path == "/api" or path.startswith("/api/"):
        return ctx.not_found()
    rel = path.lstrip("/") if root_spa else path[len("/app"):].lstrip("/")
    parts = rel.split("/") if rel else []
    # Never serve dotfiles, path traversal or Windows-style separators.
    if any(part.startswith(".") for part in parts) or "\\" in rel or "\x00" in rel:
        return ctx.not_found()
    dist_dir = services.dist_dir
    if dist_dir.is_dir():
        served = _serve_file(ctx, dist_dir, rel)
        if served is not None:
            return served
    # A deployed Python app without a built frontend should fail clearly, not
    # with a misleading JSON 404 from the API router.
    return ctx.json(
        "503 Service Unavailable",
        {
            "error": "web_not_built",
            "detail": "web/dist is missing; build Gamas Web and upload web/dist.",
        },
    )
