"""Regression coverage for initialization/retention outside Telegram."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import tempfile
import unittest
from pathlib import Path

from gamas_bot.db import Database
from gamas_bot.maintenance import initialize_database, run_maintenance
from tests.support import make_settings


class TransportNeutralMaintenanceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = make_settings(db_path=self.root / "fresh.sqlite", temp_dir=self.root / "tmp")
        self.db = Database(self.settings.db_path)
        await self.db.connect()

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self.tmp.cleanup()

    async def test_fresh_database_seed_is_idempotent_and_complete(self) -> None:
        first = await initialize_database(self.db)
        second = await initialize_database(self.db)
        rows = await self.db.db.execute_fetchall(
            "SELECT COUNT(*) FROM explore_questions WHERE status='approved' AND seed_key IS NOT NULL"
        )
        self.assertGreater(first["inserted"], 0)
        self.assertEqual(second["inserted"], 0)
        self.assertEqual(int(rows[0][0]), first["bank"])

    async def test_expired_sessions_and_otps_are_removed(self) -> None:
        await self.db.ensure_user(9898, "maintenance user")
        past = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        await self.db.db.execute(
            "INSERT INTO web_sessions(token_hash, csrf_hash, user_id, created_at, last_seen_at, expires_at) "
            "VALUES ('expired-session','csrf',9898,?,?,?)", (past, past, past))
        await self.db.db.execute(
            "INSERT INTO web_otp_codes(purpose,identifier,code_hash,created_at,expires_at) "
            "VALUES ('verify','user@example.test','hash',?,?)", (past, past))
        await self.db.db.commit()
        removed = await self.db.cleanup_expired_web_state()
        self.assertEqual(removed, 2)
        self.assertEqual((await self.db.db.execute_fetchall("SELECT COUNT(*) FROM web_sessions"))[0][0], 0)
        self.assertEqual((await self.db.db.execute_fetchall("SELECT COUNT(*) FROM web_otp_codes"))[0][0], 0)

    async def test_maintenance_checkpoints_without_telegram(self) -> None:
        settings = replace(self.settings, receipt_retention_days=1, transcript_retention_days=1)
        result = await run_maintenance(self.db, settings, optimize=True)
        self.assertIn("terminal_jobs", result)
        self.assertEqual(result["wal_checkpoint"], 1)
        self.assertEqual(result["job_inputs"], 0)
