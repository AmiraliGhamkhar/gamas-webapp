"""Additive identity backfill must not alter historical ownership."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from gamas.db import MIGRATIONS_DIR, Database

MIGRATION = MIGRATIONS_DIR / "045_internal_identity_foundation.sql"


class InternalIdentityMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_populated_upgrade_replay_and_new_telegram_user(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "identity.db"
            conn = sqlite3.connect(path)
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(
                "CREATE TABLE schema_migrations(name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            for migration in sorted(MIGRATIONS_DIR.glob("*.sql")):
                if migration.name >= MIGRATION.name:
                    break
                conn.executescript(migration.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations VALUES (?, ?)", (migration.name, "2026-01-01"))
            owner = 770000000123456789
            conn.execute("INSERT INTO users(telegram_id, joined_at) VALUES (?, ?)", (owner, "2026-01-01"))
            conn.execute(
                "INSERT INTO ledger(user_id, seconds, kind, note, created_at) VALUES (?, 1200, 'credit', 'test', '2026-01-01')",
                (owner,),
            )
            conn.execute(
                "INSERT INTO study_packs(user_id, title, source_type, created_at, updated_at) VALUES (?, 'owned', 'text', '2026-01-01', '2026-01-01')",
                (owner,),
            )
            conn.commit()
            conn.close()

            db = Database(path)
            await db.connect()
            try:
                rows = await db.db.execute_fetchall(
                    "SELECT i.id, x.provider, x.subject FROM internal_users i "
                    "JOIN user_identities x ON x.user_id=i.id WHERE i.legacy_user_id=?", (owner,)
                )
                self.assertEqual(len(rows), 1)
                internal_id = rows[0][0]
                self.assertNotEqual(internal_id, owner)
                self.assertEqual((rows[0][1], rows[0][2]), ("telegram", str(owner)))
                identity = await db.db.execute_fetchall(
                    "SELECT user_id FROM user_identities WHERE provider='telegram' AND subject=?",
                    (str(owner),),
                )
                self.assertEqual(identity[0][0], internal_id)
                legacy_mapping = await db.db.execute_fetchall(
                    "SELECT legacy_user_id FROM internal_users WHERE id=?", (internal_id,)
                )
                self.assertEqual(legacy_mapping[0][0], owner)
                self.assertEqual(
                    await db.db.execute_fetchall(
                        "SELECT user_id FROM user_identities WHERE provider='telegram' AND subject=?",
                        (str(owner + 10),),
                    ),
                    [],
                )
                self.assertEqual(await db.available_seconds(owner), 1200)
                self.assertEqual((await db.study_packs.study_pack_list(owner))[0]["title"], "owned")
                self.assertEqual(await db.study_packs.study_pack_list(owner + 1), [])
                await db.ensure_user(owner + 1)
                self.assertEqual(
                    len(await db.db.execute_fetchall("SELECT id FROM internal_users WHERE legacy_user_id=?", (owner + 1,))), 1
                )
                await db.ensure_user(owner + 1)
                # Replaying a partially applied migration must not remap accounts.
                await db.db.executescript(MIGRATION.read_text(encoding="utf-8"))
                mapping = await db.db.execute_fetchall(
                    "SELECT id FROM internal_users WHERE legacy_user_id=?", (owner,)
                )
                self.assertEqual(mapping[0][0], internal_id)
                self.assertEqual(len(await db.db.execute_fetchall("SELECT * FROM user_identities")), 2)
                self.assertEqual(await db.db.execute_fetchall("PRAGMA foreign_key_check"), [])
            finally:
                await db.close()

    async def test_independent_internal_key_does_not_create_legacy_user(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            db = Database(Path(temp) / "fresh.db")
            await db.connect()
            try:
                await db._write("INSERT INTO internal_users(created_at) VALUES (?)", ("2026-01-01",))
                self.assertEqual(len(await db.db.execute_fetchall("SELECT id FROM internal_users")), 1)
                self.assertEqual(len(await db.db.execute_fetchall("SELECT telegram_id FROM users")), 0)
                self.assertEqual(len(await db.db.execute_fetchall("SELECT identity_id FROM user_identities")), 0)
            finally:
                await db.close()
