"""Stdlib WSGI JSON API & static Mini App handler for cPanel Passenger."""

from __future__ import annotations

import asyncio
import gzip
import hmac
import json
import logging
import mimetypes
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, quote, urlencode

from . import payment_gateway, web_rbac, web_auth
from .config import PROJECT_DIR, Settings, from_env
from .db import Database
from .db_broker import db_reuse_enabled, get_broker
from .db_core import InsufficientBalanceError, OpenPaymentError, UserBannedError
from .db_jobs import (
    ACTIVE_DURABLE_STATUSES,
    JobNotFoundError,
    JobQueueError,
    QueueCapacityError,
)
from .job_service import JobSubmissionService, booklet_price_seconds
from .metrics import METRICS
from .explore_recommender import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    recommend_explore_page,
)
from .explore_sources import row_source_payload
from .rewards import REWARD_CATALOG as _REWARD_CATALOG
from .study_storage import resolve_private_asset
from .telegram_auth import InitDataError, validate_init_data

logger = logging.getLogger(__name__)

_PACK_RE = re.compile(r"^/api/packs/(\d+)$")
_ASSET_DL_RE = re.compile(r"^/api/assets/(\d+)/download$")

_V1_LIB_PACK_RE = re.compile(r"^/api/v1/library/(\d+)$")
_V1_LIB_ASSETS_RE = re.compile(r"^/api/v1/library/(\d+)/assets$")
_V1_LIB_DL_RE = re.compile(r"^/api/v1/library/(\d+)/download/(\d+)$")
_V1_REVIEW_Q_RE = re.compile(r"^/api/v1/review/questions/(\d+)$")
_V1_JOB_ACTION_RE = re.compile(r"^/api/v1/jobs/([A-Za-z0-9-]{1,64})/(cancel|retry)$")
_V1_JOB_RE = re.compile(r"^/api/v1/jobs/([A-Za-z0-9-]{1,64})$")
_V1_PAYMENT_ITEM_RE = re.compile(r"^/api/v1/me/payments/(\d+)$")
_V1_PAYMENT_ACTION_RE = re.compile(r"^/api/v1/me/payments/(\d+)/(cancel|verify)$")

# Match paths before authentication so an unknown API path never falls through
# to the SPA and is consistently 404. Keep in sync with the handlers below.
_API_PATHS = frozenset({
    "/api/health", "/api/v1/health", "/api/v1/healthz", "/api/me", "/api/v1/me",
    "/api/v1/me/subscription", "/api/v1/me/plan", "/api/v1/plans",
    "/api/v1/me/credits", "/api/v1/me/referrals", "/api/v1/me/payments",
    "/api/v1/me/credits/events", "/api/v1/payments/callback",
    "/api/v1/jobs", "/api/v1/jobs/cancel",
    "/api/packs", "/api/v1/library", "/api/v1/review/groups",
    "/api/v1/review/questions", "/api/v1/review/answers", "/api/v1/review/share",
    "/api/v1/explore/feed", "/api/v1/explore/impressions",
    "/api/v1/explore/engagement", "/api/v1/explore/answers",
    "/api/v1/rewards/balance", "/api/v1/rewards/catalog", "/api/v1/rewards/redeem",
    "/api/v1/blog",
    "/api/v1/auth/session", "/api/v1/auth/register", "/api/v1/auth/login",
    "/api/v1/auth/logout", "/api/v1/auth/password/recovery",
    "/api/v1/auth/password/recovery/verify", "/api/v1/auth/password/reset",
    "/api/v1/auth/password/change", "/api/v1/auth/verify/email",
    "/api/v1/auth/verify/email/resend",
})
_API_PATH_PATTERNS = (_PACK_RE, _ASSET_DL_RE, _V1_LIB_PACK_RE, _V1_LIB_ASSETS_RE,
                      _V1_LIB_DL_RE, _V1_REVIEW_Q_RE, _V1_JOB_RE, _V1_JOB_ACTION_RE,
                      _V1_PAYMENT_ITEM_RE, _V1_PAYMENT_ACTION_RE)


def _known_api_path(path: str) -> bool:
    return (
        path in _API_PATHS
        or any(pattern.fullmatch(path) for pattern in _API_PATH_PATTERNS)
        or path.startswith("/api/v1/blog/")
        # The administrative dispatcher answers every /api/v1/admin/* subpath
        # itself (404 for unknown ones), so the whole prefix is a known API
        # path and never falls through to the SPA.
        or path.startswith("/api/v1/admin/")
    )


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _job_payload(record: Any) -> dict[str, Any]:
    """Client-safe projection of a durable job (no payload internals, no ids).

    The stored payload may contain inline document text, so only the fields a
    UI needs are exposed. Billing state is included because it is what makes a
    charge explainable to its owner.
    """
    from .job_service import can_retry_booklet

    result = record.parsed_result_reference() if record.status == "completed" else None
    # Whitelist Web navigation references; never return provider/path internals.
    result = ({k: result[k] for k in ("pack_id", "asset_ids", "submission_id", "title")
               if k in result} if isinstance(result, dict) else None)
    return {
        "result_reference": result,
        "can_retry": can_retry_booklet(record),
        "started_at": record.started_at,
        "job_id": record.job_id,
        "job_type": record.job_type,
        "status": record.status,
        "stage": record.stage,
        "progress": int(record.progress),
        "progress_message": record.progress_message,
        "attempts": int(record.attempts),
        "max_attempts": int(record.max_attempts),
        "error_code": record.error_code,
        "safe_error_message": record.safe_error_message,
        "submission_id": record.submission_id,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
        "finished_at": record.finished_at,
        "reserved_seconds": int(record.reserved_seconds or 0),
        "billing_status": record.billing_status,
    }


def _sanitize_asset(asset: dict[str, Any]) -> dict[str, Any]:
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


def _sanitize_payment(row: dict[str, Any]) -> dict[str, Any]:
    """Client-safe payment record; callback tokens and raw hashes stay server-only."""
    raw_amount = row.get("amount_toman")
    if raw_amount is None:
        raw_amount = row.get("purchased_price")
    return {
        "payment_id": int(row["payment_id"]),
        "plan_code": str(row["plan_code"]),
        "status": str(row["status"]),
        "created_at": row["created_at"],
        "amount_toman": int(raw_amount or 0),
        "purchased_seconds": row.get("purchased_seconds"),
        "purchased_validity_days": row.get("purchased_validity_days"),
        "payment_channel": str(row.get("payment_channel") or "manual"),
        "gateway_provider": row.get("gateway_provider"),
        "gateway_ref_id": row.get("gateway_ref_id"),
        "verified_at": row.get("verified_at"),
        "expires_at": row.get("expires_at"),
        "can_cancel": (
            str(row.get("payment_channel") or "manual") == "gateway"
            and str(row.get("status")) in {"pending", "processing"}
        ),
        "can_verify": (
            str(row.get("payment_channel") or "manual") == "gateway"
            and str(row.get("status")) in {"processing", "verification_failed"}
            and bool(row.get("gateway_authority"))
        ),
    }


_SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("Permissions-Policy", "camera=(), geolocation=()"),
)
_INT64_MIN = -(1 << 63)
_INT64_MAX = (1 << 63) - 1
_STREAM_CHUNK_BYTES = 65_536
_STREAM_THRESHOLD_BYTES = 262_144
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _safe_int64(raw: str) -> int | None:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value < _INT64_MIN or value > _INT64_MAX:
        return None
    return value


def _decode_path_info(raw: str) -> str:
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


def _redirect_response(start_response: Callable, location: str) -> list[bytes]:
    headers = [
        ("Location", location),
        ("Content-Type", "text/plain; charset=utf-8"),
        ("Content-Length", "0"),
        ("Cache-Control", "no-store"),
        *_SECURITY_HEADERS,
    ]
    start_response("303 See Other", headers)
    return [b""]


def _public_origin(environ: dict[str, Any]) -> str:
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


def _request_cookies(environ: dict[str, Any]) -> SimpleCookie:
    jar: SimpleCookie = SimpleCookie()
    try:
        jar.load(str(environ.get("HTTP_COOKIE") or ""))
    except Exception:  # noqa: BLE001 - a malformed Cookie header is just empty
        jar = SimpleCookie()
    return jar


def _cookie_value(environ: dict[str, Any], name: str) -> str:
    morsel = _request_cookies(environ).get(name)
    return morsel.value if morsel is not None else ""


def _session_cookie_flags(environ: dict[str, Any]) -> tuple[bool, str]:
    """``(secure, samesite)`` for cookies on this request's scheme."""
    forwarded = str(environ.get("HTTP_X_FORWARDED_PROTO") or "").split(",")[0]
    secure = (
        forwarded.strip().lower() == "https"
        or environ.get("wsgi.url_scheme") == "https"
    )
    return secure, "Lax"


def _set_cookie(
    environ: dict[str, Any],
    name: str,
    value: str,
    *,
    http_only: bool,
    max_age: int | None,
) -> tuple[str, str]:
    secure, samesite = _session_cookie_flags(environ)
    parts = [f"{name}={value}", "Path=/", f"SameSite={samesite}"]
    if http_only:
        parts.append("HttpOnly")
    if secure:
        parts.append("Secure")
    if max_age is not None:
        parts.append(f"Max-Age={max_age}")
    return ("Set-Cookie", "; ".join(parts))


def _query_params(environ: dict[str, Any]) -> dict[str, str]:
    """First value of every query-string parameter (empty for no query)."""
    raw = str(environ.get("QUERY_STRING") or "")
    if not raw:
        return {}
    return {key: values[0] for key, values in parse_qs(raw).items() if values}


def _paging(params: dict[str, str], *, default: int = 50, maximum: int = 200) -> tuple[int, int]:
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
    settings = from_env()
    _env_settings_cache = (key, settings)
    return settings


# --------------------------------------------------------------- gzip helpers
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
_GZIP_MIN_BYTES = 1024
_GZIP_CACHE_MAX = 32
_gzip_cache: dict[tuple[str, int, int], bytes] = {}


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


def _gzip_bytes(data: bytes, cache_key: tuple[str, int, int]) -> bytes:
    """Compress once per (file, mtime, size); the dist is immutable per deploy."""
    cached = _gzip_cache.get(cache_key)
    if cached is not None:
        return cached
    compressed = gzip.compress(data, compresslevel=6)
    if len(_gzip_cache) >= _GZIP_CACHE_MAX:
        _gzip_cache.clear()
    _gzip_cache[cache_key] = compressed
    return compressed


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


def _authenticate(environ: dict[str, Any], settings: Settings) -> int:
    init_data = environ.get("HTTP_X_TELEGRAM_INIT_DATA", "")
    auth = validate_init_data(init_data, settings.bot_token)
    return int(auth["user_id"])


class _AuthRequired(Exception):
    """No usable credential on the request; carries a stable client code."""

    def __init__(self, code: str, *, clear_session_cookie: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.clear_session_cookie = clear_session_cookie


@dataclass
class _Identity:
    user_id: int
    #: ``"telegram"`` (validated initData header) or ``"session"`` (web cookie).
    via: str
    session: web_auth.Session | None = None


def _resolve_identity(
    environ: dict[str, Any], settings: Settings
) -> _Identity:
    """Authenticate one request via Telegram initData or a web session cookie.

    The two mechanisms are independent: the bot/Mini App keeps sending signed
    ``initData`` (an explicit header, immune to CSRF), while browsers hold an
    opaque session cookie. A browser never sends a ``user_id``; ownership
    always comes from the validated credential. Session lookup needs the
    database and happens in :meth:`make_wsgi_app`; this helper only validates
    the header credential and reports which credential the request carries.
    """
    init_data = environ.get("HTTP_X_TELEGRAM_INIT_DATA", "")
    if init_data:
        auth = validate_init_data(init_data, settings.bot_token)
        return _Identity(int(auth["user_id"]), "telegram")
    if _cookie_value(environ, web_auth.SESSION_COOKIE):
        # Resolved against the database inside make_wsgi_app; the placeholder
        # session is replaced there before any handler sees the identity.
        return _Identity(-1, "session")
    raise _AuthRequired("authentication_required")


def _csrf_error(
    environ: dict[str, Any], session: web_auth.Session | None
) -> str | None:
    """Double-submit CSRF check for cookie-authenticated mutations.

    The ``X-CSRF-Token`` header must equal the readable ``gamas_csrf`` cookie
    and, when a session is present, hash to the session's stored ``csrf_hash``.
    Requests authenticated by Telegram ``initData`` carry an explicit header
    (never sent automatically by a browser) and skip this check entirely.
    """
    token = str(environ.get("HTTP_X_CSRF_TOKEN") or "")
    cookie = _cookie_value(environ, web_auth.CSRF_COOKIE)
    if not token or not cookie or not hmac.compare_digest(token, cookie):
        return "csrf"
    if session is not None and not hmac.compare_digest(
        web_auth.token_digest(token), session.csrf_hash
    ):
        return "csrf"
    return None


#: Per-IP sliding-window budgets for auth POSTs. The persistent per-account
#: protections in :mod:`gamas_bot.web_auth` are the durable defense; these
#: bound credential probing and OTP email floods from one client.
AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE = 30
AUTH_OTP_POSTS_PER_IP_PER_MINUTE = 20


class _SlidingWindowLimiter:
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


def make_wsgi_app(
    settings: Settings | None = None,
    *,
    miniapp_dist: Path | None = None,
    private_assets_dir: Path | None = None,
    root_spa: bool = False,
    otp_sender: web_auth.OtpSender | None = None,
    gateway: payment_gateway.PaymentGateway | None = None,
) -> Callable:
    """Create a WSGI callable for ``/api/*``, ``/api/v1/*``, and ``/app/*``.

    ``otp_sender`` is the one-time-code delivery channel for web verification
    and recovery. ``None`` defers to :func:`web_auth.otp_sender_from_env`; with
    nothing configured, the dependent flows are refused honestly (``503``)
    instead of pretending a message was sent.
    ``gateway`` is the online payment gateway adapter; ``None`` defers to
    :func:`payment_gateway.payment_gateway_from_env`.
    """
    dist_dir = (
        Path(miniapp_dist)
        if miniapp_dist is not None
        else Path(__file__).resolve().parent.parent / "miniapp" / "dist"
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
    _payment_limiter = _SlidingWindowLimiter(20, 60.0)

    def _get_settings() -> Settings:
        return settings if settings is not None else _cached_env_settings()

    def _assets_root(cfg: Settings) -> Path:
        if private_assets_dir is not None:
            return Path(private_assets_dir)
        return Path(cfg.temp_dir).parent / "private_assets"

    async def _with_db(cfg: Settings, fn: Callable[[Database], Any]) -> Any:
        # One shared connection per data file per process (~5-8x request
        # capacity); GAMAS_DB_REUSE=0 restores the connect/close-per-request
        # path, and :memory: databases can never be shared.
        db_path = str(cfg.db_path)
        if db_reuse_enabled() and db_path not in {":memory:", ""}:
            return await get_broker().run(Path(db_path), fn)
        db = Database(cfg.db_path)
        await db.connect()
        try:
            return await fn(db)
        finally:
            await db.close()

    def _safe_filename(name: str) -> str:
        """A download name that can never break the header or the path."""
        cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", name or "").strip("._")
        return cleaned or "file"

    async def _read_asset(
        db: Database, user_id: int, cfg: Settings, asset: dict[str, Any]
    ) -> tuple[bytes, str, str] | None:
        """Resolve one asset to ``(bytes, content_type, filename)``.

        A pack asset is a *reference*: the bytes stay in the store that already
        owns them (transcription, submission artifact, document text or library
        blob), so nothing is copied and every source keeps a single owner. The
        owning row's ``user_id`` is re-checked here so a reference can never be
        used to read another account's content.
        """
        source_kind = str(asset.get("source_kind") or "file")
        ref = str(asset.get("source_ref") or "")
        mime = str(asset.get("mime_type") or "application/octet-stream")
        if source_kind == "file":
            try:
                path = resolve_private_asset(_assets_root(cfg), str(asset["storage_path"]))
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

    def _serve_asset(
        start_response: Callable, resolved: tuple[bytes, str, str] | None
    ) -> list[bytes]:
        if resolved is None:
            return _json_response(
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
                    f'filename="{_safe_filename(filename)}"; '
                    f"filename*=UTF-8''{quote(filename or _safe_filename(filename), safe='')}",
                ),
                ("Cache-Control", "private, no-store"),
                *_SECURITY_HEADERS,
            ],
        )
        return [data]

    def _wallet_return_url(payment_id: int | None, result_code: str) -> str:
        params: dict[str, str] = {"payment_result": result_code}
        if payment_id is not None and payment_id > 0:
            params["payment_id"] = str(int(payment_id))
        return f"/app/wallet?{urlencode(params)}"

    def _verify_and_settle_gateway_order(
        cfg: Settings,
        order: dict[str, Any],
        *,
        callback_params: dict[str, str] | None = None,
    ) -> tuple[dict[str, Any], bool, str]:
        """Verify ``order`` server-to-server with ``pay_gateway`` and persist the result.

        Returns ``(updated_order, newly_credited, result_code)`` where
        ``result_code`` is one of ``paid``, ``already_paid``, ``cancelled``,
        ``failed``, ``amount_mismatch``, ``verification_failed``, or ``expired``.
        Browser callback parameters are never trusted as proof of payment.
        """
        payment_id = int(order["payment_id"])
        current_status = str(order.get("status") or "")
        if current_status == "approved":
            return order, False, "already_paid"
        if current_status in {"failed", "cancelled", "expired"}:
            return order, False, current_status

        if pay_gateway is None or str(order.get("gateway_provider") or "") != pay_gateway.slug:
            return order, False, "verification_failed"

        authority = str(order.get("gateway_authority") or "").strip()
        expected_rial = int(order.get("amount_rial") or 0)
        if not authority or expected_rial <= 0:
            if callback_params is None:
                # Never mutate an un-attached pending order on a plain status/verify poll.
                return order, False, str(order.get("status") or "pending")
            updated = asyncio.run(
                _with_db(
                    cfg,
                    lambda db: db.record_gateway_verification_outcome(
                        payment_id,
                        new_status="failed",
                        reason="missing gateway authority or amount",
                        status_code="missing_authority",
                    ),
                )
            )
            return updated, False, "failed"

        if callback_params is not None:
            parsed_cb = pay_gateway.parse_callback(callback_params)
            if not hmac.compare_digest(parsed_cb.authority, authority):
                raise payment_gateway.PaymentGatewayError(
                    "authority_mismatch", "callback authority does not match order"
                )
            if parsed_cb.order_id is not None and parsed_cb.order_id != str(payment_id):
                raise payment_gateway.PaymentGatewayError(
                    "order_mismatch", "callback orderId does not match order"
                )
            if parsed_cb.cancelled and not parsed_cb.claimed_ok:
                updated = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: db.record_gateway_verification_outcome(
                            payment_id,
                            new_status="cancelled",
                            reason="cancelled or declined at gateway callback",
                            status_code=parsed_cb.raw_status,
                        ),
                    )
                )
                result_code = (
                    "already_paid"
                    if updated["status"] == "approved"
                    else str(updated["status"])
                )
                return updated, False, result_code

        verification = pay_gateway.verify_payment(
            order_id=payment_id,
            authority=authority,
            expected_amount_rial=expected_rial,
        )
        if verification.is_paid and verification.ref_id:
            if (
                verification.verified_amount_rial is not None
                and int(verification.verified_amount_rial) != expected_rial
            ):
                updated = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: db.record_gateway_verification_outcome(
                            payment_id,
                            new_status="failed",
                            reason="gateway verified amount mismatch",
                            status_code="amount_mismatch",
                        ),
                    )
                )
                return updated, False, "amount_mismatch"
            settled, newly_credited = asyncio.run(
                _with_db(
                    cfg,
                    lambda db: db.settle_gateway_payment_verified(
                        payment_id,
                        provider=pay_gateway.slug,
                        authority=authority,
                        ref_id=str(verification.ref_id),
                        expected_amount_rial=expected_rial,
                        card_pan=verification.card_pan,
                        card_hash=verification.card_hash,
                        fee_rial=verification.fee_rial,
                        status_code=verification.provider_code or "100",
                    ),
                )
            )
            return settled, newly_credited, ("paid" if newly_credited else "already_paid")

        if verification.outcome == payment_gateway.VERIFIED_TRANSIENT_ERROR:
            updated = asyncio.run(
                _with_db(
                    cfg,
                    lambda db: db.record_gateway_verification_outcome(
                        payment_id,
                        new_status="verification_failed",
                        reason=verification.detail or "gateway verification timeout",
                        status_code=verification.provider_code or "timeout",
                    ),
                )
            )
            return updated, False, "verification_failed"

        if verification.outcome == payment_gateway.VERIFIED_AMOUNT_MISMATCH:
            updated = asyncio.run(
                _with_db(
                    cfg,
                    lambda db: db.record_gateway_verification_outcome(
                        payment_id,
                        new_status="failed",
                        reason="gateway amount mismatch",
                        status_code=verification.provider_code or "amount_mismatch",
                    ),
                )
            )
            return updated, False, "amount_mismatch"

        if verification.outcome == payment_gateway.VERIFIED_CANCELLED:
            updated = asyncio.run(
                _with_db(
                    cfg,
                    lambda db: db.record_gateway_verification_outcome(
                        payment_id,
                        new_status="cancelled",
                        reason=verification.detail or "payment cancelled",
                        status_code=verification.provider_code or "cancelled",
                    ),
                )
            )
            return updated, False, str(updated["status"])

        updated = asyncio.run(
            _with_db(
                cfg,
                lambda db: db.record_gateway_verification_outcome(
                    payment_id,
                    new_status="failed",
                    reason=verification.detail or "gateway verification rejected",
                    status_code=verification.provider_code or "failed",
                ),
            )
        )
        return updated, False, str(updated["status"])

    # ------------------------------------------------------------ web sessions
    AUTH_PREFIX = "/api/v1/auth/"
    _MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
    _AUTH_STATUS = {
        400: "400 Bad Request",
        401: "401 Unauthorized",
        403: "403 Forbidden",
        409: "409 Conflict",
        429: "429 Too Many Requests",
    }

    def _session_cookies(
        environ: dict[str, Any], cookie_token: str, csrf_token: str
    ) -> list[tuple[str, str]]:
        max_age = web_auth.SESSION_TTL_DAYS * 86_400
        return [
            _set_cookie(
                environ,
                web_auth.SESSION_COOKIE,
                cookie_token,
                http_only=True,
                max_age=max_age,
            ),
            _set_cookie(
                environ,
                web_auth.CSRF_COOKIE,
                csrf_token,
                http_only=False,
                max_age=max_age,
            ),
        ]

    def _auth_routes(
        environ: dict[str, Any],
        start_response: Callable,
        cfg: Settings,
        method: str,
        path: str,
    ) -> list[bytes] | None:
        """The independent web session endpoints; ``None`` when not one of them."""
        if not path.startswith(AUTH_PREFIX):
            return None
        sub = path[len(AUTH_PREFIX):]

        # --- session restoration (public) --------------------------------
        if sub == "session" and method in {"GET", "HEAD"}:
            headers: list[tuple[str, str]] = []
            raw = _cookie_value(environ, web_auth.SESSION_COOKIE)
            session = (
                asyncio.run(_with_db(cfg, lambda db: web_auth.load_session(db, raw)))
                if raw
                else None
            )
            user = None
            if session is not None:
                active_uid = session.user_id
                user = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.web_user_payload(
                            db, active_uid, admin_ids=cfg.admin_ids
                        ),
                    )
                )
                if user is None:
                    session = None
            csrf_token = _cookie_value(environ, web_auth.CSRF_COOKIE)
            if session is not None:
                # Keep the readable CSRF cookie synchronized with the session's
                # persisted digest so a dropped/stale cookie never wedges mutations.
                if not csrf_token or not hmac.compare_digest(
                    web_auth.token_digest(csrf_token), session.csrf_hash
                ):
                    csrf_token = asyncio.run(
                        _with_db(
                            cfg, lambda db: web_auth.rotate_session_csrf(db, raw)
                        )
                    )
                    headers.append(
                        _set_cookie(
                            environ,
                            web_auth.CSRF_COOKIE,
                            csrf_token,
                            http_only=False,
                            max_age=web_auth.SESSION_TTL_DAYS * 86_400,
                        )
                    )
            elif not csrf_token:
                csrf_token = web_auth.new_token()
                headers.append(
                    _set_cookie(
                        environ,
                        web_auth.CSRF_COOKIE,
                        csrf_token,
                        http_only=False,
                        max_age=web_auth.SESSION_TTL_DAYS * 86_400,
                    )
                )
            if raw and session is None:
                # A dead or expired cookie is cleared so the browser stops
                # sending it; the client is told the session expired.
                headers.append(
                    _set_cookie(
                        environ, web_auth.SESSION_COOKIE, "", http_only=True, max_age=0
                    )
                )
            return _json_response(
                start_response,
                "200 OK",
                {
                    "authenticated": session is not None,
                    "user": user,
                    "csrf_token": csrf_token,
                    "session_expired": bool(raw) and session is None,
                },
                method=method,
                extra_headers=headers,
            )

        if method != "POST":
            return _json_response(
                start_response, "404 Not Found", {"error": "not found"}, method=method
            )

        # Per-IP budgets for credential probing and OTP email flows. Checked
        # before any hashing or delivery work so a noisy client cannot make the
        # process expensive; the durable per-account limits still apply below.
        _otp_routes = {
            "verify/email",
            "verify/email/resend",
            "password/recovery",
            "password/recovery/verify",
            "password/reset",
        }
        _limiter = _otp_limiter if sub in _otp_routes else _credential_limiter
        if not _limiter.allow(str(environ.get("REMOTE_ADDR") or "")):
            return _json_response(
                start_response,
                "429 Too Many Requests",
                {"error": "rate_limited"},
            )

        # Every state-changing auth call needs the double-submit CSRF pair, so
        # a third-party page can never post a login or recovery form on behalf
        # of a visiting browser.
        csrf_err = _csrf_error(environ, None)
        if csrf_err:
            return _json_response(
                start_response, "403 Forbidden", {"error": csrf_err}
            )
        body = _read_json_body(environ)

        def _auth_error(exc: web_auth.AuthError) -> list[bytes]:
            status = _AUTH_STATUS.get(exc.status, "400 Bad Request")
            return _json_response(start_response, status, {"error": exc.code})

        def _issue_session(
            user: dict[str, Any],
            *,
            status: str = "200 OK",
            extra: dict[str, Any] | None = None,
        ) -> list[bytes]:
            # Session fixation: whatever session the request presented is
            # revoked before the fresh one is issued, so a planted cookie can
            # never survive the moment of authentication.
            presented = _cookie_value(environ, web_auth.SESSION_COOKIE)
            if presented:
                asyncio.run(
                    _with_db(cfg, lambda db: web_auth.revoke_session(db, presented))
                )
            cookie_token, csrf_token, _session = asyncio.run(
                _with_db(cfg, lambda db: web_auth.create_session(db, user["user_id"]))
            )
            # The session's role is resolved from the database plus ADMIN_IDS
            # so the client only mirrors what the server will enforce.
            role = asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_rbac.effective_role(
                        db, int(user["user_id"]), admin_ids=cfg.admin_ids
                    ),
                )
            )
            user["role"] = role
            user["admin"] = web_rbac.has_role(role, web_rbac.ROLE_ADMIN)
            payload: dict[str, Any] = {"user": user, "csrf_token": csrf_token}
            if extra:
                payload.update(extra)
            return _json_response(
                start_response,
                status,
                payload,
                extra_headers=_session_cookies(environ, cookie_token, csrf_token),
            )

        # --- registration ------------------------------------------------
        if sub == "register":
            try:
                user = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.create_web_account(
                            db,
                            email=body.get("email"),
                            password=body.get("password"),
                            display_name=body.get("display_name"),
                        ),
                    )
                )
            except web_auth.AuthError as exc:
                return _auth_error(exc)
            # Verification is best-effort and never blocks registration: when
            # no delivery provider is configured (or delivery fails) the
            # account simply stays unverified and the response says exactly
            # that — the client never pretends a message was sent.
            # Outbound SMTP/HTTP runs outside ``_with_db`` so slow providers
            # never stall other requests behind the DatabaseBroker lock.
            verification_sent = False
            if otp_delivery is not None and user is not None:
                reg_email = str(user["email"])
                prepared = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.prepare_otp(
                            db,
                            purpose=web_auth.PURPOSE_EMAIL_VERIFICATION,
                            identifier=reg_email,
                        ),
                    )
                )
                if prepared is not None:
                    otp_id, raw_code = prepared
                    verification_sent = web_auth.deliver_otp_sync(
                        otp_delivery,
                        otp_id=otp_id,
                        purpose=web_auth.PURPOSE_EMAIL_VERIFICATION,
                        identifier=reg_email,
                        code=raw_code,
                    )
                    if not verification_sent:
                        asyncio.run(
                            _with_db(
                                cfg,
                                lambda db: web_auth.cancel_undelivered_otp(db, otp_id),
                            )
                        )
            return _issue_session(
                user,
                status="201 Created",
                extra={"verification_sent": verification_sent},
            )

        # --- login -------------------------------------------------------
        if sub == "login":
            try:
                user = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.authenticate_password(
                            db, email=body.get("email"), password=body.get("password")
                        ),
                    )
                )
            except web_auth.AuthError as exc:
                return _auth_error(exc)
            return _issue_session(user)

        # --- logout ------------------------------------------------------
        if sub == "logout":
            raw = _cookie_value(environ, web_auth.SESSION_COOKIE)
            if raw:
                asyncio.run(_with_db(cfg, lambda db: web_auth.revoke_session(db, raw)))
            # Rotate to a fresh anonymous CSRF cookie rather than deleting it,
            # so a user who logs out can immediately log back in or register
            # without hitting a client-side csrf_required error.
            anon_csrf = web_auth.new_token()
            return _json_response(
                start_response,
                "200 OK",
                {"ok": True},
                extra_headers=[
                    _set_cookie(
                        environ, web_auth.SESSION_COOKIE, "", http_only=True, max_age=0
                    ),
                    _set_cookie(
                        environ,
                        web_auth.CSRF_COOKIE,
                        anon_csrf,
                        http_only=False,
                        max_age=web_auth.SESSION_TTL_DAYS * 86_400,
                    ),
                ],
            )

        # --- email verification -----------------------------------------
        if sub == "verify/email":
            email = str(body.get("email") or "").strip().lower()
            if not asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_auth.verify_otp(
                        db,
                        purpose=web_auth.PURPOSE_EMAIL_VERIFICATION,
                        identifier=email,
                        code=body.get("code"),
                    ),
                )
            ):
                return _json_response(
                    start_response, "400 Bad Request", {"error": "invalid_code"}
                )
            user_id = asyncio.run(
                _with_db(cfg, lambda db: web_auth.user_id_for_email(db, email))
            )
            if user_id is not None:
                asyncio.run(
                    _with_db(cfg, lambda db: web_auth.mark_email_verified(db, user_id))
                )
            return _json_response(start_response, "200 OK", {"ok": True})

        if sub == "verify/email/resend":
            if otp_delivery is None:
                return _json_response(
                    start_response,
                    "503 Service Unavailable",
                    {"error": "delivery_unavailable"},
                )
            try:
                email = web_auth.normalize_email(body.get("email"))
            except web_auth.AuthError as exc:
                return _auth_error(exc)
            user_id = asyncio.run(
                _with_db(cfg, lambda db: web_auth.user_id_for_email(db, email))
            )
            if user_id is not None:
                prepared = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.prepare_otp(
                            db,
                            purpose=web_auth.PURPOSE_EMAIL_VERIFICATION,
                            identifier=email,
                        ),
                    )
                )
                if prepared is not None:
                    otp_id, raw_code = prepared
                    if not web_auth.deliver_otp_sync(
                        otp_delivery,
                        otp_id=otp_id,
                        purpose=web_auth.PURPOSE_EMAIL_VERIFICATION,
                        identifier=email,
                        code=raw_code,
                    ):
                        asyncio.run(
                            _with_db(
                                cfg,
                                lambda db: web_auth.cancel_undelivered_otp(db, otp_id),
                            )
                        )
            return _json_response(start_response, "202 Accepted", {"status": "accepted"})

        # --- password recovery ------------------------------------------
        if sub == "password/recovery":
            if otp_delivery is None:
                # Honest refusal: nothing was or will be sent. This answer is
                # independent of whether the email has an account.
                return _json_response(
                    start_response,
                    "503 Service Unavailable",
                    {"error": "delivery_unavailable"},
                )
            try:
                email = web_auth.normalize_email(body.get("email"))
            except web_auth.AuthError as exc:
                return _auth_error(exc)
            user_id = asyncio.run(
                _with_db(cfg, lambda db: web_auth.user_id_for_email(db, email))
            )
            if user_id is not None:
                prepared = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.prepare_otp(
                            db,
                            purpose=web_auth.PURPOSE_PASSWORD_RESET,
                            identifier=email,
                        ),
                    )
                )
                if prepared is not None:
                    otp_id, raw_code = prepared
                    if not web_auth.deliver_otp_sync(
                        otp_delivery,
                        otp_id=otp_id,
                        purpose=web_auth.PURPOSE_PASSWORD_RESET,
                        identifier=email,
                        code=raw_code,
                    ):
                        asyncio.run(
                            _with_db(
                                cfg,
                                lambda db: web_auth.cancel_undelivered_otp(db, otp_id),
                            )
                        )
            # Enumeration-resistant: identical answer for unknown emails.
            return _json_response(
                start_response, "202 Accepted", {"status": "accepted"}
            )

        if sub == "password/recovery/verify":
            email = str(body.get("email") or "").strip().lower()
            ok = asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_auth.verify_otp(
                        db,
                        purpose=web_auth.PURPOSE_PASSWORD_RESET,
                        identifier=email,
                        code=body.get("code"),
                    ),
                )
            )
            if not ok:
                return _json_response(
                    start_response, "400 Bad Request", {"error": "invalid_code"}
                )
            grant = asyncio.run(
                _with_db(cfg, lambda db: web_auth.issue_reset_grant(db, email=email))
            )
            return _json_response(start_response, "200 OK", {"reset_token": grant})

        if sub == "password/reset":
            # Validate the new password BEFORE consuming the one-use reset token
            # so a typo/weak password does not force a brand-new recovery email.
            try:
                web_auth.validate_password(body.get("password"))
            except web_auth.AuthError as exc:
                return _auth_error(exc)
            email = asyncio.run(
                _with_db(
                    cfg, lambda db: web_auth.consume_reset_grant(db, body.get("reset_token"))
                )
            )
            if email is None:
                return _json_response(
                    start_response, "400 Bad Request", {"error": "invalid_token"}
                )
            user_id = asyncio.run(
                _with_db(cfg, lambda db: web_auth.user_id_for_email(db, email))
            )
            if user_id is None:
                return _json_response(
                    start_response, "400 Bad Request", {"error": "invalid_token"}
                )
            asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_auth.update_password(db, user_id, body.get("password")),
                )
            )
            # A recovered account must not leave old sessions behind.
            asyncio.run(
                _with_db(cfg, lambda db: web_auth.revoke_user_sessions(db, user_id))
            )
            return _json_response(start_response, "200 OK", {"ok": True})

        # --- password change (authenticated) -----------------------------
        if sub == "password/change":
            raw = _cookie_value(environ, web_auth.SESSION_COOKIE)
            session = (
                asyncio.run(_with_db(cfg, lambda db: web_auth.load_session(db, raw)))
                if raw
                else None
            )
            if session is None:
                return _json_response(
                    start_response,
                    "401 Unauthorized",
                    {"error": "session_expired" if raw else "authentication_required"},
                )
            bound_err = _csrf_error(environ, session)
            if bound_err:
                return _json_response(
                    start_response, "403 Forbidden", {"error": bound_err}
                )
            user = asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_auth.web_user_payload(
                        db, session.user_id, admin_ids=cfg.admin_ids
                    ),
                )
            )
            if user is None:
                return _json_response(
                    start_response, "401 Unauthorized", {"error": "authentication_required"}
                )
            ok = asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_auth.verify_user_password(
                        db, session.user_id, body.get("current_password")
                    ),
                )
            )
            if not ok:
                return _json_response(
                    start_response, "400 Bad Request", {"error": "invalid_credentials"}
                )
            try:
                asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.update_password(
                            db, session.user_id, body.get("new_password")
                        ),
                    )
                )
            except web_auth.AuthError as exc:
                return _auth_error(exc)
            asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_auth.revoke_user_sessions(
                        db, session.user_id, keep_token=raw
                    ),
                )
            )
            return _json_response(start_response, "200 OK", {"ok": True})

        return _json_response(
            start_response, "404 Not Found", {"error": "not found"}, method=method
        )

    def app(environ: dict[str, Any], start_response: Callable) -> Any:
        path = _decode_path_info(str(environ.get("PATH_INFO", "/") or "/"))
        method = (environ.get("REQUEST_METHOD") or "GET").upper()

        if path in {"/api/health", "/api/v1/health"} and method in {"GET", "HEAD"}:
            return _json_response(
                start_response, "200 OK", {"status": "ok"}, method=method
            )

        if path == "/api/v1/healthz" and method in {"GET", "HEAD"}:
            # Deep health for uptime monitors: the shallow /api/health above
            # must stay cheap and stable, so database reachability lives here.
            async def _healthz(db: Database) -> dict[str, Any]:
                await db.db.execute_fetchall("SELECT 1")
                return {
                    "status": "ok",
                    "db": "ok",
                    "time": _utc_now_iso(),
                }

            try:
                payload = asyncio.run(_with_db(_get_settings(), _healthz))
                return _json_response(
                    start_response, "200 OK", payload, method=method
                )
            except Exception:
                logger.warning("healthz database check failed", exc_info=True)
                return _json_response(
                    start_response,
                    "503 Service Unavailable",
                    {"status": "error", "db": "down"},
                    method=method,
                )

        # Public blog reads are the only unauthenticated content routes. Drafts
        # and scheduled articles are filtered in the repository on both paths.
        # Short public Cache-Control lets the PWA service worker retain recently
        # viewed journal pages for offline reading without ever caching private APIs.
        if method in {"GET", "HEAD"} and (
            path == "/api/v1/blog" or path.startswith("/api/v1/blog/")
        ):
            cfg = _get_settings()
            if path == "/api/v1/blog":
                params = _query_params(environ)
                limit, offset = _paging(params, default=20, maximum=50)
                category = str(params.get("category") or "").strip() or None
                tag = str(params.get("tag") or "").strip() or None
                payload = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: db.blog.list_published(
                            limit=limit, offset=offset, category=category, tag=tag
                        ),
                    )
                )
                return _json_response(
                    start_response,
                    "200 OK",
                    payload,
                    method=method,
                    cache_control="public, max-age=60",
                )
            if path == "/api/v1/blog/taxonomy":
                payload = asyncio.run(_with_db(cfg, lambda db: db.blog.taxonomy()))
                return _json_response(
                    start_response,
                    "200 OK",
                    payload,
                    method=method,
                    cache_control="public, max-age=60",
                )
            slug = path[len("/api/v1/blog/"):]
            # Slugs are generated from titles, so Persian letters are legal;
            # anything outside the slug grammar is an honest 404.
            if (
                len(slug) > 160
                or re.fullmatch(r"[0-9a-z\u0600-\u06ff]+(?:-[0-9a-z\u0600-\u06ff]+)*", slug)
                is None
            ):
                return _json_response(
                    start_response, "404 Not Found", {"error": "not found"}, method=method
                )
            article = asyncio.run(_with_db(cfg, lambda db: db.blog.published_by_slug(slug)))
            if article is None:
                return _json_response(
                    start_response, "404 Not Found", {"error": "not found"}, method=method
                )
            return _json_response(
                start_response,
                "200 OK",
                {"article": article},
                method=method,
                cache_control="public, max-age=60",
            )

        # ``GET /api/v1/plans`` is a public catalog (API_CONTRACT.md): the web
        # pricing page shows real server prices without any credential.
        if method in {"GET", "HEAD"} and path == "/api/v1/plans":
            cfg = _get_settings()

            async def _plans(db: Database) -> dict[str, Any]:
                rows = await db.plans()
                return {
                    "plans": [
                        {
                            "code": row["code"],
                            "hours": row["hours"],
                            "price": int(row["price"]),
                            "original_price": (
                                int(row["original_price"])
                                if row.get("original_price") is not None
                                else None
                            ),
                            "validity_days": row.get("validity_days"),
                        }
                        for row in rows
                        if int(row["price"]) > 0
                    ]
                }

            return _json_response(
                start_response,
                "200 OK",
                asyncio.run(_with_db(cfg, _plans)),
                method=method,
            )

        # Payment gateway browser callback (GET redirect from IPG).
        # Authenticated via the per-order ``token`` + gateway ``Authority``/``trackId``
        # and verified server-to-server; never returns sensitive account/order
        # fields directly to unauthenticated callers — redirects to /app/wallet.
        if method == "GET" and path == "/api/v1/payments/callback":
            if not _payment_limiter.allow(
                f"cb:{str(environ.get('REMOTE_ADDR') or '')}"
            ):
                return _json_response(
                    start_response,
                    "429 Too Many Requests",
                    {"error": "rate_limited"},
                )
            cfg = _get_settings()
            params = _query_params(environ)
            token = str(params.get("token") or "").strip()
            wants_json = str(params.get("format") or "").strip().lower() == "json"

            def _cb_finish(payment_id: int | None, result_code: str, http_status: str = "200 OK") -> list[bytes]:
                if wants_json:
                    return _json_response(
                        start_response,
                        http_status,
                        {"ok": result_code in {"paid", "already_paid"}, "result": result_code},
                    )
                return _redirect_response(
                    start_response, _wallet_return_url(payment_id, result_code)
                )

            if pay_gateway is None or not token or len(token) > 128:
                return _cb_finish(None, "invalid_callback", "400 Bad Request")

            order = asyncio.run(
                _with_db(cfg, lambda db: db.gateway_payment_by_callback_token(token))
            )
            if order is None:
                return _cb_finish(None, "invalid_callback", "400 Bad Request")

            payment_id = int(order["payment_id"])
            try:
                _, _, result_code = _verify_and_settle_gateway_order(
                    cfg, order, callback_params=params
                )
            except (payment_gateway.PaymentGatewayError, ValueError) as exc:
                logger.warning(
                    "gateway callback rejected payment_id=%s err=%s", payment_id, exc
                )
                return _cb_finish(payment_id, "invalid_callback", "400 Bad Request")
            except Exception:  # noqa: BLE001
                logger.exception(
                    "unexpected error verifying gateway callback payment_id=%s",
                    payment_id,
                )
                return _cb_finish(payment_id, "verification_failed", "502 Bad Gateway")
            return _cb_finish(payment_id, result_code)

        if path.startswith("/api/"):
            if not _known_api_path(path):
                return _json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
            cfg = _get_settings()

            auth_result = _auth_routes(environ, start_response, cfg, method, path)
            if auth_result is not None:
                return auth_result

            # Two independent credentials: Telegram initData (explicit header)
            # or an opaque web session cookie. A browser never sends a
            # ``user_id``; ownership always comes from the validated credential.
            session: web_auth.Session | None = None
            init_data = environ.get("HTTP_X_TELEGRAM_INIT_DATA", "")
            if init_data:
                try:
                    user_id = _authenticate(environ, cfg)
                except InitDataError as exc:
                    return _json_response(
                        start_response,
                        "401 Unauthorized",
                        {"error": str(exc)},
                        method=method,
                    )
            else:
                raw_session = _cookie_value(environ, web_auth.SESSION_COOKIE)
                if not raw_session:
                    return _json_response(
                        start_response,
                        "401 Unauthorized",
                        {"error": "authentication_required"},
                        method=method,
                    )
                session = asyncio.run(
                    _with_db(cfg, lambda db: web_auth.load_session(db, raw_session))
                )
                if session is None:
                    return _json_response(
                        start_response,
                        "401 Unauthorized",
                        {"error": "session_expired"},
                        method=method,
                        extra_headers=[
                            _set_cookie(
                                environ,
                                web_auth.SESSION_COOKIE,
                                "",
                                http_only=True,
                                max_age=0,
                            )
                        ],
                    )
                user_id = session.user_id
                # Cookie-authenticated mutations need the double-submit CSRF
                # pair; initData requests carry an explicit header and skip it.
                if method in _MUTATING_METHODS:
                    csrf_err = _csrf_error(environ, session)
                    if csrf_err:
                        return _json_response(
                            start_response,
                            "403 Forbidden",
                            {"error": csrf_err},
                            method=method,
                        )

            # -------------------------------------------- Administrative API
            # Every /api/v1/admin/* path is dispatched here, after the
            # credential and CSRF gates above. The dispatcher resolves the
            # caller's role first and answers 403 for non-admins before any
            # handler runs — React hiding a button is never authorization.
            from . import web_admin  # noqa: PLC0415 - avoids an import cycle

            admin_response = web_admin.handle(
                environ, start_response, cfg, method, path, int(user_id),
                with_db=_with_db,
            )
            if admin_response is not None:
                return admin_response

            # ------------------------------------------------ Account APIs
            if path in {"/api/me", "/api/v1/me"} and method == "GET":
                async def _me(db: Database) -> dict[str, Any]:
                    await db.ensure_user(int(user_id))
                    ident = await db.user_identity(user_id) or {}
                    # ``user_identity`` carries no credit balance, so reading one
                    # from it always produced 0. Ask the ledger instead: this is
                    # the same authoritative number a redemption increases.
                    bal = int(await db.available_seconds(int(user_id)))
                    pts = await db.study_packs.reward_points_balance(user_id)
                    return {
                        "user_id": user_id,
                        "credit_seconds": bal,
                        "reward_points": int(pts),
                        "free_uses": ident.get("free_uses", {"quiz": True}),
                        "banned": bool(ident.get("banned", False)),
                        # The Mini App builds invite/share/support/purchase links
                        # from this, so no deployment name is baked into the UI.
                        "bot_username": cfg.bot_username,
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _me))
                )

            if path == "/api/v1/me/subscription" and method == "GET":
                # ``required_channel`` never existed on Settings: the endpoint
                # raised AttributeError for every caller. The field is
                # ``subscription_channel``, and its public URL is derived from it.
                channel = (cfg.subscription_channel or "").strip()
                return _json_response(
                    start_response,
                    "200 OK",
                    {
                        "required_channel": channel or None,
                        "channel_url": cfg.subscription_channel_url if channel else None,
                        "required": bool(cfg.subscription_required and channel),
                    },
                )

            if path == "/api/v1/me/plan" and method == "GET":
                """The user's current plan, read from the rows that own it.

                Nothing here is derived from the client: the plan is the one on
                the latest *approved* payment, and the active window is the
                earliest expiry among live credit lots. An admin-granted
                unlimited flag is reported as ``unlimited``.
                """

                async def _plan(db: Database) -> dict[str, Any]:
                    unlimited = bool(await db.is_unlimited(int(user_id)))
                    credit = int(await db.available_seconds(int(user_id)))
                    expiry_rows = list(await db.db.execute_fetchall(
                        """
                        SELECT MIN(l.expires_at) AS expires_at
                        FROM ledger l
                        WHERE l.user_id = ? AND l.kind = 'credit'
                          AND l.expires_at IS NOT NULL
                          AND julianday(l.expires_at) > julianday('now')
                          AND l.seconds > COALESCE(
                              (SELECT SUM(d.seconds) FROM debit_allocations d
                               WHERE d.credit_id = l.id),
                              0
                          )
                        """,
                        (int(user_id),),
                    ))
                    expires_at = expiry_rows[0]["expires_at"] if expiry_rows else None
                    plan_rows = list(await db.db.execute_fetchall(
                        """
                        SELECT p.plan_code,
                               p.purchased_seconds, p.purchased_price, p.purchased_validity_days,
                               p.created_at, p.reviewed_at,
                               pl.hours AS plan_hours, pl.price AS plan_price,
                               pl.original_price AS plan_original_price,
                               pl.validity_days AS plan_validity_days
                        FROM payments p
                        LEFT JOIN plans pl ON pl.code = p.plan_code
                        WHERE p.user_id = ? AND p.status = 'approved'
                        ORDER BY p.payment_id DESC LIMIT 1
                        """,
                        (int(user_id),),
                    ))
                    plan: dict[str, Any] | None = None
                    if plan_rows:
                        row = dict(plan_rows[0])
                        purchased_seconds = row.get("purchased_seconds")
                        if purchased_seconds is None and row.get("plan_hours") is not None:
                            purchased_seconds = int(round(float(row["plan_hours"]) * 3600))
                        hours = (
                            int(round(int(purchased_seconds) / 3600))
                            if purchased_seconds is not None
                            else row.get("plan_hours")
                        )
                        purchased_price = row.get("purchased_price")
                        if purchased_price is None:
                            purchased_price = row.get("plan_price")
                        purchased_validity_days = row.get("purchased_validity_days")
                        if purchased_validity_days is None:
                            purchased_validity_days = row.get("plan_validity_days")
                        plan = {
                            "code": row.get("plan_code"),
                            "hours": hours,
                            "price": (
                                int(purchased_price)
                                if purchased_price is not None
                                else None
                            ),
                            "original_price": (
                                int(row["plan_original_price"])
                                if row.get("plan_original_price") is not None
                                else None
                            ),
                            "validity_days": purchased_validity_days,
                            "purchased_at": row.get("reviewed_at") or row.get("created_at"),
                        }
                    return {
                        "unlimited": unlimited,
                        "credit_seconds": credit,
                        "expires_at": expires_at,
                        "plan": plan,
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _plan))
                )

            if path == "/api/v1/me/credits" and method == "GET":
                async def _credits(db: Database) -> dict[str, Any]:
                    ident = await db.user_identity(user_id) or {}
                    return {
                        "credit_seconds": int(await db.available_seconds(int(user_id))),
                        "free_uses": ident.get("free_uses", {"quiz": True}),
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _credits))
                )

            if path == "/api/v1/me/credits/events" and method == "GET":
                # Every credit movement for the signed-in user, straight from
                # the append-only ledger (never from a client-supplied id).
                params = _query_params(environ)
                limit, offset = _paging(params, default=50, maximum=200)

                async def _events(db: Database) -> dict[str, Any]:
                    return {
                        "events": await db.financial_events(
                            int(user_id), limit=limit, offset=offset
                        ),
                        "limit": limit,
                        "offset": offset,
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _events))
                )

            # ------------------------------------------------- Durable jobs
            if path == "/api/v1/jobs":
                if method == "GET":
                    params = _query_params(environ)
                    limit, offset = _paging(params, default=25, maximum=100)
                    raw_statuses = str(params.get("status") or "").strip()
                    requested = {
                        s.strip().lower()
                        for s in raw_statuses.split(",")
                        if s.strip()
                    } if raw_statuses else set()
                    if requested - ACTIVE_DURABLE_STATUSES - {
                        "completed", "failed", "cancelled"
                    }:
                        return _json_response(
                            start_response,
                            "400 Bad Request",
                            {"error": "unknown status filter"},
                            method=method,
                        )

                    async def _jobs(db: Database) -> dict[str, Any]:
                        rows = await db.jobs.list_for_user(
                            int(user_id),
                            statuses=requested or None,
                            limit=limit,
                            offset=offset,
                        )
                        return {
                            "jobs": [_job_payload(r) for r in rows],
                            "limit": limit,
                            "offset": offset,
                        }

                    return _json_response(
                        start_response, "200 OK", asyncio.run(_with_db(cfg, _jobs))
                    )

                if method != "POST":
                    return _json_response(
                        start_response,
                        "405 Method Not Allowed",
                        {"error": "method not allowed"},
                        method=method,
                    )

                # ------------------------- atomic, server-priced job admission
                try:
                    body_size = int(environ.get("CONTENT_LENGTH") or 0)
                except (TypeError, ValueError):
                    body_size = 0
                if body_size > 1_048_576:
                    return _json_response(start_response, "413 Payload Too Large", {"error": "payload_too_large"})
                body = _read_json_body(environ)
                raw_text = body.get("raw_text")
                if not isinstance(raw_text, str) or not raw_text.strip():
                    return _json_response(
                        start_response,
                        "400 Bad Request",
                        {"error": "raw_text is required"},
                        method=method,
                    )
                # Prices, credits, ownership and identity are all server-side:
                # ``billed_seconds``/``user_id`` in the body are ignored.
                idem_raw = body.get("idempotency_key")
                if idem_raw is not None and not isinstance(idem_raw, str):
                    return _json_response(
                        start_response,
                        "400 Bad Request",
                        {"error": "idempotency_key must be a string"},
                        method=method,
                    )
                for field in ("title", "file_name", "language", "note_mode"):
                    if field in body and not isinstance(body[field], str):
                        return _json_response(start_response, "400 Bad Request",
                                              {"error": f"{field} must be a string"})
                if isinstance(idem_raw, str) and idem_raw.strip().startswith("retry:"):
                    return _json_response(start_response, "400 Bad Request", {"error": "reserved_idempotency_key"})
                output_formats = body.get("output_formats", ["pdf"])
                if not isinstance(output_formats, list) or not all(
                    isinstance(item, str) for item in output_formats
                ):
                    return _json_response(
                        start_response,
                        "400 Bad Request",
                        {"error": "output_formats must be a list of strings"},
                        method=method,
                    )

                async def _admit(db: Database) -> Any:
                    await db.ensure_user(int(user_id))
                    service = JobSubmissionService.from_settings(
                        db, cfg, text_storage_dir=cfg.db_path.parent / "job_inputs",
                    )
                    return await service.submit_text_booklet(
                        user_id=int(user_id),
                        raw_text=raw_text,
                        title=str(body.get("title") or ""),
                        file_name=(str(body["file_name"]) if body.get("file_name") else None),
                        language=str(body.get("language") or "auto"),
                        note_mode=str(body.get("note_mode") or ""),
                        output_formats=[str(item) for item in output_formats],
                        idempotency_key=idem_raw,
                        source="web",
                    )

                try:
                    result = asyncio.run(_with_db(cfg, _admit))
                except InsufficientBalanceError as exc:
                    METRICS.record_job_rejected()
                    return _json_response(
                        start_response,
                        "402 Payment Required",
                        {
                            "error": "insufficient_balance",
                            "required_seconds": exc.required_seconds,
                            "available_seconds": exc.available_seconds,
                            "price_seconds": booklet_price_seconds(),
                        },
                        method=method,
                    )
                except UserBannedError:
                    METRICS.record_job_rejected()
                    return _json_response(
                        start_response, "403 Forbidden", {"error": "user_banned"}, method=method
                    )
                except QueueCapacityError as exc:
                    METRICS.record_job_rejected()
                    return _json_response(
                        start_response,
                        "429 Too Many Requests",
                        {"error": "queue_capacity", "detail": str(exc)},
                        method=method,
                    )
                except ValueError as exc:
                    return _json_response(
                        start_response,
                        "400 Bad Request",
                        {"error": str(exc)},
                        method=method,
                    )

                # ``deduplicated`` is reported so a retried request is
                # observably the same job, never a second charge.
                payload = {
                    "job": _job_payload(result.job),
                    "deduplicated": bool(result.deduplicated),
                    "price_seconds": booklet_price_seconds(),
                }
                return _json_response(
                    start_response,
                    "200 OK" if result.deduplicated else "201 Created",
                    payload,
                    method=method,
                )

            action_match = _V1_JOB_ACTION_RE.match(path)
            if action_match and action_match.group(2) == "retry" and method == "POST":
                async def _retry(db: Database) -> Any:
                    return await JobSubmissionService.from_settings(
                        db, cfg, text_storage_dir=cfg.db_path.parent / "job_inputs",
                    ).retry_text_booklet(
                        action_match.group(1), user_id=int(user_id),
                    )
                try:
                    result = asyncio.run(_with_db(cfg, _retry))
                except JobNotFoundError:
                    return _json_response(start_response, "404 Not Found", {"error": "job_not_found"})
                except InsufficientBalanceError:
                    return _json_response(start_response, "402 Payment Required", {"error": "insufficient_balance"})
                except UserBannedError:
                    return _json_response(start_response, "403 Forbidden", {"error": "user_banned"})
                except ValueError:
                    return _json_response(start_response, "409 Conflict", {"error": "job_not_retryable"})
                except (QueueCapacityError, JobQueueError):
                    return _json_response(start_response, "429 Too Many Requests", {"error": "queue_capacity"})
                return _json_response(start_response, "200 OK" if result.deduplicated else "201 Created",
                                      {"job": _job_payload(result.job), "deduplicated": result.deduplicated,
                                       "price_seconds": booklet_price_seconds()})

            if (path == "/api/v1/jobs/cancel" or
                (action_match and action_match.group(2) == "cancel")) and method == "POST":
                body = _read_json_body(environ)
                job_id = action_match.group(1) if action_match else str(body.get("job_id") or "").strip()
                if not job_id:
                    return _json_response(
                        start_response,
                        "400 Bad Request",
                        {"error": "job_id is required"},
                        method=method,
                    )

                async def _cancel(db: Database) -> Any:
                    # Owner-scoped in SQL: another account's job is "not found",
                    # and cancelling releases the reservation exactly once.
                    return await db.jobs.cancel(
                        job_id,
                        user_id=int(user_id),
                        close_submission=True,
                        reason_code="cancelled_by_user",
                    )

                try:
                    record = asyncio.run(_with_db(cfg, _cancel))
                except JobNotFoundError:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "job_not_found"}, method=method
                    )
                except JobQueueError as exc:
                    return _json_response(
                        start_response,
                        "409 Conflict",
                        {"error": "job_not_cancellable", "detail": str(exc)},
                        method=method,
                    )
                return _json_response(
                    start_response, "200 OK", {"job": _job_payload(record)}, method=method
                )

            job_match = _V1_JOB_RE.match(path)
            if job_match and method == "GET":
                requested_job = job_match.group(1)

                async def _one(db: Database) -> Any:
                    return await db.jobs.get(requested_job, user_id=int(user_id))

                record = asyncio.run(_with_db(cfg, _one))
                if record is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "job_not_found"}
                    )
                return _json_response(
                    start_response, "200 OK", {"job": _job_payload(record)}
                )

            if path == "/api/v1/me/referrals" and method == "GET":
                async def _refs(db: Database) -> dict[str, Any]:
                    await db.ensure_user(int(user_id))
                    rows = await db.db.execute_fetchall(
                        "SELECT COUNT(*) AS cnt FROM referrals WHERE referrer_id = ?",
                        (user_id,),
                    )
                    first = next(iter(rows), None)
                    return {
                        "invited_count": int(first["cnt"]) if first is not None else 0,
                        "referral_code": await db.ensure_referral_code(user_id),
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _refs))
                )

            if path == "/api/v1/me/payments" and method == "GET":
                async def _pays(db: Database) -> dict[str, Any]:
                    await db.expire_stale_gateway_payments(user_id=int(user_id))
                    rows = await db.payment_history_paginated(
                        int(user_id), limit=50, offset=0
                    )
                    return {
                        "payments": [_sanitize_payment(dict(r)) for r in rows],
                        "gateway_enabled": pay_gateway is not None,
                        "gateway_provider": pay_gateway.slug if pay_gateway is not None else None,
                        "gateway_sandbox": bool(pay_gateway.is_sandbox) if pay_gateway is not None else False,
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _pays))
                )

            if path == "/api/v1/me/payments" and method == "POST":
                body = _read_json_body(environ)
                # Strict anti-tampering guard: browser must NEVER send amount,
                # price, credits, or hours; only plan_code (+ idempotency_key).
                forbidden = {"price", "amount", "amount_toman", "amount_rial", "seconds", "hours", "credits"}
                if any(field in body for field in forbidden):
                    return _json_response(
                        start_response,
                        "400 Bad Request",
                        {"error": "client_price_forbidden"},
                    )
                plan_code = str(body.get("plan_code") or "").strip()
                if not plan_code or len(plan_code) > 64 or not re.fullmatch(r"[A-Za-z0-9_.-]+", plan_code):
                    return _json_response(
                        start_response,
                        "400 Bad Request",
                        {"error": "invalid_plan"},
                    )
                idem_key = body.get("idempotency_key")
                if idem_key is not None and (not isinstance(idem_key, str) or len(idem_key.strip()) > 128):
                    return _json_response(
                        start_response,
                        "400 Bad Request",
                        {"error": "invalid_idempotency_key"},
                    )
                if pay_gateway is None:
                    return _json_response(
                        start_response,
                        "503 Service Unavailable",
                        {"error": "payment_gateway_unavailable"},
                    )
                if not _payment_limiter.allow(f"pay:{user_id}"):
                    return _json_response(
                        start_response,
                        "429 Too Many Requests",
                        {"error": "rate_limited"},
                    )

                async def _open_gateway_order(db: Database) -> tuple[dict[str, Any], bool, str]:
                    await db.ensure_user(int(user_id))
                    ident = await db.user_identity(int(user_id)) or {}
                    if ident.get("banned"):
                        raise UserBannedError("account is banned")
                    order_row, reused = await db.create_gateway_order(
                        int(user_id),
                        plan_code,
                        provider=pay_gateway.slug,
                        idempotency_key=idem_key,
                    )
                    web_user = await web_auth.web_user_payload(
                        db, int(user_id), admin_ids=cfg.admin_ids
                    )
                    email = str(web_user["email"]) if web_user and web_user.get("email") else ""
                    return order_row, reused, email

                try:
                    order_row, reused, buyer_email = asyncio.run(
                        _with_db(cfg, _open_gateway_order)
                    )
                except UserBannedError:
                    return _json_response(
                        start_response, "403 Forbidden", {"error": "forbidden"}
                    )
                except OpenPaymentError as exc:
                    return _json_response(
                        start_response,
                        "409 Conflict",
                        {"error": "open_payment_exists", "open_plan_code": str(exc)},
                    )
                except ValueError as exc:
                    msg = str(exc)
                    code = "idempotency_conflict" if msg == "idempotency_key_plan_mismatch" else "invalid_plan"
                    status_str = "409 Conflict" if code == "idempotency_conflict" else "400 Bad Request"
                    return _json_response(start_response, status_str, {"error": code})

                def _session_redirect_url(row: dict[str, Any]) -> str | None:
                    auth = str(row.get("gateway_authority") or "").strip()
                    if not auth or row.get("status") != "processing":
                        return None
                    if isinstance(pay_gateway, payment_gateway.ZarinpalPaymentGateway):
                        return f"{pay_gateway.startpay_base_url}/{auth}"
                    if isinstance(pay_gateway, payment_gateway.ZibalPaymentGateway):
                        return f"{pay_gateway.base_url}/start/{auth}"
                    if isinstance(pay_gateway, payment_gateway.SandboxMockPaymentGateway):
                        return pay_gateway.redirect_url_for(auth)
                    return None

                existing_redirect = _session_redirect_url(order_row)
                if reused and (existing_redirect is not None or order_row["status"] != "pending"):
                    return _json_response(
                        start_response,
                        "200 OK",
                        {
                            "payment": _sanitize_payment(order_row),
                            "redirect_url": existing_redirect,
                            "reused": True,
                        },
                    )

                payment_id = int(order_row["payment_id"])
                amount_rial = int(order_row["amount_rial"])
                cb_token = str(order_row["callback_token"])
                callback_url = (
                    f"{_public_origin(environ)}/api/v1/payments/callback?"
                    f"{urlencode({'token': cb_token})}"
                )
                hours_num = round(int(order_row["purchased_seconds"]) / 3600)
                description = f"خرید بسته {hours_num} ساعته گاماس — سفارش #{payment_id}"

                try:
                    gw_session = pay_gateway.request_payment(
                        order_id=payment_id,
                        amount_rial=amount_rial,
                        callback_url=callback_url,
                        description=description,
                        email=buyer_email or None,
                    )
                except payment_gateway.PaymentGatewayError as exc:
                    err_reason = str(exc)
                    err_code = exc.provider_code or exc.code
                    is_transient = exc.transient
                    asyncio.run(
                        _with_db(
                            cfg,
                            lambda db: db.fail_gateway_order_init(
                                payment_id,
                                reason=err_reason,
                                status_code=err_code,
                            ),
                        )
                    )
                    http_status = "502 Bad Gateway" if is_transient else "400 Bad Request"
                    return _json_response(
                        start_response,
                        http_status,
                        {"error": "gateway_request_failed"},
                    )

                attached = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: db.attach_gateway_session(
                            payment_id,
                            provider=gw_session.provider,
                            authority=gw_session.authority,
                            fee_rial=gw_session.fee_rial,
                        ),
                    )
                )
                return _json_response(
                    start_response,
                    "201 Created" if not reused else "200 OK",
                    {
                        "payment": _sanitize_payment(attached),
                        "redirect_url": gw_session.redirect_url,
                        "reused": bool(reused),
                    },
                )

            m_pay_item = _V1_PAYMENT_ITEM_RE.match(path)
            if m_pay_item and method == "GET":
                parsed_pid = _safe_int64(m_pay_item.group(1))
                if parsed_pid is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                requested_pid = parsed_pid

                async def _get_pay(db: Database) -> tuple[dict[str, Any] | None, int]:
                    await db.expire_stale_gateway_payments(user_id=int(user_id))
                    row = await db.user_payment(int(user_id), requested_pid)
                    bal = int(await db.available_seconds(int(user_id)))
                    return row, bal

                pay_row, credit_bal = asyncio.run(_with_db(cfg, _get_pay))
                if pay_row is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                return _json_response(
                    start_response,
                    "200 OK",
                    {
                        "payment": _sanitize_payment(pay_row),
                        "credit_seconds": credit_bal,
                    },
                )

            m_pay_action = _V1_PAYMENT_ACTION_RE.match(path)
            if m_pay_action and method == "POST":
                parsed_action_pid = _safe_int64(m_pay_action.group(1))
                if parsed_action_pid is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                requested_pid = parsed_action_pid
                action = m_pay_action.group(2)
                if action == "verify" and not _payment_limiter.allow(
                    f"pay_verify:{user_id}"
                ):
                    return _json_response(
                        start_response,
                        "429 Too Many Requests",
                        {"error": "rate_limited"},
                    )

                pay_row = asyncio.run(
                    _with_db(cfg, lambda db: db.user_payment(int(user_id), requested_pid))
                )
                if pay_row is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )

                if action == "cancel":
                    cancelled = asyncio.run(
                        _with_db(
                            cfg,
                            lambda db: db.cancel_gateway_payment(
                                requested_pid, int(user_id)
                            ),
                        )
                    )
                    if not cancelled:
                        return _json_response(
                            start_response,
                            "409 Conflict",
                            {"error": "payment_not_cancellable"},
                        )
                    refreshed = asyncio.run(
                        _with_db(
                            cfg, lambda db: db.user_payment(int(user_id), requested_pid)
                        )
                    )
                    return _json_response(
                        start_response,
                        "200 OK",
                        {"payment": _sanitize_payment(refreshed or pay_row)},
                    )

                # action == "verify" (delayed callback / manual inquiry recovery)
                if str(pay_row.get("payment_channel") or "manual") != "gateway":
                    return _json_response(
                        start_response,
                        "400 Bad Request",
                        {"error": "not_gateway_payment"},
                    )
                if pay_gateway is None:
                    return _json_response(
                        start_response,
                        "503 Service Unavailable",
                        {"error": "payment_gateway_unavailable"},
                    )
                try:
                    settled_row, newly_credited, result_code = _verify_and_settle_gateway_order(
                        cfg, pay_row, callback_params=None
                    )
                except (payment_gateway.PaymentGatewayError, ValueError):
                    return _json_response(
                        start_response,
                        "502 Bad Gateway",
                        {"error": "verification_failed"},
                    )
                credit_bal = asyncio.run(
                    _with_db(cfg, lambda db: db.available_seconds(int(user_id)))
                )
                return _json_response(
                    start_response,
                    "200 OK",
                    {
                        "payment": _sanitize_payment(settled_row),
                        "result": result_code,
                        "credited": newly_credited,
                        "credit_seconds": int(credit_bal),
                    },
                )

            # ------------------------------------------------ Library APIs
            if path in {"/api/packs", "/api/v1/library"} and method == "GET":
                params = _query_params(environ)
                limit, offset = _paging(params, default=50, maximum=200)

                async def _list(db: Database) -> dict[str, Any]:
                    packs = await db.study_packs.study_pack_list(
                        user_id, limit=limit, offset=offset
                    )
                    return {
                        "packs": packs,
                        "limit": limit,
                        "offset": offset,
                        "total": await db.study_packs.study_pack_count(user_id),
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _list))
                )

            if path == "/api/packs" and method == "POST":
                body = _read_json_body(environ)
                title = str(body.get("title") or "").strip()
                if not title:
                    return _json_response(
                        start_response,
                        "400 Bad Request",
                        {"error": "title is required"},
                    )
                source_type = str(body.get("source_type") or "upload")[:40]

                async def _create(db: Database) -> dict[str, Any]:
                    await db.ensure_user(int(user_id))
                    if await db.is_banned(int(user_id)):
                        raise UserBannedError("account is banned")
                    pack_id = await db.study_packs.study_pack_create(
                        user_id, title, source_type=source_type
                    )
                    pack = await db.study_packs.study_pack_get(user_id, pack_id)
                    return {"pack": pack}

                try:
                    created_pack = asyncio.run(_with_db(cfg, _create))
                except UserBannedError:
                    return _json_response(
                        start_response, "403 Forbidden", {"error": "user_banned"}
                    )
                return _json_response(start_response, "201 Created", created_pack)

            m_pack = _PACK_RE.match(path) or _V1_LIB_PACK_RE.match(path)
            if m_pack:
                parsed_pack_id = _safe_int64(m_pack.group(1))
                if parsed_pack_id is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                pack_id = parsed_pack_id
                if method == "GET":
                    async def _get(db: Database) -> dict[str, Any] | None:
                        pack = await db.study_packs.study_pack_get(user_id, pack_id)
                        if pack is None:
                            return None
                        assets = await db.study_packs.study_pack_assets(user_id, pack_id)
                        return {
                            "pack": pack,
                            "assets": [_sanitize_asset(a) for a in assets],
                            # Review is the pack's own questions; the count lets
                            # the detail screen offer Review only when it exists.
                            "question_count": await db.review.review_question_count(
                                user_id, pack_id
                            ),
                        }

                    res = asyncio.run(_with_db(cfg, _get))
                    if res is None:
                        return _json_response(
                            start_response, "404 Not Found", {"error": "not found"}
                        )
                    return _json_response(start_response, "200 OK", res)

                if method == "DELETE":
                    async def _del(db: Database) -> bool:
                        return await db.study_packs.study_pack_delete(user_id, pack_id)

                    if not asyncio.run(_with_db(cfg, _del)):
                        return _json_response(
                            start_response, "404 Not Found", {"error": "not found"}
                        )
                    return _json_response(
                        start_response, "200 OK", {"deleted": True, "pack_id": pack_id}
                    )

            m_assets = _V1_LIB_ASSETS_RE.match(path)
            if m_assets and method == "GET":
                parsed_assets_pack_id = _safe_int64(m_assets.group(1))
                if parsed_assets_pack_id is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                pack_id = parsed_assets_pack_id

                async def _list_assets(db: Database) -> list[dict[str, Any]] | None:
                    if await db.study_packs.study_pack_get(user_id, pack_id) is None:
                        return None
                    assets = await db.study_packs.study_pack_assets(user_id, pack_id)
                    return [_sanitize_asset(a) for a in assets]

                res = asyncio.run(_with_db(cfg, _list_assets))
                if res is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                return _json_response(start_response, "200 OK", {"assets": res})

            m_v1_dl = _V1_LIB_DL_RE.match(path)
            if m_v1_dl and method == "GET":
                parsed_dl_pack_id = _safe_int64(m_v1_dl.group(1))
                parsed_dl_asset_id = _safe_int64(m_v1_dl.group(2))
                if parsed_dl_pack_id is None or parsed_dl_asset_id is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                pack_id = parsed_dl_pack_id
                asset_id = parsed_dl_asset_id

                async def _get_v1_asset(db: Database) -> dict[str, Any] | None:
                    asset = await db.study_packs.study_asset_get(user_id, asset_id)
                    if asset is None or int(asset["pack_id"]) != pack_id:
                        return None
                    return asset

                asset = asyncio.run(_with_db(cfg, _get_v1_asset))
                if asset is None:
                    resolved = None
                elif str(asset.get("source_kind") or "file") == "file":
                    try:
                        file_path = resolve_private_asset(
                            _assets_root(cfg), str(asset["storage_path"])
                        )
                    except ValueError:
                        resolved = None
                    else:
                        resolved = (
                            (file_path.read_bytes(),
                             str(asset.get("mime_type") or "application/octet-stream"),
                             file_path.name)
                            if file_path.is_file() else None
                        )
                else:
                    resolved = asyncio.run(
                        _with_db(cfg, lambda db: _read_asset(db, user_id, cfg, asset))
                    )
                return _serve_asset(start_response, resolved)

            m_dl = _ASSET_DL_RE.match(path)
            if m_dl and method == "GET":
                parsed_legacy_asset_id = _safe_int64(m_dl.group(1))
                if parsed_legacy_asset_id is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                asset_id = parsed_legacy_asset_id

                async def _get_asset(db: Database) -> dict[str, Any] | None:
                    return await db.study_packs.study_asset_get(user_id, asset_id)

                asset = asyncio.run(_with_db(cfg, _get_asset))
                if asset is None:
                    resolved = None
                elif str(asset.get("source_kind") or "file") == "file":
                    try:
                        file_path = resolve_private_asset(
                            _assets_root(cfg), str(asset["storage_path"])
                        )
                    except ValueError:
                        resolved = None
                    else:
                        resolved = (
                            (file_path.read_bytes(),
                             str(asset.get("mime_type") or "application/octet-stream"),
                             file_path.name)
                            if file_path.is_file() else None
                        )
                else:
                    resolved = asyncio.run(
                        _with_db(cfg, lambda db: _read_asset(db, user_id, cfg, asset))
                    )
                return _serve_asset(start_response, resolved)

            # ------------------------------------------------- Review APIs
            # Review is a Study Pack view: questions are read through the pack
            # that owns them, grouped by it, and titled with the pack's own
            # title. Questions whose source predates Study Packs are returned as
            # explicit legacy groups instead of being attached to a pack they
            # never belonged to.
            if path == "/api/v1/review/groups" and method == "GET":
                params = _query_params(environ)
                limit, offset = _paging(params)

                async def _groups(db: Database) -> dict[str, Any]:
                    groups, total = await db.review.review_groups(
                        user_id, limit=limit, offset=offset
                    )
                    return {
                        "groups": groups,
                        "limit": limit,
                        "offset": offset,
                        "total": total,
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _groups))
                )

            if path == "/api/v1/review/questions" and method == "GET":
                params = _query_params(environ)
                limit, offset = _paging(params)
                review_pack_id: int | None = None
                review_legacy_item_id: int | None = None
                try:
                    if params.get("pack_id"):
                        review_pack_id = int(params["pack_id"])
                    group_key = str(params.get("group_key") or "")
                    if group_key.startswith("pack:"):
                        review_pack_id = int(group_key[len("pack:"):])
                    elif group_key.startswith("legacy:"):
                        review_legacy_item_id = int(group_key[len("legacy:"):])
                    elif group_key:
                        raise ValueError("unknown group")
                except ValueError:
                    return _json_response(
                        start_response, "400 Bad Request", {"error": "invalid group"}
                    )

                async def _r_qs(db: Database) -> dict[str, Any]:
                    questions, total = await db.review.review_questions(
                        user_id,
                        pack_id=review_pack_id,
                        legacy_item_id=review_legacy_item_id,
                        limit=limit,
                        offset=offset,
                    )
                    return {
                        "questions": questions,
                        "limit": limit,
                        "offset": offset,
                        "total": total,
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _r_qs))
                )

            m_rq = _V1_REVIEW_Q_RE.match(path)
            if m_rq and method == "GET":
                parsed_qid = _safe_int64(m_rq.group(1))
                if parsed_qid is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                qid = parsed_qid

                async def _r_q(db: Database) -> dict[str, Any] | None:
                    return await db.review.review_question(user_id, qid)

                res = asyncio.run(_with_db(cfg, _r_q))
                if res is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                return _json_response(start_response, "200 OK", {"question": res})

            if path == "/api/v1/review/answers" and method == "POST":
                body = _read_json_body(environ)
                raw_qid = body.get("question_id")
                raw_chosen = body.get("chosen_index")
                if not isinstance(raw_qid, int) or not isinstance(raw_chosen, int):
                    return _json_response(
                        start_response, "400 Bad Request", {"error": "invalid payload"}
                    )
                answer_qid: int = raw_qid
                answer_choice: int = raw_chosen
                if (
                    isinstance(raw_qid, bool)
                    or isinstance(raw_chosen, bool)
                    or not 0 <= answer_choice <= 3
                ):
                    return _json_response(
                        start_response, "400 Bad Request", {"error": "invalid payload"}
                    )

                async def _r_ans(db: Database) -> dict[str, Any] | None:
                    return await db.review.review_answer(
                        user_id, answer_qid, answer_choice
                    )

                res = asyncio.run(_with_db(cfg, _r_ans))
                if res is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                return _json_response(start_response, "200 OK", res)

            if path == "/api/v1/review/share" and method == "POST":
                body = _read_json_body(environ)
                raw_share_qid = body.get("question_id")
                if not isinstance(raw_share_qid, int) or isinstance(raw_share_qid, bool):
                    return _json_response(
                        start_response, "400 Bad Request", {"error": "invalid payload"}
                    )
                share_qid: int = raw_share_qid

                async def _share(db: Database) -> dict[str, Any] | None:
                    return await db.review.review_share(user_id, share_qid)

                res = asyncio.run(_with_db(cfg, _share))
                if res is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                return _json_response(
                    start_response,
                    "200 OK" if res.get("already_shared") else "201 Created",
                    res,
                )

            # ------------------------------------------ Admin Moderation APIs
            # (Handled by the ``web_admin`` dispatcher above: explore pending
            # and moderate now require an administrative role from the
            # database/ADMIN_IDS and write audit rows for every decision.)

            # ------------------------------------------------ Explore APIs
            if path == "/api/v1/explore/feed" and method == "GET":
                # Cursor-paginated continuous feed. ``limit`` is clamped by the
                # recommender (1..MAX_PAGE_SIZE); ``cursor`` is the opaque token
                # from the previous page. A missing cursor starts a session.
                params = _query_params(environ)
                try:
                    want = int(params.get("limit") or DEFAULT_PAGE_SIZE)
                except (TypeError, ValueError):
                    want = DEFAULT_PAGE_SIZE
                limit = max(1, min(MAX_PAGE_SIZE, want))
                cursor_token = str(params.get("cursor") or "")

                async def _feed(db: Database) -> dict[str, Any]:
                    page = await recommend_explore_page(
                        db, user_id, limit=limit, cursor=cursor_token
                    )
                    return page.as_payload()

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _feed))
                )

            if path in {"/api/v1/explore/impressions", "/api/v1/explore/engagement"} and method == "POST":
                body = _read_json_body(environ)
                impression_qid = body.get("question_id")
                raw_dwell = body.get("dwell_ms")
                # "source_opened" is a real interest signal from the scroll
                # feed: the user expanded the academic citation. It is recorded
                # with a read-level signal so it strengthens the topic affinity
                # without ever awarding points. Everything else is unchanged.
                source_opened = bool(body.get("source_opened"))
                if isinstance(raw_dwell, (bool, float)):
                    return _json_response(
                        start_response, "400 Bad Request", {"error": "invalid payload"}
                    )
                try:
                    dwell_ms = int(raw_dwell or 0)
                except (TypeError, ValueError):
                    return _json_response(
                        start_response, "400 Bad Request", {"error": "invalid payload"}
                    )
                if isinstance(impression_qid, bool) or not isinstance(impression_qid, int) or dwell_ms < 0:
                    return _json_response(
                        start_response, "400 Bad Request", {"error": "invalid payload"}
                    )
                signal = 2 if dwell_ms > 8000 else (1 if dwell_ms < 3000 else 0)
                if source_opened and signal < 2:
                    signal = 2

                async def _imp(db: Database) -> bool:
                    async with db._transaction():
                        exists = await db.db.execute_fetchall(
                            "SELECT 1 FROM explore_questions WHERE question_id = ? AND status = 'approved'",
                            (impression_qid,),
                        )
                        if not exists:
                            return False
                        await db.db.execute(
                            """
                            INSERT INTO explore_impressions(user_id, question_id, shown_at, dwell_ms, signal)
                            VALUES(?, ?, ?, ?, ?)
                            """,
                            (user_id, impression_qid, _utc_now_iso(), dwell_ms, signal),
                        )
                    return True

                if not asyncio.run(_with_db(cfg, _imp)):
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                return _json_response(start_response, "200 OK", {"recorded": True})

            if path == "/api/v1/explore/answers" and method == "POST":
                body = _read_json_body(environ)
                explore_answer_qid = body.get("question_id")
                chosen = body.get("chosen_index")
                raw_dwell = body.get("dwell_ms")
                if isinstance(raw_dwell, (bool, float)):
                    return _json_response(
                        start_response, "400 Bad Request", {"error": "invalid payload"}
                    )
                try:
                    dwell_ms = int(raw_dwell or 0)
                except (TypeError, ValueError):
                    return _json_response(
                        start_response, "400 Bad Request", {"error": "invalid payload"}
                    )
                if (
                    isinstance(explore_answer_qid, bool)
                    or not isinstance(explore_answer_qid, int)
                    or isinstance(chosen, bool)
                    or not isinstance(chosen, int)
                    or chosen < 0
                    or chosen > 3
                ):
                    return _json_response(
                        start_response, "400 Bad Request", {"error": "invalid payload"}
                    )

                async def _e_ans(db: Database) -> dict[str, Any] | None:
                    rows = await db.db.execute_fetchall(
                        """
                        SELECT correct_index, explanation, source_type,
                               source_title, source_author, source_institution,
                               source_url, source_year, source_page_or_section,
                               evidence_level
                        FROM explore_questions
                        WHERE question_id = ? AND status = 'approved'
                        """,
                        (explore_answer_qid,),
                    )
                    first = next(iter(rows), None)
                    if first is None:
                        return None
                    correct_idx = int(first["correct_index"])
                    is_correct = 1 if chosen == correct_idx else 0
                    now = _utc_now_iso()
                    points_awarded = 0
                    async with db._transaction():
                        await db.db.execute(
                            """
                            INSERT INTO explore_impressions(user_id, question_id, shown_at, dwell_ms, signal, is_correct)
                            VALUES(?, ?, ?, ?, 3, ?)
                            """,
                            (user_id, explore_answer_qid, now, max(0, dwell_ms), is_correct),
                        )
                        if is_correct:
                            ref_id = f"explore_q:{explore_answer_qid}"
                            cur = await db.db.execute(
                                """
                                INSERT OR IGNORE INTO reward_points_ledger(user_id, delta, reason, ref_id, created_at)
                                VALUES(?, 10, 'explore_correct_answer', ?, ?)
                                """,
                                (user_id, ref_id, now),
                            )
                            if cur.rowcount > 0:
                                points_awarded = 10
                    # The citation travels with the answer result too, so a
                    # card answered before its feed payload was enriched still
                    # renders its source panel without a second round-trip.
                    source = row_source_payload(dict(first))
                    return {
                        "is_correct": bool(is_correct),
                        "correct_index": correct_idx,
                        "explanation": first["explanation"] or "",
                        "points_awarded": points_awarded,
                        "source": source,
                        "verified": source is not None,
                    }

                res = asyncio.run(_with_db(cfg, _e_ans))
                if res is None:
                    return _json_response(
                        start_response, "404 Not Found", {"error": "not found"}
                    )
                return _json_response(start_response, "200 OK", res)

            # ------------------------------------------------ Rewards APIs
            if path == "/api/v1/rewards/balance" and method == "GET":
                async def _r_bal(db: Database) -> dict[str, Any]:
                    pts = await db.study_packs.reward_points_balance(user_id)
                    hist_rows = await db.db.execute_fetchall(
                        """
                        SELECT entry_id, delta, reason, ref_id, created_at
                        FROM reward_points_ledger
                        WHERE user_id = ?
                        ORDER BY entry_id DESC LIMIT 50
                        """,
                        (user_id,),
                    )
                    return {"balance": int(pts), "history": [dict(r) for r in hist_rows]}

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _r_bal))
                )

            if path == "/api/v1/rewards/catalog" and method == "GET":
                return _json_response(
                    start_response,
                    "200 OK",
                    {"catalog": [c for c in _REWARD_CATALOG if c.get("enabled", True)]},
                )

            if path == "/api/v1/rewards/redeem" and method == "POST":
                body = _read_json_body(environ)
                code = str(body.get("reward_code") or "").strip()
                client_key = body.get("idempotency_key")
                if client_key is None:
                    client_key = environ.get("HTTP_IDEMPOTENCY_KEY")
                if client_key is not None and not isinstance(client_key, str):
                    return _json_response(
                        start_response,
                        "400 Bad Request",
                        {"error": "idempotency_key must be a string"},
                    )

                async def _redeem(db: Database) -> dict[str, Any]:
                    if await db.is_banned(int(user_id)):
                        raise UserBannedError("account is banned")
                    # The catalog, the rules, the debit and the credit grant all
                    # live in one transaction owned by the repository; the handler
                    # only translates the outcome. Client-supplied balances are
                    # never read, and nothing is reported as granted until the
                    # transaction that wrote the credit lot has committed.
                    result = await db.rewards.redeem(
                        user_id, code, idempotency_key=client_key
                    )
                    result["available_seconds"] = int(
                        await db.available_seconds(int(user_id))
                    )
                    return result

                try:
                    result = asyncio.run(_with_db(cfg, _redeem))
                except UserBannedError:
                    return _json_response(
                        start_response, "403 Forbidden", {"error": "user_banned"}
                    )
                except Exception:  # noqa: BLE001 - the transaction rolled back
                    # Nothing was committed: no points were spent and no credit
                    # was granted, so this is the only honest answer.
                    return _json_response(
                        start_response,
                        "500 Internal Server Error",
                        {
                            "error": "redemption_failed",
                            "detail": "no points were deducted and no credit was granted",
                        },
                    )
                if not result.get("ok"):
                    error = str(result.get("error") or "")
                    if error in {"unknown_reward", "reward_expired"}:
                        return _json_response(
                            start_response,
                            "400 Bad Request",
                            {"error": "invalid or disabled reward_code"},
                        )
                    if error == "usage_limit":
                        return _json_response(
                            start_response,
                            "400 Bad Request",
                            {"error": "usage limit reached"},
                        )
                    if error == "insufficient_points":
                        return _json_response(
                            start_response,
                            "400 Bad Request",
                            {
                                "error": "insufficient points",
                                "balance": int(result.get("reward_points") or 0),
                            },
                        )
                    logger.warning("reward redeem returned unexpected error=%s user=%s", error, user_id)
                    return _json_response(
                        start_response,
                        "400 Bad Request",
                        {
                            "error": "redemption_not_completed",
                            "detail": error or "unknown_error",
                        },
                    )

                payload = {
                    "balance": int(result["reward_points"]),
                    "credit_seconds_granted": int(result["credit_seconds_granted"]),
                    "credited": bool(result.get("credited")),
                    "reward_code": str(result["reward_code"]),
                    "redemption_id": int(result["redemption_id"]),
                    "ledger_id": result.get("ledger_id"),
                    "available_seconds": int(result.get("available_seconds") or 0),
                    "idempotent": bool(result.get("idempotent")),
                }
                return _json_response(start_response, "200 OK", payload)

            return _json_response(
                start_response, "404 Not Found", {"error": "not found"}, method=method
            )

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
                    # request must never receive the HTML shell (and the
                    # Telegram SDK loader needs a real failure to trigger its
                    # fallback). Only extension-less view paths fall back to
                    # the SPA entry.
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
                    "error": "miniapp_not_built",
                    "detail": "miniapp/dist is missing; build the Mini App and upload miniapp/dist.",
                },
                method=method,
            )

        return _json_response(
            start_response, "404 Not Found", {"error": "not found"}, method=method
        )

    return app
