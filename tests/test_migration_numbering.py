"""v3 migration filenames must carry a unique numeric prefix.

Migrations are recorded in ``schema_migrations`` by full filename, so two files
sharing a number still apply (in name order) and existing databases have both
names recorded. Renaming either would make every deployed database re-run it,
so the historical ``016`` pair is allowlisted and must never be renamed; any
*new* duplicate number fails here.
"""

from __future__ import annotations

import re
import unittest
from collections import defaultdict

from gamas.db import MIGRATIONS_DIR

_NAME_RE = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")

#: Known, already-deployed duplicate. Do not rename these files and do not
#: add to this set: give a new migration the next free number instead.
ALLOWED_DUPLICATES = frozenset(
    {
        "016_office_library_kind.sql",
        "016_subscription_enforcement.sql",
    }
)


class MigrationNumberingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.names = sorted(path.name for path in MIGRATIONS_DIR.glob("*.sql"))
        self.assertTrue(self.names, "no v3 migrations found")

    def test_filenames_follow_the_numbered_pattern(self) -> None:
        bad = [name for name in self.names if not _NAME_RE.fullmatch(name)]
        self.assertEqual(bad, [])

    def test_numbers_are_unique_except_the_allowlist(self) -> None:
        by_number: dict[str, list[str]] = defaultdict(list)
        for name in self.names:
            by_number[name[:3]].append(name)
        duplicates = {
            number: files
            for number, files in by_number.items()
            if len(files) > 1 and not set(files) <= ALLOWED_DUPLICATES
        }
        self.assertEqual(duplicates, {}, "duplicate migration numbers")

    def test_allowlisted_files_still_exist(self) -> None:
        # Guards against a rename slipping through: deployed databases record
        # these exact names in schema_migrations.
        missing = sorted(ALLOWED_DUPLICATES - set(self.names))
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
