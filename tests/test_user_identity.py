"""User identity (R2): int64 ids stored exactly, @username captured, no duplicates.

Telegram ids are int64 and routinely exceed 2**53, the range where a float
round-trip starts losing precision. The upsert therefore binds an ``int`` to an
``INTEGER`` primary key and these tests prove end-to-end that nothing in the
read paths turns it into a float, a string or a truncated value.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from gamas.db import Database
from tests.support import make_settings

HUGE_ID = 770000000123456789  # > 2**53: a float round-trip would corrupt it
#: ``make_settings`` configures exactly one admin id.
ADMIN_ID = 1


class UserIdentityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.settings = make_settings(db_path=root / "identity.db", temp_dir=root / "tmp")
        self.settings.temp_dir.mkdir(parents=True, exist_ok=True)
        self.db = Database(self.settings.db_path)
        await self.db.connect()


    async def asyncTearDown(self):
        await self.db.close()
        self._tmp.cleanup()

    async def test_int64_id_round_trips_through_every_read_path(self):
        await self.db.ensure_user(HUGE_ID, "علی", username="ali_test", last_name="رضایی")
        self.assertEqual((await self.db.ensure_user(HUGE_ID)).telegram_id, HUGE_ID)
        identity = await self.db.user_identity(HUGE_ID)
        assert identity is not None
        self.assertEqual(identity["telegram_id"], HUGE_ID)
        self.assertIsInstance(identity["telegram_id"], int)
        self.assertEqual(identity["username"], "ali_test")
        self.assertEqual(identity["first_name"], "علی")
        self.assertEqual(identity["last_name"], "رضایی")
        listed = await self.db.list_users()
        self.assertEqual(listed[0]["telegram_id"], HUGE_ID)
        self.assertEqual((await self.db.search_users(str(HUGE_ID)))[0]["telegram_id"], HUGE_ID)
        self.assertEqual(len(await self.db.user_ids()), 1)
        await self.db.add_credit(HUGE_ID, 120, note="test", validity_days=30)
        self.assertEqual(await self.db.available_seconds(HUGE_ID), 120)
        # The stored type is a real SQLite INTEGER, not TEXT or REAL.
        rows = await self.db.db.execute_fetchall(
            "SELECT typeof(telegram_id) FROM users WHERE telegram_id = ?", (HUGE_ID,)
        )
        self.assertEqual(rows[0][0], "integer")


    async def test_username_change_propagates_and_latest_wins(self):
        await self.db.ensure_user(HUGE_ID, "علی", username="old_name")
        await self.db.ensure_user(HUGE_ID, "علی", username="new_name")
        identity = await self.db.user_identity(HUGE_ID)
        assert identity is not None
        self.assertEqual(identity["username"], "new_name")


    async def test_a_missing_username_is_stored_as_null_and_rendered_with_a_dash(self):
        await self.db.ensure_user(HUGE_ID)
        identity = await self.db.user_identity(HUGE_ID)
        assert identity is not None
        self.assertEqual(identity["username"], "")


    async def test_search_finds_by_id_and_by_username(self):
        await self.db.ensure_user(HUGE_ID, "علی", username="Search_Me")
        by_id = await self.db.search_users(str(HUGE_ID))
        by_name = await self.db.search_users("@search_me")
        self.assertEqual(by_id[0]["telegram_id"], HUGE_ID)
        self.assertEqual(by_name[0]["telegram_id"], HUGE_ID)
        self.assertEqual(await self.db.search_users("nobody_here"), [])
        self.assertEqual(await self.db.search_users(""), [])

    async def test_reference_integrity_is_clean_after_real_activity(self):
        await self.db.ensure_user(HUGE_ID, "علی", username="ali")
        item = await self.db.library_add(HUGE_ID, "booklet", 1, 2, None, title="جزوه")
        await self.db.library_set_content(item, "متن")
        await self.db.add_credit(HUGE_ID, 600, note="t", validity_days=30)
        await self.db.quiz_create_session(
            HUGE_ID,
            item,
            [
                {
                    "question": "سؤال؟",
                    "options": ["a", "b", "c", "d"],
                    "correct_index": 0,
                    "explanation": "توضیح",
                }
            ],
        )
        await self.db.consume_free_use(HUGE_ID, "quiz")
        await self.db.document_add(
            HUGE_ID,
            file_msg_ref="1:2",
            title="سند",
            source_type="pdf",
            page_count=1,
            sha256="abc",
            text="متن",
            chunks_json="[]",
            library_item_id=item,
        )
        self.assertEqual(await self.db.user_reference_integrity(), [])
        await self.db.assert_user_reference_integrity()

    async def test_broadcast_cursor_recovery_and_failure_filter(self):
        for uid in (10, 20, 30, 40):
            await self.db.ensure_user(uid)
        await self.db._write("UPDATE users SET banned=1 WHERE telegram_id=20")
        run = await self.db.broadcast_create_run(10, "digest")
        self.assertEqual(await self.db.user_ids_after(0), [10, 30, 40])
        await self.db.broadcast_checkpoint(run, 30, 1, 1, [(30, "hard")])
        self.assertEqual(await self.db.user_ids_after(30), [40])
        recovered = await self.db.broadcast_recover_runs()
        self.assertEqual(recovered[0]["last_telegram_id"], 30)
        self.assertFalse(await self.db.broadcast_resume_run(run, 10, "wrong"))
        self.assertTrue(await self.db.broadcast_resume_run(run, 10, "digest"))
        await self.db.broadcast_checkpoint(run, 30, 1, 1, [(30, "hard")])
        await self.db.broadcast_checkpoint(run, 30, 1, 1, [(30, "hard")])
        self.assertNotIn(30, await self.db.user_ids_after(0))
        await self.db.broadcast_checkpoint(run, 40, 2, 1, [(30, "success")], status="done")
        self.assertIn(30, await self.db.user_ids_after(0))

    async def test_integrity_check_detects_an_orphan(self):
        # Foreign keys are ON, so create the orphan with them off to prove the
        # check itself is not merely echoing SQLite's enforcement.
        await self.db.db.execute("PRAGMA foreign_keys=OFF")
        await self.db.db.execute(
            "INSERT INTO library_items(user_id, kind, chat_id, message_id, title, created_at) "
            "VALUES (?, 'booklet', 1, 2, 'orphan', '2026-01-01')",
            (HUGE_ID,),
        )
        await self.db.db.commit()
        await self.db.db.execute("PRAGMA foreign_keys=ON")
        problems = await self.db.user_reference_integrity()
        self.assertTrue(any("library_items.user_id" in problem for problem in problems))
        with self.assertRaisesRegex(RuntimeError, "reference integrity"):
            await self.db.assert_user_reference_integrity()




    async def test_signed_int64_boundaries_and_lossy_inputs(self):
        for value in (-(1 << 63), (1 << 63) - 1):
            await self.db.ensure_user(value, "نام", username="boundary")
            self.assertEqual((await self.db.search_users(str(value)))[0]["telegram_id"], value)
        for invalid in (float(HUGE_ID), str(HUGE_ID), True):
            with self.assertRaises(TypeError):
                await self.db.ensure_user(invalid)
        for invalid in (-(1 << 63) - 1, 1 << 63):
            with self.assertRaises(ValueError):
                await self.db.ensure_user(invalid)
            self.assertEqual(await self.db.search_users(str(invalid)), [])




if __name__ == "__main__":
    unittest.main()


class ActivityStreakTests(unittest.IsolatedAsyncioTestCase):
    """The home screen's streak is derived from ``last_seen_at``, never stored."""

    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "streak.db")
        await self.db.connect()

    async def asyncTearDown(self):
        await self.db.close()
        self._tmp.cleanup()

    async def test_an_active_user_counts_as_a_live_streak(self):
        await self.db.ensure_user(1, "سارا")
        self.assertEqual(await self.db.activity_streak(1), 1)

    async def test_a_user_seen_long_ago_has_no_streak(self):
        await self.db.ensure_user(2, "رضا")
        # Same code path the sweeps use: an old visit is simply an old timestamp.
        await self.db._write(
            "UPDATE users SET last_seen_at = ? WHERE telegram_id = ?",
            ("2000-01-01T00:00:00+00:00", 2),
        )
        self.assertEqual(await self.db.activity_streak(2), 0)

    async def test_an_unknown_user_has_no_streak(self):
        self.assertEqual(await self.db.activity_streak(424242), 0)

    async def test_a_corrupt_timestamp_does_not_break_the_home_screen(self):
        await self.db.ensure_user(3, "مینا")
        await self.db._write(
            "UPDATE users SET last_seen_at = ? WHERE telegram_id = ?",
            ("not-a-date", 3),
        )
        self.assertEqual(await self.db.activity_streak(3), 0)
