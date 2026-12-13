"""Phase 5 characterization: ledger/wallet behaviour is frozen.

These tests were written **before** the Phase 5 package move (mixins ->
repositories) and pin the observable money semantics of the billing slice:

* balance after a credit, after a debit, and after expiry;
* double-spend: concurrent debits can never overdraw, and a second reservation
  for the same submission is idempotent rather than a fresh charge;
* idempotent replay of the same operation key (learning charges);
* refund paths: refund returns the *same* ledger id on replay, never exceeds
  the original debit, inherits the earliest contributing expiry, and is
  rejected without the original debit id;
* rollback: an error raised mid-transaction leaves no partial ledger, hold,
  allocation or balance-cache rows behind, and the balance cache still agrees
  with a from-scratch lot recomputation.

Every assertion here is about behaviour that must survive the refactor
unchanged; if one of these fails after the move, the move changed semantics.
"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from gamas.db import Database, InsufficientBalanceError, iso, utc_now

UTC_NOW_PATH = "gamas.db.utc_now"


class LedgerTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "ledger.db"
        self.db = Database(self.path)
        await self.db.connect()
        await self.db.ensure_user(100)
        await self.db.ensure_user(200)

    async def asyncTearDown(self):
        await self.db.close()
        self._tmp.cleanup()

    # -- helpers ---------------------------------------------------------
    async def grant(self, user_id: int, seconds: int, *, days: int | None = None) -> None:
        await self.db.add_credit(user_id, seconds, note="test", validity_days=days)

    async def submission(self, user_id: int) -> int:
        return await self.db.create_submission(user_id, "media", "file.mp4")

    async def ledger_rows(self, user_id: int) -> list[tuple]:
        return list(
            await self.db.db.execute_fetchall(
                "SELECT id, seconds, kind, expires_at, refund_of_debit_id "
                "FROM ledger WHERE user_id = ? ORDER BY id",
                (user_id,),
            )
        )

    async def cached_balance(self, user_id: int) -> int:
        rows = await self.db.db.execute_fetchall(
            "SELECT available_seconds FROM user_balances WHERE user_id = ?", (user_id,)
        )
        return int(rows[0][0]) if rows else 0


class BalanceTests(LedgerTestCase):
    async def test_credit_increases_available_seconds(self):
        self.assertEqual(await self.db.available_seconds(100), 0)
        await self.grant(100, 3600)
        self.assertEqual(await self.db.available_seconds(100), 3600)
        await self.grant(100, 900)
        self.assertEqual(await self.db.available_seconds(100), 4500)

    async def test_debit_through_spend_seconds_uses_oldest_expiring_lot_first(self):
        await self.grant(100, 600, days=30)
        await self.grant(100, 300, days=1)  # expires sooner, granted later
        self.assertTrue(await self.db.spend_seconds(100, 400, "work"))
        self.assertEqual(await self.db.available_seconds(100), 500)
        lots = {
            int(row[0]): row[3]  # credit id -> expires_at
            for row in await self.ledger_rows(100)
            if row[2] == "credit"
        }
        short_lot = next(
            cid for cid, expires in lots.items() if expires is not None
            and self._days_until(expires) < 7
        )
        long_lot = next(
            cid for cid, expires in lots.items() if expires is not None
            and self._days_until(expires) >= 7
        )
        allocations = dict(
            await self.db.db.execute_fetchall(
                "SELECT credit_id, seconds FROM debit_allocations WHERE debit_id = "
                "(SELECT id FROM ledger WHERE kind = 'debit' AND user_id = 100)"
            )
        )
        # The soonest-expiring lot is consumed first, then the 30-day lot.
        self.assertEqual(int(allocations[short_lot]), 300)
        self.assertEqual(int(allocations[long_lot]), 100)

    @staticmethod
    def _days_until(expires_at: str) -> float:
        from datetime import datetime, timezone

        target = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        return (target - utc_now()).total_seconds() / 86400

    async def test_available_seconds_ignores_expired_lots(self):
        await self.grant(100, 1200, days=-1)  # already expired
        await self.grant(100, 600, days=30)
        self.assertEqual(await self.db.available_seconds(100), 600)

    async def test_insufficient_balance_raises_and_does_not_debit(self):
        await self.grant(100, 100)
        with self.assertRaises(InsufficientBalanceError):
            await self.db.spend_seconds(100, 101, "work")
        self.assertEqual(await self.db.available_seconds(100), 100)
        self.assertEqual(len(await self.ledger_rows(100)), 1)

    async def test_balance_cache_matches_lot_recomputation(self):
        await self.grant(100, 900, days=30)
        await self.grant(100, 600, days=1)
        await self.db.spend_seconds(100, 250, "work")
        cached = await self.cached_balance(100)
        recomputed = sum(
            int(row[1])
            for row in await self.db._credit_lots(100, iso(utc_now()))
        )
        self.assertEqual(cached, recomputed)


class DoubleSpendTests(LedgerTestCase):
    async def test_concurrent_debits_never_overdraw(self):
        await self.grant(100, 1000)

        async def attempt() -> bool:
            try:
                return await self.db.spend_seconds(100, 400, "race")
            except InsufficientBalanceError:
                return False

        results = await asyncio.gather(*(attempt() for _ in range(5)))
        # Exactly two 400s fit inside 1000.
        self.assertEqual(sum(1 for r in results if r), 2)
        self.assertEqual(await self.db.available_seconds(100), 200)
        debits = [row for row in await self.ledger_rows(100) if row[2] == "debit"]
        self.assertEqual(len(debits), 2)
        self.assertLessEqual(sum(int(row[1]) for row in debits), 1000)

    async def test_second_reservation_for_same_submission_is_idempotent(self):
        await self.grant(100, 1000)
        sub = await self.submission(100)
        await self.db.reserve(100, sub, 300)
        self.assertEqual(await self.db.available_seconds(100), 700)
        await self.db.reserve(100, sub, 300)  # replay, same submission
        self.assertEqual(await self.db.available_seconds(100), 700)
        holds = list(
            await self.db.db.execute_fetchall(
                "SELECT seconds, released_at FROM holds WHERE submission_id = ?", (sub,)
            )
        )
        self.assertEqual(len(holds), 1)
        self.assertEqual(int(holds[0][0]), 300)

    async def test_settle_is_clamped_and_runs_once(self):
        await self.grant(100, 1000)
        sub = await self.submission(100)
        await self.db.reserve(100, sub, 300)
        await self.db.settle_hold(sub, 5000)  # measured > reserved
        await self.db.settle_hold(sub, 5000)  # replay
        debits = [row for row in await self.ledger_rows(100) if row[2] == "debit"]
        self.assertEqual(len(debits), 1)
        self.assertEqual(int(debits[0][1]), 300)
        self.assertEqual(await self.db.available_seconds(100), 700)

    async def test_released_hold_returns_balance(self):
        await self.grant(100, 1000)
        sub = await self.submission(100)
        await self.db.reserve(100, sub, 300)
        self.assertEqual(await self.db.available_seconds(100), 700)
        self.assertTrue(await self.db.release_hold(sub, "failed"))
        self.assertEqual(await self.db.available_seconds(100), 1000)


class IdempotencyTests(LedgerTestCase):
    async def test_learning_charge_refund_is_idempotent_for_one_operation_id(self):
        await self.grant(100, 1000, days=30)
        self.assertTrue(await self.db.spend_seconds(100, 400, "learn", operation_id="op-1"))
        first = await self.db.refund_learning_charge(100, "op-1")
        second = await self.db.refund_learning_charge(100, "op-1")
        self.assertTrue(first)
        self.assertFalse(second, "a replayed refund must not credit twice")
        refunds = [row for row in await self.ledger_rows(100) if row[4] is not None]
        self.assertEqual(len(refunds), 1)
        self.assertEqual(await self.db.available_seconds(100), 1000)

    async def test_unknown_operation_id_refund_is_a_noop(self):
        await self.grant(100, 500)
        self.assertFalse(await self.db.refund_learning_charge(100, "never-charged"))
        self.assertEqual(await self.db.available_seconds(100), 500)

    async def test_recover_pending_learning_charges_refunds_each_pending_once(self):
        await self.grant(100, 1000, days=30)
        await self.db.spend_seconds(100, 200, "learn", operation_id="op-a")
        await self.db.spend_seconds(100, 300, "learn", operation_id="op-b")
        self.assertEqual(await self.db.recover_pending_learning_charges(), 2)
        self.assertEqual(await self.db.recover_pending_learning_charges(), 0)
        self.assertEqual(await self.db.available_seconds(100), 1000)


class RefundTests(LedgerTestCase):
    async def test_refund_replay_returns_the_same_ledger_id(self):
        await self.grant(100, 1000, days=30)
        await self.db.spend_seconds(100, 400, "work")
        debit_id = [row for row in await self.ledger_rows(100) if row[2] == "debit"][0][0]
        first = await self.db.refund_seconds(100, 400, "rollback", debit_id=debit_id)
        second = await self.db.refund_seconds(100, 400, "rollback", debit_id=debit_id)
        self.assertIsNotNone(first)
        self.assertEqual(first, second)
        self.assertEqual(await self.db.available_seconds(100), 1000)

    async def test_refund_inherits_earliest_contributing_expiry(self):
        await self.grant(100, 300, days=1)
        await self.grant(100, 300, days=30)
        await self.db.spend_seconds(100, 400, "work")
        debit_id = [row for row in await self.ledger_rows(100) if row[2] == "debit"][0][0]
        refund_id = await self.db.refund_seconds(100, 400, "rollback", debit_id=debit_id)
        rows = await self.db.db.execute_fetchall(
            "SELECT l.expires_at, c.expires_at FROM ledger l "
            "JOIN ledger c ON c.id = (SELECT MIN(credit_id) FROM debit_allocations "
            "WHERE debit_id = ?) WHERE l.id = ?",
            (debit_id, refund_id),
        )
        self.assertEqual(rows[0][0], rows[0][1])

    async def test_refund_cannot_exceed_the_original_debit(self):
        await self.grant(100, 1000, days=30)
        await self.db.spend_seconds(100, 400, "work")
        debit_id = [row for row in await self.ledger_rows(100) if row[2] == "debit"][0][0]
        with self.assertRaises(ValueError):
            await self.db.refund_seconds(100, 401, "over", debit_id=debit_id)

    async def test_refund_without_debit_id_is_rejected(self):
        await self.grant(100, 1000, days=30)
        with self.assertRaises(ValueError):
            await self.db.refund_seconds(100, 100, "no debit")
        self.assertEqual(await self.db.available_seconds(100), 1000)

    async def test_refund_of_a_credit_row_is_rejected(self):
        await self.grant(100, 1000, days=30)
        credit_id = (await self.ledger_rows(100))[0][0]
        with self.assertRaises(ValueError):
            await self.db.refund_seconds(100, 100, "wrong kind", debit_id=credit_id)

    async def test_refund_writes_an_audit_link_row(self):
        await self.grant(100, 1000, days=30)
        await self.db.spend_seconds(100, 400, "work")
        debit_id = [row for row in await self.ledger_rows(100) if row[2] == "debit"][0][0]
        refund_id = await self.db.refund_seconds(100, 400, "audit", debit_id=debit_id)
        links = list(
            await self.db.db.execute_fetchall(
                "SELECT debit_id, refund_ledger_id, seconds FROM ledger_refunds "
                "WHERE debit_id = ?",
                (debit_id,),
            )
        )
        self.assertEqual(len(links), 1)
        self.assertEqual(int(links[0][1]), int(refund_id))
        self.assertEqual(int(links[0][2]), 400)


class TransactionRollbackTests(LedgerTestCase):
    async def test_error_inside_transaction_leaves_no_partial_writes(self):
        await self.grant(100, 1000, days=30)
        before = await self.cached_balance(100)

        class Boom(RuntimeError):
            pass

        with self.assertRaises(Boom):
            async with self.db._transaction():
                await self.db.db.execute(
                    "INSERT INTO ledger(user_id, seconds, kind, note, created_at) "
                    "VALUES (?, ?, 'debit', 'partial', ?)",
                    (100, 250, "2025-01-01T00:00:00"),
                )
                raise Boom

        self.assertEqual(
            [row for row in await self.ledger_rows(100) if row[3 - 1] == "debit"], []
        )
        self.assertEqual(await self.cached_balance(100), before)
        self.assertEqual(await self.db.available_seconds(100), 1000)

    async def test_failed_reservation_rolls_back_hold_and_allocations(self):
        await self.grant(100, 500, days=30)
        sub = await self.submission(100)
        with self.assertRaises(InsufficientBalanceError):
            await self.db.reserve(100, sub, 900)
        self.assertEqual(
            list(
                await self.db.db.execute_fetchall(
                    "SELECT 1 FROM holds WHERE submission_id = ?", (sub,)
                )
            ),
            [],
        )
        self.assertEqual(
            list(
                await self.db.db.execute_fetchall(
                    "SELECT 1 FROM hold_allocations WHERE submission_id = ?", (sub,)
                )
            ),
            [],
        )
        self.assertEqual(await self.db.available_seconds(100), 500)

    async def test_rollback_keeps_balance_cache_consistent_with_ledger(self):
        await self.grant(100, 800, days=30)
        await self.db.spend_seconds(100, 300, "ok")

        class Boom(RuntimeError):
            pass

        with self.assertRaises(Boom):
            async with self.db._transaction():
                await self.db.db.execute(
                    "INSERT INTO ledger(user_id, seconds, kind, note, created_at) "
                    "VALUES (?, ?, 'debit', 'partial', ?)",
                    (100, 500, "2025-01-01T00:00:00"),
                )
                await self.db.db.execute(
                    "INSERT INTO debit_allocations(debit_id, credit_id, seconds) "
                    "SELECT cursor_debit.id, c.id, 500 FROM ledger cursor_debit, "
                    "(SELECT id FROM ledger WHERE kind = 'credit' LIMIT 1) c "
                    "WHERE cursor_debit.note = 'partial'"
                )
                raise Boom

        cached = await self.cached_balance(100)
        recomputed = sum(
            int(row[1])
            for row in await self.db._credit_lots(100, iso(utc_now()))
        )
        self.assertEqual(cached, recomputed)
        self.assertEqual(cached, 500)


if __name__ == "__main__":
    unittest.main()
