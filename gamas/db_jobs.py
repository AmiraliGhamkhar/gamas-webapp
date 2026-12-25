"""SQLite-backed durable job queue repository for the standalone application.

Persists jobs in the ``jobs`` table (migration ``048_durable_jobs.sql``) using
the repository's shared SQLite WAL connection, serialized ``BEGIN IMMEDIATE``
transactions, and query-only read handle.

Concurrency & reliability guarantees:

* **Atomic claiming**: ``claim_next`` executes inside ``BEGIN IMMEDIATE`` using
  a single guarded ``UPDATE ... RETURNING`` statement, so two workers (tasks or
  OS processes) can never claim the same job simultaneously.
* **Leases and fencing tokens**: every claim assigns a fresh ``lease_token``
  and ``locked_until`` deadline. Heartbeats, progress updates, retries,
  completions, failures, and shutdown releases all require matching
  ``(worker_id, lease_token)``; a stalled worker whose lease expired receives
  :class:`LeaseLostError` and cannot overwrite the reclaiming worker's state.
* **Defense-in-depth state machine**: valid transitions are enforced in Python
  (:func:`validate_job_transition`) and in SQLite triggers
  (``trg_jobs_insert_status`` / ``trg_jobs_update_status``).
* **Fair priority scheduling**: higher ``priority`` claims first; within the
  same priority tier, users with fewer currently running jobs are served first,
  then earliest ``available_at`` / ``created_at`` (FIFO per user).
* **Idempotency & capacity limits**: duplicate ``(user_id, idempotency_key)``
  submissions return the existing job atomically without consuming queue
  capacity or creating orphan rows; per-user and global caps are checked inside
  the same ``BEGIN IMMEDIATE`` transaction as the insert.
* **Zero transport coupling**: payloads are strictly bounded JSON objects; no
  transport events, messages, or live file handles are accepted or stored.
"""

from __future__ import annotations
from .errors import GamasError

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import logging
import math
import random
import re
import sqlite3
from typing import Any
import uuid

from .db_core import _rows, iso

logger = logging.getLogger("gamas.db.jobs")

DURABLE_JOB_STATUSES: tuple[str, ...] = (
    "queued",
    "running",
    "retry_wait",
    "completed",
    "failed",
    "cancelled",
)

ACTIVE_DURABLE_STATUSES: frozenset[str] = frozenset({"queued", "running", "retry_wait"})
CLAIMABLE_DURABLE_STATUSES: frozenset[str] = frozenset({"queued", "retry_wait"})
TERMINAL_DURABLE_STATUSES: frozenset[str] = frozenset({"completed", "failed", "cancelled"})
VALID_JOB_SOURCES: frozenset[str] = frozenset({"web", "system"})
# The authoritative durable-job contract: booklets from approved text, and from
# uploaded audio/video transcribed on the server. Documents are extracted before
# admission. Adding a type requires a payload validator, a worker handler
# (``job_service``) and a forward migration updating the ``jobs`` triggers.
JOB_TYPE_TEXT_BOOKLET = "text_booklet"
JOB_TYPE_MEDIA_TRANSCRIPTION = "media_transcription"
#: Review questions generated from an owned booklet (migration 059).
JOB_TYPE_QUESTION_GENERATION = "question_generation"
#: Re-render an edited booklet (and its questions) to PDF/DOCX (migration 059).
JOB_TYPE_BOOKLET_EXPORT = "booklet_export"
#: Job types that produce a booklet from source input and pay the booklet tariff.
BOOKLET_JOB_TYPES: frozenset[str] = frozenset(
    {JOB_TYPE_TEXT_BOOKLET, JOB_TYPE_MEDIA_TRANSCRIPTION}
)
SUPPORTED_JOB_TYPES: frozenset[str] = frozenset(
    {
        JOB_TYPE_TEXT_BOOKLET,
        JOB_TYPE_MEDIA_TRANSCRIPTION,
        JOB_TYPE_QUESTION_GENERATION,
        JOB_TYPE_BOOKLET_EXPORT,
    }
)

VALID_JOB_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "cancelled"}),
    "retry_wait": frozenset({"running", "cancelled"}),
    "running": frozenset({"completed", "failed", "retry_wait", "queued", "cancelled"}),
    "completed": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
}

PRIORITY_LOW = 0
PRIORITY_NORMAL = 50
PRIORITY_HIGH = 100
PRIORITY_URGENT = 200
MIN_PRIORITY = -1000
MAX_PRIORITY = 1000

MAX_ALLOWED_ATTEMPTS = 20
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_MAX_PAYLOAD_BYTES = 1024 * 1024  # 1 MiB JSON payload ceiling
MAX_IDEMPOTENCY_KEY_LEN = 160
MAX_WORKER_ID_LEN = 128
MAX_ERROR_CODE_LEN = 64
MAX_SAFE_ERROR_LEN = 400
MAX_PROGRESS_MESSAGE_LEN = 200
MAX_STAGE_LEN = 64
MAX_RESULT_REFERENCE_BYTES = 64 * 1024

_JOB_TYPE_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,63}$")
_STAGE_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,63}$")
_ERROR_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,63}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_SECRET_RE = re.compile(
    r"(?i)(?:"
    r"\bbearer\s+\S+"
    r"|\bsk-[A-Za-z0-9_-]{8,}"
    r"|\bAIza[0-9A-Za-z_-]{20,}"
    r"|\b\d{6,}:[A-Za-z0-9_-]{20,}"
    r"|\b(?:api[_-]?key|token|secret|password)\s*[:=]\s*\S+"
    r")"
)

_JOB_COLUMNS = (
    "job_id, user_id, submission_id, job_type, source, status, stage, payload, "
    "priority, attempts, max_attempts, available_at, locked_until, worker_id, "
    "lease_token, heartbeat_at, progress, progress_message, error_code, "
    "safe_error_message, result_reference, idempotency_key, created_at, "
    "updated_at, started_at, finished_at, reserved_seconds, billing_status"
)

DEFAULT_QUEUE_FULL_MESSAGE_FA = (
    "صف پردازش پر است؛ لطفاً چند لحظه بعد دوباره بفرستید."
)
DEFAULT_USER_LIMIT_MESSAGE_FA = (
    "شما هم‌اکنون حداکثر تعداد پردازش فعال مجاز را دارید؛ لطفاً تا پایان یکی از آن‌ها صبر کنید."
)
DEFAULT_LEASE_EXPIRED_RETRY_FA = (
    "پردازش به‌دلیل قطع موقت سرویس‌دهنده دوباره در صف قرار گرفت."
)
DEFAULT_LEASE_EXPIRED_FAILED_FA = (
    "مهلت پردازش پس از حداکثر تلاش مجاز به پایان رسید؛ لطفاً دوباره تلاش کنید."
)
DEFAULT_SHUTDOWN_RELEASE_FA = (
    "پردازش به‌دلیل راه‌اندازی مجدد سرویس دوباره در صف قرار گرفت."
)
DEFAULT_CANCELLED_MESSAGE_FA = "پردازش لغو شد."
DEFAULT_SAFE_ERROR_FA = "پردازش با خطا متوقف شد؛ لطفاً دوباره تلاش کنید."


class QueueFullError(GamasError, RuntimeError):
    """The pending queue is at capacity; the work item was not accepted."""


class JobQueueError(GamasError, RuntimeError):
    """Base error for durable job-queue operations."""


class QueueCapacityError(QueueFullError, JobQueueError):
    """Raised when global or per-user queue capacity is exhausted."""

    def __init__(
        self,
        message: str = DEFAULT_QUEUE_FULL_MESSAGE_FA,
        *,
        limit: int,
        current: int,
        scope: str = "global",
    ) -> None:
        self.limit = int(limit)
        self.current = int(current)
        self.scope = str(scope)
        super().__init__(message)


class UserJobLimitError(QueueCapacityError):
    """Raised when one user already has the maximum active durable jobs."""

    def __init__(
        self,
        limit: int,
        current: int,
        message: str = DEFAULT_USER_LIMIT_MESSAGE_FA,
    ) -> None:
        super().__init__(message, limit=limit, current=current, scope="user")


class InvalidJobTransitionError(JobQueueError):
    """Raised on an illegal durable job state transition."""

    def __init__(self, current: str, target: str, *, detail: str = "") -> None:
        self.current = current
        self.target = target
        suffix = f" ({detail})" if detail else ""
        super().__init__(f"invalid job transition {current!r} -> {target!r}{suffix}")


class InvalidJobPayloadError(JobQueueError, ValueError):
    """Raised when a job payload fails schema, type, JSON, or size validation."""


class UnsupportedJobTypeError(InvalidJobPayloadError):
    """Raised before any SQL runs for a type outside ``SUPPORTED_JOB_TYPES``."""

    def __init__(self, job_type: str) -> None:
        self.job_type = job_type
        super().__init__(f"unsupported durable job type: {job_type or 'empty'}")


class JobNotFoundError(JobQueueError):
    """Raised when a referenced durable job does not exist (or fails owner check)."""

    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        super().__init__(f"job not found: {job_id}")


class LeaseLostError(JobQueueError):
    """Raised when a worker mutates a job whose lease expired or moved on."""

    def __init__(self, job_id: str, reason: str = "lease lost or expired") -> None:
        self.job_id = job_id
        self.reason = reason
        super().__init__(f"lease lost for job {job_id}: {reason}")


class DuplicateJobError(JobQueueError):
    """Raised when ``on_duplicate='raise'`` encounters an existing idempotency key."""

    def __init__(self, existing: JobRecord) -> None:
        self.existing = existing
        super().__init__(f"duplicate job for idempotency_key (existing={existing.job_id})")


def new_durable_job_id(submission_id: int | None = None) -> str:
    """Return a unique, URL- and log-safe job identifier."""
    suffix = uuid.uuid4().hex[:12]
    if submission_id is not None:
        return f"job-{int(submission_id)}-{suffix}"
    return f"job-{uuid.uuid4().hex}"


def iso_utc_precise(value: datetime) -> str:
    """Canonical UTC ISO-8601 string with fixed microsecond precision.

    Fixed precision ensures lexicographical ordering in SQLite B-tree indexes
    matches chronological ordering down to the microsecond.
    """
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.isoformat(timespec="microseconds")


def parse_iso_utc(raw: str) -> datetime:
    """Parse an ISO-8601 timestamp into an aware UTC :class:`datetime`."""
    parsed = datetime.fromisoformat(str(raw))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def validate_job_transition(current: str, target: str) -> None:
    """Raise :class:`InvalidJobTransitionError` unless ``current -> target`` is valid."""
    if current not in VALID_JOB_TRANSITIONS:
        raise InvalidJobTransitionError(current, target, detail="unknown current status")
    if target not in VALID_JOB_TRANSITIONS:
        raise InvalidJobTransitionError(current, target, detail="unknown target status")
    if target not in VALID_JOB_TRANSITIONS[current]:
        detail = "terminal status" if current in TERMINAL_DURABLE_STATUSES else "disallowed"
        raise InvalidJobTransitionError(current, target, detail=detail)


def sanitize_safe_error(
    message: str | None,
    *,
    fallback: str = DEFAULT_SAFE_ERROR_FA,
    max_length: int = MAX_SAFE_ERROR_LEN,
) -> str:
    """Strip stack traces, secret tokens, and control characters from error text."""
    text = str(message or "").strip()
    if not text or "Traceback (most recent call last)" in text:
        return fallback[:max_length]
    text = _CONTROL_CHAR_RE.sub(" ", text)
    text = " ".join(text.split())
    text = _SECRET_RE.sub("[redacted]", text)
    if not text:
        return fallback[:max_length]
    return text[:max_length]


def normalize_error_code(code: str | None, *, default: str = "internal_error") -> str:
    cleaned = str(code or "").strip().lower()
    if not cleaned:
        return default
    cleaned = re.sub(r"[^a-z0-9_.:-]+", "_", cleaned).strip("_.:-")
    if not cleaned or not _ERROR_CODE_RE.fullmatch(cleaned[:MAX_ERROR_CODE_LEN]):
        return default
    return cleaned[:MAX_ERROR_CODE_LEN]


def normalize_stage(stage: str | None, *, default: str = "running") -> str:
    cleaned = str(stage or "").strip().lower()
    if not cleaned or not _STAGE_RE.fullmatch(cleaned):
        return default
    return cleaned[:MAX_STAGE_LEN]


def normalize_progress_message(message: str | None) -> str:
    text = _CONTROL_CHAR_RE.sub(" ", str(message or ""))
    return " ".join(text.split())[:MAX_PROGRESS_MESSAGE_LEN]


def normalize_source(source: str | None, *, default: str = "web") -> str:
    cleaned = str(source if source is not None else default).strip().lower()
    if cleaned not in VALID_JOB_SOURCES:
        raise InvalidJobPayloadError(
            f"source must be one of {sorted(VALID_JOB_SOURCES)}, got {source!r}"
        )
    return cleaned


def normalize_idempotency_key(key: str | None) -> str | None:
    if key is None:
        return None
    if not isinstance(key, str):
        raise InvalidJobPayloadError("idempotency_key must be a string")
    cleaned = key.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_IDEMPOTENCY_KEY_LEN:
        raise InvalidJobPayloadError(
            f"idempotency_key exceeds {MAX_IDEMPOTENCY_KEY_LEN} characters"
        )
    if _CONTROL_CHAR_RE.search(cleaned):
        raise InvalidJobPayloadError("idempotency_key must not contain control characters")
    return cleaned


def serialize_payload(
    payload: dict[str, Any] | None,
    *,
    max_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
) -> str:
    """Validate and canonically serialize a normalized JSON object payload."""
    if payload is None:
        return "{}"
    if not isinstance(payload, dict):
        raise InvalidJobPayloadError("job payload must be a JSON object (dict)")
    try:
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise InvalidJobPayloadError(
            f"job payload is not strictly JSON-serializable: {type(exc).__name__}"
        ) from exc
    byte_len = len(encoded.encode("utf-8"))
    if byte_len > max(1024, int(max_bytes)):
        raise InvalidJobPayloadError(
            f"job payload size ({byte_len} bytes) exceeds maximum ({int(max_bytes)} bytes)"
        )
    return encoded


def serialize_result_reference(
    result: str | dict[str, Any] | None,
    *,
    max_bytes: int = MAX_RESULT_REFERENCE_BYTES,
) -> str | None:
    """Serialize an optional result reference (opaque string or JSON object)."""
    if result is None:
        return None
    if isinstance(result, dict):
        try:
            encoded = json.dumps(
                result,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
                allow_nan=False,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"result_reference dict is not JSON-serializable: {type(exc).__name__}"
            ) from exc
    elif isinstance(result, str):
        encoded = result.strip()
        if not encoded:
            return None
    else:
        raise TypeError("result_reference must be a dict, str, or None")
    if len(encoded.encode("utf-8")) > max_bytes:
        raise ValueError(f"result_reference exceeds {max_bytes} bytes")
    return encoded


def compute_backoff_seconds(
    attempt: int,
    *,
    base_seconds: float = 5.0,
    max_seconds: float = 300.0,
    factor: float = 2.0,
    jitter_ratio: float = 0.0,
    retry_after: float | None = None,
) -> float:
    """Bounded exponential backoff delay in seconds for failed attempt *attempt*."""
    base = max(0.0, float(base_seconds))
    ceiling = max(base, float(max_seconds))
    mult = max(1.0, float(factor))
    if retry_after is not None and math.isfinite(retry_after) and retry_after >= 0.0:
        return min(ceiling, float(retry_after))
    if base == 0.0:
        return 0.0
    exponent = max(0, min(30, int(attempt) - 1))
    delay = min(ceiling, base * (mult ** exponent))
    jitter = max(0.0, min(0.5, float(jitter_ratio)))
    if jitter > 0.0 and delay > 0.0:
        delay = min(ceiling, max(0.0, delay * random.uniform(1.0 - jitter, 1.0 + jitter)))
    return delay


def _validate_user_id(user_id: int) -> int:
    if isinstance(user_id, bool) or not isinstance(user_id, int):
        raise ValueError("user_id must be an integer")
    if user_id < -(2**63) or user_id >= 2**63:
        raise ValueError("user_id out of int64 range")
    return user_id


def _validate_worker_id(worker_id: str) -> str:
    if not isinstance(worker_id, str):
        raise ValueError("worker_id must be a string")
    cleaned = worker_id.strip()
    if not cleaned or len(cleaned) > MAX_WORKER_ID_LEN or _CONTROL_CHAR_RE.search(cleaned):
        raise ValueError("invalid worker_id")
    return cleaned


def _validate_lease_seconds(lease_seconds: float) -> float:
    val = float(lease_seconds)
    if not math.isfinite(val) or val <= 0.0 or val > 86400.0:
        raise ValueError("lease_seconds must be > 0 and <= 86400")
    return val


@dataclass(frozen=True, slots=True)
class JobRecord:
    """Immutable snapshot of one durable job row."""

    job_id: str
    user_id: int
    job_type: str
    status: str
    payload: dict[str, Any]
    priority: int
    attempts: int
    max_attempts: int
    available_at: str
    locked_until: str | None
    worker_id: str | None
    heartbeat_at: str | None
    progress: int
    error_code: str | None
    safe_error_message: str | None
    result_reference: str | None
    idempotency_key: str | None
    created_at: str
    updated_at: str
    started_at: str | None
    finished_at: str | None
    submission_id: int | None = None
    source: str = "web"
    stage: str = "queued"
    lease_token: str | None = None
    progress_message: str = ""
    #: Credit reserved for this job (0 = free or unlimited user).
    reserved_seconds: int = 0
    #: Reservation lifecycle: none -> reserved -> settled | released.
    billing_status: str = "none"

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_DURABLE_STATUSES

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_DURABLE_STATUSES

    def parsed_result_reference(self) -> Any:
        """Decode ``result_reference`` as JSON when applicable, else return raw string."""
        raw = self.result_reference
        if raw is None:
            return None
        stripped = raw.strip()
        if stripped.startswith(("{", "[")):
            try:
                return json.loads(stripped)
            except ValueError:
                return raw
        return raw

    def to_public_dict(self, *, include_user_id: bool = False) -> dict[str, Any]:
        """Sanitized projection safe for APIs and logs (excludes payload & lease_token)."""
        out: dict[str, Any] = {
            "job_id": self.job_id,
            "job_type": self.job_type,
            "source": self.source,
            "submission_id": self.submission_id,
            "status": self.status,
            "stage": self.stage,
            "priority": self.priority,
            "attempts": self.attempts,
            "max_attempts": self.max_attempts,
            "progress": self.progress,
            "progress_message": self.progress_message,
            "error_code": self.error_code,
            "safe_error_message": self.safe_error_message,
            "result_reference": self.parsed_result_reference(),
            "idempotency_key": self.idempotency_key,
            "available_at": self.available_at,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "reserved_seconds": self.reserved_seconds,
            "billing_status": self.billing_status,
        }
        if include_user_id:
            out["user_id"] = self.user_id
        return out


@dataclass(frozen=True, slots=True)
class EnqueueResult:
    """Outcome of :meth:`JobRepository.enqueue`."""

    job: JobRecord
    created: bool
    deduplicated: bool = False


def _row_to_record(row: sqlite3.Row) -> JobRecord:
    raw_payload = row["payload"]
    try:
        parsed = json.loads(raw_payload) if raw_payload else {}
    except (TypeError, ValueError):
        parsed = {}
    if not isinstance(parsed, dict):
        parsed = {}
    return JobRecord(
        job_id=str(row["job_id"]),
        user_id=int(row["user_id"]),
        submission_id=(
            int(row["submission_id"]) if row["submission_id"] is not None else None
        ),
        job_type=str(row["job_type"]),
        source=str(row["source"]),
        status=str(row["status"]),
        stage=str(row["stage"]),
        payload=parsed,
        priority=int(row["priority"]),
        attempts=int(row["attempts"]),
        max_attempts=int(row["max_attempts"]),
        available_at=str(row["available_at"]),
        locked_until=(
            str(row["locked_until"]) if row["locked_until"] is not None else None
        ),
        worker_id=str(row["worker_id"]) if row["worker_id"] is not None else None,
        lease_token=(
            str(row["lease_token"]) if row["lease_token"] is not None else None
        ),
        heartbeat_at=(
            str(row["heartbeat_at"]) if row["heartbeat_at"] is not None else None
        ),
        progress=int(row["progress"]),
        progress_message=str(row["progress_message"] or ""),
        error_code=str(row["error_code"]) if row["error_code"] is not None else None,
        safe_error_message=(
            str(row["safe_error_message"])
            if row["safe_error_message"] is not None
            else None
        ),
        result_reference=(
            str(row["result_reference"])
            if row["result_reference"] is not None
            else None
        ),
        idempotency_key=(
            str(row["idempotency_key"]) if row["idempotency_key"] is not None else None
        ),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        started_at=str(row["started_at"]) if row["started_at"] is not None else None,
        finished_at=str(row["finished_at"]) if row["finished_at"] is not None else None,
        reserved_seconds=int(row["reserved_seconds"] or 0),
        billing_status=str(row["billing_status"] or "none"),
    )


class JobRepository:
    """Single-responsibility persistence slice for durable background jobs."""

    def __init__(self, core: Any) -> None:
        self._core = core

    def _now_dt(self) -> datetime:
        now = self._core._now()
        if now.tzinfo is None:
            return now.replace(tzinfo=timezone.utc)
        return now.astimezone(timezone.utc)

    # --------------------------------------------------------------- enqueue
    async def enqueue(
        self,
        *,
        user_id: int,
        job_type: str,
        payload: dict[str, Any] | None = None,
        source: str = "web",
        priority: int = PRIORITY_NORMAL,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        available_at: datetime | None = None,
        idempotency_key: str | None = None,
        submission_id: int | None = None,
        job_id: str | None = None,
        max_active_per_user: int | None = None,
        max_queued_global: int | None = None,
        max_active_global: int | None = None,
        max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
        on_duplicate: str = "return",
    ) -> EnqueueResult:
        """Atomically enqueue a durable job with idempotency and capacity checks.

        ``on_duplicate`` controls behavior when ``(user_id, idempotency_key)``
        already exists: ``"return"`` (default) returns the existing job without
        charging capacity; ``"raise"`` raises :class:`DuplicateJobError`.
        """
        uid = _validate_user_id(user_id)
        jtype = str(job_type or "").strip().lower()
        if jtype not in SUPPORTED_JOB_TYPES:
            raise UnsupportedJobTypeError(jtype)
        if not _JOB_TYPE_RE.fullmatch(jtype):
            raise InvalidJobPayloadError(f"invalid job_type: {job_type!r}")
        src = str(source or "web").strip().lower()
        if src not in VALID_JOB_SOURCES:
            raise InvalidJobPayloadError(f"invalid job source: {source!r}")
        if isinstance(priority, bool) or not isinstance(priority, int):
            raise InvalidJobPayloadError("priority must be an integer")
        if priority < MIN_PRIORITY or priority > MAX_PRIORITY:
            raise InvalidJobPayloadError(
                f"priority must be between {MIN_PRIORITY} and {MAX_PRIORITY}"
            )
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int):
            raise InvalidJobPayloadError("max_attempts must be an integer")
        if max_attempts < 1 or max_attempts > MAX_ALLOWED_ATTEMPTS:
            raise InvalidJobPayloadError(
                f"max_attempts must be between 1 and {MAX_ALLOWED_ATTEMPTS}"
            )
        if on_duplicate not in {"return", "raise"}:
            raise ValueError("on_duplicate must be 'return' or 'raise'")

        idem_key = normalize_idempotency_key(idempotency_key)
        payload_json = serialize_payload(payload, max_bytes=max_payload_bytes)
        jid = (
            str(job_id).strip()
            if job_id is not None and str(job_id).strip()
            else new_durable_job_id(submission_id)
        )
        if len(jid) > 128 or _CONTROL_CHAR_RE.search(jid):
            raise InvalidJobPayloadError("invalid job_id")
        sub_id = int(submission_id) if submission_id is not None else None

        try:
            async with self._core._transaction():
                if idem_key is not None:
                    existing_rows = await _rows(
                        self._core.db,
                        f"SELECT {_JOB_COLUMNS} FROM jobs "
                        "WHERE user_id = ? AND idempotency_key = ? LIMIT 1",
                        (uid, idem_key),
                    )
                    if existing_rows:
                        existing = _row_to_record(existing_rows[0])
                        if on_duplicate == "raise":
                            raise DuplicateJobError(existing)
                        return EnqueueResult(job=existing, created=False, deduplicated=True)

                await self._enforce_capacity_locked(
                    uid,
                    max_active_per_user=max_active_per_user,
                    max_queued_global=max_queued_global,
                    max_active_global=max_active_global,
                )

                now_dt = self._now_dt()
                now_str = iso_utc_precise(now_dt)
                avail_str = iso_utc_precise(available_at) if available_at is not None else now_str

                rows = list(
                    await self._core.db.execute_fetchall(
                        "INSERT INTO jobs("
                        "job_id, user_id, submission_id, job_type, source, status, stage, "
                        "payload, priority, attempts, max_attempts, available_at, "
                        "progress, progress_message, idempotency_key, created_at, updated_at"
                        ") VALUES (?, ?, ?, ?, ?, 'queued', 'queued', ?, ?, 0, ?, ?, 0, '', ?, ?, ?) "
                        f"RETURNING {_JOB_COLUMNS}",
                        (
                            jid,
                            uid,
                            sub_id,
                            jtype,
                            src,
                            payload_json,
                            priority,
                            max_attempts,
                            avail_str,
                            idem_key,
                            now_str,
                            now_str,
                        ),
                    )
                )
                record = _row_to_record(rows[0])
        except sqlite3.IntegrityError:
            # Handle race against a concurrent writer with the same idempotency key.
            if idem_key is not None:
                again = await self.get_by_idempotency_key(uid, idem_key)
                if again is not None:
                    if on_duplicate == "raise":
                        raise DuplicateJobError(again) from None
                    return EnqueueResult(job=again, created=False, deduplicated=True)
            raise

        logger.info(
            "durable_job_enqueued job_id=%s job_type=%s source=%s submission=%s priority=%d max_attempts=%d",
            record.job_id,
            record.job_type,
            record.source,
            record.submission_id,
            record.priority,
            record.max_attempts,
        )
        return EnqueueResult(job=record, created=True, deduplicated=False)

    async def enqueue_with_submission(
        self,
        *,
        user_id: int,
        job_type: str,
        submission_kind: str,
        filename: str | None,
        payload: dict[str, Any] | None = None,
        source: str = "web",
        priority: int = PRIORITY_NORMAL,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        available_at: datetime | None = None,
        idempotency_key: str | None = None,
        job_id: str | None = None,
        max_active_per_user: int | None = None,
        max_queued_global: int | None = None,
        max_active_global: int | None = None,
        max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
        pack_title: str | None = None,
        pack_source_type: str | None = None,
        on_duplicate: str = "return",
        reserved_seconds: int = 0,
    ) -> EnqueueResult:
        """Atomically create a ``submissions`` row, optional ``study_packs`` row, and ``jobs`` row.

        Idempotency is checked *before* inserting the submission, so duplicate
        requests never create orphan submissions or Study Packs and never fail
        spuriously when the queue is full.

        When ``reserved_seconds > 0`` the credit reservation is part of the same
        transaction: the balance is checked, the ``holds`` row and its FIFO
        allocations are written, and ``jobs.reserved_seconds``/``billing_status``
        are stamped before the commit. A job therefore can never exist without
        the credits that fund it, and an insufficient balance rolls back the
        submission, the Study Pack and the job together.
        """
        uid = _validate_user_id(user_id)
        jtype = str(job_type or "").strip().lower()
        if jtype not in SUPPORTED_JOB_TYPES:
            raise UnsupportedJobTypeError(jtype)
        if not _JOB_TYPE_RE.fullmatch(jtype):
            raise InvalidJobPayloadError(f"invalid job_type: {job_type!r}")
        src = str(source or "web").strip().lower()
        if src not in VALID_JOB_SOURCES:
            raise InvalidJobPayloadError(f"invalid job source: {source!r}")
        if isinstance(priority, bool) or not isinstance(priority, int) or not (
            MIN_PRIORITY <= priority <= MAX_PRIORITY
        ):
            raise InvalidJobPayloadError(
                f"priority must be an integer between {MIN_PRIORITY} and {MAX_PRIORITY}"
            )
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not (
            1 <= max_attempts <= MAX_ALLOWED_ATTEMPTS
        ):
            raise InvalidJobPayloadError(
                f"max_attempts must be an integer between 1 and {MAX_ALLOWED_ATTEMPTS}"
            )
        if on_duplicate not in {"return", "raise"}:
            raise ValueError("on_duplicate must be 'return' or 'raise'")

        if isinstance(reserved_seconds, bool) or not isinstance(reserved_seconds, int):
            raise InvalidJobPayloadError("reserved_seconds must be an integer")
        if reserved_seconds < 0 or reserved_seconds > 86_400:
            raise InvalidJobPayloadError(
                "reserved_seconds must be between 0 and 86400"
            )
        idem_key = normalize_idempotency_key(idempotency_key)
        base_payload = dict(payload) if payload is not None else {}
        # Validate payload upfront before starting the write transaction.
        serialize_payload(base_payload, max_bytes=max_payload_bytes)
        charge = int(reserved_seconds)

        async with self._core._transaction():
            if idem_key is not None:
                existing_rows = await _rows(
                    self._core.db,
                    f"SELECT {_JOB_COLUMNS} FROM jobs "
                    "WHERE user_id = ? AND idempotency_key = ? LIMIT 1",
                    (uid, idem_key),
                )
                if existing_rows:
                    existing = _row_to_record(existing_rows[0])
                    if on_duplicate == "raise":
                        raise DuplicateJobError(existing)
                    return EnqueueResult(job=existing, created=False, deduplicated=True)

            await self._enforce_capacity_locked(
                uid,
                max_active_per_user=max_active_per_user,
                max_queued_global=max_queued_global,
                max_active_global=max_active_global,
                include_unlinked_submissions=True,
            )

            now_dt = self._now_dt()
            now_sec = iso(now_dt)
            now_str = iso_utc_precise(now_dt)
            avail_str = iso_utc_precise(available_at) if available_at is not None else now_str

            sub_cur = await self._core.db.execute(
                "INSERT INTO submissions(user_id, kind, filename, status, created_at) "
                "VALUES (?, ?, ?, 'pending', ?)",
                (uid, str(submission_kind), filename, now_sec),
            )
            submission_id = int(sub_cur.lastrowid or 0)
            base_payload["submission_id"] = submission_id

            if pack_title is not None:
                clean_title = (pack_title or "").strip()[:200] or "بستهٔ مطالعاتی"
                clean_name = (filename or "").strip()[:255]
                pack_cur = await self._core.db.execute(
                    "INSERT INTO study_packs("
                    "user_id, title, source_type, status, created_at, updated_at, "
                    "submission_id, source_filename"
                    ") VALUES (?, ?, ?, 'processing', ?, ?, ?, ?)",
                    (
                        uid,
                        clean_title,
                        str(pack_source_type or submission_kind or "upload"),
                        now_str,
                        now_str,
                        submission_id,
                        clean_name,
                    ),
                )
                base_payload["pack_id"] = int(pack_cur.lastrowid or 0)

            payload_json = serialize_payload(base_payload, max_bytes=max_payload_bytes)
            jid = (job_id or "").strip() or new_durable_job_id(submission_id)
            billing_status = "none"
            if charge > 0:
                # Raises InsufficientBalanceError/UserBannedError, rolling back
                # the submission and Study Pack inserted above.
                hold_state = await self._core._reserve_locked(
                    uid, submission_id, charge
                )
                if hold_state in {"reserved", "held"}:
                    billing_status = "reserved"
                elif hold_state == "settled":
                    # Idempotent replay of an already settled submission.
                    billing_status = "settled"
            rows = list(
                await self._core.db.execute_fetchall(
                    "INSERT INTO jobs("
                    "job_id, user_id, submission_id, job_type, source, status, stage, "
                    "payload, priority, attempts, max_attempts, available_at, "
                    "progress, progress_message, idempotency_key, created_at, updated_at, "
                    "reserved_seconds, billing_status"
                    ") VALUES (?, ?, ?, ?, ?, 'queued', 'queued', ?, ?, 0, ?, ?, 0, '', "
                    "?, ?, ?, ?, ?) "
                    f"RETURNING {_JOB_COLUMNS}",
                    (
                        jid,
                        uid,
                        submission_id,
                        jtype,
                        src,
                        payload_json,
                        priority,
                        max_attempts,
                        avail_str,
                        idem_key,
                        now_str,
                        now_str,
                        charge if billing_status in {"reserved", "settled"} else 0,
                        billing_status,
                    ),
                )
            )
            record = _row_to_record(rows[0])

        logger.info(
            "durable_job_enqueued job_id=%s job_type=%s source=%s submission=%s priority=%d "
            "max_attempts=%d reserved_seconds=%d billing_status=%s",
            record.job_id,
            record.job_type,
            record.source,
            record.submission_id,
            record.priority,
            record.max_attempts,
            record.reserved_seconds,
            record.billing_status,
        )
        return EnqueueResult(job=record, created=True, deduplicated=False)

    async def _enforce_capacity_locked(
        self,
        user_id: int,
        *,
        max_active_per_user: int | None,
        max_queued_global: int | None,
        max_active_global: int | None,
        include_unlinked_submissions: bool = False,
    ) -> None:
        if max_active_per_user is not None:
            limit = int(max_active_per_user)
            if limit < 1:
                raise ValueError("max_active_per_user must be >= 1")
            rows = await _rows(
                self._core.db,
                "SELECT COUNT(*) FROM jobs "
                "WHERE user_id = ? AND status IN ('queued', 'running', 'retry_wait')",
                (user_id,),
            )
            active_for_user = int(rows[0][0]) if rows else 0
            if include_unlinked_submissions:
                # Also count legacy pending/processing submissions without a jobs row.
                sub_rows = await _rows(
                    self._core.db,
                    "SELECT COUNT(*) FROM submissions s "
                    "WHERE s.user_id = ? AND s.status IN ('pending', 'processing') "
                    "AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.submission_id = s.submission_id)",
                    (user_id,),
                )
                active_for_user += int(sub_rows[0][0]) if sub_rows else 0
            if active_for_user >= limit:
                raise UserJobLimitError(limit=limit, current=active_for_user)

        if max_queued_global is not None:
            limit = int(max_queued_global)
            if limit < 1:
                raise ValueError("max_queued_global must be >= 1")
            rows = await _rows(
                self._core.db,
                "SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'retry_wait')",
            )
            pending_global = int(rows[0][0]) if rows else 0
            if pending_global >= limit:
                raise QueueCapacityError(
                    DEFAULT_QUEUE_FULL_MESSAGE_FA,
                    limit=limit,
                    current=pending_global,
                    scope="global",
                )

        if max_active_global is not None:
            limit = int(max_active_global)
            if limit < 1:
                raise ValueError("max_active_global must be >= 1")
            rows = await _rows(
                self._core.db,
                "SELECT COUNT(*) FROM jobs "
                "WHERE status IN ('queued', 'running', 'retry_wait')",
            )
            active_global = int(rows[0][0]) if rows else 0
            if active_global >= limit:
                raise QueueCapacityError(
                    DEFAULT_QUEUE_FULL_MESSAGE_FA,
                    limit=limit,
                    current=active_global,
                    scope="global_active",
                )

    # ---------------------------------------------------------- atomic claims
    async def claim_next(
        self,
        *,
        worker_id: str,
        lease_seconds: float,
        job_types: Collection[str] | None = None,
        sources: Collection[str] | None = None,
        max_running_per_user: int | None = None,
        max_running_global: int | None = None,
    ) -> JobRecord | None:
        """Atomically claim the next eligible job, returning ``None`` when idle.

        Ordering is ``priority DESC``, fewest currently running jobs for that
        user ``ASC`` (preventing one user's backlog from starving another),
        ``available_at ASC``, ``created_at ASC``, ``rowid ASC``.
        """
        wid = _validate_worker_id(worker_id)
        lease = _validate_lease_seconds(lease_seconds)

        filters: list[str] = [
            "j.status IN ('queued', 'retry_wait')",
            "j.available_at <= ?",
            "j.attempts < j.max_attempts",
        ]
        now_dt = self._now_dt()
        now_str = iso_utc_precise(now_dt)
        lock_str = iso_utc_precise(now_dt + timedelta(seconds=lease))
        token = uuid.uuid4().hex
        filter_params: list[Any] = [now_str]

        allowed_types = set(SUPPORTED_JOB_TYPES)
        if job_types is not None:
            allowed_types.intersection_update(
                str(t).strip().lower() for t in job_types if str(t).strip()
            )
        clean_types = sorted(allowed_types)
        if not clean_types:
            return None
        placeholders = ",".join("?" for _ in clean_types)
        filters.append(f"j.job_type IN ({placeholders})")
        filter_params.extend(clean_types)

        if sources is not None:
            clean_sources = sorted({str(s).strip().lower() for s in sources if str(s).strip()})
            if not clean_sources:
                return None
            placeholders = ",".join("?" for _ in clean_sources)
            filters.append(f"j.source IN ({placeholders})")
            filter_params.extend(clean_sources)

        if max_running_per_user is not None:
            per_user_cap = max(1, int(max_running_per_user))
            filters.append(
                "(SELECT COUNT(*) FROM jobs r "
                "WHERE r.user_id = j.user_id AND r.status = 'running') < ?"
            )
            filter_params.append(per_user_cap)

        where_sql = " AND ".join(filters)
        sql = (
            "WITH candidate AS ("
            "  SELECT j.job_id FROM jobs j "
            f"  WHERE {where_sql} "
            "  ORDER BY "
            "    j.priority DESC, "
            "    (SELECT COUNT(*) FROM jobs r "
            "     WHERE r.user_id = j.user_id AND r.status = 'running') ASC, "
            "    j.available_at ASC, "
            "    j.created_at ASC, "
            "    j.rowid ASC "
            "  LIMIT 1"
            ") "
            "UPDATE jobs "
            "SET status = 'running', "
            "    stage = 'running', "
            "    attempts = attempts + 1, "
            "    worker_id = ?, "
            "    lease_token = ?, "
            "    locked_until = ?, "
            "    heartbeat_at = ?, "
            "    started_at = COALESCE(started_at, ?), "
            "    updated_at = ? "
            "WHERE job_id = (SELECT job_id FROM candidate) "
            "  AND status IN ('queued', 'retry_wait') "
            "  AND available_at <= ? "
            "  AND attempts < max_attempts "
            f"RETURNING {_JOB_COLUMNS}"
        )

        async with self._core._transaction():
            if max_running_global is not None:
                cap = max(1, int(max_running_global))
                cnt_rows = await _rows(
                    self._core.db,
                    "SELECT COUNT(*) FROM jobs WHERE status = 'running'",
                )
                if cnt_rows and int(cnt_rows[0][0]) >= cap:
                    return None
            # Re-read the clock once the write lock is held so timestamps stay monotonic.
            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            lock_str = iso_utc_precise(now_dt + timedelta(seconds=lease))
            filter_params[0] = now_str
            rows = list(
                await self._core.db.execute_fetchall(
                    sql,
                    (
                        *filter_params,
                        wid,
                        token,
                        lock_str,
                        now_str,
                        now_str,
                        now_str,
                        now_str,
                    ),
                )
            )
            if not rows:
                return None
            record = _row_to_record(rows[0])

        logger.info(
            "durable_job_claimed job_id=%s job_type=%s worker=%s attempt=%d/%d",
            record.job_id,
            record.job_type,
            wid,
            record.attempts,
            record.max_attempts,
        )
        return record

    async def claim_specific(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_seconds: float,
        ignore_available_at: bool = False,
    ) -> JobRecord | None:
        """Atomically claim one known ``job_id`` if currently claimable."""
        wid = _validate_worker_id(worker_id)
        lease = _validate_lease_seconds(lease_seconds)
        token = uuid.uuid4().hex
        async with self._core._transaction():
            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            lock_str = iso_utc_precise(now_dt + timedelta(seconds=lease))
            avail_clause = "" if ignore_available_at else "AND available_at <= ? "
            params: list[Any] = [
                wid,
                token,
                lock_str,
                now_str,
                now_str,
                now_str,
                str(job_id),
            ]
            if not ignore_available_at:
                params.append(now_str)
            rows = list(
                await self._core.db.execute_fetchall(
                    "UPDATE jobs "
                    "SET status = 'running', "
                    "    stage = 'running', "
                    "    attempts = attempts + 1, "
                    "    worker_id = ?, "
                    "    lease_token = ?, "
                    "    locked_until = ?, "
                    "    heartbeat_at = ?, "
                    "    started_at = COALESCE(started_at, ?), "
                    "    updated_at = ? "
                    "WHERE job_id = ? "
                    "  AND status IN ('queued', 'retry_wait') "
                    f"  {avail_clause}"
                    "  AND attempts < max_attempts "
                    f"RETURNING {_JOB_COLUMNS}",
                    tuple(params),
                )
            )
            return _row_to_record(rows[0]) if rows else None

    # ------------------------------------------------- lease & progress ops
    async def heartbeat(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
        lease_seconds: float,
        progress: int | None = None,
        stage: str | None = None,
        progress_message: str | None = None,
    ) -> JobRecord:
        """Renew the lease of a running job; fenced by ``(worker_id, lease_token)``."""
        wid = _validate_worker_id(worker_id)
        lease = _validate_lease_seconds(lease_seconds)
        async with self._core._transaction():
            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            lock_str = iso_utc_precise(now_dt + timedelta(seconds=lease))
            updates = ["locked_until = ?", "heartbeat_at = ?", "updated_at = ?"]
            params: list[Any] = [lock_str, now_str, now_str]
            if progress is not None:
                clamped = max(0, min(100, int(progress)))
                updates.append("progress = MAX(progress, ?)")
                params.append(clamped)
            if stage is not None:
                updates.append("stage = ?")
                params.append(normalize_stage(stage))
            if progress_message is not None:
                updates.append("progress_message = ?")
                params.append(normalize_progress_message(progress_message))
            params.extend([str(job_id), wid, str(lease_token)])
            rows = list(
                await self._core.db.execute_fetchall(
                    f"UPDATE jobs SET {', '.join(updates)} "
                    "WHERE job_id = ? AND status = 'running' "
                    "  AND worker_id = ? AND lease_token = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    tuple(params),
                )
            )
            if not rows:
                await self._raise_lease_error_locked(str(job_id), wid, str(lease_token))
            return _row_to_record(rows[0])

    async def assert_lease_active(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
    ) -> None:
        """Raise :class:`LeaseLostError` unless *(worker_id, lease_token)* owns a live lease."""
        wid = _validate_worker_id(worker_id)
        now_str = iso_utc_precise(self._now_dt())
        rows = await _rows(
            self._core.db,
            "SELECT 1 FROM jobs "
            "WHERE job_id = ? AND status = 'running' "
            "  AND worker_id = ? AND lease_token = ? "
            "  AND locked_until > ?",
            (str(job_id), wid, str(lease_token), now_str),
        )
        if not rows:
            raise LeaseLostError(
                str(job_id), "worker lease expired or reassigned"
            )

    async def update_progress(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
        progress: int,
        stage: str | None = None,
        progress_message: str | None = None,
        extend_lease_seconds: float | None = None,
    ) -> JobRecord:
        """Persist monotonic progress (``0..100``) for a running leased job."""
        wid = _validate_worker_id(worker_id)
        clamped = max(0, min(100, int(progress)))
        async with self._core._transaction():
            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            updates = ["progress = MAX(progress, ?)", "heartbeat_at = ?", "updated_at = ?"]
            params: list[Any] = [clamped, now_str, now_str]
            if stage is not None:
                updates.append("stage = ?")
                params.append(normalize_stage(stage))
            if progress_message is not None:
                updates.append("progress_message = ?")
                params.append(normalize_progress_message(progress_message))
            if extend_lease_seconds is not None:
                lease = _validate_lease_seconds(extend_lease_seconds)
                updates.append("locked_until = ?")
                params.append(iso_utc_precise(now_dt + timedelta(seconds=lease)))
            params.extend([str(job_id), wid, str(lease_token)])
            rows = list(
                await self._core.db.execute_fetchall(
                    f"UPDATE jobs SET {', '.join(updates)} "
                    "WHERE job_id = ? AND status = 'running' "
                    "  AND worker_id = ? AND lease_token = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    tuple(params),
                )
            )
            if not rows:
                await self._raise_lease_error_locked(str(job_id), wid, str(lease_token))
            return _row_to_record(rows[0])

    # -------------------------------------------------- transition mutations
    async def complete(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
        result_reference: str | dict[str, Any] | None = None,
        progress_message: str = "",
    ) -> JobRecord:
        """Transition ``running -> completed`` and store ``result_reference``."""
        wid = _validate_worker_id(worker_id)
        ref_str = serialize_result_reference(result_reference)
        msg = normalize_progress_message(progress_message)
        async with self._core._transaction():
            now_str = iso_utc_precise(self._now_dt())
            rows = list(
                await self._core.db.execute_fetchall(
                    "UPDATE jobs "
                    "SET status = 'completed', "
                    "    stage = 'completed', "
                    "    progress = 100, "
                    "    progress_message = CASE WHEN ? <> '' THEN ? ELSE progress_message END, "
                    "    locked_until = NULL, "
                    "    lease_token = NULL, "
                    "    error_code = NULL, "
                    "    safe_error_message = NULL, "
                    "    result_reference = COALESCE(?, result_reference), "
                    "    heartbeat_at = ?, "
                    "    updated_at = ?, "
                    "    finished_at = ? "
                    "WHERE job_id = ? AND status = 'running' "
                    "  AND worker_id = ? AND lease_token = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    (
                        msg,
                        msg,
                        ref_str,
                        now_str,
                        now_str,
                        now_str,
                        str(job_id),
                        wid,
                        str(lease_token),
                    ),
                )
            )
            if not rows:
                await self._raise_lease_error_locked(
                    str(job_id), wid, str(lease_token), target="completed"
                )
            record = _row_to_record(rows[0])
        logger.info(
            "durable_job_completed job_id=%s job_type=%s attempts=%d/%d",
            record.job_id,
            record.job_type,
            record.attempts,
            record.max_attempts,
        )
        return record

    async def schedule_retry(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
        delay_seconds: float,
        error_code: str,
        safe_error_message: str | None = None,
    ) -> JobRecord:
        """Transition ``running -> retry_wait``, or terminal ``failed`` at ``max_attempts``."""
        wid = _validate_worker_id(worker_id)
        delay = max(0.0, float(delay_seconds))
        if not math.isfinite(delay):
            raise ValueError("delay_seconds must be finite")
        code = normalize_error_code(error_code, default="transient_error")
        safe_msg = sanitize_safe_error(safe_error_message)

        async with self._core._transaction():
            current_rows = await _rows(
                self._core.db,
                "SELECT status, worker_id, lease_token, attempts, max_attempts, submission_id "
                "FROM jobs WHERE job_id = ?",
                (str(job_id),),
            )
            if not current_rows:
                raise JobNotFoundError(str(job_id))
            cur = current_rows[0]
            if cur["status"] != "running":
                validate_job_transition(str(cur["status"]), "retry_wait")
                raise LeaseLostError(str(job_id), f"status is {cur['status']!r}")
            if str(cur["worker_id"] or "") != wid or str(cur["lease_token"] or "") != str(lease_token):
                raise LeaseLostError(str(job_id), "worker_id or lease_token mismatch")

            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            attempts = int(cur["attempts"])
            max_attempts = int(cur["max_attempts"])

            if attempts >= max_attempts:
                rows = list(
                    await self._core.db.execute_fetchall(
                        "UPDATE jobs "
                        "SET status = 'failed', "
                        "    stage = 'failed', "
                        "    locked_until = NULL, "
                        "    lease_token = NULL, "
                        "    error_code = ?, "
                        "    safe_error_message = ?, "
                        "    updated_at = ?, "
                        "    finished_at = ? "
                        "WHERE job_id = ? AND status = 'running' "
                        "  AND worker_id = ? AND lease_token = ? "
                        f"RETURNING {_JOB_COLUMNS}",
                        (code, safe_msg, now_str, now_str, str(job_id), wid, str(lease_token)),
                    )
                )
                if not rows:
                    await self._raise_lease_error_locked(str(job_id), wid, str(lease_token))
                record = _row_to_record(rows[0])
                await self._close_submission_on_terminal_failure_locked(
                    record, now_sec=iso(now_dt), now_str=now_str
                )
                refreshed = await _rows(
                    self._core.db,
                    f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ?",
                    (str(job_id),),
                )
                if refreshed:
                    record = _row_to_record(refreshed[0])
                logger.warning(
                    "durable_job_failed_max_attempts job_id=%s job_type=%s attempts=%d/%d error_code=%s",
                    record.job_id,
                    record.job_type,
                    record.attempts,
                    record.max_attempts,
                    code,
                )
                return record

            avail_str = iso_utc_precise(now_dt + timedelta(seconds=delay))
            rows = list(
                await self._core.db.execute_fetchall(
                    "UPDATE jobs "
                    "SET status = 'retry_wait', "
                    "    stage = 'retry_wait', "
                    "    progress = 0, "
                    "    progress_message = '', "
                    "    available_at = ?, "
                    "    locked_until = NULL, "
                    "    lease_token = NULL, "
                    "    worker_id = NULL, "
                    "    error_code = ?, "
                    "    safe_error_message = ?, "
                    "    updated_at = ? "
                    "WHERE job_id = ? AND status = 'running' "
                    "  AND worker_id = ? AND lease_token = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    (avail_str, code, safe_msg, now_str, str(job_id), wid, str(lease_token)),
                )
            )
            if not rows:
                await self._raise_lease_error_locked(str(job_id), wid, str(lease_token))
            record = _row_to_record(rows[0])

        logger.warning(
            "durable_job_retry_scheduled job_id=%s job_type=%s attempt=%d/%d delay_s=%.2f error_code=%s",
            record.job_id,
            record.job_type,
            record.attempts,
            record.max_attempts,
            delay,
            code,
        )
        return record

    async def fail(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
        error_code: str,
        safe_error_message: str | None = None,
        result_reference: str | dict[str, Any] | None = None,
        close_submission: bool = False,
    ) -> JobRecord:
        """Transition ``running -> failed`` (terminal)."""
        wid = _validate_worker_id(worker_id)
        code = normalize_error_code(error_code, default="internal_error")
        safe_msg = sanitize_safe_error(safe_error_message)
        ref_str = serialize_result_reference(result_reference)
        async with self._core._transaction():
            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            rows = list(
                await self._core.db.execute_fetchall(
                    "UPDATE jobs "
                    "SET status = 'failed', "
                    "    stage = 'failed', "
                    "    locked_until = NULL, "
                    "    lease_token = NULL, "
                    "    error_code = ?, "
                    "    safe_error_message = ?, "
                    "    result_reference = COALESCE(?, result_reference), "
                    "    updated_at = ?, "
                    "    finished_at = ? "
                    "WHERE job_id = ? AND status = 'running' "
                    "  AND worker_id = ? AND lease_token = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    (
                        code,
                        safe_msg,
                        ref_str,
                        now_str,
                        now_str,
                        str(job_id),
                        wid,
                        str(lease_token),
                    ),
                )
            )
            if not rows:
                await self._raise_lease_error_locked(
                    str(job_id), wid, str(lease_token), target="failed"
                )
            record = _row_to_record(rows[0])
            if close_submission:
                await self._close_submission_on_terminal_failure_locked(
                    record, now_sec=iso(now_dt), now_str=now_str
                )
                refreshed = await _rows(
                    self._core.db,
                    f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ?",
                    (str(job_id),),
                )
                if refreshed:
                    record = _row_to_record(refreshed[0])
        logger.warning(
            "durable_job_failed job_id=%s job_type=%s attempts=%d/%d error_code=%s",
            record.job_id,
            record.job_type,
            record.attempts,
            record.max_attempts,
            code,
        )
        return record

    async def release_for_shutdown(
        self,
        job_id: str,
        *,
        worker_id: str,
        lease_token: str,
        refund_attempt: bool = True,
        error_code: str = "worker_shutdown",
        safe_error_message: str = DEFAULT_SHUTDOWN_RELEASE_FA,
    ) -> JobRecord:
        """Release a running job cleanly back to ``queued`` on worker shutdown.

        When ``refund_attempt`` is ``False`` and ``attempts >= max_attempts``,
        the job transitions to terminal ``failed`` instead of re-entering an
        unclaimable ``queued`` state.
        """
        wid = _validate_worker_id(worker_id)
        code = normalize_error_code(error_code, default="worker_shutdown")
        safe_msg = sanitize_safe_error(safe_error_message, fallback=DEFAULT_SHUTDOWN_RELEASE_FA)

        async with self._core._transaction():
            current_rows = await _rows(
                self._core.db,
                "SELECT status, worker_id, lease_token, attempts, max_attempts "
                "FROM jobs WHERE job_id = ?",
                (str(job_id),),
            )
            if not current_rows:
                raise JobNotFoundError(str(job_id))
            cur = current_rows[0]
            if cur["status"] != "running":
                validate_job_transition(str(cur["status"]), "queued")
                raise LeaseLostError(str(job_id), f"status is {cur['status']!r}")
            if str(cur["worker_id"] or "") != wid or str(cur["lease_token"] or "") != str(lease_token):
                raise LeaseLostError(str(job_id), "worker_id or lease_token mismatch")

            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            attempts = int(cur["attempts"])
            max_attempts = int(cur["max_attempts"])
            new_attempts = max(0, attempts - 1) if refund_attempt else attempts

            if new_attempts >= max_attempts:
                rows = list(
                    await self._core.db.execute_fetchall(
                        "UPDATE jobs "
                        "SET status = 'failed', "
                        "    stage = 'failed', "
                        "    locked_until = NULL, "
                        "    lease_token = NULL, "
                        "    error_code = ?, "
                        "    safe_error_message = ?, "
                        "    updated_at = ?, "
                        "    finished_at = ? "
                        "WHERE job_id = ? AND status = 'running' "
                        "  AND worker_id = ? AND lease_token = ? "
                        f"RETURNING {_JOB_COLUMNS}",
                        (code, safe_msg, now_str, now_str, str(job_id), wid, str(lease_token)),
                    )
                )
                record = _row_to_record(rows[0])
                await self._close_submission_on_terminal_failure_locked(
                    record, now_sec=iso(now_dt), now_str=now_str
                )
                refreshed = await _rows(
                    self._core.db,
                    f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ?",
                    (str(job_id),),
                )
                if refreshed:
                    record = _row_to_record(refreshed[0])
                return record

            rows = list(
                await self._core.db.execute_fetchall(
                    "UPDATE jobs "
                    "SET status = 'queued', "
                    "    stage = 'queued', "
                    "    progress = 0, "
                    "    progress_message = '', "
                    "    attempts = ?, "
                    "    available_at = ?, "
                    "    locked_until = NULL, "
                    "    lease_token = NULL, "
                    "    worker_id = NULL, "
                    "    error_code = ?, "
                    "    safe_error_message = ?, "
                    "    updated_at = ? "
                    "WHERE job_id = ? AND status = 'running' "
                    "  AND worker_id = ? AND lease_token = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    (
                        new_attempts,
                        now_str,
                        code,
                        safe_msg,
                        now_str,
                        str(job_id),
                        wid,
                        str(lease_token),
                    ),
                )
            )
            if not rows:
                await self._raise_lease_error_locked(str(job_id), wid, str(lease_token))
            record = _row_to_record(rows[0])

        logger.info(
            "durable_job_released_for_shutdown job_id=%s attempts=%d/%d",
            record.job_id,
            record.attempts,
            record.max_attempts,
        )
        return record

    async def cancel(
        self,
        job_id: str,
        *,
        user_id: int | None = None,
        allow_running: bool = False,
        worker_id: str | None = None,
        lease_token: str | None = None,
        reason_code: str = "cancelled",
        safe_error_message: str = DEFAULT_CANCELLED_MESSAGE_FA,
        close_submission: bool = False,
    ) -> JobRecord:
        """Cancel a non-terminal job (owner-scoped when ``user_id`` is given)."""
        code = normalize_error_code(reason_code, default="cancelled")
        safe_msg = sanitize_safe_error(safe_error_message, fallback=DEFAULT_CANCELLED_MESSAGE_FA)
        async with self._core._transaction():
            rows = await _rows(
                self._core.db,
                "SELECT user_id, status, worker_id, lease_token FROM jobs WHERE job_id = ?",
                (str(job_id),),
            )
            if not rows:
                raise JobNotFoundError(str(job_id))
            cur = rows[0]
            if user_id is not None and int(cur["user_id"]) != int(user_id):
                raise JobNotFoundError(str(job_id))
            cur_status = str(cur["status"])
            validate_job_transition(cur_status, "cancelled")
            if cur_status == "running":
                if not allow_running:
                    raise InvalidJobTransitionError(
                        cur_status, "cancelled", detail="running job requires allow_running=True"
                    )
                if worker_id is not None and str(cur["worker_id"] or "") != worker_id.strip():
                    raise LeaseLostError(str(job_id), "worker_id mismatch on cancel")
                if lease_token is not None and str(cur["lease_token"] or "") != str(lease_token):
                    raise LeaseLostError(str(job_id), "lease_token mismatch on cancel")

            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            updated = list(
                await self._core.db.execute_fetchall(
                    "UPDATE jobs "
                    "SET status = 'cancelled', "
                    "    stage = 'cancelled', "
                    "    locked_until = NULL, "
                    "    lease_token = NULL, "
                    "    error_code = ?, "
                    "    safe_error_message = ?, "
                    "    updated_at = ?, "
                    "    finished_at = ? "
                    "WHERE job_id = ? AND status = ? "
                    f"RETURNING {_JOB_COLUMNS}",
                    (code, safe_msg, now_str, now_str, str(job_id), cur_status),
                )
            )
            if not updated:
                raise LeaseLostError(str(job_id), "status changed concurrently during cancel")
            record = _row_to_record(updated[0])
            if close_submission:
                await self._close_submission_on_terminal_failure_locked(
                    record,
                    now_sec=iso(now_dt),
                    now_str=now_str,
                    submission_error=code,
                    error_kind="cancelled",
                )
                # The release above bubbles the billing state to ``released``;
                # return the row that callers (and the API) should observe.
                refreshed = await _rows(
                    self._core.db,
                    f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ?",
                    (str(job_id),),
                )
                if refreshed:
                    record = _row_to_record(refreshed[0])
        logger.info("durable_job_cancelled job_id=%s prev=%s reason=%s", record.job_id, cur_status, code)
        return record

    async def cancel_unsupported(self) -> list[JobRecord]:
        """Cancel waiting jobs no handler can run, releasing their reservations.

        Rows admitted under an older contract are never claimed, so without this
        they would stay queued with credit locked. Each cancellation is the
        normal single-transaction one. Running jobs are picked up after lease
        recovery returns them to ``retry_wait``.
        """
        types = sorted(SUPPORTED_JOB_TYPES)
        rows = await _rows(
            self._core.read_db,
            "SELECT job_id FROM jobs WHERE status IN ('queued', 'retry_wait') "
            f"AND job_type NOT IN ({','.join('?' for _ in types)})",
            tuple(types),
        )
        cancelled: list[JobRecord] = []
        for row in rows:
            try:
                cancelled.append(
                    await self.cancel(
                        row["job_id"],
                        reason_code="unsupported_job_type",
                        safe_error_message="نوع پردازش درخواستی پشتیبانی نمی‌شود.",
                        close_submission=True,
                    )
                )
            except JobQueueError:
                continue  # another worker retired or removed it first
        return cancelled

    # ----------------------------------------------- expired lease recovery
    async def recover_expired_leases(
        self,
        *,
        base_backoff_seconds: float = 5.0,
        max_backoff_seconds: float = 300.0,
        backoff_factor: float = 2.0,
        limit: int = 100,
    ) -> list[JobRecord]:
        """Requeue or terminally fail running jobs whose lease expired.

        * If ``attempts < max_attempts``: transitions ``running -> retry_wait``
          with bounded exponential backoff (keeping any open billing hold intact
          for the next attempt).
        * If ``attempts >= max_attempts``: transitions ``running -> failed``,
          releases any open billing hold, closes non-terminal linked submission
          (preserving ``partial`` when a transcript already exists), and closes
          any still-processing Study Pack.
        """
        batch = max(1, min(500, int(limit)))
        recovered: list[JobRecord] = []
        async with self._core._transaction():
            now_dt = self._now_dt()
            now_str = iso_utc_precise(now_dt)
            now_sec = iso(now_dt)
            expired = await _rows(
                self._core.db,
                "SELECT job_id, attempts, max_attempts, lease_token "
                "FROM jobs "
                "WHERE status = 'running' AND locked_until <= ? "
                "ORDER BY locked_until ASC LIMIT ?",
                (now_str, batch),
            )
            for row in expired:
                jid = str(row["job_id"])
                attempts = int(row["attempts"])
                max_attempts = int(row["max_attempts"])
                expected_token = str(row["lease_token"] or "")
                if attempts < max_attempts:
                    delay = compute_backoff_seconds(
                        attempts,
                        base_seconds=base_backoff_seconds,
                        max_seconds=max_backoff_seconds,
                        factor=backoff_factor,
                        jitter_ratio=0.0,
                    )
                    avail_str = iso_utc_precise(now_dt + timedelta(seconds=delay))
                    updated = list(
                        await self._core.db.execute_fetchall(
                            "UPDATE jobs "
                            "SET status = 'retry_wait', "
                            "    stage = 'retry_wait', "
                            "    progress = 0, "
                            "    progress_message = '', "
                            "    available_at = ?, "
                            "    locked_until = NULL, "
                            "    lease_token = NULL, "
                            "    worker_id = NULL, "
                            "    error_code = 'lease_expired', "
                            "    safe_error_message = ?, "
                            "    updated_at = ? "
                            "WHERE job_id = ? AND status = 'running' "
                            "  AND lease_token = ? AND locked_until <= ? "
                            f"RETURNING {_JOB_COLUMNS}",
                            (
                                avail_str,
                                DEFAULT_LEASE_EXPIRED_RETRY_FA,
                                now_str,
                                jid,
                                expected_token,
                                now_str,
                            ),
                        )
                    )
                    if updated:
                        recovered.append(_row_to_record(updated[0]))
                else:
                    updated = list(
                        await self._core.db.execute_fetchall(
                            "UPDATE jobs "
                            "SET status = 'failed', "
                            "    stage = 'failed', "
                            "    locked_until = NULL, "
                            "    lease_token = NULL, "
                            "    error_code = 'lease_expired', "
                            "    safe_error_message = ?, "
                            "    updated_at = ?, "
                            "    finished_at = ? "
                            "WHERE job_id = ? AND status = 'running' "
                            "  AND lease_token = ? AND locked_until <= ? "
                            f"RETURNING {_JOB_COLUMNS}",
                            (
                                DEFAULT_LEASE_EXPIRED_FAILED_FA,
                                now_str,
                                now_str,
                                jid,
                                expected_token,
                                now_str,
                            ),
                        )
                    )
                    if updated:
                        rec = _row_to_record(updated[0])
                        await self._close_submission_on_terminal_failure_locked(
                            rec,
                            now_sec=now_sec,
                            now_str=now_str,
                            submission_error="worker lease expired after max attempts",
                            error_kind="cancelled",
                        )
                        refreshed = await _rows(
                            self._core.db,
                            f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ?",
                            (jid,),
                        )
                        if refreshed:
                            rec = _row_to_record(refreshed[0])
                        recovered.append(rec)

        if recovered:
            retried = sum(1 for r in recovered if r.status == "retry_wait")
            failed = sum(1 for r in recovered if r.status == "failed")
            logger.warning(
                "durable_job_leases_recovered total=%d retry_wait=%d failed=%d",
                len(recovered),
                retried,
                failed,
            )
        return recovered

    async def _close_submission_on_terminal_failure_locked(
        self,
        record: JobRecord,
        *,
        now_sec: str,
        now_str: str,
        submission_error: str | None = None,
        error_kind: str | None = None,
    ) -> None:
        if record.submission_id is None:
            return
        sub_id = int(record.submission_id)
        err_text = (submission_error or record.safe_error_message or record.error_code or "failed")[:500]
        kind = error_kind or record.error_code or "internal"
        await self._core.db.execute(
            "UPDATE submissions "
            "SET status = CASE WHEN EXISTS ("
            "  SELECT 1 FROM transcriptions t "
            "  WHERE t.submission_id = submissions.submission_id "
            "    AND length(trim(COALESCE(t.text, ''))) > 0"
            ") THEN 'partial' ELSE 'failed' END, "
            "error = COALESCE(error, ?), "
            "error_kind = COALESCE(error_kind, ?), "
            "finished_at = COALESCE(finished_at, ?) "
            "WHERE submission_id = ? AND status IN ('pending', 'processing')",
            (err_text, kind, now_sec, sub_id),
        )
        released = await self._core.db.execute(
            "UPDATE holds "
            "SET released_at = ?, settled = 0, "
            "    release_reason = COALESCE(release_reason, ?) "
            "WHERE submission_id = ? AND released_at IS NULL",
            (now_sec, f"job {record.status}: {record.error_code or 'failed'}"[:200], sub_id),
        )
        if released.rowcount:
            # Exactly-once release, mirrored on the job so reconciliation can
            # never mistake a closed reservation for a live one.
            await self._core.db.execute(
                "UPDATE jobs SET billing_status = 'released', updated_at = ? "
                "WHERE job_id = ? AND billing_status = 'reserved'",
                (now_str, str(record.job_id)),
            )
        await self._core.db.execute(
            "UPDATE study_packs "
            "SET status = 'failed', "
            "    error = CASE WHEN error = '' THEN ? ELSE error END, "
            "    error_kind = COALESCE(error_kind, ?), "
            "    updated_at = ? "
            "WHERE submission_id = ? AND user_id = ? "
            "  AND status = 'processing' AND deleted_at IS NULL",
            (err_text[:500], kind, now_str, sub_id, int(record.user_id)),
        )

    async def _raise_lease_error_locked(
        self,
        job_id: str,
        worker_id: str,
        lease_token: str,
        *,
        target: str | None = None,
    ) -> None:
        rows = await _rows(
            self._core.db,
            "SELECT status, worker_id, lease_token FROM jobs WHERE job_id = ?",
            (job_id,),
        )
        if not rows:
            raise JobNotFoundError(job_id)
        row = rows[0]
        status = str(row["status"])
        if status != "running":
            if target is not None and status in TERMINAL_DURABLE_STATUSES:
                raise LeaseLostError(job_id, f"job is already terminal ({status})")
            raise LeaseLostError(job_id, f"job status is {status!r}, not 'running'")
        if str(row["worker_id"] or "") != worker_id:
            raise LeaseLostError(job_id, "owned by another worker")
        if str(row["lease_token"] or "") != lease_token:
            raise LeaseLostError(job_id, "stale lease token")
        raise LeaseLostError(job_id, "concurrent modification")

    # --------------------------------------------------------------- queries
    async def get(
        self, job_id: str, *, user_id: int | None = None
    ) -> JobRecord | None:
        """Fetch one job by ``job_id`` (owner-scoped when ``user_id`` is given)."""
        if user_id is not None:
            rows = await _rows(
                self._core.read_db,
                f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ? AND user_id = ?",
                (str(job_id), int(user_id)),
            )
        else:
            rows = await _rows(
                self._core.read_db,
                f"SELECT {_JOB_COLUMNS} FROM jobs WHERE job_id = ?",
                (str(job_id),),
            )
        return _row_to_record(rows[0]) if rows else None

    async def get_by_idempotency_key(
        self, user_id: int, idempotency_key: str
    ) -> JobRecord | None:
        key = normalize_idempotency_key(idempotency_key)
        if key is None:
            return None
        rows = await _rows(
            self._core.read_db,
            f"SELECT {_JOB_COLUMNS} FROM jobs WHERE user_id = ? AND idempotency_key = ? LIMIT 1",
            (int(user_id), key),
        )
        return _row_to_record(rows[0]) if rows else None

    async def get_by_submission_id(self, submission_id: int) -> JobRecord | None:
        rows = await _rows(
            self._core.read_db,
            f"SELECT {_JOB_COLUMNS} FROM jobs WHERE submission_id = ? "
            "ORDER BY created_at DESC LIMIT 1",
            (int(submission_id),),
        )
        return _row_to_record(rows[0]) if rows else None

    async def list_for_user(
        self,
        user_id: int,
        *,
        statuses: Collection[str] | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[JobRecord]:
        lim = max(1, min(200, int(limit)))
        off = max(0, int(offset))
        params: list[Any] = [int(user_id)]
        status_sql = ""
        if statuses is not None:
            clean = [str(s) for s in statuses if str(s) in DURABLE_JOB_STATUSES]
            if not clean:
                return []
            placeholders = ",".join("?" for _ in clean)
            status_sql = f" AND status IN ({placeholders})"
            params.extend(clean)
        params.extend([lim, off])
        rows = await _rows(
            self._core.read_db,
            f"SELECT {_JOB_COLUMNS} FROM jobs WHERE user_id = ?{status_sql} "
            "ORDER BY created_at DESC, job_id DESC LIMIT ? OFFSET ?",
            tuple(params),
        )
        return [_row_to_record(row) for row in rows]

    async def count_for_user(
        self,
        user_id: int,
        *,
        statuses: Collection[str] | None = None,
    ) -> int:
        params: list[Any] = [int(user_id)]
        status_sql = ""
        if statuses is not None:
            clean = [str(s) for s in statuses if str(s) in DURABLE_JOB_STATUSES]
            if not clean:
                return 0
            placeholders = ",".join("?" for _ in clean)
            status_sql = f" AND status IN ({placeholders})"
            params.extend(clean)
        rows = await _rows(
            self._core.read_db,
            f"SELECT COUNT(*) FROM jobs WHERE user_id = ?{status_sql}",
            tuple(params),
        )
        return int(rows[0][0]) if rows else 0

    async def next_available_at(
        self,
        *,
        job_types: Collection[str] | None = None,
        sources: Collection[str] | None = None,
    ) -> str | None:
        """Earliest ``available_at`` among claimable jobs, for low-overhead sleeping."""
        clauses = ["status IN ('queued', 'retry_wait')", "attempts < max_attempts"]
        params: list[Any] = []
        if job_types is not None:
            clean_types = sorted({str(t).strip().lower() for t in job_types if str(t).strip()})
            if not clean_types:
                return None
            clauses.append(f"job_type IN ({','.join('?' for _ in clean_types)})")
            params.extend(clean_types)
        if sources is not None:
            clean_sources = sorted({str(s).strip().lower() for s in sources if str(s).strip()})
            if not clean_sources:
                return None
            clauses.append(f"source IN ({','.join('?' for _ in clean_sources)})")
            params.extend(clean_sources)
        rows = await _rows(
            self._core.read_db,
            f"SELECT MIN(available_at) FROM jobs WHERE {' AND '.join(clauses)}",
            tuple(params),
        )
        if not rows or rows[0][0] is None:
            return None
        return str(rows[0][0])

    async def queue_stats(self) -> dict[str, Any]:
        """Aggregate counts and expired-lease count (privacy-safe, read-only)."""
        rows = await _rows(
            self._core.read_db,
            "SELECT status, COUNT(*) FROM jobs GROUP BY status",
        )
        by_status = dict.fromkeys(DURABLE_JOB_STATUSES, 0)
        for row in rows:
            st = str(row[0])
            if st in by_status:
                by_status[st] = int(row[1])
        now_str = iso_utc_precise(self._now_dt())
        expired_rows = await _rows(
            self._core.read_db,
            "SELECT COUNT(*) FROM jobs WHERE status = 'running' AND locked_until <= ?",
            (now_str,),
        )
        oldest_rows = await _rows(
            self._core.read_db,
            "SELECT MIN(created_at) FROM jobs WHERE status IN ('queued', 'retry_wait')",
        )
        return {
            "by_status": by_status,
            "queued": by_status["queued"],
            "running": by_status["running"],
            "retry_wait": by_status["retry_wait"],
            "completed": by_status["completed"],
            "failed": by_status["failed"],
            "cancelled": by_status["cancelled"],
            "pending": by_status["queued"] + by_status["retry_wait"],
            "active": by_status["queued"] + by_status["running"] + by_status["retry_wait"],
            "expired_leases": int(expired_rows[0][0]) if expired_rows else 0,
            "oldest_pending_at": str(oldest_rows[0][0]) if oldest_rows and oldest_rows[0][0] else None,
        }

    async def active_snapshot(self, *, limit: int = 100) -> dict[str, dict[str, Any]]:
        """Privacy-safe snapshot of currently running jobs (no user_id or payload)."""
        now_dt = self._now_dt()
        rows = await _rows(
            self._core.read_db,
            "SELECT job_id, submission_id, job_type, source, stage, worker_id, "
            "attempts, max_attempts, progress, started_at, created_at, locked_until, heartbeat_at "
            "FROM jobs WHERE status = 'running' ORDER BY started_at ASC LIMIT ?",
            (max(1, min(500, int(limit))),),
        )
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            anchor_raw = row["started_at"] or row["created_at"]
            try:
                elapsed = max(0.0, (now_dt - parse_iso_utc(str(anchor_raw))).total_seconds())
            except ValueError:
                elapsed = 0.0
            out[str(row["job_id"])] = {
                "submission_id": (
                    int(row["submission_id"]) if row["submission_id"] is not None else None
                ),
                "job_type": str(row["job_type"]),
                "source": str(row["source"]),
                "stage": str(row["stage"]),
                "worker_id": str(row["worker_id"] or ""),
                "attempts": int(row["attempts"]),
                "max_attempts": int(row["max_attempts"]),
                "progress": int(row["progress"]),
                "heartbeat_at": str(row["heartbeat_at"]) if row["heartbeat_at"] else None,
                "locked_until": str(row["locked_until"]) if row["locked_until"] else None,
                "elapsed_seconds": round(elapsed, 3),
            }
        return out

    async def expired_input_paths(self, *, older_than_days: int, batch: int = 500) -> list[str]:
        """Return input paths for old terminal jobs only; active/retryable inputs survive."""
        if older_than_days <= 0:
            return []
        cutoff = iso_utc_precise(self._now_dt() - timedelta(days=int(older_than_days)))
        rows = await _rows(
            self._core.read_db,
            "SELECT status, finished_at, payload FROM jobs ORDER BY finished_at LIMIT 10000",
        )
        candidates: set[str] = set()
        in_use: set[str] = set()
        for row in rows:
            try:
                payload = json.loads(str(row["payload"]))
            except (TypeError, ValueError):
                continue
            path = payload.get("storage_path") if isinstance(payload, dict) else None
            if not isinstance(path, str) or not path:
                continue
            if row["status"] not in ("completed", "failed", "cancelled"):
                in_use.add(path)
            elif row["finished_at"] and str(row["finished_at"]) < cutoff and len(candidates) < max(1, min(500, int(batch))):
                candidates.add(path)
        return sorted(candidates - in_use)

    async def prune_terminal(
        self, *, older_than_days: int, batch: int = 500
    ) -> int:
        """Delete one bounded batch of terminal jobs older than *older_than_days*."""
        if older_than_days <= 0:
            return 0
        cutoff = iso_utc_precise(self._now_dt() - timedelta(days=int(older_than_days)))
        limit = max(1, min(500, int(batch)))
        async with self._core._transaction():
            rows = await _rows(
                self._core.db,
                "SELECT job_id FROM jobs "
                "WHERE status IN ('completed', 'failed', 'cancelled') "
                "  AND finished_at IS NOT NULL AND finished_at < ? "
                "ORDER BY finished_at ASC LIMIT ?",
                (cutoff, limit),
            )
            ids = [str(row[0]) for row in rows]
            if not ids:
                return 0
            placeholders = ",".join("?" for _ in ids)
            cursor = await self._core.db.execute(
                f"DELETE FROM jobs WHERE job_id IN ({placeholders}) "
                "AND status IN ('completed', 'failed', 'cancelled')",
                tuple(ids),
            )
            return max(0, int(cursor.rowcount or 0))
