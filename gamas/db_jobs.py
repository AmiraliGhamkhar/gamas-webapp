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

Layout (behaviour-preserving split; this module re-exports every historical
name and defines :class:`JobRepository` from its slices):

* ``db_jobs_model`` — statuses, job types, limits, errors, normalizers, records;
* ``db_jobs_base`` — core handle, clock, locked helpers, read queries/maintenance;
* ``db_jobs_admission`` — idempotent, capacity-checked enqueue;
* ``db_jobs_leases`` — atomic claims, heartbeats/progress, lease-fenced transitions;
* ``db_jobs_recovery`` — cancellation and expired-lease recovery.
"""

# ruff: noqa: F401  (this module is a re-exporting facade)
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

from .db_jobs_model import (
    DURABLE_JOB_STATUSES,
    ACTIVE_DURABLE_STATUSES,
    CLAIMABLE_DURABLE_STATUSES,
    TERMINAL_DURABLE_STATUSES,
    VALID_JOB_SOURCES,
    JOB_TYPE_TEXT_BOOKLET,
    JOB_TYPE_MEDIA_TRANSCRIPTION,
    JOB_TYPE_DOCUMENT_INGESTION,
    UPLOAD_JOB_TYPES,
    JOB_TYPE_QUESTION_GENERATION,
    JOB_TYPE_BOOKLET_EXPORT,
    BOOKLET_JOB_TYPES,
    SUPPORTED_JOB_TYPES,
    VALID_JOB_TRANSITIONS,
    PRIORITY_LOW,
    PRIORITY_NORMAL,
    PRIORITY_HIGH,
    PRIORITY_URGENT,
    MIN_PRIORITY,
    MAX_PRIORITY,
    MAX_ALLOWED_ATTEMPTS,
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_MAX_PAYLOAD_BYTES,
    MAX_IDEMPOTENCY_KEY_LEN,
    MAX_WORKER_ID_LEN,
    MAX_ERROR_CODE_LEN,
    MAX_SAFE_ERROR_LEN,
    MAX_PROGRESS_MESSAGE_LEN,
    MAX_STAGE_LEN,
    MAX_RESULT_REFERENCE_BYTES,
    _JOB_TYPE_RE,
    _STAGE_RE,
    _ERROR_CODE_RE,
    _CONTROL_CHAR_RE,
    _SECRET_RE,
    _JOB_COLUMNS,
    DEFAULT_QUEUE_FULL_MESSAGE_FA,
    DEFAULT_USER_LIMIT_MESSAGE_FA,
    DEFAULT_LEASE_EXPIRED_RETRY_FA,
    DEFAULT_LEASE_EXPIRED_FAILED_FA,
    DEFAULT_SHUTDOWN_RELEASE_FA,
    DEFAULT_CANCELLED_MESSAGE_FA,
    DEFAULT_SAFE_ERROR_FA,
    QueueFullError,
    JobQueueError,
    QueueCapacityError,
    UserJobLimitError,
    InvalidJobTransitionError,
    InvalidJobPayloadError,
    UnsupportedJobTypeError,
    JobNotFoundError,
    LeaseLostError,
    DuplicateJobError,
    new_durable_job_id,
    iso_utc_precise,
    parse_iso_utc,
    validate_job_transition,
    sanitize_safe_error,
    normalize_error_code,
    normalize_stage,
    normalize_progress_message,
    normalize_source,
    normalize_idempotency_key,
    serialize_payload,
    serialize_result_reference,
    compute_backoff_seconds,
    _validate_user_id,
    _validate_worker_id,
    _validate_lease_seconds,
    JobRecord,
    EnqueueResult,
    _row_to_record,
)
from .db_jobs_base import _JobRepositoryBase
from .db_jobs_admission import _JobAdmission
from .db_jobs_leases import _JobLeases
from .db_jobs_recovery import _JobRecovery

logger = logging.getLogger("gamas.db.jobs")

# Classes keep reporting the historical module path (exception hierarchy
# checks and pickling resolve through it).
for _cls in (
    QueueFullError,
    JobQueueError,
    QueueCapacityError,
    UserJobLimitError,
    InvalidJobTransitionError,
    InvalidJobPayloadError,
    UnsupportedJobTypeError,
    JobNotFoundError,
    LeaseLostError,
    DuplicateJobError,
    JobRecord,
    EnqueueResult,
):
    _cls.__module__ = __name__
del _cls


class JobRepository(_JobAdmission, _JobLeases, _JobRecovery):
    """Single-responsibility persistence slice for durable background jobs.

    The methods live in cohesive slices (all sharing :class:`_JobRepositoryBase`):
    admission (``db_jobs_admission``), claims/leases/transitions
    (``db_jobs_leases``), cancellation and lease recovery (``db_jobs_recovery``),
    and the core handle, locked helpers and read queries (``db_jobs_base``).
    """
