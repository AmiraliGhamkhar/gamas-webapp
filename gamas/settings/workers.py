"""The durable SQLite job queue: lease, heartbeat, retry and admission ceilings.

Parsed once from the environment by :meth:`WorkerSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

from dataclasses import dataclass

from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin


@dataclass(frozen=True, slots=True)
class WorkerSettings(DomainFieldsMixin):
    """The durable SQLite job queue: lease, heartbeat, retry and admission ceilings."""

    job_lease_seconds: float = 120.0
    job_heartbeat_interval_seconds: float = 30.0
    job_poll_interval_seconds: float = 2.0
    job_recovery_interval_seconds: float = 30.0
    job_default_max_attempts: int = 3
    job_retry_base_seconds: float = 10.0
    job_retry_max_seconds: float = 300.0
    job_max_pending_per_user: int = 3
    job_max_payload_bytes: int = 65_536
    job_shutdown_grace_seconds: float = 30.0

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> WorkerSettings:
        """Parse the workers settings from the environment."""
        job_lease_seconds = (
            primitives.env_float(
                "JOB_LEASE_SECONDS", 120.0, minimum=10.0, maximum=3600.0
            )
        )
        job_heartbeat_interval_seconds = (
            primitives.env_float(
                "JOB_HEARTBEAT_INTERVAL_SECONDS", 30.0, minimum=1.0, maximum=1800.0
            )
        )
        job_poll_interval_seconds = (
            primitives.env_float(
                "JOB_POLL_INTERVAL_SECONDS", 2.0, minimum=0.1, maximum=60.0
            )
        )
        job_recovery_interval_seconds = (
            primitives.env_float(
                "JOB_RECOVERY_INTERVAL_SECONDS", 30.0, minimum=1.0, maximum=600.0
            )
        )
        job_default_max_attempts = (
            primitives.env_int(
                "JOB_DEFAULT_MAX_ATTEMPTS", 3, minimum=1, maximum=20
            )
        )
        job_retry_base_seconds = (
            primitives.env_float(
                "JOB_RETRY_BASE_SECONDS", 10.0, minimum=0.0, maximum=600.0
            )
        )
        job_retry_max_seconds = (
            primitives.env_float(
                "JOB_RETRY_MAX_SECONDS", 300.0, minimum=1.0, maximum=86400.0
            )
        )
        job_max_pending_per_user = (
            primitives.env_int(
                "JOB_MAX_PENDING_PER_USER", 3, minimum=1, maximum=100
            )
        )
        job_max_payload_bytes = (
            primitives.env_int(
                "JOB_MAX_PAYLOAD_BYTES", 65536, minimum=1024, maximum=1048576
            )
        )
        job_shutdown_grace_seconds = (
            primitives.env_float(
                "JOB_SHUTDOWN_GRACE_SECONDS", 30.0, minimum=0.0, maximum=300.0
            )
        )
        return cls(
            job_lease_seconds=job_lease_seconds,
            job_heartbeat_interval_seconds=job_heartbeat_interval_seconds,
            job_poll_interval_seconds=job_poll_interval_seconds,
            job_recovery_interval_seconds=job_recovery_interval_seconds,
            job_default_max_attempts=job_default_max_attempts,
            job_retry_base_seconds=job_retry_base_seconds,
            job_retry_max_seconds=job_retry_max_seconds,
            job_max_pending_per_user=job_max_pending_per_user,
            job_max_payload_bytes=job_max_payload_bytes,
            job_shutdown_grace_seconds=job_shutdown_grace_seconds,
        )
