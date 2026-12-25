"""Dialect conformance suite.

Every :class:`gamas.persistence.dialect.Dialect` implementation must pass this
suite against a live database of its engine. Today there is one dialect
(SQLite), run against a scratch database file. A future backend adds a :class:`DialectHarness` that opens its
own connection and translates nothing else: the assertions are about
*behaviour*, not SQL text, so they hold for any engine.

Run it alone with ``python -m pytest -q tests/test_dialect_conformance.py``.
"""

from __future__ import annotations

import re
import sqlite3
import tempfile
import threading
import unittest
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from gamas.db_core import iso
from gamas.persistence import SQLITE, Dialect, SQLiteDialect, is_transient_lock
from gamas.persistence.sync import open_sync_connection, write_transaction


@dataclass(frozen=True)
class DialectHarness:
    """How the suite reaches one engine: its dialect plus a connection factory."""

    dialect: Dialect
    #: Open a fresh DB-API connection to the scratch database in *directory*.
    connect: Callable[[Path], Any]
    #: Turn the engine's lock-timeout error into ``True`` (retryable).
    is_lock_error: Callable[[BaseException], bool]


def _sqlite_connect(directory: Path) -> sqlite3.Connection:
    return open_sync_connection(directory / "conformance.sqlite3", timeout=0.05)


HARNESSES: tuple[DialectHarness, ...] = (
    DialectHarness(SQLITE, _sqlite_connect, is_transient_lock),
)


class _Conformance:
    """Mixin: the engine-neutral assertions; ``harness`` picks the engine."""

    harness: DialectHarness

    def setUp(self) -> None:  # noqa: D401 - unittest hook
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.conn = self.harness.connect(self.dir)
        self.conn.execute(
            "CREATE TABLE kv (k TEXT PRIMARY KEY, v INTEGER NOT NULL, note TEXT, doc TEXT)"
        )
        self.conn.execute("CREATE TABLE seq (id INTEGER PRIMARY KEY, label TEXT NOT NULL)")

    def tearDown(self) -> None:
        self.conn.close()
        self._tmp.cleanup()

    @property
    def d(self) -> Dialect:
        return self.harness.dialect

    def _all(self, sql: str, params: Sequence[Any] = ()) -> list[tuple]:
        return [tuple(row) for row in self.conn.execute(sql, tuple(params)).fetchall()]

    # -- protocol shape ---------------------------------------------------
    def test_implements_the_protocol(self) -> None:
        self.assertIsInstance(self.d, Dialect)
        self.assertTrue(self.d.name)
        self.assertIn(self.d.paramstyle, {"qmark", "numeric", "named", "format", "pyformat"})

    # -- placeholders -----------------------------------------------------
    def test_placeholders_bind_positionally(self) -> None:
        sql = f"SELECT {self.d.placeholders(3)}"
        self.assertEqual(self._all(sql, (1, "two", None)), [(1, "two", None)])
        self.assertEqual(
            self._all(f"SELECT {self.d.placeholder(0)} + {self.d.placeholder(1)}", (2, 3)),
            [(5,)],
        )

    def test_placeholders_reject_nonsense(self) -> None:
        with self.assertRaises(ValueError):
            self.d.placeholders(0)
        with self.assertRaises(ValueError):
            self.d.placeholder(-1)

    # -- upsert -----------------------------------------------------------
    def test_upsert_inserts_then_updates_non_key_columns(self) -> None:
        sql = self.d.upsert("kv", ["k", "v", "note"], ["k"])
        self.conn.execute(sql, ("a", 1, "first"))
        self.conn.execute(sql, ("a", 2, "second"))
        self.conn.execute(sql, ("b", 5, None))
        self.assertEqual(
            self._all("SELECT k, v, note FROM kv ORDER BY k"),
            [("a", 2, "second"), ("b", 5, None)],
        )

    def test_upsert_updates_only_the_named_columns(self) -> None:
        sql = self.d.upsert("kv", ["k", "v", "note"], ["k"], update=["v"])
        self.conn.execute(sql, ("a", 1, "kept"))
        self.conn.execute(sql, ("a", 9, "ignored"))
        self.assertEqual(self._all("SELECT v, note FROM kv"), [(9, "kept")])

    def test_upsert_do_nothing_keeps_the_first_row(self) -> None:
        sql = self.d.upsert("kv", ["k", "v"], ["k"], update=[])
        self.conn.execute(sql, ("a", 1))
        self.conn.execute(sql, ("a", 2))
        self.assertEqual(self._all("SELECT v FROM kv"), [(1,)])

    def test_upsert_validates_identifiers(self) -> None:
        for bad in ("kv; DROP TABLE kv", "1kv", "k v", ""):
            with self.assertRaises(ValueError):
                self.d.upsert(bad, ["k"], ["k"])
            with self.assertRaises(ValueError):
                self.d.upsert("kv", [bad or "''"], ["k"])
        with self.assertRaises(ValueError):
            self.d.upsert("kv", ["v"], ["k"])  # conflict key not inserted
        with self.assertRaises(ValueError):
            self.d.upsert("kv", "k", ["k"])  # a bare string is not a column list

    # -- RETURNING ----------------------------------------------------------
    def test_insert_returning_yields_the_new_row(self) -> None:
        if not self.d.supports_returning:
            with self.assertRaises(NotImplementedError):
                self.d.insert_returning("seq", ["label"], ["id"])
            return
        sql = self.d.insert_returning("seq", ["label"], ["id", "label"])
        first = self.conn.execute(sql, ("x",)).fetchone()
        second = self.conn.execute(sql, ("y",)).fetchone()
        self.assertEqual(tuple(first)[1], "x")
        self.assertEqual(tuple(second)[1], "y")
        self.assertGreater(tuple(second)[0], tuple(first)[0])
        self.assertEqual(self._all("SELECT COUNT(*) FROM seq"), [(2,)])

    # -- now() --------------------------------------------------------------
    def test_now_utc_matches_the_application_timestamp_format(self) -> None:
        before = datetime.now(timezone.utc).replace(microsecond=0)
        (value,) = self._all(f"SELECT {self.d.now_utc()}")[0]
        after = datetime.now(timezone.utc)
        self.assertRegex(value, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$")
        parsed = datetime.fromisoformat(value)
        self.assertLessEqual(before - timedelta(seconds=1), parsed)
        self.assertLessEqual(parsed, after + timedelta(seconds=1))
        # Same shape as the Python-side clock, so the two sort together.
        self.assertEqual(len(value), len(iso(after)))
        self.assertEqual(value[-6:], iso(after)[-6:])

    # -- JSON ---------------------------------------------------------------
    def test_json_extract_reads_nested_values(self) -> None:
        self.conn.execute(
            "INSERT INTO kv(k, v, doc) VALUES (?, 0, ?)",
            ("j", '{"a": {"b": 7, "s": "متن"}, "list": [10, 20]}'),
        )
        cases = {"$.a.b": 7, "$.a.s": "متن", "$.list[1]": 20, "$.missing": None}
        for path, expected in cases.items():
            sql = f"SELECT {self.d.json_extract('doc', path)} FROM kv WHERE k = 'j'"
            self.assertEqual(self._all(sql), [(expected,)], path)

    def test_json_extract_rejects_unsafe_paths_and_columns(self) -> None:
        for path in ("$.a'); DROP TABLE kv; --", "a.b", "$..a", "$.a b"):
            with self.assertRaises(ValueError):
                self.d.json_extract("doc", path)
        with self.assertRaises(ValueError):
            self.d.json_extract("doc)", "$.a")

    # -- write transactions ---------------------------------------------------
    def test_write_transaction_commits_and_rolls_back(self) -> None:
        with write_transaction(self.conn, dialect=self.d):
            self.conn.execute("INSERT INTO seq(label) VALUES ('kept')")
        with self.assertRaises(ZeroDivisionError):
            with write_transaction(self.conn, dialect=self.d):
                self.conn.execute("INSERT INTO seq(label) VALUES ('dropped')")
                raise ZeroDivisionError
        self.assertEqual(self._all("SELECT label FROM seq"), [("kept",)])

    def test_begin_write_excludes_a_second_writer(self) -> None:
        with closing(self.harness.connect(self.dir)) as other:
            with write_transaction(self.conn, dialect=self.d):
                with self.assertRaises(Exception) as caught:
                    other.execute(self.d.begin_write())
                self.assertTrue(self.harness.is_lock_error(caught.exception))
            # Released on commit: the second writer gets in now.
            with write_transaction(other, dialect=self.d):
                other.execute("INSERT INTO seq(label) VALUES ('second')")
        self.assertEqual(self._all("SELECT label FROM seq"), [("second",)])

    def test_concurrent_upserts_converge(self) -> None:
        sql = self.d.upsert("kv", ["k", "v"], ["k"])
        errors: list[BaseException] = []

        def worker(n: int) -> None:
            with closing(self.harness.connect(self.dir)) as conn:
                for _attempt in range(200):
                    try:
                        with write_transaction(conn, dialect=self.d):
                            conn.execute(sql, ("shared", n))
                        return
                    except Exception as exc:  # noqa: BLE001 - retried below
                        if not self.harness.is_lock_error(exc):
                            errors.append(exc)
                            return
                errors.append(RuntimeError("writer never got the lock"))

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        rows = self._all("SELECT k, v FROM kv")
        self.assertEqual(len(rows), 1)
        self.assertIn(rows[0][1], range(8))


class SQLiteConformanceTests(_Conformance, unittest.TestCase):
    harness = HARNESSES[0]

    def test_sqlite_specifics(self) -> None:
        self.assertIsInstance(self.d, SQLiteDialect)
        self.assertEqual(self.d.paramstyle, "qmark")
        self.assertEqual(self.d.begin_write(), "BEGIN IMMEDIATE")
        self.assertEqual(
            self.d.supports_returning, sqlite3.sqlite_version_info >= (3, 35, 0)
        )

    def test_upsert_text_matches_the_hand_written_repository_style(self) -> None:
        # The repositories' existing upserts use this exact shape (e.g. the
        # role change in ``db_web_auth``), so new code built through the
        # dialect reads the same as the SQL it sits beside.
        sql = self.d.upsert("internal_users", ["legacy_user_id", "created_at", "role"],
                            ["legacy_user_id"], update=["role"])
        self.assertEqual(
            re.sub(r"\s+", " ", sql),
            "INSERT INTO internal_users(legacy_user_id, created_at, role) "
            "VALUES (?, ?, ?) ON CONFLICT(legacy_user_id) DO UPDATE SET role = excluded.role",
        )


if __name__ == "__main__":
    unittest.main()
