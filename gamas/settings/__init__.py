"""Per-domain settings objects for the Gamas process configuration.

``gamas.config`` remains the import path every caller uses; this package holds
the implementation. Each domain (storage, limits, payments, notes, ...) owns a
frozen dataclass with one ``from_env`` parser, and :class:`~gamas.config.Settings`
composes them while keeping every historical flat attribute
(``settings.db_path``, ``settings.note_concurrency``, ...) working.

Behaviour is unchanged from the single-``from_env`` version: the same
environment variable names, parsing rules, defaults, clamps, evaluation order
and warning lines. The characterization tests in
``tests/test_settings_characterization.py`` pin that contract.
"""

from __future__ import annotations

__all__ = [
    "Primitives",
    "EnvMode",
    "Settings",  # re-exported from gamas.config for convenience
]
