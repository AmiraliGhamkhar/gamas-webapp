"""Persistent support tickets: DB transitions, ownership, bot flows, notifications."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from gamas.db import Database, MIGRATIONS_DIR
from gamas.db import TicketStateError
from gamas.db_support import TicketLimitError
from tests.test_db_billing import DatabaseTestCase

ADMIN = 1
USER_A = 555
USER_B = 556


class SupportDatabaseTests(DatabaseTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.db.ensure_user(USER_A)
        await self.db.ensure_user(USER_B)

    async def ticket(self, user=USER_A, category="technical", subject="مشکل ورود"):
        return await self.db.create_ticket(user, category, subject, max_open_tickets=100, cooldown_seconds=0)

    async def status(self, ticket_id):
        return (await self.db.get_ticket(ticket_id))["status"]

    async def test_ticket_creation_cooldown_and_open_cap(self):
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.db._clock = lambda: now
        await self.db.create_ticket(USER_A, "other", "first")
        with self.assertRaises(TicketLimitError) as denied:
            await self.db.create_ticket(USER_A, "other", "second")
        self.assertEqual(denied.exception.reason, "cooldown")
        now += timedelta(seconds=600)
        await self.db.create_ticket(USER_A, "other", "second")
        now += timedelta(seconds=600)
        await self.db.create_ticket(USER_A, "other", "third")
        now += timedelta(seconds=600)
        with self.assertRaises(TicketLimitError) as denied:
            await self.db.create_ticket(USER_A, "other", "fourth")
        self.assertEqual(denied.exception.reason, "open")
        self.assertEqual(len(await self.db.list_user_tickets(USER_A)), 3)

    async def test_ids_are_unique_and_human_readable(self):
        first = await self.ticket()
        second = await self.ticket()
        self.assertEqual(first["public_ticket_id"], "T-000001")
        self.assertEqual(second["public_ticket_id"], "T-000002")
        self.assertEqual(first["status"], "open")

    async def test_all_four_categories_are_accepted_and_others_refused(self):
        for category in ("payment", "technical", "subscription", "other"):
            self.assertEqual((await self.ticket(category=category))["category"], category)
        with self.assertRaises(ValueError):
            await self.db.create_ticket(USER_A, "bogus", "سلام")
        with self.assertRaises(ValueError):
            await self.db.create_ticket(USER_A, "other", "x")

    async def test_status_transitions_follow_the_central_table(self):
        t = await self.ticket()
        tid = t["id"]
        await self.db.add_ticket_message(tid, USER_A, "user", "سلام")
        self.assertEqual(await self.status(tid), "awaiting_admin")
        await self.db.add_ticket_message(tid, ADMIN, "admin", "پاسخ")
        self.assertEqual(await self.status(tid), "awaiting_user")
        await self.db.add_ticket_message(tid, USER_A, "user", "ممنون")
        self.assertEqual(await self.status(tid), "awaiting_admin")
        self.assertTrue(await self.db.close_ticket(tid, ADMIN, admin=True))
        self.assertEqual(await self.status(tid), "closed")
        self.assertFalse(await self.db.close_ticket(tid, ADMIN, admin=True))

    async def test_closed_ticket_refuses_messages_until_reopened(self):
        tid = (await self.ticket())["id"]
        await self.db.close_ticket(tid, USER_A, admin=False)
        with self.assertRaises(TicketStateError):
            await self.db.add_ticket_message(tid, USER_A, "user", "هنوز")
        with self.assertRaises(TicketStateError):
            await self.db.add_ticket_message(tid, ADMIN, "admin", "هنوز")
        self.assertTrue(await self.db.reopen_ticket(tid, ADMIN, admin=True))
        self.assertEqual(await self.status(tid), "open")
        await self.db.add_ticket_message(tid, USER_A, "user", "دوباره")

    async def test_reopen_preserves_previous_history(self):
        tid = (await self.ticket())["id"]
        await self.db.add_ticket_message(tid, USER_A, "user", "اول")
        await self.db.add_ticket_message(tid, ADMIN, "admin", "دوم")
        await self.db.close_ticket(tid, ADMIN, admin=True)
        await self.db.reopen_ticket(tid, ADMIN, admin=True)
        messages = await self.db.ticket_messages(tid, limit=10)
        self.assertEqual([m["message_text"] for m in messages], ["اول", "دوم"])

    async def test_other_users_cannot_read_write_close_or_reopen(self):
        tid = (await self.ticket(user=USER_A))["id"]
        with self.assertRaises(PermissionError):
            await self.db.add_ticket_message(tid, USER_B, "user", "نفوذ")
        with self.assertRaises(PermissionError):
            await self.db.close_ticket(tid, USER_B, admin=False)
        await self.db.close_ticket(tid, ADMIN, admin=True)
        with self.assertRaises(PermissionError):
            await self.db.reopen_ticket(tid, USER_B, admin=False)
        self.assertEqual(await self.db.list_user_tickets(USER_B), [])
        self.assertEqual(len(await self.db.list_user_tickets(USER_A)), 1)
        self.assertEqual(await self.db.count_ticket_messages(tid), 0)

    async def test_history_is_ordered_and_paged_newest_first(self):
        tid = (await self.ticket())["id"]
        for index in range(8):
            await self.db.add_ticket_message(tid, USER_A, "user", f"پیام {index}")
        newest = await self.db.ticket_messages(tid, limit=3, offset=0)
        self.assertEqual([m["message_text"] for m in newest], ["پیام 5", "پیام 6", "پیام 7"])
        older = await self.db.ticket_messages(tid, limit=3, offset=3)
        self.assertEqual([m["message_text"] for m in older], ["پیام 2", "پیام 3", "پیام 4"])
        self.assertEqual(await self.db.count_ticket_messages(tid), 8)

    async def test_new_ticket_is_an_independent_conversation(self):
        first = (await self.ticket(subject="اول"))["id"]
        await self.db.add_ticket_message(first, USER_A, "user", "متن اول")
        second = (await self.ticket(subject="دوم"))["id"]
        self.assertEqual(await self.db.count_ticket_messages(second), 0)
        self.assertEqual(await self.db.count_ticket_messages(first), 1)

    async def test_filters_and_pagination_views(self):
        a = (await self.ticket(category="payment"))["id"]
        b = (await self.ticket(category="technical"))["id"]
        c = (await self.ticket(category="payment"))["id"]
        await self.db.add_ticket_message(a, USER_A, "user", "x")   # awaiting_admin
        await self.db.add_ticket_message(b, ADMIN, "admin", "y")   # awaiting_user (admin only)
        await self.db.close_ticket(c, ADMIN, admin=True)
        ids = lambda rows: sorted(r["id"] for r in rows)  # noqa: E731
        self.assertEqual(ids(await self.db.list_tickets(view="active")), sorted([a, b]))
        self.assertEqual(ids(await self.db.list_tickets(view="open")), [a])
        self.assertEqual(ids(await self.db.list_tickets(view="wait")), [a])
        self.assertEqual(ids(await self.db.list_tickets(view="user")), [b])
        self.assertEqual(ids(await self.db.list_tickets(view="closed")), [c])
        self.assertEqual(ids(await self.db.list_tickets(view="all", category="payment")), sorted([a, c]))
        self.assertEqual(len(await self.db.list_tickets(view="all", limit=1, offset=1)), 1)
        with self.assertRaises(ValueError):
            await self.db.list_tickets(view="drop table")

    async def test_tickets_and_messages_survive_restart(self):
        tid = (await self.ticket())["id"]
        await self.db.add_ticket_message(tid, USER_A, "user", "باقی می‌ماند")
        await self.db.close()
        self.db = Database(self.path)
        await self.db.connect()
        ticket = await self.db.get_ticket(tid)
        self.assertEqual(ticket["status"], "awaiting_admin")
        self.assertEqual((await self.db.ticket_messages(tid))[0]["message_text"], "باقی می‌ماند")

    async def test_subject_is_normalised_and_bounded(self):
        t = await self.db.create_ticket(USER_A, "technical", "  خیلی\n  خوب  ")
        self.assertEqual(t["subject"], "خیلی خوب")
        with self.assertRaises(ValueError):
            await self.db.create_ticket(USER_A, "technical", "x" * 401)
        with self.assertRaises(ValueError):
            await self.db.add_ticket_message((await self.ticket())["id"], USER_A, "user", "   ")

    async def test_ticket_and_initial_message_are_atomic(self):
        await self.db._write(
            "CREATE TEMP TRIGGER fail_initial_message BEFORE INSERT ON support_messages "
            "BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.create_ticket(
                USER_A, "technical", "مشکل تازه", initial_message="شرح مشکل"
            )
        self.assertEqual(await self.db.list_user_tickets(USER_A), [])
        self.assertEqual(
            (await self.db.db.execute_fetchall("SELECT COUNT(*) FROM support_ticket_seq"))[0][0],
            0,
        )
        await self.db._write("DROP TRIGGER fail_initial_message")
        ticket = await self.db.create_ticket(
            USER_A,
            "technical",
            "مشکل تازه",
            initial_message="شرح مشکل",
            telegram_message_id=77,
        )
        self.assertEqual(ticket["status"], "awaiting_admin")
        messages = await self.db.ticket_messages(ticket["id"])
        self.assertEqual(messages[0]["message_text"], "شرح مشکل")
        self.assertEqual(messages[0]["telegram_message_id"], 77)


class SupportMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_legacy_pending_payments_migrate_and_tickets_table_is_created(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "legacy.db"
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE schema_migrations(name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
            files = sorted(MIGRATIONS_DIR.glob("*.sql"))
            before_005 = [f for f in files if f.name < "005"]
            for path_sql in before_005:
                conn.executescript(path_sql.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations VALUES (?, '2026-01-01')", (path_sql.name,))
            conn.execute("INSERT INTO users(telegram_id, joined_at) VALUES (100, '2026-01-01')")
            conn.execute(
                "INSERT INTO payments(user_id, plan_code, status, created_at, purchased_seconds, "
                "purchased_price, purchased_validity_days) VALUES (100, 'paid_5h_30d', 'pending', "
                "'2026-01-01', 18000, 50000, 30)"
            )
            conn.execute("INSERT INTO users(telegram_id, joined_at) VALUES (101, '2026-01-01')")
            conn.execute(
                "INSERT INTO payments(user_id, plan_code, status, receipt_path, created_at, "
                "purchased_seconds, purchased_price, purchased_validity_days) VALUES (101, "
                "'paid_5h_30d', 'pending', 'r.jpg', '2026-01-01', 18000, 50000, 30)"
            )
            conn.commit()
            conn.close()

            db = Database(path)
            await db.connect()
            try:
                rows = await db.db.execute_fetchall(
                    "SELECT payment_id, status FROM payments ORDER BY payment_id"
                )
                self.assertEqual([tuple(r) for r in rows],
                                 [(1, "awaiting_payment"), (2, "pending_review")])
                tables = await db.db.execute_fetchall(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='support_tickets'"
                )
                self.assertEqual(len(tables), 1)
                # A migrated database keeps working for the new ticket flow.
                ticket = await db.create_ticket(100, "payment", "رسید نامشخص")
                self.assertEqual(ticket["public_ticket_id"], "T-000001")
            finally:
                await db.close()


if __name__ == "__main__":
    unittest.main()
