"""Transport-neutral durable job worker pool with leases, heartbeats, and retries.

Drains the SQLite-backed ``jobs`` table (:mod:`gamas.db_jobs`) as an
independent process. Suitable for running:

* as a standalone worker process (``python -m gamas.job_worker``),
* embedded alongside another asyncio service sharing the same WAL database, or
* as multiple concurrent worker processes competing safely via atomic SQLite
  ``BEGIN IMMEDIATE`` + ``UPDATE ... RETURNING`` claiming and fencing tokens.
"""

from __future__ import annotations
from .errors import GamasError

import asyncio
from collections.abc import Awaitable, Callable
import copy
from dataclasses import dataclass, field
import logging
import math
import os
import signal
import socket
import sys
import time
from typing import TYPE_CHECKING, Any
import uuid

from .db_core import InsufficientBalanceError, UserBannedError, _is_transient_sqlite_lock
from .persistence.errors import DatabaseError, OperationalError
from .db_jobs import (
    DEFAULT_SAFE_ERROR_FA,
    InvalidJobPayloadError,
    JobNotFoundError,
    JobRecord,
    LeaseLostError,
    compute_backoff_seconds,
    normalize_error_code,
    parse_iso_utc,
    sanitize_safe_error,
)
from .logging_config import log_job_id
from .metrics import METRICS

if TYPE_CHECKING:
    from .config import Settings
    from .db import Database

logger = logging.getLogger("gamas.job_worker")

JobResult = dict[str, Any] | str | None
JobHandler = Callable[["JobContext"], Awaitable[JobResult]]
PayloadValidator = Callable[[dict[str, Any]], dict[str, Any]]
ProgressListener = Callable[[JobRecord, int, str, str], Awaitable[None]]

DEFAULT_INSUFFICIENT_BALANCE_FA = (
    "اعتبار حساب شما برای انجام این پردازش کافی نیست."
)
DEFAULT_BANNED_USER_FA = "حساب کاربری شما مسدود است و درخواست لغو شد."
DEFAULT_INVALID_PAYLOAD_FA = "اطلاعات ورودی درخواست نامعتبر است."
DEFAULT_UNKNOWN_JOB_TYPE_FA = "نوع پردازش درخواستی پشتیبانی نمی‌شود."
DEFAULT_TRANSIENT_ERROR_FA = (
    "خطای موقت در ارتباط با سرویس رخ داد؛ پردازش به‌صورت خودکار دوباره تلاش می‌شود."
)
DEFAULT_TERMINAL_ERROR_FA = (
    "خطای داخلی رخ داد و پردازش تکمیل نشد؛ لطفاً دوباره تلاش کنید."
)


class JobExecutionError(GamasError, RuntimeError):
    """Structured domain failure raised by a job handler."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "job_error",
        safe_message: str | None = None,
        retryable: bool = False,
        retry_after_seconds: float | None = None,
        result_reference: dict[str, Any] | None = None,
    ) -> None:
        self.error_code = normalize_error_code(error_code, default="job_error")
        #: Client-safe diagnostics stored with a terminal failure (counts only).
        self.result_reference = result_reference
        self.safe_message = sanitize_safe_error(
            safe_message if safe_message is not None else message,
            fallback=DEFAULT_SAFE_ERROR_FA,
        )
        self.retryable = bool(retryable)
        self.retry_after_seconds = (
            float(retry_after_seconds)
            if retry_after_seconds is not None and math.isfinite(retry_after_seconds)
            else None
        )
        super().__init__(message)


class TransientJobError(JobExecutionError):
    """Temporary failure eligible for bounded retry with exponential backoff."""

    def __init__(
        self,
        message: str = "transient failure",
        *,
        error_code: str = "transient_error",
        safe_message: str | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(
            message,
            error_code=error_code,
            safe_message=safe_message or DEFAULT_TRANSIENT_ERROR_FA,
            retryable=True,
            retry_after_seconds=retry_after_seconds,
        )


class PermanentJobError(JobExecutionError):
    """Non-retryable failure that terminates the job immediately."""

    def __init__(
        self,
        message: str = "permanent failure",
        *,
        error_code: str = "permanent_error",
        safe_message: str | None = None,
        result_reference: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message,
            error_code=error_code,
            safe_message=safe_message or DEFAULT_SAFE_ERROR_FA,
            retryable=False,
            retry_after_seconds=None,
            result_reference=result_reference,
        )


def _default_worker_id() -> str:
    host = socket.gethostname().split(".", 1)[0][:32] or "host"
    safe_host = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in host)
    return f"worker-{safe_host}-{os.getpid()}-{uuid.uuid4().hex[:8]}"


def _extract_retry_after(exc: BaseException) -> float | None:
    raw = getattr(exc, "retry_after", None)
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(raw):
        return max(0.0, float(raw))
    return None


def _classify_domain_error(exc: BaseException) -> tuple[bool, str, str, float | None] | None:
    """Classify ASR, note-quality and media-input errors; ``None`` for anything else."""
    exc_type_name = type(exc).__name__
    # ASR workflow errors carry their own safe, non-sensitive classification.
    if type(exc).__module__.startswith("gamas.asr"):
        from .asr.errors import AsrError as _AsrError

        if isinstance(exc, _AsrError):
            return exc.transient, exc.error_code, exc.safe_message, None

    if exc_type_name in {"NoteQualityError", "StructuringError", "SectionGenerationError"}:
        return (
            False,
            "note_quality",
            "جزوهٔ ساختارمند به‌دلیل نبود پشتوانهٔ کافی در متن درس تأیید نشد.",
            None,
        )
    if exc_type_name in {"PresentationError", "MediaToolError", "OfficeError"}:
        return False, "media_input", DEFAULT_INVALID_PAYLOAD_FA, None
    return None


def classify_job_exception(
    exc: BaseException,
    *,
    retry_unknown: bool = False,
) -> tuple[bool, str, str, float | None]:
    """Classify *exc* into ``(retryable, error_code, safe_message, retry_after)``.

    Never returns raw stack traces or secret tokens in ``safe_message``.
    Imports provider modules lazily so worker startup does not load heavy
    optional stacks unless needed.
    """
    if isinstance(exc, JobExecutionError):
        return (
            exc.retryable,
            exc.error_code,
            exc.safe_message,
            exc.retry_after_seconds,
        )
    if isinstance(exc, InvalidJobPayloadError):
        return False, "invalid_payload", DEFAULT_INVALID_PAYLOAD_FA, None
    if isinstance(exc, InsufficientBalanceError):
        return False, "insufficient_balance", DEFAULT_INSUFFICIENT_BALANCE_FA, None
    if isinstance(exc, UserBannedError):
        return False, "user_banned", DEFAULT_BANNED_USER_FA, None
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return True, "timeout", DEFAULT_TRANSIENT_ERROR_FA, None
    if isinstance(exc, ConnectionError):
        return True, "connection_error", DEFAULT_TRANSIENT_ERROR_FA, None
    if _is_transient_sqlite_lock(exc):
        return True, "database_busy", DEFAULT_TRANSIENT_ERROR_FA, None
    if isinstance(exc, DatabaseError):
        return False, "database_error", DEFAULT_TERMINAL_ERROR_FA, None
    if isinstance(exc, (ValueError, TypeError, KeyError)):
        return False, "invalid_input", DEFAULT_INVALID_PAYLOAD_FA, None

    # Check imported/domain exception hierarchies without importing adapters.
    exc_type_name = type(exc).__name__
    exc_module = type(exc).__module__
    if exc_module.startswith("aiohttp"):
        return True, "http_transport", DEFAULT_TRANSIENT_ERROR_FA, _extract_retry_after(exc)

    if exc_module == "gamas.llm":
        if exc_type_name in {"LLMTransientError", "_TTFBTimeoutError"}:
            return True, "llm_transient", DEFAULT_TRANSIENT_ERROR_FA, _extract_retry_after(exc)
        return False, "llm_permanent", DEFAULT_TERMINAL_ERROR_FA, None

    domain = _classify_domain_error(exc)
    if domain is not None:
        return domain

    if isinstance(exc, OSError):
        return True, "io_error", DEFAULT_TRANSIENT_ERROR_FA, None

    if retry_unknown:
        return True, "internal_error", DEFAULT_TRANSIENT_ERROR_FA, None
    return False, "internal_error", DEFAULT_TERMINAL_ERROR_FA, None


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Bounded exponential backoff policy for transient job failures."""

    base_delay_seconds: float = 10.0
    max_delay_seconds: float = 300.0
    backoff_factor: float = 2.0
    jitter_ratio: float = 0.2
    retry_unknown_errors: bool = False
    recovery_base_delay_seconds: float | None = None

    def __post_init__(self) -> None:
        if not math.isfinite(self.base_delay_seconds) or self.base_delay_seconds < 0:
            raise ValueError("base_delay_seconds must be >= 0")
        if not math.isfinite(self.max_delay_seconds) or self.max_delay_seconds < self.base_delay_seconds:
            raise ValueError("max_delay_seconds must be >= base_delay_seconds")
        if not math.isfinite(self.backoff_factor) or self.backoff_factor < 1.0:
            raise ValueError("backoff_factor must be >= 1.0")
        if not math.isfinite(self.jitter_ratio) or not (0.0 <= self.jitter_ratio <= 0.5):
            raise ValueError("jitter_ratio must be in [0.0, 0.5]")
        if self.recovery_base_delay_seconds is not None and (
            not math.isfinite(self.recovery_base_delay_seconds)
            or self.recovery_base_delay_seconds < 0
        ):
            raise ValueError("recovery_base_delay_seconds must be >= 0")

    def compute_delay(
        self, attempt: int, *, retry_after: float | None = None
    ) -> float:
        return compute_backoff_seconds(
            attempt,
            base_seconds=self.base_delay_seconds,
            max_seconds=self.max_delay_seconds,
            factor=self.backoff_factor,
            jitter_ratio=self.jitter_ratio,
            retry_after=retry_after,
        )

    @property
    def effective_recovery_base_delay(self) -> float:
        if self.recovery_base_delay_seconds is not None:
            return self.recovery_base_delay_seconds
        return self.base_delay_seconds


@dataclass(frozen=True, slots=True)
class WorkerConfig:
    """Runtime configuration for :class:`DurableJobWorker`."""

    worker_id: str = field(default_factory=_default_worker_id)
    concurrency: int = 3
    lease_seconds: float = 120.0
    heartbeat_interval_seconds: float = 30.0
    poll_interval_seconds: float = 2.0
    recovery_interval_seconds: float = 30.0
    shutdown_grace_seconds: float = 30.0
    requeue_on_shutdown: bool = True
    refund_attempt_on_shutdown: bool = True
    recover_on_start: bool = True
    close_submission_on_terminal_failure: bool = True
    max_running_per_user: int | None = None
    max_running_global: int | None = None
    job_types: tuple[str, ...] | None = None
    sources: tuple[str, ...] | None = None
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)

    def __post_init__(self) -> None:
        if not self.worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        if self.concurrency < 1 or self.concurrency > 32:
            raise ValueError("concurrency must be in [1, 32]")
        if not math.isfinite(self.lease_seconds) or self.lease_seconds <= 0:
            raise ValueError("lease_seconds must be > 0")
        if (
            not math.isfinite(self.heartbeat_interval_seconds)
            or self.heartbeat_interval_seconds <= 0
            or self.heartbeat_interval_seconds >= self.lease_seconds
        ):
            raise ValueError(
                "heartbeat_interval_seconds must be > 0 and strictly less than lease_seconds"
            )
        if not math.isfinite(self.poll_interval_seconds) or self.poll_interval_seconds <= 0:
            raise ValueError("poll_interval_seconds must be > 0")
        if not math.isfinite(self.recovery_interval_seconds) or self.recovery_interval_seconds <= 0:
            raise ValueError("recovery_interval_seconds must be > 0")
        if not math.isfinite(self.shutdown_grace_seconds) or self.shutdown_grace_seconds < 0:
            raise ValueError("shutdown_grace_seconds must be >= 0")

    @classmethod
    def from_settings(cls, settings: Settings, **overrides: Any) -> WorkerConfig:
        """Build a conservative :class:`WorkerConfig` from application ``Settings``."""
        retry_policy = overrides.pop(
            "retry_policy",
            RetryPolicy(
                base_delay_seconds=settings.job_retry_base_seconds,
                max_delay_seconds=settings.job_retry_max_seconds,
            ),
        )
        defaults: dict[str, Any] = {
            "concurrency": settings.max_active_jobs,
            "lease_seconds": settings.job_lease_seconds,
            "heartbeat_interval_seconds": settings.job_heartbeat_interval_seconds,
            "poll_interval_seconds": settings.job_poll_interval_seconds,
            "recovery_interval_seconds": settings.job_recovery_interval_seconds,
            "shutdown_grace_seconds": settings.job_shutdown_grace_seconds,
            "max_running_per_user": settings.max_active_jobs_per_user,
            "retry_policy": retry_policy,
        }
        defaults.update(overrides)
        return cls(**defaults)


@dataclass(frozen=True, slots=True)
class JobHandlerSpec:
    """Registered handler + optional payload validator for one ``job_type``."""

    job_type: str
    handler: JobHandler
    validator: PayloadValidator | None = None


class JobHandlerRegistry:
    """Open/closed registry mapping normalized ``job_type`` names to handlers."""

    def __init__(self) -> None:
        self._specs: dict[str, JobHandlerSpec] = {}

    def register(
        self,
        job_type: str,
        handler: JobHandler,
        *,
        validator: PayloadValidator | None = None,
        replace: bool = False,
    ) -> None:
        key = str(job_type or "").strip().lower()
        if not key:
            raise ValueError("job_type must be non-empty")
        if key in self._specs and not replace:
            raise ValueError(f"job handler already registered for {key!r}")
        self._specs[key] = JobHandlerSpec(job_type=key, handler=handler, validator=validator)

    def get(self, job_type: str) -> JobHandlerSpec | None:
        return self._specs.get(str(job_type or "").strip().lower())

    def registered_types(self) -> tuple[str, ...]:
        return tuple(sorted(self._specs))

    def validate_payload(
        self, job_type: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Validate *payload* with the handler's validator (returns isolated copy)."""
        if not isinstance(payload, dict):
            raise InvalidJobPayloadError("payload must be a JSON object")
        cloned = copy.deepcopy(payload)
        spec = self.get(job_type)
        if spec is None or spec.validator is None:
            return cloned
        try:
            validated = spec.validator(cloned)
        except InvalidJobPayloadError:
            raise
        except (ValueError, TypeError, KeyError) as exc:
            raise InvalidJobPayloadError(str(exc) or "invalid payload") from exc
        if not isinstance(validated, dict):
            raise InvalidJobPayloadError("payload validator must return a dict")
        return validated


class JobContext:
    """Isolated execution context passed to one durable job handler invocation."""

    def __init__(
        self,
        *,
        db: Database,
        job: JobRecord,
        payload: dict[str, Any],
        worker_id: str,
        lease_token: str,
        lease_seconds: float,
        on_progress: ProgressListener | None = None,
    ) -> None:
        self.db = db
        self.job = job
        self.payload = payload
        self.worker_id = worker_id
        self.lease_token = lease_token
        self.lease_seconds = lease_seconds
        self._on_progress = on_progress
        self.cancelled = asyncio.Event()
        self.lease_lost = asyncio.Event()
        self._progress = int(job.progress)
        self._stage = str(job.stage)

    @property
    def job_id(self) -> str:
        return self.job.job_id

    @property
    def user_id(self) -> int:
        return self.job.user_id

    @property
    def job_type(self) -> str:
        return self.job.job_type

    @property
    def submission_id(self) -> int | None:
        return self.job.submission_id

    @property
    def attempt(self) -> int:
        return self.job.attempts

    @property
    def max_attempts(self) -> int:
        return self.job.max_attempts

    @property
    def progress(self) -> int:
        return self._progress

    @property
    def stage(self) -> str:
        return self._stage

    def ensure_active(self) -> None:
        """Raise immediately if the worker lost its lease or is shutting down."""
        if self.lease_lost.is_set():
            raise LeaseLostError(self.job_id, "lease lost during execution")
        if self.cancelled.is_set():
            raise asyncio.CancelledError("worker shutdown requested")

    async def heartbeat(self) -> JobRecord:
        """Explicitly renew the job lease in SQLite."""
        try:
            updated = await self.db.jobs.heartbeat(
                self.job_id,
                worker_id=self.worker_id,
                lease_token=self.lease_token,
                lease_seconds=self.lease_seconds,
            )
            self.job = updated
            return updated
        except (LeaseLostError, JobNotFoundError):
            self.lease_lost.set()
            raise

    async def report_progress(
        self,
        percent: int,
        *,
        stage: str | None = None,
        message: str = "",
        extend_lease: bool = True,
    ) -> JobRecord:
        """Persist monotonic real progress and optionally renew the active lease."""
        if self.lease_lost.is_set():
            raise LeaseLostError(self.job_id, "lease already lost")
        clamped = max(self._progress, min(100, int(percent)))
        try:
            updated = await self.db.jobs.update_progress(
                self.job_id,
                worker_id=self.worker_id,
                lease_token=self.lease_token,
                progress=clamped,
                stage=stage,
                progress_message=message,
                extend_lease_seconds=self.lease_seconds if extend_lease else None,
            )
        except (LeaseLostError, JobNotFoundError):
            self.lease_lost.set()
            raise
        self.job = updated
        self._progress = updated.progress
        self._stage = updated.stage
        if self._on_progress is not None:
            try:
                await self._on_progress(updated, updated.progress, updated.stage, updated.progress_message)
            except Exception:
                logger.warning(
                    "progress listener failed job_id=%s", self.job_id, exc_info=True
                )
        return updated


class DurableJobWorker:
    """Bounded async worker pool consuming persistent SQLite jobs."""

    def __init__(
        self,
        db: Database,
        registry: JobHandlerRegistry,
        *,
        config: WorkerConfig | None = None,
        on_progress: ProgressListener | None = None,
        on_terminal: Callable[[JobRecord], Awaitable[None]] | None = None,
    ) -> None:
        self._db = db
        self._registry = registry
        self.config = config if config is not None else WorkerConfig()
        self._on_progress = on_progress
        self._on_terminal = on_terminal
        self._slot_tasks: list[asyncio.Task[None]] = []
        self._recovery_task: asyncio.Task[None] | None = None
        self._active_exec_tasks: dict[str, asyncio.Task[JobResult]] = {}
        self._active_contexts: dict[str, JobContext] = {}
        self._stop_event = asyncio.Event()
        self._wake_event = asyncio.Event()
        self._started = False
        self._stopping = False
        self._completed_count = 0
        self._retried_count = 0
        self._failed_count = 0
        self._recovered_count = 0
        self._lease_lost_count = 0

    @property
    def worker_id(self) -> str:
        return self.config.worker_id

    @property
    def is_running(self) -> bool:
        return self._started and not self._stopping

    @property
    def active_count(self) -> int:
        return len(self._active_exec_tasks)

    def stats(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "concurrency": self.config.concurrency,
            "running": self.is_running,
            "active_count": self.active_count,
            "completed": self._completed_count,
            "retried": self._retried_count,
            "failed": self._failed_count,
            "recovered_leases": self._recovered_count,
            "lease_lost": self._lease_lost_count,
        }

    def wake(self) -> None:
        """Hint idle local slots to poll SQLite immediately (never a source of truth)."""
        self._wake_event.set()

    async def start(self) -> None:
        """Recover expired leases (when configured) and start bounded worker slots."""
        if self._started:
            return
        self._stopping = False
        self._stop_event.clear()
        self._wake_event.clear()
        if self.config.recover_on_start:
            await self.recover_expired_leases()
        self._started = True
        for idx in range(self.config.concurrency):
            task = asyncio.create_task(
                self._slot_loop(idx + 1),
                name=f"durable-job-worker-{self.worker_id}-{idx + 1}",
            )
            self._slot_tasks.append(task)
        self._recovery_task = asyncio.create_task(
            self._recovery_loop(),
            name=f"durable-job-recovery-{self.worker_id}",
        )
        logger.info(
            "durable_worker_started worker_id=%s concurrency=%d lease_s=%.1f heartbeat_s=%.1f",
            self.worker_id,
            self.config.concurrency,
            self.config.lease_seconds,
            self.config.heartbeat_interval_seconds,
        )

    async def recover_expired_leases(self) -> list[JobRecord]:
        """Run one expired-lease recovery pass and wake slots if work became ready."""
        policy = self.config.retry_policy
        recovered = await self._db.jobs.recover_expired_leases(
            base_backoff_seconds=policy.effective_recovery_base_delay,
            max_backoff_seconds=policy.max_delay_seconds,
            backoff_factor=policy.backoff_factor,
        )
        if recovered:
            self._recovered_count += len(recovered)
            self.wake()
            for rec in recovered:
                if rec.is_terminal:
                    await self._notify_terminal(rec)
        # After recovery, so an expired running job is retired in the same pass.
        for rec in await self._db.jobs.cancel_unsupported():
            await self._notify_terminal(rec)
        return recovered

    async def run_once(self, *, recover_expired: bool = False) -> bool:
        """Claim and process at most one eligible job synchronously on this loop."""
        if recover_expired:
            await self.recover_expired_leases()
        job = await self._claim_one()
        if job is None:
            return False
        await self._execute_claimed(job)
        return True

    async def drain(self, *, timeout: float = 30.0, poll_step: float = 0.02) -> None:
        """Wait until all matching queued/running/retry_wait jobs reach terminal state."""
        deadline = time.monotonic() + max(0.05, float(timeout))
        while True:
            next_avail = await self._db.jobs.next_available_at(
                job_types=self.config.job_types,
                sources=self.config.sources,
            )
            snap = await self._db.jobs.queue_stats()
            if next_avail is None and snap["running"] == 0 and self.active_count == 0:
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise asyncio.TimeoutError(
                    f"worker drain timed out (pending={snap['pending']}, running={snap['running']})"
                )
            self.wake()
            await asyncio.sleep(min(poll_step, remaining))

    async def shutdown(self, *, timeout: float | None = None) -> None:
        """Gracefully stop claiming, drain in-flight jobs, and release leftovers."""
        if not self._started and not self._slot_tasks and self._recovery_task is None:
            self._stopping = True
            self._stop_event.set()
            return
        self._stopping = True
        self._stop_event.set()
        self._wake_event.set()

        # Notify cooperative handlers that shutdown has begun.
        for ctx in list(self._active_contexts.values()):
            ctx.cancelled.set()

        recovery = self._recovery_task
        self._recovery_task = None
        if recovery is not None and not recovery.done():
            recovery.cancel()
            await asyncio.gather(recovery, return_exceptions=True)

        grace = (
            max(0.0, float(timeout))
            if timeout is not None
            else self.config.shutdown_grace_seconds
        )
        slots = list(self._slot_tasks)
        if slots:
            if grace > 0.0:
                _done, pending = await asyncio.wait(slots, timeout=grace)
            else:
                pending = {t for t in slots if not t.done()}
            if pending:
                # Cancel only the inner handler execution tasks first so each slot's
                # CancelledError handler cleanly persists release_for_shutdown().
                for exec_task in list(self._active_exec_tasks.values()):
                    if not exec_task.done():
                        exec_task.cancel()
                _done2, still_pending = await asyncio.wait(pending, timeout=10.0)
                if still_pending:
                    for slot in still_pending:
                        slot.cancel()
                    await asyncio.gather(*still_pending, return_exceptions=True)
            # Reap exceptions from finished slot tasks.
            await asyncio.gather(*slots, return_exceptions=True)

        self._slot_tasks.clear()
        self._active_exec_tasks.clear()
        self._active_contexts.clear()
        self._started = False
        logger.info(
            "durable_worker_stopped worker_id=%s completed=%d retried=%d failed=%d recovered=%d",
            self.worker_id,
            self._completed_count,
            self._retried_count,
            self._failed_count,
            self._recovered_count,
        )

    # ------------------------------------------------------------ internals
    async def _recovery_loop(self) -> None:
        try:
            while not self._stop_event.is_set():
                try:
                    await asyncio.wait_for(
                        self._stop_event.wait(),
                        timeout=self.config.recovery_interval_seconds,
                    )
                    break
                except asyncio.TimeoutError:
                    pass
                if self._stop_event.is_set():
                    break
                try:
                    await self.recover_expired_leases()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception(
                        "durable_worker_recovery_error worker_id=%s", self.worker_id
                    )
        except asyncio.CancelledError:
            pass

    async def _slot_loop(self, slot_index: int) -> None:
        logger.debug("durable_worker_slot_started worker_id=%s slot=%d", self.worker_id, slot_index)
        while not self._stopping:
            try:
                job = await self._claim_one()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception(
                    "durable_worker_claim_error worker_id=%s slot=%d",
                    self.worker_id,
                    slot_index,
                )
                await self._wait_idle(min(self.config.poll_interval_seconds, 1.0))
                continue

            if job is None:
                sleep_for = await self._compute_idle_sleep()
                await self._wait_idle(sleep_for)
                continue

            await self._execute_claimed(job)
        logger.debug("durable_worker_slot_stopped worker_id=%s slot=%d", self.worker_id, slot_index)

    async def _claim_one(self) -> JobRecord | None:
        return await self._db.jobs.claim_next(
            worker_id=self.worker_id,
            lease_seconds=self.config.lease_seconds,
            job_types=self.config.job_types,
            sources=self.config.sources,
            max_running_per_user=self.config.max_running_per_user,
            max_running_global=self.config.max_running_global,
        )

    async def _compute_idle_sleep(self) -> float:
        base = self.config.poll_interval_seconds
        try:
            next_avail = await self._db.jobs.next_available_at(
                job_types=self.config.job_types,
                sources=self.config.sources,
            )
            if next_avail is None:
                return base
            now = self._db._now()
            delta = (parse_iso_utc(next_avail) - now).total_seconds()
            if delta <= 0:
                return min(base, 0.05)
            return max(0.01, min(base, delta))
        except Exception:
            return base

    async def _wait_idle(self, seconds: float) -> None:
        if self._stopping:
            return
        self._wake_event.clear()
        if self._stopping:
            return
        stop_wait = asyncio.create_task(self._stop_event.wait())
        wake_wait = asyncio.create_task(self._wake_event.wait())
        try:
            await asyncio.wait(
                {stop_wait, wake_wait},
                timeout=max(0.005, seconds),
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            for waiter in (stop_wait, wake_wait):
                if not waiter.done():
                    waiter.cancel()
            await asyncio.gather(stop_wait, wake_wait, return_exceptions=True)

    async def _heartbeat_loop(
        self, ctx: JobContext, exec_task: asyncio.Task[JobResult]
    ) -> None:
        interval = self.config.heartbeat_interval_seconds
        try:
            while not exec_task.done() and not ctx.lease_lost.is_set():
                await asyncio.sleep(interval)
                if exec_task.done() or ctx.lease_lost.is_set():
                    break
                try:
                    await ctx.heartbeat()
                except (LeaseLostError, JobNotFoundError):
                    self._lease_lost_count += 1
                    logger.warning(
                        "durable_job_lease_lost job_id=%s worker_id=%s; cancelling local task",
                        ctx.job_id,
                        self.worker_id,
                    )
                    if not exec_task.done():
                        exec_task.cancel()
                    return
                except OperationalError as exc:
                    if _is_transient_sqlite_lock(exc):
                        logger.warning(
                            "durable_job_heartbeat_busy job_id=%s worker_id=%s",
                            ctx.job_id,
                            self.worker_id,
                        )
                        continue
                    logger.exception(
                        "durable_job_heartbeat_db_error job_id=%s worker_id=%s",
                        ctx.job_id,
                        self.worker_id,
                    )
                except Exception:
                    logger.exception(
                        "durable_job_heartbeat_error job_id=%s worker_id=%s",
                        ctx.job_id,
                        self.worker_id,
                    )
        except asyncio.CancelledError:
            pass

    async def _execute_claimed(self, job: JobRecord) -> None:
        lease_token = str(job.lease_token or "")
        started_mono = time.monotonic()
        try:
            queue_wait = max(
                0.0,
                (self._db._now() - parse_iso_utc(job.created_at)).total_seconds(),
            )
        except ValueError:
            queue_wait = 0.0
        METRICS.record_job_started(queue_wait_seconds=queue_wait, queued_now=0)
        log_token = log_job_id.set(job.job_id)
        outcome = "failed"
        terminal_record: JobRecord | None = None
        hb_task: asyncio.Task[None] | None = None
        try:
            # 1. Verify registered handler exists.
            spec = self._registry.get(job.job_type)
            if spec is None:
                terminal_record = await self._db.jobs.fail(
                    job.job_id,
                    worker_id=self.worker_id,
                    lease_token=lease_token,
                    error_code="unknown_job_type",
                    safe_error_message=DEFAULT_UNKNOWN_JOB_TYPE_FA,
                    close_submission=self.config.close_submission_on_terminal_failure,
                )
                self._failed_count += 1
                outcome = "failed"
                return

            # 2. Validate payload before starting heavy work.
            try:
                validated_payload = self._registry.validate_payload(job.job_type, job.payload)
            except InvalidJobPayloadError as exc:
                logger.warning(
                    "durable_job_invalid_payload job_id=%s job_type=%s reason=%s",
                    job.job_id,
                    job.job_type,
                    sanitize_safe_error(str(exc), fallback="invalid"),
                )
                terminal_record = await self._db.jobs.fail(
                    job.job_id,
                    worker_id=self.worker_id,
                    lease_token=lease_token,
                    error_code="invalid_payload",
                    safe_error_message=DEFAULT_INVALID_PAYLOAD_FA,
                    close_submission=self.config.close_submission_on_terminal_failure,
                )
                self._failed_count += 1
                outcome = "failed"
                return

            # 3. Respect user ban status before executing billable/external work.
            if await self._db.is_banned(job.user_id):
                terminal_record = await self._db.jobs.cancel(
                    job.job_id,
                    allow_running=True,
                    worker_id=self.worker_id,
                    lease_token=lease_token,
                    reason_code="user_banned",
                    safe_error_message=DEFAULT_BANNED_USER_FA,
                    close_submission=self.config.close_submission_on_terminal_failure,
                )
                outcome = "cancelled"
                return

            # 4. Run handler with active background lease heartbeat.
            ctx = JobContext(
                db=self._db,
                job=job,
                payload=validated_payload,
                worker_id=self.worker_id,
                lease_token=lease_token,
                lease_seconds=self.config.lease_seconds,
                on_progress=self._on_progress,
            )
            if self._stopping:
                ctx.cancelled.set()
            async def _invoke_handler() -> JobResult:
                return await spec.handler(ctx)

            exec_task: asyncio.Task[JobResult] = asyncio.create_task(
                _invoke_handler(),
                name=f"durable-job-exec-{job.job_id}",
            )
            self._active_contexts[job.job_id] = ctx
            self._active_exec_tasks[job.job_id] = exec_task
            hb_task = asyncio.create_task(
                self._heartbeat_loop(ctx, exec_task),
                name=f"durable-job-hb-{job.job_id}",
            )

            try:
                result = await exec_task
            except asyncio.CancelledError:
                if ctx.lease_lost.is_set():
                    outcome = "cancelled"
                    return
                await self._handle_shutdown_cancellation(job, lease_token)
                outcome = "cancelled"
                return
            except LeaseLostError:
                self._lease_lost_count += 1
                logger.warning(
                    "durable_job_lease_lost_in_handler job_id=%s worker_id=%s",
                    job.job_id,
                    self.worker_id,
                )
                outcome = "cancelled"
                return
            except Exception as exc:
                if ctx.lease_lost.is_set():
                    outcome = "cancelled"
                    return
                terminal_record, outcome = await self._handle_execution_error(
                    job, lease_token, exc
                )
                return

            if ctx.lease_lost.is_set():
                outcome = "cancelled"
                return

            try:
                terminal_record = await self._db.jobs.complete(
                    job.job_id,
                    worker_id=self.worker_id,
                    lease_token=lease_token,
                    result_reference=result,
                )
                self._completed_count += 1
                outcome = "completed"
            except LeaseLostError:
                self._lease_lost_count += 1
                logger.warning(
                    "durable_job_lease_lost_on_complete job_id=%s worker_id=%s",
                    job.job_id,
                    self.worker_id,
                )
                outcome = "cancelled"
        finally:
            if hb_task is not None and not hb_task.done():
                hb_task.cancel()
                await asyncio.gather(hb_task, return_exceptions=True)
            self._active_exec_tasks.pop(job.job_id, None)
            self._active_contexts.pop(job.job_id, None)
            METRICS.record_job_finished(
                outcome,
                end_to_end_seconds=max(0.0, time.monotonic() - started_mono),
            )
            log_job_id.reset(log_token)
            if terminal_record is not None and terminal_record.is_terminal:
                await self._notify_terminal(terminal_record)

    async def _handle_execution_error(
        self, job: JobRecord, lease_token: str, exc: BaseException
    ) -> tuple[JobRecord | None, str]:
        policy = self.config.retry_policy
        retryable, error_code, safe_message, retry_after = classify_job_exception(
            exc, retry_unknown=policy.retry_unknown_errors
        )
        try:
            if retryable and job.attempts < job.max_attempts:
                delay = policy.compute_delay(job.attempts, retry_after=retry_after)
                logger.warning(
                    "durable_job_transient_failure job_id=%s job_type=%s attempt=%d/%d "
                    "error_code=%s retry_in_s=%.2f exc_type=%s",
                    job.job_id,
                    job.job_type,
                    job.attempts,
                    job.max_attempts,
                    error_code,
                    delay,
                    type(exc).__name__,
                )
                rec = await self._db.jobs.schedule_retry(
                    job.job_id,
                    worker_id=self.worker_id,
                    lease_token=lease_token,
                    delay_seconds=delay,
                    error_code=error_code,
                    safe_error_message=safe_message,
                )
                if rec.status == "retry_wait":
                    self._retried_count += 1
                    self.wake()
                    return None, "failed"
                self._failed_count += 1
                return rec, "failed"

            logger.error(
                "durable_job_terminal_failure job_id=%s job_type=%s attempt=%d/%d "
                "error_code=%s exc_type=%s",
                job.job_id,
                job.job_type,
                job.attempts,
                job.max_attempts,
                error_code,
                type(exc).__name__,
            )
            rec = await self._db.jobs.fail(
                job.job_id,
                worker_id=self.worker_id,
                lease_token=lease_token,
                error_code=error_code,
                safe_error_message=safe_message,
                result_reference=getattr(exc, "result_reference", None),
                close_submission=self.config.close_submission_on_terminal_failure,
            )
            self._failed_count += 1
            return rec, "failed"
        except LeaseLostError:
            self._lease_lost_count += 1
            logger.warning(
                "durable_job_lease_lost_on_error job_id=%s worker_id=%s",
                job.job_id,
                self.worker_id,
            )
            return None, "cancelled"

    async def _handle_shutdown_cancellation(
        self, job: JobRecord, lease_token: str
    ) -> None:
        try:
            if self.config.requeue_on_shutdown:
                rec = await asyncio.shield(
                    self._db.jobs.release_for_shutdown(
                        job.job_id,
                        worker_id=self.worker_id,
                        lease_token=lease_token,
                        refund_attempt=self.config.refund_attempt_on_shutdown,
                    )
                )
                if rec.is_terminal:
                    await self._notify_terminal(rec)
            else:
                rec = await asyncio.shield(
                    self._db.jobs.cancel(
                        job.job_id,
                        allow_running=True,
                        worker_id=self.worker_id,
                        lease_token=lease_token,
                        reason_code="worker_shutdown",
                        close_submission=self.config.close_submission_on_terminal_failure,
                    )
                )
                await self._notify_terminal(rec)
        except (LeaseLostError, JobNotFoundError):
            logger.debug(
                "job lease already released before shutdown cleanup job_id=%s", job.job_id
            )
        except Exception:
            logger.exception(
                "failed to release job lease during shutdown job_id=%s", job.job_id
            )

    async def _notify_terminal(self, record: JobRecord) -> None:
        if self._on_terminal is None:
            return
        try:
            await self._on_terminal(record)
        except Exception:
            logger.warning(
                "terminal callback failed job_id=%s", record.job_id, exc_info=True
            )


async def sync_plans_from_settings(db: Any, settings: Settings) -> int:
    """Sync the purchasable standard plan catalog into SQLite.

    Keep plan-catalog refresh available as a standalone operation, so web and
    worker deployments expose configured prices immediately.
    """
    from .billing import plan_catalog

    rows = [
        {
            "code": plan.code,
            "credits": plan.included_credits,
            "hours": plan.included_seconds / 3600,
            "original_price": plan.original_price_toman,
            "price": plan.price_toman,
            "validity_days": plan.validity_days,
        }
        for plan in plan_catalog(settings.tariff_values())
        if not plan.is_free and plan.purchase_available
    ]
    await db.sync_plans(rows, full_sync=True)
    return len(rows)


async def _run_standalone_worker(
    settings: Settings,
    *,
    once: bool = False,
    sync_plans: bool = False,
) -> int:
    import aiohttp
    from concurrent.futures import ThreadPoolExecutor

    from .db import Database
    from .job_service import register_default_handlers
    from .logging_config import install_asyncio_exception_handler

    loop = asyncio.get_running_loop()
    loop.set_default_executor(
        ThreadPoolExecutor(max_workers=8, thread_name_prefix="gamas-worker-io")
    )
    install_asyncio_exception_handler(loop)

    db = Database(settings.db_path)
    await db.connect()
    if sync_plans:
        synced = await sync_plans_from_settings(db, settings)
        logger.info("Synced %d purchasable plan catalog entries", synced)
    connector = aiohttp.TCPConnector(
        limit=settings.llm_connector_limit,
        limit_per_host=settings.llm_connector_limit_per_host,
        ttl_dns_cache=settings.llm_connector_ttl_dns_cache,
        keepalive_timeout=float(settings.llm_connector_keepalive),
    )
    http_session = aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=None, sock_read=settings.note_request_timeout),
        connector=connector,
    )
    registry = JobHandlerRegistry()
    register_default_handlers(
        registry,
        settings=settings,
        http_session=http_session,
        storage_root=settings.db_path.parent / "job_inputs",
    )
    worker = DurableJobWorker(
        db,
        registry,
        config=WorkerConfig.from_settings(
            settings,
            sources=("web", "system"),
        ),
    )

    stop_signal = asyncio.Event()
    if hasattr(loop, "add_signal_handler"):
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, stop_signal.set)
            except (NotImplementedError, RuntimeError, ValueError):
                pass

    try:
        # Close reservations left behind by a crash *before* claiming anything:
        # a job that ended while still ``reserved`` must not keep its credits
        # locked, and a hold whose submission never got a job must not survive
        # a restart. Both sweeps are idempotent and bounded.
        try:
            released = await db.reconcile_orphaned_reservations()
            if released:
                logger.warning(
                    "Released %d orphaned credit reservations at worker startup",
                    released,
                )
        except Exception:  # noqa: BLE001 - startup must not die on bookkeeping
            logger.warning("credit reconciliation at startup failed", exc_info=True)
        if once:
            await worker.recover_expired_leases()
            await worker.run_once()
            return 0
        await worker.start()
        await stop_signal.wait()
        return 0
    finally:
        await worker.shutdown()
        await http_session.close()
        await db.close()


def main(argv: list[str] | None = None) -> None:
    """Entry point for running a standalone transport-neutral durable job worker."""
    from .config import from_web_env
    from .logging_config import configure_logging

    args = sys.argv[1:] if argv is None else list(argv)
    once = "--once" in args
    sync_plans = "--sync-plans" in args
    maintenance_only = "--maintenance" in args
    seed_explore = "--seed-explore" in args
    if maintenance_only or seed_explore:
        from .maintenance import maintenance_cli
        if hasattr(os, "umask"):
            os.umask(0o077)
        configure_logging()
        settings = from_web_env()
        configure_logging(settings)
        try:
            result = asyncio.run(maintenance_cli(settings, seed=seed_explore))
            logger.info("standalone maintenance complete: %s", result)
        except (KeyboardInterrupt, asyncio.CancelledError):
            raise SystemExit(0) from None
        return
    if hasattr(os, "umask"):
        os.umask(0o077)
    configure_logging()
    settings = from_web_env()
    configure_logging(settings)
    from .instance_lock import AlreadyRunningError, InstanceLock
    lock = InstanceLock(settings.db_path.parent / "gamas-job-worker.lock")
    try:
        lock.acquire()
        code = asyncio.run(
            _run_standalone_worker(settings, once=once, sync_plans=sync_plans)
        )
    except AlreadyRunningError as exc:
        logger.error("standalone worker already active: %s", exc)
        code = 2
    except (KeyboardInterrupt, asyncio.CancelledError):
        code = 0
    finally:
        lock.release()
    raise SystemExit(code)


if __name__ == "__main__":
    main()
