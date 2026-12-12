"""Settings resolution for the web surface.

Only production calls ``make_wsgi_app()`` without explicit settings; parsing
``.env`` on every request would cost ~0.4 ms for a result that only changes
when the file on disk changes. The cache is keyed on the mtime/size of the
``.env`` files, so a changed deployment file is re-parsed exactly once.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from gamas.config import PROJECT_DIR, Settings, from_web_env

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
    """``from_env()`` once per process; re-parsed only when ``.env`` changes."""
    global _env_settings_cache
    key = _env_file_stamp()
    if _env_settings_cache is not None and _env_settings_cache[0] == key:
        return _env_settings_cache[1]
    settings = from_web_env()
    _env_settings_cache = (key, settings)
    return settings


def get_settings(explicit: Settings | None) -> Settings:
    """The resolved settings: the explicit instance, or the env-derived cache."""
    if explicit is not None:
        return explicit
    return _cached_env_settings()
