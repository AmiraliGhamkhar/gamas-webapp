from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gamas_bot.db as db_module

from gamas_bot.db import Database
from scripts.identity_reconciliation import build_report, verified_backup


class CanonicalOwnershipBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_migration_maps_ownership_without_changing_ledger_or_audit(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "populated.sqlite"
            db = Database(path)
            await db.connect()
            try:
                await db.db.execute(
                    "INSERT INTO users(telegram_id, joined_at, last_seen_at, first_name) "
                    "VALUES (99123, '2024-01-01T00:00:00+00:00', '2024-01-01T00:00:00+00:00', 'Existing')"
                )
                await db.db.execute(
                    "INSERT INTO ledger(user_id, seconds, kind, note, created_at) "
                    "VALUES (99123, 7200, 'credit', 'preserve me', '2024-01-02T00:00:00+00:00')"
                )
                await db.db.execute(
                    "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                    "VALUES (99123, 'review', 'original audit', 99123, '2024-01-03T00:00:00+00:00')"
                )
                await db.db.commit()

                canonical = await db.db.execute_fetchall(
                    "SELECT id FROM internal_users WHERE legacy_user_id = 99123"
                )
                canonical_id = int(canonical[0][0])
                mapped_ledger = await db.db.execute_fetchall(
                    "SELECT user_id, canonical_user_id, seconds, note FROM ledger"
                )
                self.assertEqual(tuple(mapped_ledger[0]), (99123, canonical_id, 7200, "preserve me"))
                audit = await db.db.execute_fetchall(
                    "SELECT admin_id, canonical_actor_id, subject_user, canonical_subject_id, detail FROM audit"
                )
                self.assertEqual(
                    tuple(audit[0]),
                    (99123, canonical_id, 99123, canonical_id, "original audit"),
                )

                # A normal subsequent owner write is bridged by the trigger.
                await db.db.execute(
                    "INSERT INTO ledger(user_id, seconds, kind, note, created_at) "
                    "VALUES (99123, 60, 'credit', 'new', '2024-01-04T00:00:00+00:00')"
                )
                latest = await db.db.execute_fetchall(
                    "SELECT canonical_user_id FROM ledger WHERE note = 'new'"
                )
                self.assertEqual(int(latest[0][0]), canonical_id)
                await db.db.commit()

                # Simulate a crash after SQL execution but before the runner
                # recorded its filename: rerun is safe and preserves all facts.
                await db.db.execute(
                    "DELETE FROM schema_migrations WHERE name = '052_canonical_ownership_bridge.sql'"
                )
                await db.db.commit()
                await db._apply_migrations()
                audit_count = await db.db.execute_fetchall("SELECT COUNT(*) FROM audit")
                self.assertEqual(int(audit_count[0][0]), 1)
            finally:
                await db.close()
            import sqlite3

            with sqlite3.connect(path) as conn:
                report = build_report(conn)
            self.assertTrue(report["safe_to_consider_next_cutover_phase"])
            self.assertEqual(report["ownership"]["ledger"]["rows"], 2)
            self.assertEqual(report["accounting_preservation_fingerprint"]["ledger"]["seconds_by_kind"], {"credit": 7260})

    async def test_populated_pre_bridge_database_is_backfilled_exactly(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            old_migrations = root / "old-migrations"
            old_migrations.mkdir()
            for migration in db_module.MIGRATIONS_DIR.glob("*.sql"):
                if int(migration.name[:3]) <= 51:
                    shutil.copy2(migration, old_migrations / migration.name)
            path = root / "pre-bridge.sqlite"
            with patch.object(db_module, "MIGRATIONS_DIR", old_migrations):
                old_db = Database(path)
                await old_db.connect()
                try:
                    await old_db.db.execute(
                        "INSERT INTO users(telegram_id, joined_at, last_seen_at) "
                        "VALUES (77551, '2023-01-01', '2023-01-01')"
                    )
                    await old_db.db.execute(
                        "INSERT INTO ledger(user_id, seconds, kind, note, created_at) "
                        "VALUES (77551, 900, 'credit', 'pre-migration', '2023-01-02')"
                    )
                    await old_db.db.commit()
                finally:
                    await old_db.close()

            upgraded = Database(path)
            await upgraded.connect()
            try:
                rows = await upgraded.db.execute_fetchall(
                    "SELECT l.user_id, l.canonical_user_id, i.id, l.seconds, l.note "
                    "FROM ledger l JOIN internal_users i ON i.legacy_user_id = l.user_id"
                )
                self.assertEqual(int(rows[0][0]), 77551)
                self.assertEqual(int(rows[0][1]), int(rows[0][2]))
                self.assertEqual((int(rows[0][3]), str(rows[0][4])), (900, "pre-migration"))
            finally:
                await upgraded.close()
            import sqlite3

            with sqlite3.connect(path) as conn:
                report = build_report(conn)
            self.assertTrue(report["safe_to_consider_next_cutover_phase"])
            self.assertEqual(report["ownership"]["ledger"]["legacy_owner_count_before"], 1)
            self.assertEqual(report["ownership"]["ledger"]["canonical_owner_count_after"], 1)

    async def test_sqlite_backup_and_isolated_restore_are_verified(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Database(Path(temp) / "source.sqlite")
            await db.connect()
            await db.close()
            result = verified_backup(Path(temp) / "source.sqlite", Path(temp) / "backup.sqlite")
            self.assertEqual(result["integrity_check"], "ok")
            self.assertEqual(result["foreign_key_violations"], 0)
            self.assertTrue(result["isolated_restore_verified"])
