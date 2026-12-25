"""Thin database-access layer: the only place that talks to the SQLite driver.

Everything outside the db layer reaches the database through this package or
through the repositories behind :class:`gamas.db.Database`. Nothing else may
``import sqlite3`` or ``aiosqlite`` (enforced by
``tests/test_db_layer_boundary.py``), so a future backend only has to replace
this package and the repository SQL, not every caller.

Modules:

* :mod:`gamas.persistence.errors` — backend-neutral exception aliases, the row
  type, and transient-lock classification.
* :mod:`gamas.persistence.dialect` — the small :class:`Dialect` interface
  (placeholders, upsert, ``RETURNING``, ``now()``, JSON) and its only
  implementation, :data:`SQLITE`.
* :mod:`gamas.persistence.sync` — blocking connections and ``BEGIN IMMEDIATE``
  transactions for the side stores that live in their own files (LLM quota
  ledger, shared rate-limit windows). Callers must keep these off the event loop.
* :mod:`gamas.persistence.session` — the async read/write API over the shared
  :class:`gamas.db_core.DatabaseCore` connections: :func:`read_rows`,
  :func:`primary_rows` and the single :func:`transaction` context manager.

See ``docs/DB_LAYER.md`` for the inventory, the rules, and the roadmap.
"""

from __future__ import annotations

from .dialect import SQLITE, Dialect, SQLiteDialect
from .errors import (
    DatabaseError,
    IntegrityError,
    OperationalError,
    Row,
    is_transient_lock,
)

__all__ = [
    "SQLITE",
    "DatabaseError",
    "Dialect",
    "IntegrityError",
    "OperationalError",
    "Row",
    "SQLiteDialect",
    "is_transient_lock",
]
