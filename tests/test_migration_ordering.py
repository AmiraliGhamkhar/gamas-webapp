"""Migration ordering invariants.

Migrations apply in ascending filename order (``sorted(glob("*.sql"))``).
This suite locks the three properties that make that order trustworthy:

* the order is deterministic and identical on repeated scans;
* numeric prefixes are unique except for the documented duplicate 016
  (``016_office_library_kind.sql`` and ``016_subscription_enforcement.sql``),
  and the sequence has no gaps from 001 through the latest migration;
* re-applying migrations to an already-migrated database is a no-op
  (idempotent).
"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from gamas.db import MIGRATIONS_DIR, Database

EXPECTED_DUPLICATE_PREFIX = "016"
EXPECTED_DUPLICATE_FILES = (
    "016_office_library_kind.sql",
    "016_subscription_enforcement.sql",
)


class MigrationOrderingTests(unittest.TestCase):
    def test_filename_order_is_deterministic_and_unique_by_name(self) -> None:
        first = sorted(path.name for path in MIGRATIONS_DIR.glob("*.sql"))
        second = sorted(path.name for path in MIGRATIONS_DIR.glob("*.sql"))
        self.assertEqual(first, second)
        self.assertEqual(len(first), len(set(first)), "file names must be unique")

    def test_numeric_prefixes_are_unique_except_the_documented_duplicate_016(self) -> None:
        by_prefix: dict[str, list[str]] = {}
        for name in sorted(path.name for path in MIGRATIONS_DIR.glob("*.sql")):
            prefix = name.split("_", 1)[0]
            by_prefix.setdefault(prefix, []).append(name)
        duplicates = {p: names for p, names in by_prefix.items() if len(names) > 1}
        self.assertEqual(set(duplicates), {EXPECTED_DUPLICATE_PREFIX})
        self.assertEqual(
            duplicates[EXPECTED_DUPLICATE_PREFIX], list(EXPECTED_DUPLICATE_FILES)
        )
        self.assertTrue(
            all(re.fullmatch(r"0[0-9][0-9]", prefix) for prefix in by_prefix),
            "every migration must carry a zero-padded 001..099 prefix",
        )

    def test_filenames_follow_the_numbered_snake_case_pattern(self) -> None:
        # Ported from PR #21 (test_migration_numbering.py): the only check that
        # suite added beyond this one. Deployed databases record migrations by
        # full filename, so the name shape is part of the contract.
        bad = [
            path.name
            for path in MIGRATIONS_DIR.glob("*.sql")
            if not re.fullmatch(r"\d{3}_[a-z0-9_]+\.sql", path.name)
        ]
        self.assertEqual(bad, [])

    def test_numbering_has_no_gaps_from_001_to_the_latest_migration(self) -> None:
        prefixes = {int(path.name.split("_", 1)[0]) for path in MIGRATIONS_DIR.glob("*.sql")}
        latest = max(prefixes)
        self.assertEqual(prefixes, set(range(1, latest + 1)),
                         "numeric migration prefixes must form a gapless 001..latest sequence")


class MigrationOrderingIdempotenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_reapplying_migrations_is_a_noop(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "ordering.sqlite3"
            db = Database(path)
            await db.connect()
            first = [row["name"] for row in await db.db.execute_fetchall(
                "SELECT name FROM schema_migrations ORDER BY name"
            )]
            await db.close()

            db = Database(path)
            await db.connect()
            second = [row["name"] for row in await db.db.execute_fetchall(
                "SELECT name FROM schema_migrations ORDER BY name"
            )]
            await db.close()

            expected = sorted(path.name for path in MIGRATIONS_DIR.glob("*.sql"))
            self.assertEqual(first, expected)
            self.assertEqual(second, first, "re-applying must not add or rewrite ledger rows")


if __name__ == "__main__":
    unittest.main()
