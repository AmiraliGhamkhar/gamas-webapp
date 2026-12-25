"""Atomicity of the money and authorization writes behind the db layer.

AGENTS.md: "Receipt approval, credit and audit commit together." These tests
make a statement late in each transaction fail (a TEMP trigger that aborts the
audit or ledger insert, or a failing referral step) and prove that nothing the
transaction already wrote survives: no status change, no ledger credit, no
cached balance, no audit row. Then they prove the same operation succeeds
once the fault is gone, exactly once.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamas import web_rbac
from gamas.db import Database
from gamas.persistence import DatabaseError

PLAN = "atomic_5h_30d"
USER = 100
ADMIN = 1


class _Boom(RuntimeError):
    pass


class AtomicityTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "atomic.sqlite3")
        await self.db.connect()
        await self.db.ensure_user(USER)
        await self.db.sync_plans(
            [{"code": PLAN, "hours": 5, "price": 50000, "validity_days": 30}]
        )

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def _abort_inserts_into(self, table: str, when: str = "1") -> None:
        await self.db.db.execute(
            f"CREATE TEMP TRIGGER fail_{table} BEFORE INSERT ON {table} "
            f"WHEN {when} BEGIN SELECT RAISE(ABORT, 'injected failure'); END"
        )

    async def _drop_fault(self, table: str) -> None:
        await self.db.db.execute(f"DROP TRIGGER IF EXISTS temp.fail_{table}")

    async def _scalar(self, sql: str, params: tuple = ()) -> int:
        rows = await self.db.db.execute_fetchall(sql, params)
        return int(list(rows)[0][0] or 0)

    async def _money_state(self, payment_id: int) -> dict:
        payment = await self.db.payment(payment_id)
        assert payment is not None
        return {
            "status": payment["status"],
            "credits": await self._scalar(
                "SELECT COUNT(*) FROM ledger WHERE payment_id = ? AND kind = 'credit'",
                (payment_id,),
            ),
            "available": await self.db.available_seconds(USER),
            "cached": await self._scalar(
                "SELECT COALESCE(SUM(available_seconds), 0) FROM user_balances WHERE user_id = ?",
                (USER,),
            ),
            "approved_audit": await self._scalar(
                "SELECT COUNT(*) FROM audit WHERE action = 'payment_approved' AND detail LIKE ?",
                (f"payment:{payment_id} %",),
            ),
        }

    async def _card_order_in_review(self) -> int:
        order, reused = await self.db.create_card_order(USER, PLAN, idempotency_key="k1")
        self.assertFalse(reused)
        payment_id = int(order["payment_id"])
        await self.db.submit_card_receipt(
            payment_id, USER, receipt_path="receipts/r1.jpg", receipt_hash="h" * 64
        )
        return payment_id


class CardApprovalAtomicityTests(AtomicityTestCase):
    async def test_audit_failure_rolls_back_approval_and_credit(self) -> None:
        payment_id = await self._card_order_in_review()
        before = await self._money_state(payment_id)
        self.assertEqual(before["status"], "pending_review")

        await self._abort_inserts_into("audit", "NEW.action = 'payment_approved'")
        with self.assertRaises(DatabaseError):
            await self.db.review_payment(payment_id, True, ADMIN)
        self.assertEqual(await self._money_state(payment_id), before)
        self.assertFalse(self.db.db.in_transaction)

        await self._drop_fault("audit")
        self.assertTrue(await self.db.review_payment(payment_id, True, ADMIN))
        after = await self._money_state(payment_id)
        self.assertEqual(after["status"], "approved")
        self.assertEqual(after["credits"], 1)
        self.assertEqual(after["available"], 5 * 3600)
        self.assertEqual(after["cached"], 5 * 3600)
        self.assertEqual(after["approved_audit"], 1)
        # Exactly once: a second approval changes nothing.
        self.assertFalse(await self.db.review_payment(payment_id, True, ADMIN))
        self.assertEqual(await self._money_state(payment_id), after)

    async def test_ledger_failure_rolls_back_the_status_change(self) -> None:
        payment_id = await self._card_order_in_review()
        before = await self._money_state(payment_id)
        await self._abort_inserts_into("ledger")
        with self.assertRaises(DatabaseError):
            await self.db.review_payment(payment_id, True, ADMIN)
        self.assertEqual(await self._money_state(payment_id), before)

    async def test_referral_step_failure_rolls_back_credit_and_status(self) -> None:
        payment_id = await self._card_order_in_review()
        before = await self._money_state(payment_id)
        with mock.patch.object(
            self.db._referrals, "_credit_referral_for_payment", side_effect=_Boom
        ):
            with self.assertRaises(_Boom):
                await self.db.review_payment(payment_id, True, ADMIN)
        self.assertEqual(await self._money_state(payment_id), before)
        self.assertTrue(await self.db.review_payment(payment_id, True, ADMIN))
        self.assertEqual((await self._money_state(payment_id))["credits"], 1)


class ManualReceiptAtomicityTests(AtomicityTestCase):
    async def test_audit_failure_rolls_back_manual_receipt_approval(self) -> None:
        payment_id = await self.db.create_payment(USER, PLAN)
        await self.db.set_payment_receipt(payment_id, "receipt.jpg", user_id=USER)
        before = await self._money_state(payment_id)
        await self._abort_inserts_into("audit", "NEW.action = 'payment_approved'")
        with self.assertRaises(DatabaseError):
            await self.db.review_payment(payment_id, True, ADMIN)
        self.assertEqual(await self._money_state(payment_id), before)
        await self._drop_fault("audit")
        self.assertTrue(await self.db.review_payment(payment_id, True, ADMIN))
        self.assertEqual(await self.db.available_seconds(USER), 5 * 3600)

    async def test_rejection_audit_failure_keeps_the_payment_open(self) -> None:
        payment_id = await self.db.create_payment(USER, PLAN)
        await self.db.set_payment_receipt(payment_id, "receipt.jpg", user_id=USER)
        await self._abort_inserts_into("audit", "NEW.action = 'payment_rejected'")
        with self.assertRaises(DatabaseError):
            await self.db.review_payment(payment_id, False, ADMIN, reason="blurry")
        payment = await self.db.payment(payment_id)
        assert payment is not None
        self.assertEqual(payment["status"], "pending_review")


class RoleChangeAtomicityTests(AtomicityTestCase):
    """The role change moved into ``db_web_auth`` keeps role + audit in one txn."""

    async def _stored(self) -> str:
        return await web_rbac.stored_role(self.db, USER)

    async def test_audit_failure_rolls_back_the_role_change(self) -> None:
        self.assertEqual(await self._stored(), web_rbac.ROLE_USER)
        await self._abort_inserts_into("audit", "NEW.action = 'role_change'")
        with self.assertRaises(DatabaseError):
            await web_rbac.set_user_role(
                self.db,
                target_id=USER,
                new_role=web_rbac.ROLE_ADMIN,
                actor_id=ADMIN,
                actor_role=web_rbac.ROLE_SUPER,
                admin_ids=(ADMIN,),
            )
        self.assertEqual(await self._stored(), web_rbac.ROLE_USER)
        await self._drop_fault("audit")
        result = await web_rbac.set_user_role(
            self.db,
            target_id=USER,
            new_role=web_rbac.ROLE_ADMIN,
            actor_id=ADMIN,
            actor_role=web_rbac.ROLE_SUPER,
            admin_ids=(ADMIN,),
        )
        self.assertEqual(result["role"], web_rbac.ROLE_ADMIN)
        self.assertEqual(await self._stored(), web_rbac.ROLE_ADMIN)
        self.assertEqual(
            await self._scalar("SELECT COUNT(*) FROM audit WHERE action = 'role_change'"), 1
        )


if __name__ == "__main__":
    unittest.main()
