"""Static SPA serving: dotfile/traversal guard, byte ranges, gzip, cache rules.

Extracted from the historical app so the composition root only orders this
last — a request that never matched an API route lands here or returns 404.
"""

from __future__ import annotations

import gzip
import html
import mimetypes
import re
from pathlib import Path
from typing import Any, Callable, cast

from gamas.http.wsgi import SECURITY_HEADERS, json_response

_STREAM_CHUNK_BYTES = 65_536
_STREAM_THRESHOLD_BYTES = 262_144
_GZIP_MIN_BYTES = 1024
_GZIP_CACHE_MAX = 32
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")

_COMPRESSIBLE_SUFFIXES = {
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

_MIME_TYPES = {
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

_ALLOWED_SUFFIXES = {
    ".html", ".js", ".mjs", ".css", ".json", ".webmanifest",
    ".svg", ".png", ".jpg", ".jpeg", ".webp", ".ico",
    ".woff", ".woff2", ".ttf", ".txt", ".xml", ".map",
    # Local TinyASR assets (fetch_tinyasr_assets.py): public GPL binaries the
    # browser fetches once into OPFS/IndexedDB.
    ".wasm", ".tzf", ".gz",
}

_CACHE_NAMES = {"index.html", "sw.js", "service-worker.js", "manifest.webmanifest"}


def _accepts_gzip(accept_encoding: str) -> bool:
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


def _gzip_bytes(data: bytes, cache_key: tuple[str, int, int], cache: dict[tuple[str, int, int], bytes]) -> bytes:
    """Compress once per (file, mtime, size); the dist is immutable per deploy."""
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    compressed = gzip.compress(data, compresslevel=6)
    if len(cache) >= _GZIP_CACHE_MAX:
        cache.clear()
    cache[cache_key] = compressed
    return compressed


def _parse_byte_range(header: str, total: int) -> tuple[int, int] | str | None:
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


def _stream_file_range(path: Path, start: int, length: int) -> Any:
    """Yield *length* bytes from *path* starting at *start* in bounded chunks."""
    with path.open("rb") as handle:
        if start:
            handle.seek(start)
        remaining = length
        while remaining > 0:
            chunk = handle.read(min(_STREAM_CHUNK_BYTES, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _content_type_for(candidate: Path) -> str | None:
    ctype, _ = mimetypes.guess_type(str(candidate))
    if candidate.suffix.lower() == ".webmanifest":
        ctype = "application/manifest+json"
    if not ctype:
        ctype = _MIME_TYPES.get(candidate.suffix.lower())
    return ctype


def _cache_control_for(candidate: Path, rel: str, spa_fallback: bool) -> str:
    # index.html must be revalidated so deploys take effect; Vite-hashed
    # assets under /assets/ are immutable.
    if spa_fallback or candidate.name in _CACHE_NAMES:
        return "no-store"
    if rel.startswith("assets/") and re.search(r"-[A-Za-z0-9_-]{8,}\.", candidate.name):
        return "public, max-age=31536000, immutable"
    return "public, max-age=3600"


def _range_response(
    candidate: Path,
    range_header: str,
    ctype: str | None,
    total_size: int,
    cache_control: str,
    method: str,
    start_response: Callable,
) -> Any:
    parsed_range = _parse_byte_range(range_header, total_size)
    if parsed_range == "invalid":
        start_response(
            "416 Range Not Satisfiable",
            [
                ("Content-Range", f"bytes */{total_size}"),
                ("Accept-Ranges", "bytes"),
                ("Content-Length", "0"),
                *SECURITY_HEADERS,
            ],
        )
        return [b""]
    if not isinstance(parsed_range, tuple):
        return None
    start_pos, end_pos = parsed_range
    slice_len = end_pos - start_pos + 1
    headers = [
        ("Content-Type", ctype or "application/octet-stream"),
        ("Content-Length", str(slice_len)),
        ("Content-Range", f"bytes {start_pos}-{end_pos}/{total_size}"),
        ("Accept-Ranges", "bytes"),
        ("Cache-Control", cache_control),
        ("Vary", "Accept-Encoding"),
        *SECURITY_HEADERS,
    ]
    start_response("206 Partial Content", headers)
    if method == "HEAD":
        return [b""]
    return _stream_file_range(candidate, start_pos, slice_len)


def _gzip_payload(
    candidate: Path,
    total_size: int,
    stat: Any,
    environ: dict[str, Any],
    dist_dir: Path,
    cache: dict[tuple[str, int, int], bytes],
) -> tuple[str | None, Path, bytes | None, int]:
    """Return ``(encoding, serve_path, data, total_size)`` after gzip negotiation."""
    if not _accepts_gzip(str(environ.get("HTTP_ACCEPT_ENCODING") or "")):
        return None, candidate, None, total_size
    gz_sibling = candidate.with_name(candidate.name + ".gz")
    if gz_sibling.is_file() and gz_sibling.resolve().is_relative_to(dist_dir.resolve()):
        return "gzip", gz_sibling, None, gz_sibling.stat().st_size
    if candidate.suffix.lower() in _COMPRESSIBLE_SUFFIXES and total_size >= _GZIP_MIN_BYTES:
        raw_data = candidate.read_bytes()
        data = _gzip_bytes(raw_data, (str(candidate), stat.st_mtime_ns, stat.st_size), cache)
        return "gzip", candidate, data, len(data)
    return None, candidate, None, total_size


def _serve_candidate(
    candidate: Path,
    rel: str,
    spa_fallback: bool,
    environ: dict[str, Any],
    method: str,
    dist_dir: Path,
    cache: dict[tuple[str, int, int], bytes],
    start_response: Callable,
) -> Any:
    if (
        candidate.suffix.lower() not in _ALLOWED_SUFFIXES
        or (candidate.suffix.lower() == ".txt" and rel != "robots.txt")
    ):
        return json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
    ctype = _content_type_for(candidate)
    cache_control = _cache_control_for(candidate, rel, spa_fallback)

    stat = candidate.stat()
    total_size = stat.st_size
    # Check byte-range requests before gzip negotiation so resumable
    # TinyASR model/WASM downloads get honest 206 slices without buffering
    # 30+ MB in RAM.
    range_header = str(environ.get("HTTP_RANGE") or "").strip()
    if range_header:
        response = _range_response(
            candidate, range_header, ctype, total_size, cache_control, method, start_response
        )
        if response is not None:
            return response

    encoding, serve_path, data, total_size = _gzip_payload(
        candidate, total_size, stat, environ, dist_dir, cache
    )
    headers = [
        ("Content-Type", ctype or "application/octet-stream"),
        ("Content-Length", str(total_size)),
        ("Accept-Ranges", "bytes"),
        ("Cache-Control", cache_control),
        ("Vary", "Accept-Encoding"),
        *SECURITY_HEADERS,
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


_BLOG_SLUG_RE = re.compile(r"^blog/([0-9a-z\u0600-\u06ff]+(?:-[0-9a-z\u0600-\u06ff]+)*)$")

_STATIC_ROUTE_META: dict[str, tuple[str, str]] = {
    "features": (
        "امکانات گاماس — تبدیل کلاس و جزوه به یادگیری فعال",
        "آشنایی با تبدیل صدا، اسلاید و PDF به جزوهٔ ساختاریافته، آزمون مرور و کارت‌های یادگیری در گاماس.",
    ),
    "pricing": (
        "تعرفه‌ها و بسته‌های اعتبار گاماس",
        "مشاهدهٔ بسته‌های اعتبار گاماس برای تولید جزوهٔ منبع‌دار و پردازش فایل‌های درسی بدون انقضا.",
    ),
    "faq": (
        "پرسش‌های متداول — گاماس",
        "پاسخ به پرسش‌های رایج دربارهٔ نحوهٔ کار گاماس، حریم خصوصی، اعتبار و خروجی جزوه‌ها.",
    ),
    "blog": (
        "وبلاگ گاماس — یادداشت‌های مطالعه و یادگیری علمی",
        "مقالات و راهنماهای کاربردی دربارهٔ جزوه‌نویسی، یادگیری فعال و استفاده از ابزارهای مطالعه.",
    ),
    "transcribe": (
        "تبدیل گفتار به متن آفلاین در مرورگر — گاماس",
        "تبدیل صدای کلاس و یادداشت‌های صوتی به متن فارسی به صورت محلی و آفلاین در مرورگر شما.",
    ),
}

_TITLE_TAG_RE = re.compile(r"<title>.*?</title>", re.IGNORECASE | re.DOTALL)
_META_DESC_RE = re.compile(
    r'<meta\s+name="description"\s+content="[^"]*"\s*/?>', re.IGNORECASE
)
_OG_TITLE_RE = re.compile(
    r'<meta\s+property="og:title"\s+content="[^"]*"\s*/?>', re.IGNORECASE
)
_OG_DESC_RE = re.compile(
    r'<meta\s+property="og:description"\s+content="[^"]*"\s*/?>', re.IGNORECASE
)
_OG_TYPE_RE = re.compile(
    r'<meta\s+property="og:type"\s+content="[^"]*"\s*/?>', re.IGNORECASE
)


def _resolve_route_meta(rel: str, deps: Any) -> tuple[str, str, str] | None:
    """Return ``(title, description, og_type)`` for public SEO routes, else ``None``."""
    clean = rel.strip("/")
    if clean in _STATIC_ROUTE_META:
        title, desc = _STATIC_ROUTE_META[clean]
        return title, desc, "website"
    match = _BLOG_SLUG_RE.fullmatch(clean)
    if match is None:
        return None
    slug = match.group(1)
    if len(slug) > 160 or not hasattr(deps, "run_db_read"):
        return None
    try:
        article = deps.run_db_read(lambda db: db.blog.published_by_slug(slug))
    except Exception:  # noqa: BLE001 — SEO enrichment must never break SPA delivery
        return None
    if not isinstance(article, dict):
        return None
    title = str(article.get("meta_title") or article.get("title") or "").strip()
    desc = str(
        article.get("meta_description") or article.get("summary") or article.get("excerpt") or ""
    ).strip()
    if not title:
        return None
    full_title = f"{title} — وبلاگ گاماس"
    return full_title, desc or "مقاله‌ای در وبلاگ گاماس، فضای کار مطالعه.", "article"


def _inject_seo_meta(raw_html: bytes, title: str, description: str, og_type: str) -> bytes:
    """Inject escaped title/description/OG tags into ``index.html`` without touching CSP."""
    try:
        text = raw_html.decode("utf-8")
    except UnicodeDecodeError:
        return raw_html
    safe_title = html.escape(title, quote=True)
    safe_desc = html.escape(description, quote=True)
    safe_type = html.escape(og_type, quote=True)
    text = _TITLE_TAG_RE.sub(lambda _m: f"<title>{safe_title}</title>", text, count=1)
    text = _META_DESC_RE.sub(
        lambda _m: f'<meta name="description" content="{safe_desc}" />', text, count=1
    )
    text = _OG_TITLE_RE.sub(
        lambda _m: f'<meta property="og:title" content="{safe_title}" />', text, count=1
    )
    text = _OG_DESC_RE.sub(
        lambda _m: f'<meta property="og:description" content="{safe_desc}" />', text, count=1
    )
    text = _OG_TYPE_RE.sub(
        lambda _m: f'<meta property="og:type" content="{safe_type}" />', text, count=1
    )
    return text.encode("utf-8")


def _serve_html_bytes(
    html_bytes: bytes,
    environ: dict[str, Any],
    method: str,
    start_response: Callable,
) -> list[bytes]:
    encoding: str | None = None
    body = html_bytes
    if _accepts_gzip(str(environ.get("HTTP_ACCEPT_ENCODING") or "")) and len(body) >= _GZIP_MIN_BYTES:
        body = gzip.compress(body, compresslevel=6)
        encoding = "gzip"
    headers = [
        ("Content-Type", "text/html; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
        ("Vary", "Accept-Encoding"),
        *SECURITY_HEADERS,
    ]
    if encoding is not None:
        headers.append(("Content-Encoding", encoding))
    start_response("200 OK", headers)
    return [b"" if method == "HEAD" else body]

def serve_spa(ctx: Any, start_response: Callable, deps: Any) -> list[bytes]:
    """Serve the SPA shell and its static assets; never serves API paths.

    Returns a ready response for every request that reaches it (404/503 included).
    """
    path = ctx.path
    method = ctx.method
    environ = ctx.environ
    dist_dir = deps.web_dist
    root_spa = deps.root_spa

    # Keep the legacy /app mount by default. Production may mount the
    # built frontend at the domain root, outside the API namespace.
    if not (root_spa or path == "/app" or path.startswith("/app/")):
        return json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
    if method not in {"GET", "HEAD"} or path == "/api" or path.startswith("/api/"):
        return json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
    rel = path.lstrip("/") if root_spa else path[len("/app"):].lstrip("/")
    parts = rel.split("/") if rel else []
    # Never serve dotfiles, path traversal or Windows-style separators.
    if any(part.startswith(".") for part in parts) or "\\" in rel or "\x00" in rel:
        return json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)

    if not dist_dir.is_dir():
        # A deployed Python app without a built frontend must fail clearly,
        # not with a misleading JSON 404 from the API router.
        return json_response(
            start_response,
            "503 Service Unavailable",
            {
                "error": "web_not_built",
                "detail": "web/dist is missing; build Gamas Web and upload web/dist.",
            },
            method=method,
        )

    candidate = (
        (dist_dir / rel).resolve() if rel else (dist_dir / "index.html").resolve()
    )
    if not candidate.is_relative_to(dist_dir.resolve()):
        return json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)

    spa_fallback = False
    if not candidate.is_file():
        # A missing *file* request must 404 — a <script> or <img> request must
        # never receive the HTML shell. Only extension-less view paths fall back.
        if Path(rel).suffix:
            return json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
        candidate = (dist_dir / "index.html").resolve()
        spa_fallback = True

    if not candidate.is_file():
        # A deployed Python app without a built frontend must fail clearly,
        # not with a misleading JSON 404 from the API router.
        return json_response(
            start_response,
            "503 Service Unavailable",
            {
                "error": "web_not_built",
                "detail": "web/dist is missing; build Gamas Web and upload web/dist.",
            },
            method=method,
        )

    if spa_fallback and candidate.name == "index.html":
        meta = _resolve_route_meta(rel, deps)
        if meta is not None:
            injected = _inject_seo_meta(candidate.read_bytes(), *meta)
            return _serve_html_bytes(injected, environ, method, start_response)

    return cast(
        "list[bytes]",
        _serve_candidate(
            candidate, rel, spa_fallback, environ, method, dist_dir, deps.gzip_cache, start_response
        ),
    )
