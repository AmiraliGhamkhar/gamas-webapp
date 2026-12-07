"""Transaction-integrity tests for credit admission, settlement and refunds.

The acceptance criteria for the hardening work are transactional, so every test
here exercises real SQLite write transactions (``BEGIN IMMEDIATE``) and asserts
on stored state, not on in-memory bookkeeping:

* concurrency (same user and cross user) never drives a balance negative,
* an admission that cannot reserve leaves *no* trace (job/submission/hold),
* replayed admissions, settlements and refunds are exactly-once,
* a crash mid-reservation and mid-settlement recovers without loss or double
  effect,
* the ledger itself refuses history rewrites, and
* the web endpoint derives price and identity server-side.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from gamas_bot.db import Database
from gamas_bot.db_core import InsufficientBalanceError, UserBannedError
from gamas_bot.job_service import (
    DEFAULT_BOOKLET_CREDIT_SECONDS,
    JobSubmissionService,
    booklet_price_seconds,
    validate_text_booklet_payload,
)
from gamas_bot.webapp_api import make_wsgi_app
from tests.support import make_settings
from tests.test_webapp_api import BOT_TOKEN, _call_wsgi, _sign_init_data

BOOKLET = DEFAULT_BOOKLET_CREDIT_SECONDS


class _Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db = Database(self.root / "credits.db")
        await self.db.connect()
        for user in (100, 101, 200):
            await self.db.ensure_user(user)
        self.service = JobSubmissionService(self.db)

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    # ------------------------------------------------------------- helpers
    async def balance(self, user: int) -> int:
        return int(await self.db.available_seconds(user))

    async def ledger_rows(self) -> list[tuple]:
        rows = await self.db.db.execute_fetchall(
            "SELECT id, user_id, seconds, kind, refund_of_debit_id FROM ledger ORDER BY id"
        )
        return [tuple(row) for row in rows]

    async def job_count(self, user: int | None = None) -> int:
        if user is None:
            rows = await self.db.db.execute_fetchall("SELECT COUNT(*) FROM jobs")
        else:
            rows = await self.db.db.execute_fetchall(
                "SELECT COUNT(*) FROM jobs WHERE user_id = ?", (user,)
            )
        return int(rows[0][0])

    async def submission_count(self) -> int:
        rows = await self.db.db.execute_fetchall("SELECT COUNT(*) FROM submissions")
        return int(rows[0][0])

    async def hold_row(self, submission_id: int):
        rows = await self.db.db.execute_fetchall(
            "SELECT seconds, released_at, settled FROM holds WHERE submission_id = ?",
            (submission_id,),
        )
        return tuple(rows[0]) if rows else None


class PricingAuthorityTests(_Base):
    async def test_client_supplied_price_is_ignored(self) -> None:
        await self.db.add_credit(100, BOOKLET, note="seed")
        result = await self.service.submit_text_booklet(
            user_id=100,
            raw_text="x" * 32,
            billed_seconds=1,  # a hostile client asking to pay 1 second
        )
        self.assertEqual(result.job.reserved_seconds, BOOKLET)
        self.assertEqual(await self.balance(100), 0)
        self.assertEqual(booklet_price_seconds({"billed_seconds": 1}), BOOKLET)

    async def test_validation_keeps_requested_seconds_out_of_the_price(self) -> None:
        payload = validate_text_booklet_payload(
            {"raw_text": "hello", "billed_seconds": 5}
        )
        self.assertEqual(payload["requested_seconds"], 5)
        self.assertNotEqual(booklet_price_seconds(payload), 5)

    async def test_unimplemented_job_types_cannot_be_admitted(self) -> None:
        # These operations have no production handler/frontend contract yet.
        for submit in (
            self.service.submit_presentation_job(
                user_id=100, file_name="deck.pptx", source_ref={"document_id": 1}
            ),
            self.service.submit_document_job(
                user_id=100, file_name="notes.pdf", document_id=1
            ),
        ):
            with self.assertRaisesRegex(ValueError, "unsupported durable job type"):
                await submit
        self.assertEqual(await self.job_count(100), 0)


class AtomicAdmissionTests(_Base):
    async def test_insufficient_balance_leaves_no_partial_admission(self) -> None:
        await self.db.add_credit(100, BOOKLET - 1, note="almost enough")
        before = await self.ledger_rows()
        with self.assertRaises(InsufficientBalanceError):
            await self.service.submit_text_booklet(user_id=100, raw_text="hello")
        # Job, submission and hold roll back together with the reservation.
        self.assertEqual(await self.job_count(), 0)
        self.assertEqual(await self.submission_count(), 0)
        self.assertEqual(await self.ledger_rows(), before)
        self.assertEqual(
            (await self.db.db.execute_fetchall("SELECT COUNT(*) FROM holds"))[0][0], 0
        )
        self.assertEqual(await self.balance(100), BOOKLET - 1)

    async def test_banned_user_cannot_open_a_reservation(self) -> None:
        await self.db.add_credit(100, BOOKLET, note="seed")
        await self.db.set_banned(100, True)
        with self.assertRaises(UserBannedError):
            await self.service.submit_text_booklet(user_id=100, raw_text="hello")
        self.assertEqual(await self.job_count(), 0)
        self.assertEqual(await self.balance(100), BOOKLET)

    async def test_admission_reserves_and_stamps_the_job(self) -> None:
        await self.db.add_credit(100, BOOKLET * 2, note="seed")
        result = await self.service.submit_text_booklet(user_id=100, raw_text="hello")
        self.assertTrue(result.created)
        self.assertEqual(result.job.billing_status, "reserved")
        self.assertEqual(result.job.reserved_seconds, BOOKLET)
        self.assertEqual(await self.balance(100), BOOKLET)
        self.assertEqual(await self.hold_row(int(result.job.submission_id)), (BOOKLET, None, 0))  # type: ignore[arg-type]

    async def test_duplicate_idempotency_key_never_double_reserves(self) -> None:
        await self.db.add_credit(100, BOOKLET * 2, note="seed")
        first = await self.service.submit_text_booklet(
            user_id=100, raw_text="hello", idempotency_key="booklet-1"
        )
        second = await self.service.submit_text_booklet(
            user_id=100, raw_text="hello", idempotency_key="booklet-1"
        )
        self.assertTrue(second.deduplicated)
        self.assertEqual(second.job.job_id, first.job.job_id)
        self.assertEqual(await self.job_count(100), 1)
        self.assertEqual(await self.balance(100), BOOKLET)
        self.assertEqual(
            (await self.db.db.execute_fetchall("SELECT COUNT(*) FROM holds"))[0][0], 1
        )

    async def test_idempotency_is_scoped_per_user(self) -> None:
        for user in (100, 101):
            await self.db.add_credit(user, BOOKLET, note="seed")
        a = await self.service.submit_text_booklet(
            user_id=100, raw_text="a", idempotency_key="shared"
        )
        b = await self.service.submit_text_booklet(
            user_id=101, raw_text="b", idempotency_key="shared"
        )
        self.assertNotEqual(a.job.job_id, b.job.job_id)
        self.assertFalse(b.deduplicated)
        self.assertEqual(await self.balance(100), 0)
        self.assertEqual(await self.balance(101), 0)

    async def test_duplicate_hold_cannot_be_created_for_one_submission(self) -> None:
        await self.db.add_credit(100, BOOKLET * 3, note="seed")
        submission = await self.db.create_submission(100, "audio", "a")
        self.assertEqual(await self.db.reserve(100, submission, 10), None)
        # A replayed reserve reuses the open hold instead of charging twice.
        await self.db.reserve(100, submission, 10)
        self.assertEqual(await self.balance(100), BOOKLET * 3 - 10)
        self.assertEqual(
            (
                await self.db.db.execute_fetchall(
                    "SELECT COUNT(*) FROM holds WHERE submission_id = ?", (submission,)
                )
            )[0][0],
            1,
        )


class ConcurrencyTests(_Base):
    async def test_same_user_concurrent_admissions_never_overspend(self) -> None:
        # The balance affords exactly two of five booklet jobs.
        await self.db.add_credit(100, BOOKLET * 2, note="seed")

        async def attempt(index: int):
            try:
                return await self.service.submit_text_booklet(
                    user_id=100, raw_text=f"text-{index}", idempotency_key=f"k{index}"
                )
            except InsufficientBalanceError:
                return None

        results = await asyncio.gather(*(attempt(i) for i in range(5)))
        created = [r for r in results if r is not None]
        self.assertEqual(len(created), 2)
        self.assertEqual(await self.balance(100), 0)
        self.assertEqual(await self.job_count(100), 2)
        self.assertEqual(await self.submission_count(), 2)
        self.assertGreaterEqual(await self.balance(100), 0)

    async def test_cross_user_concurrent_admission_is_isolated(self) -> None:
        users = [100 + i for i in range(6)]
        for user in users:
            await self.db.ensure_user(user)
            await self.db.add_credit(user, BOOKLET, note="seed")

        async def attempt(user: int):
            return await self.service.submit_text_booklet(
                user_id=user, raw_text=f"u{user}", idempotency_key="same-key"
            )

        results = await asyncio.gather(*(attempt(u) for u in users))
        self.assertEqual(len({r.job.job_id for r in results}), len(users))
        for user in users:
            self.assertEqual(await self.balance(user), 0)
            self.assertEqual(await self.job_count(user), 1)

    async def test_concurrent_duplicate_admissions_create_one_job(self) -> None:
        await self.db.add_credit(100, BOOKLET * 3, note="seed")

        async def attempt(_index: int):
            return await self.service.submit_text_booklet(
                user_id=100, raw_text="same", idempotency_key="dup"
            )

        results = await asyncio.gather(*(attempt(i) for i in range(4)))
        self.assertEqual(len({r.job.job_id for r in results}), 1)
        self.assertEqual(await self.job_count(100), 1)
        self.assertEqual(await self.balance(100), BOOKLET * 2)

    async def test_settle_and_release_races_have_one_winner(self) -> None:
        await self.db.add_credit(100, BOOKLET, note="seed")
        submission = await self.db.create_submission(100, "audio", "a")
        await self.db.reserve(100, submission, 100)

        results = await asyncio.gather(
            self.db.settle_hold(submission, 100),
            self.db.release_hold(submission, "race"),
            return_exceptions=True,
        )
        self.assertFalse(
            any(isinstance(r, Exception) for r in results), repr(results)
        )

        holds = await self.db.db.execute_fetchall(
            "SELECT settled, released_at FROM holds WHERE submission_id = ?",
            (submission,),
        )
        debits = await self.db.db.execute_fetchall(
            "SELECT COUNT(*) FROM ledger WHERE kind = 'debit' AND submission_id = ?",
            (submission,),
        )
        self.assertIsNotNone(holds[0][1], "the hold must not stay open")
        # At most one debit can ever exist for the submission, and the balance
        # must equal the seed minus that debit -- never a double charge and
        # never a negative balance.
        self.assertLessEqual(int(debits[0][0]), 1)
        charged = 100 if int(debits[0][0]) else 0
        self.assertEqual(await self.balance(100), BOOKLET - charged)


class SettlementLifecycleTests(_Base):
    async def test_settlement_is_exactly_once_across_retries(self) -> None:
        await self.db.add_credit(100, BOOKLET, note="seed")
        result = await self.service.submit_text_booklet(user_id=100, raw_text="hi")
        submission = int(result.job.submission_id)  # type: ignore[arg-type]
        await self.db.settle_hold(submission, 100)
        await self.db.settle_hold(submission, 100)  # worker retry
        await self.db.settle_hold(submission, 500)  # hostile retry, larger
        debits = await self.db.db.execute_fetchall(
            "SELECT seconds FROM ledger WHERE kind = 'debit' AND submission_id = ?",
            (submission,),
        )
        self.assertEqual([int(row[0]) for row in debits], [100])
        self.assertEqual(await self.balance(100), BOOKLET - 100)
        job = await self.db.jobs.get(result.job.job_id)
        self.assertEqual(job.billing_status, "settled")  # type: ignore[union-attr]

    async def test_settlement_clamps_to_the_reservation(self) -> None:
        await self.db.add_credit(100, BOOKLET, note="seed")
        result = await self.service.submit_text_booklet(user_id=100, raw_text="hi")
        submission = int(result.job.submission_id)  # type: ignore[arg-type]
        await self.db.settle_hold(submission, BOOKLET * 10)
        debit = await self.db.db.execute_fetchall(
            "SELECT seconds FROM ledger WHERE kind = 'debit' AND submission_id = ?",
            (submission,),
        )
        self.assertEqual(int(debit[0][0]), BOOKLET)
        self.assertEqual(await self.balance(100), 0)

    async def test_release_after_settlement_is_a_noop(self) -> None:
        await self.db.add_credit(100, BOOKLET, note="seed")
        result = await self.service.submit_text_booklet(user_id=100, raw_text="hi")
        submission = int(result.job.submission_id)  # type: ignore[arg-type]
        await self.db.settle_hold(submission, 100)
        self.assertFalse(await self.db.release_hold(submission, "late failure"))
        self.assertEqual(await self.balance(100), BOOKLET - 100)

    async def test_cancel_releases_the_reservation_once(self) -> None:
        await self.db.add_credit(100, BOOKLET, note="seed")
        result = await self.service.submit_text_booklet(user_id=100, raw_text="hi")
        await self.service.cancel_job(result.job.job_id, user_id=100)
        self.assertEqual(await self.db.reconcile_orphaned_reservations(), 0)
        job = await self.db.jobs.get(result.job.job_id)
        self.assertEqual(job.billing_status, "released")  # type: ignore[union-attr]
        self.assertEqual(await self.balance(100), BOOKLET)
        # A second sweep finds nothing left to release.
        self.assertEqual(await self.db.reconcile_orphaned_reservations(), 0)

    async def test_terminal_failure_closes_the_reservation(self) -> None:
        await self.db.add_credit(100, BOOKLET, note="seed")
        result = await self.service.submit_text_booklet(
            user_id=100, raw_text="hi", max_attempts=1
        )
        claimed = await self.db.jobs.claim_next(worker_id="w1", lease_seconds=30)
        self.assertIsNotNone(claimed)
        await self.db.jobs.fail(
            result.job.job_id,
            worker_id="w1",
            lease_token=claimed.lease_token,  # type: ignore[union-attr]
            error_code="boom",
            close_submission=True,
        )
        job = await self.db.jobs.get(result.job.job_id)
        self.assertEqual(job.status, "failed")  # type: ignore[union-attr]
        self.assertEqual(job.billing_status, "released")  # type: ignore[union-attr]
        self.assertEqual(await self.balance(100), BOOKLET)


class CrashRecoveryTests(_Base):
    async def test_crash_between_reserve_and_enqueue_is_released(self) -> None:
        await self.db.add_credit(100, BOOKLET, note="seed")
        # Simulate a process that reserved, then died before inserting a job.
        submission = await self.db.create_submission(100, "text_booklet", "x")
        await self.db.reserve(100, submission, BOOKLET)
        self.assertEqual(await self.balance(100), 0)
        # Startup recovery closes the job-less submission and its reservation.
        self.assertEqual(await self.db.recover_interrupted(), 1)
        self.assertEqual(await self.db.reconcile_orphaned_reservations(), 0)
        self.assertEqual(await self.balance(100), BOOKLET)
        self.assertIsNotNone((await self.hold_row(submission))[1])  # type: ignore[index]
        # Idempotent: a second sweep releases nothing.
        self.assertEqual(await self.db.reconcile_orphaned_reservations(), 0)

    async def test_live_job_keeps_its_reservation_across_a_sweep(self) -> None:
        await self.db.add_credit(100, BOOKLET, note="seed")
        await self.service.submit_text_booklet(user_id=100, raw_text="hi")
        self.assertEqual(await self.db.reconcile_orphaned_reservations(), 0)
        self.assertEqual(await self.balance(100), 0)
        self.assertEqual(await self.job_count(100), 1)

    async def test_crash_after_claim_recovers_without_double_charge(self) -> None:
        await self.db.add_credit(100, BOOKLET, note="seed")
        result = await self.service.submit_text_booklet(
            user_id=100, raw_text="hi", max_attempts=1
        )
        claimed = await self.db.jobs.claim_next(worker_id="w1", lease_seconds=0.01)
        self.assertIsNotNone(claimed)
        await asyncio.sleep(0.05)
        # The worker dies: its lease expires and recovery must not settle *and*
        # release. Only the release is allowed (the job never completed).
        recovered = await self.db.jobs.recover_expired_leases(
            base_backoff_seconds=0, max_backoff_seconds=0
        )
        self.assertEqual([j.status for j in recovered], ["failed"])
        reopened = await self.db.recover_interrupted()
        self.assertEqual(reopened, 0)
        debits = await self.db.db.execute_fetchall(
            "SELECT COUNT(*) FROM ledger WHERE kind = 'debit'"
        )
        self.assertEqual(int(debits[0][0]), 0)
        self.assertEqual(await self.balance(100), BOOKLET)
        job = await self.db.jobs.get(result.job.job_id)
        self.assertEqual(job.billing_status, "released")  # type: ignore[union-attr]

    async def test_crash_mid_settlement_leaves_no_partial_debit(self) -> None:
        await self.db.add_credit(100, BOOKLET, note="seed")
        submission = await self.db.create_submission(100, "audio", "a")
        await self.db.reserve(100, submission, 100)
        # Fault injection: the settlement's first write fails, so the debit and
        # the hold closure must roll back together. Appending a ledger row that
        # violates the append-only trigger is the least invasive way to make a
        # real statement fail inside the settlement transaction.
        await self.db._write(
            "CREATE TEMP TRIGGER fail_settlement BEFORE INSERT ON debit_allocations "
            "BEGIN SELECT RAISE(ABORT, 'injected failure'); END"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.settle_hold(submission, 100)
        await self.db._write("DROP TRIGGER IF EXISTS temp.fail_settlement")
        debits = await self.db.db.execute_fetchall(
            "SELECT COUNT(*) FROM ledger WHERE kind = 'debit'"
        )
        self.assertEqual(int(debits[0][0]), 0)
        # The still-open reservation keeps 100s unavailable; no debit exists.
        self.assertEqual(await self.balance(100), BOOKLET - 100)
        self.assertIsNone((await self.hold_row(submission))[1])  # type: ignore[index]
        await self.db.settle_hold(submission, 100)
        self.assertEqual(await self.balance(100), BOOKLET - 100)


class RefundIdempotencyTests(_Base):
    async def _debit(self, seconds: int = 120) -> tuple[int, int]:
        await self.db.add_credit(100, 600, note="seed")
        await self.db.spend_seconds(100, seconds, "learning", operation_id="op")
        row = await self.db.db.execute_fetchall(
            "SELECT id FROM ledger WHERE kind = 'debit' ORDER BY id DESC LIMIT 1"
        )
        return int(row[0][0]), seconds

    async def test_repeated_refund_credits_once(self) -> None:
        debit_id, seconds = await self._debit()
        first = await self.db.refund_seconds(100, seconds, "refund", debit_id=debit_id)
        second = await self.db.refund_seconds(100, seconds, "refund", debit_id=debit_id)
        self.assertIsNotNone(first)
        self.assertEqual(first, second)
        refunds = await self.db.db.execute_fetchall(
            "SELECT COUNT(*) FROM ledger WHERE refund_of_debit_id = ?", (debit_id,)
        )
        self.assertEqual(int(refunds[0][0]), 1)
        self.assertEqual(await self.balance(100), 600)

    async def test_conflicting_refund_amount_is_rejected(self) -> None:
        debit_id, seconds = await self._debit()
        await self.db.refund_seconds(100, seconds, "refund", debit_id=debit_id)
        with self.assertRaises(ValueError):
            await self.db.refund_seconds(100, seconds - 1, "refund", debit_id=debit_id)
        self.assertEqual(await self.balance(100), 600)

    async def test_refund_cannot_exceed_or_escape_the_debit(self) -> None:
        debit_id, seconds = await self._debit()
        with self.assertRaises(ValueError):
            await self.db.refund_seconds(100, seconds + 1, "refund", debit_id=debit_id)
        # ``101`` exists but does not own the debit: refunding it must fail
        # without touching the real owner's balance.
        with self.assertRaises(ValueError):
            await self.db.refund_seconds(101, seconds, "refund", debit_id=debit_id)
        self.assertEqual(await self.balance(100), 600 - seconds)
        self.assertEqual(await self.balance(101), 0)

    async def test_database_rejects_a_second_refund_row(self) -> None:
        debit_id, seconds = await self._debit()
        await self.db.refund_seconds(100, seconds, "refund", debit_id=debit_id)
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.db.execute(
                "INSERT INTO ledger(user_id, seconds, kind, refund_of_debit_id, created_at) "
                "VALUES (100, ?, 'credit', ?, '2026-01-01T00:00:00+00:00')",
                (seconds, debit_id),
            )
        await self.db.db.rollback()

    async def test_concurrent_duplicate_refunds_credit_once(self) -> None:
        debit_id, seconds = await self._debit()

        async def refund():
            try:
                return await self.db.refund_seconds(
                    100, seconds, "refund", debit_id=debit_id
                )
            except ValueError:
                return None

        results = await asyncio.gather(*(refund() for _ in range(4)))
        self.assertEqual(len({r for r in results if r is not None}), 1)
        rows = await self.db.db.execute_fetchall(
            "SELECT COUNT(*) FROM ledger WHERE kind = 'credit' AND refund_of_debit_id = ?",
            (debit_id,),
        )
        self.assertEqual(int(rows[0][0]), 1)
        self.assertEqual(await self.balance(100), 600)


class LedgerImmutabilityTests(_Base):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.db.add_credit(100, 600, note="seed")

    async def test_financial_columns_cannot_be_rewritten(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.db.execute("UPDATE ledger SET seconds = 99999")
        await self.db.db.rollback()
        self.assertEqual(await self.balance(100), 600)

    async def test_history_cannot_be_deleted(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.db.execute("DELETE FROM ledger")
        await self.db.db.rollback()
        self.assertEqual(len(await self.ledger_rows()), 1)

    async def test_maintenance_mode_is_audited_and_restores_the_guard(self) -> None:
        await self.db.set_ledger_maintenance(
            True, operator="ops-1", reason="repair import"
        )
        await self.db.db.execute("UPDATE ledger SET seconds = 700")
        await self.db.db.commit()
        await self.db.set_ledger_maintenance(
            False, operator="ops-1", reason="repair done"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.db.execute("UPDATE ledger SET seconds = 1")
        await self.db.db.rollback()
        audit = await self.db.db.execute_fetchall(
            "SELECT action FROM audit WHERE action LIKE 'ledger_maintenance%' ORDER BY id"
        )
        self.assertEqual(
            [row[0] for row in audit],
            ["ledger_maintenance_on", "ledger_maintenance_off"],
        )

    async def test_allocation_tables_are_append_only(self) -> None:
        submission = await self.db.create_submission(100, "audio", "a")
        await self.db.reserve(100, submission, 100)
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.db.execute(
                "DELETE FROM hold_allocations WHERE submission_id = ?", (submission,)
            )
        await self.db.db.rollback()
        await self.db.settle_hold(submission, 100)
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.db.execute("UPDATE debit_allocations SET seconds = 1")
        await self.db.db.rollback()
        self.assertEqual(await self.balance(100), 500)

    async def test_billing_status_only_moves_forward(self) -> None:
        await self.db.add_credit(100, 600, note="more")
        result = await self.service.submit_text_booklet(user_id=100, raw_text="hi")
        self.assertEqual(result.job.billing_status, "reserved")
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.db.execute(
                "UPDATE jobs SET billing_status = 'none' WHERE job_id = ?",
                (result.job.job_id,),
            )
        await self.db.db.rollback()
        job = await self.db.jobs.get(result.job.job_id)
        self.assertEqual(job.billing_status, "reserved")  # type: ignore[union-attr]

    async def test_audit_view_reports_every_movement(self) -> None:
        submission = await self.db.create_submission(100, "audio", "a")
        await self.db.reserve(100, submission, 100)
        await self.db.settle_hold(submission, 60)
        await self.db.refund_seconds(
            100,
            60,
            "refund",
            debit_id=int(
                (
                    await self.db.db.execute_fetchall(
                        "SELECT id FROM ledger WHERE kind = 'debit'"
                    )
                )[0][0]
            ),
        )
        events = await self.db.financial_events(100)
        kinds = {event["transaction_type"] for event in events}
        self.assertEqual(kinds, {"adjustment", "reservation", "consumption", "refund"})
        self.assertTrue(all(event["user_id"] == 100 for event in events))
        # Another user never sees these rows.
        self.assertEqual(await self.db.financial_events(101), [])

    async def test_closed_reservation_allocations_are_frozen(self) -> None:
        submission = await self.db.create_submission(100, "audio", "a")
        await self.db.reserve(100, submission, 100)
        await self.db.release_hold(submission, "test")
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.db.execute(
                "UPDATE hold_allocations SET seconds = 10 WHERE submission_id = ?",
                (submission,),
            )
        await self.db.db.rollback()
        self.assertEqual(await self.balance(100), 600)


class ReservationTopUpTests(_Base):
    async def test_measured_cost_above_the_estimate_tops_up_the_hold(self) -> None:
        await self.db.add_credit(100, 1000, note="seed")
        submission = await self.db.create_submission(100, "audio", "a")
        await self.db.reserve(100, submission, 100)  # admission estimate
        self.assertEqual(await self.balance(100), 900)
        self.assertEqual(
            await self.db.ensure_reservation(100, submission, 300), "held"
        )
        self.assertEqual(await self.balance(100), 700)
        self.assertEqual((await self.hold_row(submission))[0], 300)  # type: ignore[index]
        # Settling charges the measured amount, not the estimate.
        await self.db.settle_hold(submission, 300)
        self.assertEqual(await self.balance(100), 700)

    async def test_top_up_beyond_the_balance_changes_nothing(self) -> None:
        await self.db.add_credit(100, 200, note="seed")
        submission = await self.db.create_submission(100, "audio", "a")
        await self.db.reserve(100, submission, 150)
        with self.assertRaises(InsufficientBalanceError):
            await self.db.ensure_reservation(100, submission, 400)
        self.assertEqual((await self.hold_row(submission))[0], 150)  # type: ignore[index]
        self.assertEqual(await self.balance(100), 50)
        # The hold still settles at its original size.
        await self.db.settle_hold(submission, 150)
        self.assertEqual(await self.balance(100), 50)

    async def test_ensure_reservation_respects_a_settled_charge(self) -> None:
        await self.db.add_credit(100, 600, note="seed")
        submission = await self.db.create_submission(100, "audio", "a")
        await self.db.reserve(100, submission, 200)
        await self.db.settle_hold(submission, 200)
        self.assertEqual(
            await self.db.ensure_reservation(
                100, submission, 200, allow_failed=True
            ),
            "settled",
        )
        self.assertEqual(await self.balance(100), 400)


class WebAdmissionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.settings = make_settings(
            bot_token=BOT_TOKEN, db_path=root / "web.db", temp_dir=root / "tmp"
        )
        db = Database(self.settings.db_path)
        await db.connect()
        await db.ensure_user(101, "Alice")
        await db.ensure_user(202, "Bob")
        self.db_path = self.settings.db_path
        await db.close()
        self.app = make_wsgi_app(self.settings, private_assets_dir=root / "assets")

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def _db(self) -> Database:
        db = Database(self.db_path)
        await db.connect()
        return db

    async def _post(self, body: dict, *, user: int = 101):
        return await asyncio.to_thread(
            _call_wsgi,
            self.app,
            "POST",
            "/api/v1/jobs",
            headers={
                "X-Telegram-Init-Data": _sign_init_data(user),
                "Content-Type": "application/json",
            },
            body=json.dumps(body).encode(),
        )

    async def test_unauthenticated_admission_is_rejected(self) -> None:
        status, _ = await asyncio.to_thread(
            _call_wsgi,
            self.app,
            "POST",
            "/api/v1/jobs",
            body=json.dumps({"raw_text": "hi"}).encode(),
        )
        self.assertTrue(status.startswith("401"), status)

    async def test_admission_without_balance_creates_nothing(self) -> None:
        status, body = await self._post({"raw_text": "hello", "billed_seconds": 0})
        self.assertTrue(status.startswith("402"), body)
        payload = json.loads(body)
        self.assertEqual(payload["price_seconds"], BOOKLET)
        self.assertEqual(payload["required_seconds"], BOOKLET)
        db = await self._db()
        try:
            rows = await db.db.execute_fetchall("SELECT COUNT(*) FROM jobs")
            self.assertEqual(int(rows[0][0]), 0)
            rows = await db.db.execute_fetchall("SELECT COUNT(*) FROM submissions")
            self.assertEqual(int(rows[0][0]), 0)
        finally:
            await db.close()

    async def test_admission_prices_server_side_and_is_idempotent(self) -> None:
        db = await self._db()
        try:
            await db.add_credit(101, BOOKLET * 2, note="seed")
        finally:
            await db.close()

        request = {"raw_text": "hello", "billed_seconds": 1, "idempotency_key": "web-1"}
        status, body = await self._post(request)
        self.assertTrue(status.startswith("201"), body)
        created = json.loads(body)
        self.assertEqual(created["price_seconds"], BOOKLET)
        self.assertEqual(created["job"]["reserved_seconds"], BOOKLET)
        self.assertEqual(created["job"]["billing_status"], "reserved")

        status, body = await self._post(request)
        self.assertTrue(status.startswith("200"), body)
        replay = json.loads(body)
        self.assertTrue(replay["deduplicated"])
        self.assertEqual(replay["job"]["job_id"], created["job"]["job_id"])

        db = await self._db()
        try:
            self.assertEqual(await db.available_seconds(101), BOOKLET)
            rows = await db.db.execute_fetchall("SELECT COUNT(*) FROM jobs")
            self.assertEqual(int(rows[0][0]), 1)
        finally:
            await db.close()

    async def test_cross_user_job_reads_and_cancels_are_not_found(self) -> None:
        db = await self._db()
        try:
            await db.add_credit(101, BOOKLET, note="seed")
        finally:
            await db.close()
        status, body = await self._post({"raw_text": "hello"})
        self.assertTrue(status.startswith("201"), body)
        job_id = json.loads(body)["job"]["job_id"]

        status, _ = await asyncio.to_thread(
            _call_wsgi,
            self.app,
            "GET",
            f"/api/v1/jobs/{job_id}",
            headers={"X-Telegram-Init-Data": _sign_init_data(202)},
        )
        self.assertTrue(status.startswith("404"), status)

        status, _ = await asyncio.to_thread(
            _call_wsgi,
            self.app,
            "POST",
            "/api/v1/jobs/cancel",
            headers={
                "X-Telegram-Init-Data": _sign_init_data(202),
                "Content-Type": "application/json",
            },
            body=json.dumps({"job_id": job_id}).encode(),
        )
        self.assertTrue(status.startswith("404"), status)

        db = await self._db()
        try:
            # The owner's reservation is untouched by the rejected cancel.
            self.assertEqual(await db.available_seconds(101), 0)
        finally:
            await db.close()

    async def test_owner_cancel_releases_the_reservation(self) -> None:
        db = await self._db()
        try:
            await db.add_credit(101, BOOKLET, note="seed")
        finally:
            await db.close()
        status, body = await self._post({"raw_text": "hello"})
        self.assertTrue(status.startswith("201"), body)
        job_id = json.loads(body)["job"]["job_id"]
        status, body = await asyncio.to_thread(
            _call_wsgi,
            self.app,
            "POST",
            "/api/v1/jobs/cancel",
            headers={
                "X-Telegram-Init-Data": _sign_init_data(101),
                "Content-Type": "application/json",
            },
            body=json.dumps({"job_id": job_id}).encode(),
        )
        self.assertTrue(status.startswith("200"), body)
        self.assertEqual(json.loads(body)["job"]["billing_status"], "released")
        db = await self._db()
        try:
            self.assertEqual(await db.available_seconds(101), BOOKLET)
        finally:
            await db.close()

    async def test_credit_event_feed_is_owner_scoped(self) -> None:
        db = await self._db()
        try:
            await db.add_credit(101, BOOKLET, note="seed")
            await db.add_credit(202, 111, note="bob seed")
        finally:
            await db.close()
        status, body = await asyncio.to_thread(
            _call_wsgi,
            self.app,
            "GET",
            "/api/v1/me/credits/events",
            headers={"X-Telegram-Init-Data": _sign_init_data(101)},
        )
        self.assertTrue(status.startswith("200"), body)
        events = json.loads(body)["events"]
        self.assertTrue(events)
        self.assertTrue(all(event["user_id"] == 101 for event in events))


if __name__ == "__main__":
    unittest.main()
