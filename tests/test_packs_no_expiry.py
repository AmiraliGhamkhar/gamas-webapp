"""Purchased credit packs have no time limit: purchased credits never expire.

Covers the catalog (no validity, no validity setting), both purchase paths
(card-to-card approval and gateway verification) writing non-expiring lots even
for an order that snapshotted the old 30-day window, the wallet's current plan,
the public plan API, the untouched free grant and admin grants, and migration
061 lifting the expiry of still-live purchase lots while leaving history alone.
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from gamas.billing import (
    NO_TIME_LIMIT_LABEL,
    PACK_1000_CODE,
    PACK_10000_CODE,
    PACK_CODES,
    PAID_PLAN_SPECS,
    format_validity,
    plan_catalog,
    purchase_validity_days,
)
from gamas.credits import credits_to_seconds
from gamas.db import MIGRATIONS_DIR, Database
from gamas.settings.constants import PLAN_ENV_FIELDS, RETIRED_PLAN_ENV
from gamas.web.routes.plans import _plans

MIGRATION_061 = MIGRATIONS_DIR / "061_purchased_credits_never_expire.sql"


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


class CatalogTests(unittest.TestCase):
    def test_every_pack_has_no_validity(self) -> None:
        packs = [plan for plan in plan_catalog() if not plan.is_free]
        self.assertEqual({plan.code for plan in packs}, {PACK_1000_CODE, PACK_10000_CODE})
        self.assertTrue(all(plan.validity_days is None for plan in packs))
        self.assertEqual(PACK_CODES, frozenset({PACK_1000_CODE, PACK_10000_CODE}))

    def test_a_stale_validity_value_cannot_reintroduce_expiry(self) -> None:
        values = {"plan_1000_validity_days": 30, "plan_10000_validity_days": 45}
        self.assertTrue(
            all(plan.validity_days is None for plan in plan_catalog(values))
        )

    def test_no_validity_setting_is_read(self) -> None:
        self.assertFalse(any("VALIDITY" in name for name, _key, _default in PLAN_ENV_FIELDS))
        self.assertEqual(
            RETIRED_PLAN_ENV, tuple(f"{spec.env}_VALIDITY_DAYS" for spec in PAID_PLAN_SPECS)
        )

    def test_validity_label(self) -> None:
        self.assertEqual(format_validity(None), NO_TIME_LIMIT_LABEL)
        self.assertEqual(NO_TIME_LIMIT_LABEL, "بدون محدودیت زمانی")
        self.assertEqual(format_validity(30), "۳۰ روز")

    def test_purchase_validity_rule(self) -> None:
        self.assertIsNone(purchase_validity_days(PACK_1000_CODE, 30))
        self.assertIsNone(purchase_validity_days(PACK_10000_CODE, "30"))
        self.assertIsNone(purchase_validity_days("custom_vip", None))
        self.assertIsNone(purchase_validity_days("custom_vip", 0))
        # An administrator's custom plan keeps its own window.
        self.assertEqual(purchase_validity_days("custom_vip", 14), 14)


class _DbCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "packs.db")
        await self.db.connect()
        for user_id in (100, 200, 300):
            await self.db.ensure_user(user_id)
        await self.db.sync_plans(
            [
                {"code": PACK_1000_CODE, "credits": 1000, "price": 100_000, "validity_days": None},
                {"code": PACK_10000_CODE, "credits": 10000, "price": 800_000, "validity_days": None},
            ]
        )

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def _lot(self, payment_id: int) -> tuple[int, str | None]:
        rows = await self.db.db.execute_fetchall(
            "SELECT seconds, expires_at FROM ledger WHERE payment_id = ? AND kind = 'credit'",
            (payment_id,),
        )
        self.assertEqual(len(rows), 1)
        return int(rows[0][0]), rows[0][1]

    async def _stale_snapshot(self, payment_id: int, days: int = 30) -> None:
        """Simulate an order placed while packs still had a 30-day window."""
        await self.db.db.execute(
            "UPDATE payments SET purchased_validity_days = ? WHERE payment_id = ?",
            (days, payment_id),
        )
        await self.db.db.commit()


class PurchasePathTests(_DbCase):
    async def test_plans_table_and_api_report_no_validity(self) -> None:
        rows = {row["code"]: row for row in await self.db.plans()}
        self.assertIsNone(rows[PACK_1000_CODE]["validity_days"])
        payload = await _plans(self.db)
        self.assertTrue(payload["plans"])
        self.assertTrue(all(plan["validity_days"] is None for plan in payload["plans"]))

    async def test_card_to_card_approval_grants_non_expiring_credit(self) -> None:
        pid = await self.db.create_payment(100, PACK_1000_CODE)
        self.assertIsNone((await self.db.payment(pid))["purchased_validity_days"])
        await self._stale_snapshot(pid)
        self.assertTrue(await self.db.set_payment_receipt(pid, "r.jpg"))
        self.assertTrue(await self.db.review_payment(pid, True, 1))
        seconds, expires_at = await self._lot(pid)
        self.assertEqual(seconds, credits_to_seconds(1000))
        self.assertIsNone(expires_at)
        self.assertIsNone(await self.db.active_credit_expiry(100))
        plan = await self.db.current_plan(100)
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertIsNone(plan["validity_days"])

    async def test_gateway_verification_grants_non_expiring_credit(self) -> None:
        order, reused = await self.db.create_gateway_order(
            200, PACK_10000_CODE, provider="mock", idempotency_key="k1"
        )
        self.assertFalse(reused)
        pid = int(order["payment_id"])
        await self._stale_snapshot(pid)
        await self.db.attach_gateway_session(pid, provider="mock", authority="A1")
        _row, credited = await self.db.settle_gateway_payment_verified(
            pid,
            provider="mock",
            authority="A1",
            ref_id="R1",
            expected_amount_rial=800_000 * 10,
        )
        self.assertTrue(credited)
        seconds, expires_at = await self._lot(pid)
        self.assertEqual(seconds, credits_to_seconds(10000))
        self.assertIsNone(expires_at)

    async def test_far_future_balance_keeps_purchased_credit(self) -> None:
        pid = await self.db.create_payment(100, PACK_1000_CODE)
        await self.db.set_payment_receipt(pid, "r.jpg")
        await self.db.review_payment(pid, True, 1)
        later = _iso(datetime.now(timezone.utc) + timedelta(days=3650))
        lots = await self.db._credit_lots(100, later)
        self.assertEqual(sum(int(row[1]) for row in lots), credits_to_seconds(1000))

    async def test_free_grant_and_default_admin_grant_never_expire(self) -> None:
        self.assertTrue(await self.db.grant_free_plan_once(300, credits_to_seconds(600)))
        await self.db.add_credit(300, credits_to_seconds(50), note="gift", admin_id=1)
        rows = await self.db.db.execute_fetchall(
            "SELECT note, expires_at FROM ledger WHERE user_id = 300 ORDER BY id"
        )
        self.assertEqual([tuple(row) for row in rows], [("free_plan", None), ("gift", None)])

    async def test_admin_grant_with_explicit_validity_still_expires(self) -> None:
        await self.db.add_credit(300, credits_to_seconds(50), note="promo", validity_days=7, admin_id=1)
        self.assertIsNotNone(await self.db.active_credit_expiry(300))


class MigrationTests(_DbCase):
    """Migration 061 re-run over seeded rows (it is safe to apply twice)."""

    async def _approved(self, user_id: int, code: str, *, expires_at: str | None) -> tuple[int, int]:
        pid = await self.db.create_payment(user_id, code)
        await self._stale_snapshot(pid)
        await self.db.set_payment_receipt(pid, f"r{pid}.jpg")
        await self.db.review_payment(pid, True, 1)
        rows = await self.db.db.execute_fetchall(
            "SELECT id FROM ledger WHERE payment_id = ? AND kind = 'credit'", (pid,)
        )
        lot = int(rows[0][0])
        # Restore the pre-061 state: a 30-day lot (expires_at is the one
        # mutable ledger column, exactly what 061 itself changes).
        await self.db.db.execute("UPDATE ledger SET expires_at = ? WHERE id = ?", (expires_at, lot))
        await self.db.db.commit()
        return pid, lot

    async def _apply_061(self) -> None:
        await self.db.db.executescript(MIGRATION_061.read_text(encoding="utf-8"))
        await self.db.db.commit()

    async def test_live_purchase_lots_lose_expiry_and_history_stays(self) -> None:
        now = datetime.now(timezone.utc)
        future = _iso(now + timedelta(days=20))
        past = _iso(now - timedelta(days=2))
        await self.db.sync_plans(
            [{"code": "custom_vip", "credits": 100, "price": 1000, "validity_days": 14}]
        )
        await self.db.db.execute("UPDATE plans SET is_custom = 1 WHERE code = 'custom_vip'")
        await self.db.db.execute("UPDATE plans SET validity_days = 30 WHERE is_custom = 0")
        await self.db.db.commit()

        live_pid, live_lot = await self._approved(100, PACK_1000_CODE, expires_at=future)
        old_pid, old_lot = await self._approved(200, PACK_1000_CODE, expires_at=past)
        vip_pid, vip_lot = await self._approved(300, "custom_vip", expires_at=future)
        open_pid = await self.db.create_payment(100, PACK_10000_CODE)
        await self._stale_snapshot(open_pid)
        await self.db.add_credit(100, credits_to_seconds(10), note="promo", validity_days=5, admin_id=1)

        await self._apply_061()

        async def expiry(lot: int) -> str | None:
            rows = await self.db.db.execute_fetchall(
                "SELECT expires_at FROM ledger WHERE id = ?", (lot,)
            )
            return rows[0][0]

        async def snapshot(pid: int) -> int | None:
            return (await self.db.payment(pid))["purchased_validity_days"]

        self.assertIsNone(await expiry(live_lot))
        self.assertEqual(await expiry(old_lot), past)
        self.assertEqual(await expiry(vip_lot), future)
        self.assertIsNone(await snapshot(live_pid))
        self.assertEqual(await snapshot(old_pid), 30)
        self.assertEqual(await snapshot(vip_pid), 30)
        self.assertIsNone(await snapshot(open_pid))
        promo = await self.db.db.execute_fetchall(
            "SELECT expires_at FROM ledger WHERE note = 'promo'"
        )
        self.assertIsNotNone(promo[0][0])
        validity = dict(
            await self.db.db.execute_fetchall("SELECT code, validity_days FROM plans")
        )
        self.assertIsNone(validity[PACK_1000_CODE])
        self.assertEqual(validity["custom_vip"], 14)

        audit = await self.db.db.execute_fetchall(
            "SELECT admin_id, detail, subject_user FROM audit "
            "WHERE action = 'credit_expiry_removed'"
        )
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0][0], 0)
        self.assertEqual(audit[0][2], 100)
        self.assertIn(f"ledger:{live_lot} payment:{live_pid}", audit[0][1])
        self.assertIn(f"previous_expires_at:{future}", audit[0][1])
        self.assertIn("previous_validity_days:30", audit[0][1])
        # The user keeps the full pack, now without a time limit.
        self.assertEqual(await self.db.available_seconds(100), credits_to_seconds(1000 + 10))

    async def test_fully_consumed_lot_is_left_untouched(self) -> None:
        future = _iso(datetime.now(timezone.utc) + timedelta(days=20))
        _pid, lot = await self._approved(100, PACK_1000_CODE, expires_at=future)
        await self.db.spend_seconds(100, credits_to_seconds(1000), "learning", operation_id="all")
        await self._apply_061()
        rows = await self.db.db.execute_fetchall("SELECT expires_at FROM ledger WHERE id = ?", (lot,))
        self.assertEqual(rows[0][0], future)
        audit = await self.db.db.execute_fetchall(
            "SELECT COUNT(*) FROM audit WHERE action = 'credit_expiry_removed'"
        )
        self.assertEqual(audit[0][0], 0)

    async def test_migration_is_recorded(self) -> None:
        rows = await self.db.db.execute_fetchall(
            "SELECT name FROM schema_migrations WHERE name = ?", (MIGRATION_061.name,)
        )
        self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
