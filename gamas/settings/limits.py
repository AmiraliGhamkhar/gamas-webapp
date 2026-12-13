"""Upload/admission ceilings, media deadlines and transfer concurrency.

Parsed once from the environment by :meth:`LimitSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

from dataclasses import dataclass

from .constants import (
    DEFAULT_DEDUP_WINDOW_SECONDS,
    DEFAULT_MAX_CONCURRENT_DOWNLOADS,
    DEFAULT_MAX_CONCURRENT_UPLOADS,
    DEFAULT_MAX_FILE_SIZE_BYTES,
    DEFAULT_MAX_MEDIA_DURATION_SECONDS,
    DEFAULT_TEMP_MIN_FREE_BYTES,
)
from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin


@dataclass(frozen=True, slots=True)
class LimitSettings(DomainFieldsMixin):
    """Upload/admission ceilings, media deadlines and transfer concurrency."""

    max_file_size: int
    max_media_duration_seconds: float
    max_active_jobs: int
    max_active_jobs_per_user: int
    max_queued_jobs: int
    media_worker_concurrency: int
    media_timeout: float
    convert_timeout: float
    temp_min_free_bytes: int
    download_stall_seconds: float
    doc_max_bytes: int = 1024**3
    doc_unpacked_max_bytes: int = 1024**3
    max_concurrent_downloads: int = DEFAULT_MAX_CONCURRENT_DOWNLOADS
    max_concurrent_uploads: int = DEFAULT_MAX_CONCURRENT_UPLOADS
    download_timeout: float = 900.0
    upload_timeout: float = 600.0
    dedup_window_seconds: float = DEFAULT_DEDUP_WINDOW_SECONDS

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> LimitSettings:
        """Parse the limits settings from the environment."""
        max_file_size = (
            primitives.env_int(
                "MAX_FILE_SIZE", DEFAULT_MAX_FILE_SIZE_BYTES, minimum=1024
            )
        )
        max_media_duration_seconds = (
            primitives.env_float(
                "MAX_MEDIA_DURATION_SECONDS",
                DEFAULT_MAX_MEDIA_DURATION_SECONDS,
                minimum=1.0,
                maximum=12 * 60 * 60,
            )
        )
        max_active_jobs = primitives.env_int("MAX_ACTIVE_JOBS", 3, minimum=1, maximum=32)
        max_active_jobs_per_user = (
            primitives.env_int(
                "MAX_ACTIVE_JOBS_PER_USER", 2, minimum=1, maximum=16
            )
        )
        max_queued_jobs = primitives.env_int("MAX_QUEUED_JOBS", 8, minimum=1, maximum=100)
        media_worker_concurrency = (
            primitives.env_int(
                "MEDIA_WORKER_CONCURRENCY", 1, minimum=1, maximum=8
            )
        )
        media_timeout = primitives.env_float("MEDIA_TIMEOUT", 3600.0, minimum=1.0)
        convert_timeout = primitives.env_float("CONVERT_TIMEOUT", 600.0, minimum=1.0)
        temp_min_free_bytes = (
            primitives.env_int(
                "TEMP_MIN_FREE_BYTES", DEFAULT_TEMP_MIN_FREE_BYTES, minimum=0
            )
        )
        download_stall_seconds = (
            primitives.env_float(
                "DOWNLOAD_STALL_SECONDS", 300.0, minimum=30.0
            )
        )
        doc_max_bytes = (
            primitives.env_int(
                "DOC_MAX_BYTES", DEFAULT_MAX_FILE_SIZE_BYTES, minimum=1024, maximum=1024**3
            )
        )
        doc_unpacked_max_bytes = (
            primitives.env_int(
                "DOC_UNPACKED_MAX_BYTES", DEFAULT_MAX_FILE_SIZE_BYTES, minimum=1024, maximum=1024**3
            )
        )
        max_concurrent_downloads = (
            primitives.env_int(
                "MAX_CONCURRENT_DOWNLOADS",
                DEFAULT_MAX_CONCURRENT_DOWNLOADS,
                minimum=1,
                maximum=8,
            )
        )
        max_concurrent_uploads = (
            primitives.env_int(
                "MAX_CONCURRENT_UPLOADS",
                DEFAULT_MAX_CONCURRENT_UPLOADS,
                minimum=1,
                maximum=8,
            )
        )
        download_timeout = (
            primitives.env_float(
                "DOWNLOAD_TIMEOUT_SECONDS",
                900.0,
                minimum=10.0,
                maximum=14400.0,
            )
        )
        upload_timeout = (
            primitives.env_float(
                "UPLOAD_TIMEOUT_SECONDS",
                600.0,
                minimum=10.0,
                maximum=14400.0,
            )
        )
        dedup_window_seconds = (
            primitives.env_float(
                "DEDUP_WINDOW_SECONDS",
                DEFAULT_DEDUP_WINDOW_SECONDS,
                minimum=0.0,
                maximum=3600.0,
            )
        )
        return cls(
            max_file_size=max_file_size,
            max_media_duration_seconds=max_media_duration_seconds,
            max_active_jobs=max_active_jobs,
            max_active_jobs_per_user=max_active_jobs_per_user,
            max_queued_jobs=max_queued_jobs,
            media_worker_concurrency=media_worker_concurrency,
            media_timeout=media_timeout,
            convert_timeout=convert_timeout,
            temp_min_free_bytes=temp_min_free_bytes,
            download_stall_seconds=download_stall_seconds,
            doc_max_bytes=doc_max_bytes,
            doc_unpacked_max_bytes=doc_unpacked_max_bytes,
            max_concurrent_downloads=max_concurrent_downloads,
            max_concurrent_uploads=max_concurrent_uploads,
            download_timeout=download_timeout,
            upload_timeout=upload_timeout,
            dedup_window_seconds=dedup_window_seconds,
        )
