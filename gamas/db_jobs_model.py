"""Durable job queue vocabulary: statuses, job types, limits, errors, payload/field
normalizers, backoff, and the ``JobRecord`` / ``EnqueueResult`` records.

Part of :mod:`gamas.db_jobs`; import public names from there.
"""

from __future__ import annotations

import json
import math
import random
import re
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .errors import GamasError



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
# The authoritative durable-job contract: booklets from approved text, from
# uploaded audio/video transcribed on the server, and from uploaded documents and
# decks read in the worker. Adding a type requires a payload validator, a worker
# handler (``job_service``) and a forward migration updating the ``jobs`` triggers.
JOB_TYPE_TEXT_BOOKLET = "text_booklet"
#: An uploaded recording or video. Before migration 063 every upload (documents
#: and decks too) was admitted under this type; such rows keep running unchanged.
JOB_TYPE_MEDIA_TRANSCRIPTION = "media_transcription"
#: An uploaded document or deck (migration 063). Same payload and processor as
#: ``media_transcription``; the stored upload's kind decides how text is read.
JOB_TYPE_DOCUMENT_INGESTION = "document_ingestion"
#: Job types created from a resumable upload (``/api/v1/media``).
UPLOAD_JOB_TYPES: frozenset[str] = frozenset(
    {JOB_TYPE_MEDIA_TRANSCRIPTION, JOB_TYPE_DOCUMENT_INGESTION}
)
#: Review questions generated from an owned booklet (migration 059).
JOB_TYPE_QUESTION_GENERATION = "question_generation"
#: Re-render an edited booklet (and its questions) to PDF/DOCX (migration 059).
JOB_TYPE_BOOKLET_EXPORT = "booklet_export"
#: Job types that produce a booklet from source input and pay the booklet tariff.
BOOKLET_JOB_TYPES: frozenset[str] = frozenset(
    {JOB_TYPE_TEXT_BOOKLET, JOB_TYPE_MEDIA_TRANSCRIPTION, JOB_TYPE_DOCUMENT_INGESTION}
)
SUPPORTED_JOB_TYPES: frozenset[str] = frozenset(
    {
        JOB_TYPE_TEXT_BOOKLET,
        JOB_TYPE_MEDIA_TRANSCRIPTION,
        JOB_TYPE_DOCUMENT_INGESTION,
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
