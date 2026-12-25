"""Blocking connections for the side stores kept in their own SQLite files.

The LLM quota ledger and the shared rate-limit windows are small, separate
databases opened per call (no connection is shared across threads or forks).
They use autocommit mode and take the write lock explicitly with
``BEGIN IMMEDIATE``, exactly as the main database does.

Everything here blocks. Async callers must run it through ``asyncio.to_thread``
or an executor; WSGI request threads may call it directly.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .dialect import SQLITE, Dialect

#: A blocking DB-API connection.
SyncConnection = sqlite3.Connection


def open_sync_connection(path: Path | str, *, timeout: float) -> SyncConnection:
    """Open an autocommit connection; *timeout* is the busy wait in seconds.

    Autocommit (``isolation_level=None``) means the driver never opens hidden
    transactions: writers use :func:`write_transaction` explicitly.
    """
    return sqlite3.connect(str(path), timeout=timeout, isolation_level=None)


@contextmanager
def write_transaction(
    conn: SyncConnection, *, dialect: Dialect = SQLITE
) -> Iterator[SyncConnection]:
    """Hold the write lock for the block; commit on success, roll back on error."""
    conn.execute(dialect.begin_write())
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise
    conn.commit()


__all__ = ["SyncConnection", "open_sync_connection", "write_transaction"]
