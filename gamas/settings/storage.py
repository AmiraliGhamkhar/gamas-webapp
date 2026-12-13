"""Database, temporary directory and logging destinations.

Parsed once from the environment by :meth:`StorageSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin


@dataclass(frozen=True, slots=True)
class StorageSettings(DomainFieldsMixin):
    """Database, temporary directory and logging destinations."""

    db_path: Path
    temp_dir: Path
    log_file: Path | None
    log_level: str
    log_format: str
    log_max_bytes: int
    log_backup_count: int

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> StorageSettings:
        """Parse the storage settings from the environment."""
        db_path = primitives.project_path(primitives.env("DB_PATH"), "data/gamas_v3.db")
        temp_dir = primitives.project_path(primitives.env("TEMP_DIR"), "data/tmp")
        log_file = (
            primitives.project_path(value, "data/gamas.log")
            if (value := primitives.env("LOG_FILE")) not in ("", "-")
            else None
        )
        log_level = primitives.env("LOG_LEVEL", "INFO").strip().upper() or "INFO"
        log_format = primitives.env("LOG_FORMAT", "plain").strip().lower() or "plain"
        log_max_bytes = primitives.env_int("LOG_MAX_BYTES", 5 * 1024 * 1024, minimum=100_000)
        log_backup_count = primitives.env_int("LOG_BACKUP_COUNT", 5, minimum=1)
        return cls(
            db_path=db_path,
            temp_dir=temp_dir,
            log_file=log_file,
            log_level=log_level,
            log_format=log_format,
            log_max_bytes=log_max_bytes,
            log_backup_count=log_backup_count,
        )
