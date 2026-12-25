"""Async read/write API over the shared :class:`gamas.db_core.DatabaseCore`.

This is the one sanctioned way for code outside the repositories to touch the
main database. It adds no new connection and no new locking: it is a typed
wrapper over the core's two handles and its serialized writer, so behaviour is
identical to the raw calls it replaces.

* :func:`read_rows` — the query-only WAL connection (reporting/admin reads;
  never blocks behind writers; retries transient lock contention).
* :func:`primary_rows` — the writer connection, for reads that must observe
  this process's own just-committed writes.
* :func:`transaction` — the **single** write path. It enters the core's
  ``_transaction()`` (``asyncio.Lock`` + ``BEGIN IMMEDIATE`` with bounded lock
  retry, balance-cache flush, commit, rollback on any exception) and yields a
  :class:`WriteSession` whose statements all run inside that transaction.
  Raising inside the block rolls back every statement in it, which is what
  keeps approval, credit and audit writes atomic.

Every function here is a coroutine that awaits the aiosqlite worker thread, so
nothing blocks the event loop.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .errors import Row

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..db_core import DatabaseCore


def _params(parameters: Iterable[Any] | None) -> tuple[Any, ...]:
    return tuple(parameters) if parameters is not None else ()


async def read_rows(
    db: "DatabaseCore", sql: str, parameters: Iterable[Any] | None = None
) -> list[Row]:
    """Rows from the query-only connection, retrying transient contention."""
    from ..db_core import _rows

    return await _rows(db.read_db, sql, parameters)


async def read_one(
    db: "DatabaseCore", sql: str, parameters: Iterable[Any] | None = None
) -> Row | None:
    """First row from :func:`read_rows`, or ``None``."""
    rows = await read_rows(db, sql, parameters)
    return rows[0] if rows else None


async def primary_rows(
    db: "DatabaseCore", sql: str, parameters: Iterable[Any] | None = None
) -> list[Row]:
    """Rows from the writer connection (read-your-writes), outside a transaction."""
    return list(await db.db.execute_fetchall(sql, _params(parameters)))


async def primary_one(
    db: "DatabaseCore", sql: str, parameters: Iterable[Any] | None = None
) -> Row | None:
    """First row from :func:`primary_rows`, or ``None``."""
    rows = await primary_rows(db, sql, parameters)
    return rows[0] if rows else None


@dataclass(frozen=True, slots=True)
class ExecResult:
    """What a write statement reports back."""

    rowcount: int
    lastrowid: int | None


class WriteSession:
    """Statements bound to one open write transaction (see :func:`transaction`)."""

    __slots__ = ("_db",)

    def __init__(self, db: "DatabaseCore") -> None:
        self._db = db

    async def execute(
        self, sql: str, parameters: Iterable[Any] | None = None
    ) -> ExecResult:
        cursor = await self._db.db.execute(sql, _params(parameters))
        try:
            return ExecResult(int(cursor.rowcount), cursor.lastrowid)
        finally:
            await cursor.close()

    async def rows(
        self, sql: str, parameters: Iterable[Any] | None = None
    ) -> list[Row]:
        return list(await self._db.db.execute_fetchall(sql, _params(parameters)))

    async def one(
        self, sql: str, parameters: Iterable[Any] | None = None
    ) -> Row | None:
        rows = await self.rows(sql, parameters)
        return rows[0] if rows else None


@asynccontextmanager
async def transaction(db: "DatabaseCore") -> AsyncIterator[WriteSession]:
    """The single write path: one serialized ``BEGIN IMMEDIATE`` transaction."""
    async with db._transaction():
        yield WriteSession(db)


__all__ = [
    "ExecResult",
    "WriteSession",
    "primary_one",
    "primary_rows",
    "read_one",
    "read_rows",
    "transaction",
]
