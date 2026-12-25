"""The db layer's own contract: sessions, the sync side-store helpers, errors."""

from __future__ import annotations

import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path

from gamas import persistence
from gamas.db import Database
from gamas.db_core import _is_transient_sqlite_lock
from gamas.persistence import session
from gamas.persistence.sync import open_sync_connection, write_transaction


class _Boom(RuntimeError):
    pass


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "s.sqlite3")
        await self.db.connect()
        async with session.transaction(self.db) as tx:
            await tx.execute("CREATE TABLE layer_probe (id INTEGER PRIMARY KEY, n INTEGER, tag TEXT)")

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def test_transaction_commits_and_reports_rowcount_and_lastrowid(self) -> None:
        async with session.transaction(self.db) as tx:
            first = await tx.execute(
                "INSERT INTO layer_probe(n, tag) VALUES (?, ?)", (1, "layer.test"),
            )
            self.assertEqual(first.rowcount, 1)
            self.assertIsNotNone(first.lastrowid)
            row = await tx.one("SELECT tag FROM layer_probe WHERE id = ?", (first.lastrowid,))
            assert row is not None
            self.assertEqual(row["tag"], "layer.test")
        rows = await session.primary_rows(self.db, "SELECT COUNT(*) FROM layer_probe WHERE tag = 'layer.test'")
        self.assertEqual(rows[0][0], 1)
        one = await session.read_one(self.db, "SELECT COUNT(*) FROM layer_probe WHERE tag = 'layer.test'")
        assert one is not None
        self.assertEqual(one[0], 1)

    async def test_exception_rolls_back_every_statement_in_the_block(self) -> None:
        with self.assertRaises(_Boom):
            async with session.transaction(self.db) as tx:
                await tx.execute(
                    "INSERT INTO layer_probe(n, tag) VALUES (1, 'layer.rollback')"
                )
                await tx.execute(
                    "INSERT INTO layer_probe(n, tag) VALUES (1, 'layer.rollback')"
                )
                raise _Boom
        self.assertIsNone(
            await session.primary_one(self.db, "SELECT 1 FROM layer_probe WHERE tag = 'layer.rollback'")
        )
        self.assertFalse(self.db.db.in_transaction)

    async def test_read_rows_uses_the_query_only_connection(self) -> None:
        with self.assertRaises(persistence.OperationalError):
            await session.read_rows(self.db, "DELETE FROM layer_probe")

    async def test_writers_are_serialized(self) -> None:
        async def bump(n: int) -> None:
            async with session.transaction(self.db) as tx:
                await tx.execute(
                    "INSERT INTO layer_probe(n, tag) VALUES (?, 'layer.serial')",
                    (n,),
                )
                await asyncio.sleep(0)

        await asyncio.gather(*(bump(i) for i in range(20)))
        rows = await session.primary_rows(self.db, "SELECT COUNT(*) FROM layer_probe WHERE tag = 'layer.serial'")
        self.assertEqual(rows[0][0], 20)


class SyncStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "side.sqlite3"
        conn = open_sync_connection(self.path, timeout=1.0)
        conn.execute("CREATE TABLE t (v INTEGER)")
        conn.close()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_autocommit_connection_with_explicit_write_transaction(self) -> None:
        conn = open_sync_connection(self.path, timeout=1.0)
        try:
            self.assertIsNone(conn.isolation_level)
            with write_transaction(conn):
                self.assertTrue(conn.in_transaction)
                conn.execute("INSERT INTO t VALUES (1)")
            self.assertFalse(conn.in_transaction)
            with self.assertRaises(_Boom):
                with write_transaction(conn):
                    conn.execute("INSERT INTO t VALUES (2)")
                    raise _Boom
            self.assertFalse(conn.in_transaction)
            self.assertEqual(conn.execute("SELECT v FROM t").fetchall(), [(1,)])
        finally:
            conn.close()

    def test_write_transaction_takes_the_write_lock_up_front(self) -> None:
        holder = open_sync_connection(self.path, timeout=1.0)
        other = open_sync_connection(self.path, timeout=0.05)
        try:
            with write_transaction(holder):
                with self.assertRaises(persistence.OperationalError) as caught:
                    with write_transaction(other):
                        pass
                self.assertTrue(persistence.is_transient_lock(caught.exception))
        finally:
            holder.close()
            other.close()


class ErrorAliasTests(unittest.TestCase):
    def test_aliases_are_the_driver_classes(self) -> None:
        self.assertIs(persistence.DatabaseError, sqlite3.Error)
        self.assertIs(persistence.OperationalError, sqlite3.OperationalError)
        self.assertIs(persistence.IntegrityError, sqlite3.IntegrityError)
        self.assertIs(persistence.Row, sqlite3.Row)

    def test_transient_lock_classification_matches_the_core(self) -> None:
        for exc, expected in (
            (sqlite3.OperationalError("database is locked"), True),
            (sqlite3.OperationalError("database table is locked"), True),
            (sqlite3.OperationalError("database is busy"), True),
            (sqlite3.OperationalError("no such table: x"), False),
            (sqlite3.IntegrityError("locked"), False),
            (RuntimeError("locked"), False),
        ):
            self.assertIs(persistence.is_transient_lock(exc), expected, exc)
            self.assertIs(_is_transient_sqlite_lock(exc), expected, exc)


if __name__ == "__main__":
    unittest.main()
