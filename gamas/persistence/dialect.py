"""SQL dialect seam: the few constructs that differ between database engines.

The repositories still carry hand-written SQLite SQL (its text is pinned by
``tests/test_phase5_facade_surface.py``). New SQL that needs one of the
constructs below should build it through :data:`SQLITE` so a second dialect
(e.g. PostgreSQL) can be added by implementing :class:`Dialect` once, instead
of hunting for engine-specific syntax across the code base.

Identifiers passed to these builders must be trusted constants from code,
never user input: they are validated and interpolated, not bound.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Sequence
from typing import Protocol, runtime_checkable

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_JSON_PATH = re.compile(r"^\$(?:\.[A-Za-z_][A-Za-z0-9_]*|\[[0-9]+\])*$")


def _ident(name: str) -> str:
    if not isinstance(name, str) or not _IDENT.match(name):
        raise ValueError(f"unsafe SQL identifier: {name!r}")
    return name


def _idents(names: Sequence[str]) -> list[str]:
    if isinstance(names, str) or not names:
        raise ValueError("at least one identifier is required")
    return [_ident(name) for name in names]


@runtime_checkable
class Dialect(Protocol):
    """Engine-specific SQL fragments. Implementations must be stateless."""

    name: str
    #: DB-API ``paramstyle`` of the driver (``qmark`` for SQLite).
    paramstyle: str

    @property
    def supports_returning(self) -> bool: ...

    def placeholder(self, index: int) -> str:
        """Bind marker for the *index*-th (0-based) parameter."""
        ...

    def placeholders(self, count: int, *, start: int = 0) -> str:
        """Comma-separated bind markers for *count* parameters."""
        ...

    def begin_write(self) -> str:
        """Statement that opens a transaction holding the write lock."""
        ...

    def now_utc(self) -> str:
        """SQL expression for the current UTC time in the app's ISO format."""
        ...

    def json_extract(self, column: str, path: str) -> str:
        """SQL expression extracting JSON *path* (``$.a.b``/``$[0]``) from *column*."""
        ...

    def upsert(
        self,
        table: str,
        columns: Sequence[str],
        conflict: Sequence[str],
        update: Sequence[str] | None = None,
    ) -> str:
        """``INSERT`` that updates *update* columns when *conflict* keys collide.

        ``update`` of ``None`` means every non-key column; an empty sequence
        means "do nothing" on conflict.
        """
        ...

    def insert_returning(
        self, table: str, columns: Sequence[str], returning: Sequence[str]
    ) -> str:
        """``INSERT`` that returns *returning* columns of the new row."""
        ...


class SQLiteDialect:
    """The SQLite implementation (qmark binds, ``ON CONFLICT``, ``RETURNING``)."""

    name = "sqlite"
    paramstyle = "qmark"

    @property
    def supports_returning(self) -> bool:
        # RETURNING arrived in SQLite 3.35.0.
        return sqlite3.sqlite_version_info >= (3, 35, 0)

    def placeholder(self, index: int) -> str:
        if index < 0:
            raise ValueError("parameter index must be >= 0")
        return "?"

    def placeholders(self, count: int, *, start: int = 0) -> str:
        if count < 1:
            raise ValueError("at least one placeholder is required")
        return ", ".join(self.placeholder(start + i) for i in range(count))

    def begin_write(self) -> str:
        return "BEGIN IMMEDIATE"

    def now_utc(self) -> str:
        # Same shape as ``gamas.db_core.iso``: seconds precision, +00:00 offset.
        return "strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')"

    def json_extract(self, column: str, path: str) -> str:
        if not _JSON_PATH.match(path):
            raise ValueError(f"unsupported JSON path: {path!r}")
        return f"json_extract({_ident(column)}, '{path}')"

    def upsert(
        self,
        table: str,
        columns: Sequence[str],
        conflict: Sequence[str],
        update: Sequence[str] | None = None,
    ) -> str:
        cols = _idents(columns)
        keys = _idents(conflict)
        missing = [key for key in keys if key not in cols]
        if missing:
            raise ValueError(f"conflict keys not inserted: {missing}")
        targets = [c for c in cols if c not in keys] if update is None else (
            [_ident(c) for c in update]
        )
        head = (
            f"INSERT INTO {_ident(table)}({', '.join(cols)}) "
            f"VALUES ({self.placeholders(len(cols))}) "
            f"ON CONFLICT({', '.join(keys)}) "
        )
        if not targets:
            return head + "DO NOTHING"
        sets = ", ".join(f"{c} = excluded.{c}" for c in targets)
        return head + f"DO UPDATE SET {sets}"

    def insert_returning(
        self, table: str, columns: Sequence[str], returning: Sequence[str]
    ) -> str:
        if not self.supports_returning:
            raise NotImplementedError("this SQLite build has no RETURNING support")
        cols = _idents(columns)
        return (
            f"INSERT INTO {_ident(table)}({', '.join(cols)}) "
            f"VALUES ({self.placeholders(len(cols))}) "
            f"RETURNING {', '.join(_idents(returning))}"
        )


#: The dialect in use. There is only one backend today.
SQLITE: Dialect = SQLiteDialect()

__all__ = ["SQLITE", "Dialect", "SQLiteDialect"]
