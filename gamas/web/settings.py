"""Settings resolution for the web surface (Phase 7 Part C shim).

Only production calls ``make_wsgi_app()`` without explicit settings; parsing
``.env`` on every request would cost ~0.4 ms for a result that only changes
when the file on disk changes. The single process-wide cache lives in
:mod:`gamas.webapp_api` — its module-level ``_env_settings_cache`` /
``_env_file_stamp`` are the surface the test suite resets and patches — so
this module's historic duplicate copy was removed and :func:`get_settings`
now delegates to that one cache. The cache is keyed on the mtime/size of
the ``.env`` files, so a changed deployment file is re-parsed exactly once.
"""

from __future__ import annotations

from gamas.config import Settings


def get_settings(explicit: Settings | None) -> Settings:
    """The resolved settings: the explicit instance, or the env-derived cache."""
    if explicit is not None:
        return explicit
    # Local import: ``gamas.webapp_api`` imports this package at module load,
    # so the composition root can only be reached once it is initialized.
    from gamas.webapp_api import _cached_env_settings

    return _cached_env_settings()
