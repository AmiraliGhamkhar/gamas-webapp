"""Guard: database drivers and raw connections stay inside the db layer.

The db layer is :mod:`gamas.persistence` plus the repository modules behind the
:class:`gamas.db.Database` facade (``gamas/db.py``, ``gamas/db_*.py`` and the
domain-local repository ``gamas/asr/db.py``). Everything else goes through the
facade, a repository, or :mod:`gamas.persistence.session`, so swapping the
backend never means editing callers. See ``docs/DB_LAYER.md``.

Two rules, both checked on the AST (comments and strings are ignored):

1. No ``import sqlite3`` / ``import aiosqlite`` outside the layer.
2. No raw connection access outside the layer: ``<x>.db.execute*``,
   ``<x>.read_db``, ``<x>._transaction()``, ``<x>._write(_many)()`` or
   importing ``_rows`` from ``gamas.db_core``. :data:`RAW_ACCESS_PENDING` is
   the shrink-only list of modules still to be moved into repositories; it is
   empty now and must stay that way.
"""

from __future__ import annotations

import ast
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
DRIVERS = frozenset({"sqlite3", "aiosqlite"})


def _in_layer(rel: str) -> bool:
    name = pathlib.PurePosixPath(rel)
    if rel.startswith("gamas/persistence/"):
        return True
    if name.parent.as_posix() == "gamas" and (
        name.name == "db.py" or name.name.startswith("db_")
    ):
        return True
    return rel == "gamas/asr/db.py"


#: Offline operator tools that work on SQLite *files* directly (read-only URI
#: opens, the online backup API, legacy-v2 import). They are not part of the
#: running application and are inherently SQLite-specific; a new backend gets
#: its own versions of them. ``web_db_bench.py`` patches the aiosqlite driver
#: to time statements, which is benchmark instrumentation, not data access.
SCRIPT_DRIVER_ALLOWLIST = frozenset(
    {
        "scripts/admin_report_bench.py",
        "scripts/identity_reconciliation.py",
        "scripts/import_v2.py",
        "scripts/plan_catalog_preview.py",
        "scripts/web_db_bench.py",
    }
)

#: Application modules that still issue SQL on the shared connections
#: themselves. Shrink-only ratchet: remove an entry when its SQL moves into a
#: repository; never add one.
RAW_ACCESS_PENDING: frozenset[str] = frozenset()


def _python_files(*dirs: str) -> list[pathlib.Path]:
    files: list[pathlib.Path] = []
    for d in dirs:
        files.extend(p for p in (ROOT / d).rglob("*.py") if "__pycache__" not in p.parts)
    return sorted(files)


def _driver_imports(tree: ast.AST) -> list[int]:
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name.split(".")[0] in DRIVERS for alias in node.names):
                hits.append(node.lineno)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            if node.module.split(".")[0] in DRIVERS:
                hits.append(node.lineno)
    return hits


def _raw_access(tree: ast.AST) -> list[int]:
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if node.attr == "read_db":
                hits.append(node.lineno)
            elif node.attr in {"execute", "execute_fetchall", "executemany", "executescript"}:
                owner = node.value
                if isinstance(owner, ast.Attribute) and owner.attr == "db":
                    hits.append(node.lineno)
            elif node.attr in {"_transaction", "_write", "_write_many"}:
                hits.append(node.lineno)
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.endswith("db_core"):
            if any(alias.name == "_rows" for alias in node.names):
                hits.append(node.lineno)
    return hits


class DbLayerBoundaryTests(unittest.TestCase):
    def test_no_driver_import_outside_the_db_layer(self) -> None:
        offenders = []
        for path in _python_files("gamas", "scripts"):
            rel = path.relative_to(ROOT).as_posix()
            if _in_layer(rel) or rel in SCRIPT_DRIVER_ALLOWLIST:
                continue
            for line in _driver_imports(ast.parse(path.read_text(encoding="utf-8"))):
                offenders.append(f"{rel}:{line}")
        self.assertEqual(
            offenders, [], "import the driver only inside gamas/persistence or a repository"
        )

    def test_entry_points_do_not_import_the_driver(self) -> None:
        for rel in ("web_wsgi.py", "passenger_wsgi.py"):
            tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
            self.assertEqual(_driver_imports(tree), [], rel)

    def test_no_raw_connection_access_outside_the_db_layer(self) -> None:
        offenders = []
        for path in _python_files("gamas"):
            rel = path.relative_to(ROOT).as_posix()
            if _in_layer(rel) or rel in RAW_ACCESS_PENDING:
                continue
            for line in _raw_access(ast.parse(path.read_text(encoding="utf-8"))):
                offenders.append(f"{rel}:{line}")
        self.assertEqual(
            offenders, [], "use gamas.persistence.session or a repository method"
        )

    def test_pending_ratchet_only_names_real_offenders(self) -> None:
        # A module that no longer needs its exemption must leave the list, so
        # the ratchet cannot silently re-admit raw access later.
        stale = []
        for rel in sorted(RAW_ACCESS_PENDING):
            path = ROOT / rel
            if not path.exists() or not _raw_access(ast.parse(path.read_text(encoding="utf-8"))):
                stale.append(rel)
        self.assertEqual(stale, [], "remove these from RAW_ACCESS_PENDING")

    def test_every_module_has_left_the_ratchet(self) -> None:
        self.assertEqual(RAW_ACCESS_PENDING, frozenset())

    def test_script_allowlist_only_names_real_driver_users(self) -> None:
        stale = [
            rel
            for rel in sorted(SCRIPT_DRIVER_ALLOWLIST)
            if not (ROOT / rel).exists()
            or not _driver_imports(ast.parse((ROOT / rel).read_text(encoding="utf-8")))
        ]
        self.assertEqual(stale, [], "remove these from SCRIPT_DRIVER_ALLOWLIST")

    def test_the_guard_detects_violations(self) -> None:
        bad = ast.parse(
            "import sqlite3\nfrom aiosqlite import connect\n"
            "from .db_core import _rows\n"
            "async def f(db):\n"
            "    await db.db.execute('SELECT 1')\n"
            "    db.read_db\n"
            "    async with db._transaction():\n"
            "        pass\n"
            "    await db._write('UPDATE t SET a = 1')\n"
        )
        self.assertEqual(_driver_imports(bad), [1, 2])
        self.assertEqual(sorted(_raw_access(bad)), [3, 5, 6, 7, 9])


if __name__ == "__main__":
    unittest.main()
