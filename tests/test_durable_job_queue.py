"""Comprehensive unit, integration, and concurrency tests for the durable job queue.

Covers migration ``048_durable_jobs.sql``, :mod:`gamas_bot.db_jobs`,
:mod:`gamas_bot.job_worker`, :mod:`gamas_bot.job_service`,
:meth:`gamas_bot.db_billing.BillingRepositoryMixin.ensure_submission_hold`,
lease-aware :meth:`gamas_bot.db_reporting.ReportingRepositoryMixin.recover_interrupted`,
configuration checks, and backward-compatible Telegram bot mirroring.
"""

from __future__ import annotations

import ast
import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from gamas_bot.bot import GamasBot
from gamas_bot.config import check_diagnostics
from gamas_bot.db import Database
from gamas_bot.db_core import InsufficientBalanceError, UserBannedError
from gamas_bot.db_jobs import (
    DURABLE_JOB_STATUSES,
    PRIORITY_HIGH,
    PRIORITY_LOW,
    PRIORITY_NORMAL,
    PRIORITY_URGENT,
    VALID_JOB_TRANSITIONS,
    DuplicateJobError,
    InvalidJobPayloadError,
    InvalidJobTransitionError,
    LeaseLostError,
    QueueCapacityError,
    QueueFullError,
    UserJobLimitError,
    compute_backoff_seconds,
    sanitize_safe_error,
    validate_job_transition,
)
from gamas_bot.job_service import (
    JOB_TYPE_DOCUMENT_BOOKLET,
    JOB_TYPE_MEDIA_TRANSCRIPTION,
    JOB_TYPE_PRESENTATION_BOOKLET,
    JOB_TYPE_TEXT_BOOKLET,
    JobSubmissionService,
    TextBookletProcessor,
    validate_job_payload,
)
from gamas_bot.job_worker import (
    DurableJobWorker,
    JobContext,
    JobHandlerRegistry,
    PermanentJobError,
    RetryPolicy,
    TransientJobError,
    WorkerConfig,
    classify_job_exception,
)
from gamas_bot.jobs import Job, QueueFullError as LegacyQueueFullError
from gamas_bot.llm import LLMAuthError, LLMTransientError
from gamas_bot.protocols import JobStoreProtocol
from gamas_bot.stt import STTAuthenticationError, STTTransientError

from tests.support import FakeJobEvent, make_settings

REPO_ROOT = Path(__file__).resolve().parents[1]


class _MutableClock:
    """Deterministic UTC clock for lease-expiration and backoff tests."""

    def __init__(self, start: datetime | None = None) -> None:
        self.current = start or (datetime.now(timezone.utc) - timedelta(hours=1))

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: float) -> datetime:
        self.current = self.current + timedelta(seconds=seconds)
        return self.current


class _DummyNotes:
    """Minimal notes object exposing the same ``title`` and ``to_json()`` contract."""

    def __init__(self, title: str = "جزوهٔ آزمایشی") -> None:
        self.title = title

    def to_json(self) -> str:
        return json.dumps({"title": self.title, "sections": [{"heading": "مقدمه", "body": "متن درس"}]}, ensure_ascii=False)


class TelegramDecouplingTests(unittest.TestCase):
    """Core durable queue modules must never depend on Telethon."""

    CORE_MODULES = (
        "gamas_bot/db_jobs.py",
        "gamas_bot/job_worker.py",
        "gamas_bot/job_service.py",
        "gamas_bot/booklet_output.py",
        "gamas_bot/booklet_service.py",
    )

    def test_ast_has_no_telethon_imports(self) -> None:
        for rel in self.CORE_MODULES:
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(source, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(
                            alias.name.startswith("telethon"),
                            f"{rel} imports {alias.name}",
                        )
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    self.assertFalse(
                        mod.startswith("telethon"),
                        f"{rel} imports from {mod}",
                    )

    def test_runtime_import_does_not_load_telethon(self) -> None:
        code = (
            "import sys; "
            "import gamas_bot.db_jobs, gamas_bot.job_worker, gamas_bot.job_service; "
            "loaded = [m for m in sys.modules if m == 'telethon' or m.startswith('telethon.')]; "
            "assert not loaded, f'telethon loaded: {loaded}'"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)

    def test_queue_full_error_is_unified_with_legacy_jobs(self) -> None:
        self.assertIs(QueueFullError, LegacyQueueFullError)
        err = QueueCapacityError(scope="global_queued", limit=8, current=8)
        self.assertIsInstance(err, LegacyQueueFullError)
        self.assertIn("صف پردازش پر است", str(err))


class StateMachineAndValidationTests(unittest.TestCase):
    """Explicit transition validation, error sanitization, and normalized payloads."""

    def test_transition_matrix(self) -> None:
        for src in DURABLE_JOB_STATUSES:
            allowed = VALID_JOB_TRANSITIONS[src]
            for dst in DURABLE_JOB_STATUSES:
                if dst in allowed:
                    validate_job_transition(src, dst)
                else:
                    with self.assertRaises(InvalidJobTransitionError):
                        validate_job_transition(src, dst)

    def test_sanitize_safe_error_redacts_secrets(self) -> None:
        raw = "API failed Bearer eyJhbGciOiJIUzI1NiJ9 sk-1234567890abcdef1234567890 api_key=TOPSECRET999\r\n"
        cleaned = sanitize_safe_error(raw)
        self.assertNotIn("eyJhbGciOiJIUzI1NiJ9", cleaned)
        self.assertNotIn("sk-1234567890abcdef1234567890", cleaned)
        self.assertNotIn("TOPSECRET999", cleaned)
        self.assertNotIn("\n", cleaned)
        self.assertNotIn("\r", cleaned)

    def test_compute_backoff_is_bounded_and_honors_retry_after(self) -> None:
        d1 = compute_backoff_seconds(1, base_seconds=10.0, max_seconds=60.0, factor=2.0, jitter_ratio=0.0)
        d2 = compute_backoff_seconds(2, base_seconds=10.0, max_seconds=60.0, factor=2.0, jitter_ratio=0.0)
        d5 = compute_backoff_seconds(5, base_seconds=10.0, max_seconds=60.0, factor=2.0, jitter_ratio=0.0)
        self.assertEqual(d1, 10.0)
        self.assertEqual(d2, 20.0)
        self.assertEqual(d5, 60.0)
        d_ra = compute_backoff_seconds(
            1, base_seconds=10.0, max_seconds=60.0, factor=2.0, jitter_ratio=0.0, retry_after=45.0
        )
        self.assertEqual(d_ra, 45.0)
        d_ra_cap = compute_backoff_seconds(
            1, base_seconds=10.0, max_seconds=60.0, factor=2.0, jitter_ratio=0.0, retry_after=999.0
        )
        self.assertEqual(d_ra_cap, 60.0)

    def test_payload_validators_reject_transport_objects_and_traversal(self) -> None:
        with self.assertRaises(InvalidJobPayloadError):
            validate_job_payload(JOB_TYPE_TEXT_BOOKLET, {"raw_text": "   "})
        with self.assertRaises(InvalidJobPayloadError):
            validate_job_payload(
                JOB_TYPE_TEXT_BOOKLET,
                {"storage_path": "../secret/passwd"},
            )
        with self.assertRaises(InvalidJobPayloadError):
            validate_job_payload(
                JOB_TYPE_TEXT_BOOKLET,
                {"raw_text": "hello", "external_ref": {"message": object()}},
            )
        with self.assertRaises(InvalidJobPayloadError):
            validate_job_payload(
                JOB_TYPE_MEDIA_TRANSCRIPTION,
                {"file_name": "a.mp3"},  # missing storage_path and source_ref
            )
        with self.assertRaises(InvalidJobPayloadError):
            validate_job_payload(
                JOB_TYPE_MEDIA_TRANSCRIPTION,
                {"file_name": "dir/sub/lecture.mp3", "storage_path": "uploads/lecture.mp3", "media_type": "audio"},
            )
        for unsupported in (JOB_TYPE_PRESENTATION_BOOKLET, JOB_TYPE_DOCUMENT_BOOKLET):
            with self.assertRaises(InvalidJobPayloadError):
                validate_job_payload(unsupported, {"file_name": "input.bin"})

    def test_media_transcription_handler_registration_is_rejected(self) -> None:
        async def handler(_ctx):
            return None

        with self.assertRaisesRegex(ValueError, "media_transcription"):
            JobHandlerRegistry().register("media_transcription", handler)

    async def test_media_transcription_cannot_enter_durable_queue(self) -> None:
        with self.assertRaisesRegex(InvalidJobPayloadError, "media_transcription"):
            await self.db.jobs.enqueue(
                user_id=1001,
                job_type=JOB_TYPE_MEDIA_TRANSCRIPTION,
                payload={"storage_path": "uploads/audio.wav"},
            )
        with self.assertRaisesRegex(InvalidJobPayloadError, "media_transcription"):
            await self.db.jobs.enqueue_with_submission(
                user_id=1001,
                job_type=JOB_TYPE_MEDIA_TRANSCRIPTION,
                submission_kind="audio",
                filename="audio.wav",
                payload={"storage_path": "uploads/audio.wav"},
            )

    def test_exception_classifier(self) -> None:
        self.assertTrue(classify_job_exception(TransientJobError("retry"))[0])
        self.assertFalse(classify_job_exception(PermanentJobError("stop"))[0])
        self.assertTrue(classify_job_exception(TimeoutError("t"))[0])
        self.assertTrue(classify_job_exception(ConnectionError("c"))[0])
        self.assertTrue(classify_job_exception(LLMTransientError("rate limit"))[0])
        self.assertFalse(classify_job_exception(LLMAuthError("bad key"))[0])
        # The durable web worker has no STT retry path; recognition exceptions
        # are treated as terminal internal errors, never a server ASR fallback.
        self.assertFalse(classify_job_exception(STTTransientError("503"))[0])
        self.assertFalse(classify_job_exception(STTAuthenticationError("401"))[0])
        self.assertFalse(classify_job_exception(InsufficientBalanceError(0, 600))[0])
        self.assertFalse(classify_job_exception(UserBannedError(1))[0])
        self.assertFalse(classify_job_exception(RuntimeError("bug"), retry_unknown=False)[0])
        self.assertTrue(classify_job_exception(RuntimeError("bug"), retry_unknown=True)[0])

    def test_config_validation_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = make_settings(
                db_path=Path(tmp) / "test.sqlite3",
                job_lease_seconds=30.0,
                job_heartbeat_interval_seconds=30.0,
                job_retry_base_seconds=60.0,
                job_retry_max_seconds=10.0,
            )
            diags = check_diagnostics(bad)
            errors = [d.message for d in diags if not d.advisory]
            self.assertTrue(any("JOB_HEARTBEAT_INTERVAL_SECONDS" in m for m in errors))
            self.assertTrue(any("JOB_RETRY_MAX_SECONDS" in m for m in errors))

            advisory_cfg = make_settings(
                db_path=Path(tmp) / "test.sqlite3",
                job_lease_seconds=40.0,
                job_heartbeat_interval_seconds=25.0,
                max_queued_jobs=4,
                job_max_pending_per_user=6,
            )
            advisories = [d.message for d in check_diagnostics(advisory_cfg) if d.advisory]
            self.assertTrue(any("half of JOB_LEASE_SECONDS" in m for m in advisories))
            self.assertTrue(any("JOB_MAX_PENDING_PER_USER" in m for m in advisories))


class DurableJobRepositoryAndWorkerTests(unittest.IsolatedAsyncioTestCase):
    """SQLite persistence, triggers, leases, retries, billing, backpressure, and shutdown."""

    async def asyncSetUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmpdir.name)
        self.db_path = self.tmp / "gamas.sqlite3"
        self.clock = _MutableClock()
        self.db = Database(self.db_path, clock=self.clock)
        await self.db.connect()
        await self.db.ensure_user(1001)
        await self.db.ensure_user(1002)
        await self.db.ensure_user(-5001)  # independent web user synthetic negative ID

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self.tmpdir.cleanup()

    async def test_schema_columns_protocol_and_sqlite_triggers(self) -> None:
        self.assertIsInstance(self.db.jobs, JobStoreProtocol)
        rows = list(await self.db.read_db.execute_fetchall("PRAGMA table_info(jobs)"))
        cols = {str(r[1]) for r in rows}
        required = {
            "job_id",
            "user_id",
            "job_type",
            "status",
            "payload",
            "priority",
            "attempts",
            "max_attempts",
            "available_at",
            "locked_until",
            "worker_id",
            "heartbeat_at",
            "progress",
            "error_code",
            "safe_error_message",
            "result_reference",
            "idempotency_key",
            "created_at",
            "updated_at",
            "started_at",
            "finished_at",
        }
        self.assertTrue(required.issubset(cols), f"missing columns: {required - cols}")

        # Trigger prevents inserting a job directly in 'running' or 'completed'.
        now_s = "2026-12-06T12:00:00.000000+00:00"
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.db.execute(
                "INSERT INTO jobs(job_id, user_id, job_type, source, status, payload, "
                "available_at, created_at, updated_at) "
                "VALUES ('bad-1', 1001, 'text_booklet', 'web', 'running', '{}', ?, ?, ?)",
                (now_s, now_s, now_s),
            )
            await self.db.db.commit()
        await self.db.db.rollback()

        enq = await self.db.jobs.enqueue(
            user_id=1001, job_type="text_booklet", payload={"raw_text": "hello"}
        )
        # Trigger prevents direct illegal SQL transition queued -> completed.
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.db.execute(
                "UPDATE jobs SET status = 'completed' WHERE job_id = ?",
                (enq.job.job_id,),
            )
            await self.db.db.commit()
        await self.db.db.rollback()

        # Once cancelled (terminal), trigger forbids transition back to queued or running.
        await self.db.jobs.cancel(enq.job.job_id, user_id=1001)
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.db.execute(
                "UPDATE jobs SET status = 'queued' WHERE job_id = ?",
                (enq.job.job_id,),
            )
            await self.db.db.commit()
        await self.db.db.rollback()

    async def test_jobs_survive_database_restart_and_complete(self) -> None:
        res_tg = await self.db.jobs.enqueue_with_submission(
            user_id=1001,
            job_type=JOB_TYPE_TEXT_BOOKLET,
            submission_kind="text_booklet",
            filename="lesson1.txt",
            payload={"raw_text": "درس اول فیزیک"},
            source="web",
            priority=PRIORITY_HIGH,
            idempotency_key="restart-key-1",
            pack_title="فیزیک ۱",
            pack_source_type="text",
        )
        res_web = await self.db.jobs.enqueue(
            user_id=-5001,
            job_type=JOB_TYPE_TEXT_BOOKLET,
            payload={"raw_text": "web user lesson"},
            source="web",
            priority=PRIORITY_NORMAL,
        )
        self.assertTrue(res_tg.created)
        self.assertIsNotNone(res_tg.job.submission_id)
        await self.db.close()

        # Reopen fresh Database simulating full process restart.
        self.db = Database(self.db_path, clock=self.clock)
        await self.db.connect()
        recovered = await self.db.recover_interrupted()
        self.assertEqual(recovered, 0)  # durable queued jobs are NOT wiped on restart!

        loaded = await self.db.jobs.get(res_tg.job.job_id)
        self.assertIsNotNone(loaded)
        assert loaded is not None
        self.assertEqual(loaded.status, "queued")
        self.assertEqual(loaded.priority, PRIORITY_HIGH)
        self.assertEqual(loaded.payload["raw_text"], "درس اول فیزیک")

        sub = await self.db.submission(int(res_tg.job.submission_id or 0))
        self.assertIsNotNone(sub)
        assert sub is not None
        self.assertEqual(sub.status, "pending")

        seen: list[str] = []
        registry = JobHandlerRegistry()

        async def _handle(ctx: JobContext) -> dict[str, str]:
            seen.append(ctx.job_id)
            await ctx.report_progress(50, stage="processing", message="halfway")
            return {"ok": ctx.job_id}

        registry.register(JOB_TYPE_TEXT_BOOKLET, _handle)
        worker = DurableJobWorker(
            self.db,
            registry,
            config=WorkerConfig(concurrency=1, poll_interval_seconds=0.05),
        )
        self.assertTrue(await worker.run_once())
        self.assertTrue(await worker.run_once())
        self.assertFalse(await worker.run_once())
        # Higher priority job ran first!
        self.assertEqual(seen, [res_tg.job.job_id, res_web.job.job_id])

        done_tg = await self.db.jobs.get(res_tg.job.job_id)
        assert done_tg is not None
        self.assertEqual(done_tg.status, "completed")
        self.assertEqual(done_tg.progress, 100)
        self.assertEqual(done_tg.parsed_result_reference(), {"ok": res_tg.job.job_id})
        self.assertIsNotNone(done_tg.started_at)
        self.assertIsNotNone(done_tg.finished_at)

    async def test_priority_and_per_user_fairness_scheduling(self) -> None:
        # User 1001 queues 3 normal jobs; user 1002 queues 1 normal job; user 1001 queues 1 urgent & 1 low.
        j_low = (await self.db.jobs.enqueue(user_id=1001, job_type="demo", payload={"n": "low"}, priority=PRIORITY_LOW)).job.job_id
        j_u1_a = (await self.db.jobs.enqueue(user_id=1001, job_type="demo", payload={"n": "u1a"}, priority=PRIORITY_NORMAL)).job.job_id
        j_u1_b = (await self.db.jobs.enqueue(user_id=1001, job_type="demo", payload={"n": "u1b"}, priority=PRIORITY_NORMAL)).job.job_id
        j_u2_a = (await self.db.jobs.enqueue(user_id=1002, job_type="demo", payload={"n": "u2a"}, priority=PRIORITY_NORMAL)).job.job_id
        j_urgent = (await self.db.jobs.enqueue(user_id=1001, job_type="demo", payload={"n": "urg"}, priority=PRIORITY_URGENT)).job.job_id

        c1 = await self.db.jobs.claim_next(worker_id="w1", lease_seconds=60)
        assert c1 is not None
        self.assertEqual(c1.job_id, j_urgent)  # urgent wins priority

        # Now user 1001 already has 1 running job; at NORMAL tier, user 1002 (0 running) wins over 1001's earlier j_u1_a!
        c2 = await self.db.jobs.claim_next(worker_id="w2", lease_seconds=60)
        assert c2 is not None
        self.assertEqual(c2.job_id, j_u2_a)

        # Next normal jobs for user 1001 keep FIFO order.
        c3 = await self.db.jobs.claim_next(worker_id="w3", lease_seconds=60)
        c4 = await self.db.jobs.claim_next(worker_id="w4", lease_seconds=60)
        c5 = await self.db.jobs.claim_next(worker_id="w5", lease_seconds=60)
        assert c3 and c4 and c5
        self.assertEqual([c3.job_id, c4.job_id, c5.job_id], [j_u1_a, j_u1_b, j_low])

    async def test_concurrent_multi_connection_workers_never_double_claim(self) -> None:
        total_jobs = 24
        for i in range(total_jobs):
            uid = 1001 if i % 2 == 0 else 1002
            await self.db.jobs.enqueue(user_id=uid, job_type="batch", payload={"idx": i})

        # Three independent Database connections on the same WAL file + 3 worker pools.
        db_a = Database(self.db_path)
        db_b = Database(self.db_path)
        db_c = Database(self.db_path)
        await asyncio.gather(db_a.connect(), db_b.connect(), db_c.connect())

        executed: list[str] = []
        in_flight: set[str] = set()
        overlap_detected = False

        async def _handle(ctx: JobContext) -> dict[str, int]:
            nonlocal overlap_detected
            if ctx.job_id in in_flight:
                overlap_detected = True
            in_flight.add(ctx.job_id)
            try:
                await asyncio.sleep(0.015)
                executed.append(ctx.job_id)
                return {"idx": int(ctx.payload["idx"])}
            finally:
                in_flight.discard(ctx.job_id)

        reg = JobHandlerRegistry()
        reg.register("batch", _handle)

        workers = [
            DurableJobWorker(
                conn,
                reg,
                config=WorkerConfig(
                    worker_id=f"pool-{name}",
                    concurrency=3,
                    lease_seconds=30.0,
                    heartbeat_interval_seconds=5.0,
                    poll_interval_seconds=0.02,
                    recovery_interval_seconds=10.0,
                    recover_on_start=False,
                ),
            )
            for name, conn in (("a", db_a), ("b", db_b), ("c", db_c))
        ]
        try:
            await asyncio.gather(*(w.start() for w in workers))
            await workers[0].drain(timeout=15.0)
        finally:
            await asyncio.gather(*(w.shutdown(timeout=5.0) for w in workers))
            await asyncio.gather(db_a.close(), db_b.close(), db_c.close())

        self.assertFalse(overlap_detected)
        self.assertEqual(len(executed), total_jobs)
        self.assertEqual(len(set(executed)), total_jobs)
        stats = await self.db.jobs.queue_stats()
        self.assertEqual(stats["completed"], total_jobs)
        self.assertEqual(stats["pending"], 0)
        self.assertEqual(stats["running"], 0)

    async def test_multiprocess_atomic_claiming_across_os_processes(self) -> None:
        total_jobs = 15
        for i in range(total_jobs):
            await self.db.jobs.enqueue(user_id=1001, job_type="mp", payload={"i": i})

        child_code = (
            "import asyncio, json, sys\n"
            "from pathlib import Path\n"
            "from gamas_bot.db import Database\n"
            "async def run(db_path, wid):\n"
            "    db = Database(Path(db_path))\n"
            "    await db.connect()\n"
            "    claimed = []\n"
            "    try:\n"
            "        while True:\n"
            "            job = await db.jobs.claim_next(worker_id=wid, lease_seconds=60.0)\n"
            "            if job is None:\n"
            "                break\n"
            "            claimed.append(job.job_id)\n"
            "            await db.jobs.complete(job.job_id, worker_id=wid, lease_token=job.lease_token, result_reference={'w': wid})\n"
            "    finally:\n"
            "        await db.close()\n"
            "    print(json.dumps(claimed))\n"
            "asyncio.run(run(sys.argv[1], sys.argv[2]))\n"
        )
        procs = [
            subprocess.Popen(
                [sys.executable, "-c", child_code, str(self.db_path), f"proc-{k}"],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for k in range(3)
        ]
        all_claimed: list[str] = []
        for proc in procs:
            out, err = await asyncio.to_thread(proc.communicate, 30)
            self.assertEqual(proc.returncode, 0, msg=err or out)
            all_claimed.extend(json.loads(out.strip()))

        self.assertEqual(len(all_claimed), total_jobs)
        self.assertEqual(len(set(all_claimed)), total_jobs)

    async def test_heartbeat_renews_lease_and_fencing_blocks_zombie_worker(self) -> None:
        enq = await self.db.jobs.enqueue(user_id=1001, job_type="slow", payload={})
        real_db = Database(self.db_path)
        await real_db.connect()
        heartbeats_seen: list[str] = []

        async def _slow_handler(ctx: JobContext) -> dict[str, bool]:
            # Sleep longer than lease_seconds (0.18s) while heartbeat ticks every 0.05s.
            for _ in range(5):
                await asyncio.sleep(0.06)
                rec = await real_db.jobs.get(ctx.job_id)
                assert rec is not None and rec.heartbeat_at is not None
                heartbeats_seen.append(rec.heartbeat_at)
            return {"finished": True}

        reg = JobHandlerRegistry()
        reg.register("slow", _slow_handler)
        worker = DurableJobWorker(
            real_db,
            reg,
            config=WorkerConfig(
                worker_id="hb-worker",
                concurrency=1,
                lease_seconds=0.22,
                heartbeat_interval_seconds=0.05,
                poll_interval_seconds=0.02,
                recovery_interval_seconds=0.1,
            ),
        )
        try:
            await worker.start()
            await worker.drain(timeout=5.0)
        finally:
            await worker.shutdown(timeout=5.0)
            await real_db.close()

        final = await self.db.jobs.get(enq.job.job_id)
        assert final is not None
        self.assertEqual(final.status, "completed")
        self.assertGreaterEqual(len(set(heartbeats_seen)), 2)

        # Direct fencing verification using deterministic clock.
        await self.db.jobs.enqueue(user_id=1001, job_type="fence", payload={}, max_attempts=3)
        claim_a = await self.db.jobs.claim_next(worker_id="worker-a", lease_seconds=10.0)
        assert claim_a is not None and claim_a.lease_token is not None

        # Simulate worker-a stall -> lease expires -> recovered -> worker-b claims.
        self.clock.advance(15.0)
        rec_list = await self.db.jobs.recover_expired_leases(base_backoff_seconds=0.0)
        self.assertEqual(len(rec_list), 1)
        self.assertEqual(rec_list[0].status, "retry_wait")

        claim_b = await self.db.jobs.claim_next(worker_id="worker-b", lease_seconds=60.0)
        assert claim_b is not None and claim_b.lease_token is not None
        self.assertNotEqual(claim_a.lease_token, claim_b.lease_token)

        # Every mutation from stale worker-a MUST raise LeaseLostError!
        with self.assertRaises(LeaseLostError):
            await self.db.jobs.heartbeat(claim_a.job_id, worker_id="worker-a", lease_token=claim_a.lease_token, lease_seconds=60.0)
        with self.assertRaises(LeaseLostError):
            await self.db.jobs.update_progress(claim_a.job_id, worker_id="worker-a", lease_token=claim_a.lease_token, progress=99)
        with self.assertRaises(LeaseLostError):
            await self.db.jobs.complete(claim_a.job_id, worker_id="worker-a", lease_token=claim_a.lease_token)
        with self.assertRaises(LeaseLostError):
            await self.db.jobs.schedule_retry(claim_a.job_id, worker_id="worker-a", lease_token=claim_a.lease_token, delay_seconds=5.0, error_code="timeout")
        with self.assertRaises(LeaseLostError):
            await self.db.jobs.fail(claim_a.job_id, worker_id="worker-a", lease_token=claim_a.lease_token, error_code="err")
        with self.assertRaises(LeaseLostError):
            await self.db.jobs.release_for_shutdown(claim_a.job_id, worker_id="worker-a", lease_token=claim_a.lease_token)

        # Worker-b completes cleanly without interference.
        done_b = await self.db.jobs.complete(
            claim_b.job_id, worker_id="worker-b", lease_token=claim_b.lease_token, result_reference={"owner": "b"}
        )
        self.assertEqual(done_b.status, "completed")
        self.assertEqual(done_b.parsed_result_reference(), {"owner": "b"})

    async def test_zombie_worker_task_cancelled_when_heartbeat_loses_lease(self) -> None:
        real_db = Database(self.db_path)
        await real_db.connect()
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def _hang(ctx: JobContext) -> None:
            started.set()
            try:
                await asyncio.sleep(10.0)
            except asyncio.CancelledError:
                cancelled.set()
                raise

        reg = JobHandlerRegistry()
        reg.register("hang", _hang)
        enq = await real_db.jobs.enqueue(user_id=1001, job_type="hang", payload={}, max_attempts=2)
        worker = DurableJobWorker(
            real_db,
            reg,
            config=WorkerConfig(
                worker_id="zombie-w",
                concurrency=1,
                lease_seconds=5.0,
                heartbeat_interval_seconds=0.05,
                poll_interval_seconds=0.02,
                recovery_interval_seconds=60.0,
                recover_on_start=False,
            ),
        )
        try:
            await worker.start()
            await asyncio.wait_for(started.wait(), timeout=3.0)
            # Externally expire lease & cancel job to force LeaseLostError on next heartbeat.
            await real_db.db.execute(
                "UPDATE jobs SET lease_token = 'stolen-token', worker_id = 'other-w' WHERE job_id = ?",
                (enq.job.job_id,),
            )
            await real_db.db.commit()
            await asyncio.wait_for(cancelled.wait(), timeout=3.0)
            self.assertGreaterEqual(worker.stats()["lease_lost"], 1)
        finally:
            await worker.shutdown(timeout=3.0)
            await real_db.close()

    async def test_crash_recovery_requeues_then_terminates_and_releases_hold(self) -> None:
        await self.db.add_credit(1001, 1200, note="test credit")
        res = await self.db.jobs.enqueue_with_submission(
            user_id=1001,
            job_type="media",
            submission_kind="audio",
            filename="crash.mp3",
            payload={"file_name": "crash.mp3"},
            max_attempts=2,
            pack_title="فایل تست",
        )
        sub_id = int(res.job.submission_id or 0)

        # Attempt 1 claims job, reserves billing hold, writes progress 45%, then crashes.
        c1 = await self.db.jobs.claim_next(worker_id="dead-1", lease_seconds=20.0)
        assert c1 is not None and c1.lease_token is not None
        hold_state = await self.db.ensure_submission_hold(1001, sub_id, 600)
        self.assertEqual(hold_state, "reserved")
        self.assertEqual(await self.db.available_seconds(1001), 600)
        await self.db.jobs.update_progress(c1.job_id, worker_id="dead-1", lease_token=c1.lease_token, progress=45)

        # Lease expires -> recover_expired_leases moves to retry_wait, resets progress to 0, KEEPS hold open!
        self.clock.advance(25.0)
        rec1 = await self.db.jobs.recover_expired_leases(base_backoff_seconds=5.0, backoff_factor=2.0)
        self.assertEqual(len(rec1), 1)
        self.assertEqual(rec1[0].status, "retry_wait")
        self.assertEqual(rec1[0].progress, 0)
        self.assertIsNone(rec1[0].worker_id)
        self.assertIsNone(rec1[0].lease_token)
        self.assertEqual(await self.db.available_seconds(1001), 600)  # hold still reserved!

        # Not claimable yet during backoff.
        self.assertIsNone(await self.db.jobs.claim_next(worker_id="dead-2", lease_seconds=20.0))

        # Advance past backoff -> attempt 2 claims and crashes again!
        self.clock.advance(10.0)
        c2 = await self.db.jobs.claim_next(worker_id="dead-2", lease_seconds=20.0)
        assert c2 is not None
        self.assertEqual(c2.attempts, 2)
        # Re-entering ensure_submission_hold reuses the open hold cleanly!
        self.assertEqual(await self.db.ensure_submission_hold(1001, sub_id, 600), "held")

        # Lease expires on final attempt -> terminal failed, submission failed, hold RELEASED!
        self.clock.advance(25.0)
        rec2 = await self.db.jobs.recover_expired_leases(base_backoff_seconds=5.0)
        self.assertEqual(len(rec2), 1)
        self.assertEqual(rec2[0].status, "failed")
        self.assertEqual(rec2[0].error_code, "lease_expired")
        self.assertIsNotNone(rec2[0].finished_at)

        sub = await self.db.submission(sub_id)
        assert sub is not None
        self.assertEqual(sub.status, "failed")
        self.assertEqual(await self.db.available_seconds(1001), 1200)  # hold refunded!

    async def test_recover_interrupted_preserves_durable_jobs_and_closes_legacy(self) -> None:
        await self.db.add_credit(1001, 2000, note="credits")
        # 1. Legacy unlinked submission (must be closed & refunded).
        legacy_sub = await self.db.create_submission(1001, "audio", "legacy.mp3")
        await self.db.set_submission_status(legacy_sub, "processing")
        await self.db.reserve(1001, legacy_sub, 300)

        # 2. Durable queued job submission (must stay pending).
        durable_q = await self.db.jobs.enqueue_with_submission(
            user_id=1001,
            job_type="text_booklet",
            submission_kind="text_booklet",
            filename="q.txt",
            payload={"raw_text": "queued"},
        )
        # 3. Durable running job with live lease (must stay processing + hold open).
        durable_r = await self.db.jobs.enqueue_with_submission(
            user_id=1001,
            job_type="text_booklet",
            submission_kind="text_booklet",
            filename="r.txt",
            payload={"raw_text": "running"},
        )
        assert durable_r.job.submission_id is not None
        await self.db.jobs.claim_specific(durable_r.job.job_id, worker_id="live-w", lease_seconds=120.0)
        await self.db.set_submission_status(durable_r.job.submission_id, "processing")
        await self.db.ensure_submission_hold(1001, durable_r.job.submission_id, 400)

        closed = await self.db.recover_interrupted()
        self.assertEqual(closed, 1)

        s_legacy = await self.db.submission(legacy_sub)
        s_q = await self.db.submission(int(durable_q.job.submission_id or 0))
        s_r = await self.db.submission(durable_r.job.submission_id)
        assert s_legacy and s_q and s_r
        self.assertEqual(s_legacy.status, "failed")
        self.assertEqual(s_q.status, "pending")
        self.assertEqual(s_r.status, "processing")
        # Legacy 300s hold released; live durable 400s hold preserved.
        self.assertEqual(await self.db.available_seconds(1001), 1600)

    async def test_retry_backoff_max_attempts_permanent_failure_and_progress(self) -> None:
        calls = {"flaky": 0, "always_transient": 0, "permanent": 0, "banned": 0}
        reg = JobHandlerRegistry()

        async def _flaky(ctx: JobContext) -> dict[str, int]:
            calls["flaky"] += 1
            await ctx.report_progress(40, stage="working")
            # Monotonic guard: lower value must not decrease progress.
            rec = await ctx.report_progress(15, stage="working")
            self.assertEqual(rec.progress, 40)
            if calls["flaky"] < 3:
                raise TransientJobError("temporary 503", error_code="upstream_503")
            await ctx.report_progress(85, stage="finishing")
            return {"attempts": ctx.attempt}

        async def _always_transient(ctx: JobContext) -> None:
            calls["always_transient"] += 1
            raise TransientJobError("still down", error_code="upstream_timeout")

        async def _permanent(ctx: JobContext) -> None:
            calls["permanent"] += 1
            raise PermanentJobError("bad schema", error_code="bad_schema")

        async def _banned_handler(ctx: JobContext) -> None:
            calls["banned"] += 1

        reg.register("flaky", _flaky)
        reg.register("always_transient", _always_transient)
        reg.register("permanent", _permanent)
        reg.register("banned_job", _banned_handler)

        worker = DurableJobWorker(
            self.db,
            reg,
            config=WorkerConfig(
                concurrency=1,
                retry_policy=RetryPolicy(
                    base_delay_seconds=10.0,
                    max_delay_seconds=60.0,
                    backoff_factor=2.0,
                    jitter_ratio=0.0,
                ),
            ),
        )

        # 1. Flaky job succeeds on attempt 3 with exponential backoff 10s -> 20s.
        j_flaky = (await self.db.jobs.enqueue(user_id=1001, job_type="flaky", payload={}, max_attempts=3)).job.job_id
        self.assertTrue(await worker.run_once())
        r1 = await self.db.jobs.get(j_flaky)
        assert r1 is not None
        self.assertEqual(r1.status, "retry_wait")
        self.assertEqual(r1.progress, 0)  # reset for clean next attempt
        self.assertEqual(r1.error_code, "upstream_503")
        self.assertFalse(await worker.run_once())  # still inside 10s backoff

        self.clock.advance(10.0)
        self.assertTrue(await worker.run_once())
        r2 = await self.db.jobs.get(j_flaky)
        assert r2 is not None
        self.assertEqual(r2.status, "retry_wait")
        self.clock.advance(15.0)
        self.assertFalse(await worker.run_once())  # 20s backoff not elapsed yet!
        self.clock.advance(5.0)
        self.assertTrue(await worker.run_once())
        r3 = await self.db.jobs.get(j_flaky)
        assert r3 is not None
        self.assertEqual(r3.status, "completed")
        self.assertEqual(r3.progress, 100)
        self.assertEqual(r3.parsed_result_reference(), {"attempts": 3})

        # 2. Always-transient hits max_attempts=2 and terminates as failed.
        j_fail = (await self.db.jobs.enqueue(user_id=1001, job_type="always_transient", payload={}, max_attempts=2)).job.job_id
        self.assertTrue(await worker.run_once())
        self.clock.advance(10.0)
        self.assertTrue(await worker.run_once())
        rf = await self.db.jobs.get(j_fail)
        assert rf is not None
        self.assertEqual(rf.status, "failed")
        self.assertEqual(rf.attempts, 2)
        self.assertEqual(rf.error_code, "upstream_timeout")
        self.assertFalse(await worker.run_once())

        # 3. Permanent error fails immediately on attempt 1 (no retry).
        j_perm = (await self.db.jobs.enqueue(user_id=1001, job_type="permanent", payload={}, max_attempts=5)).job.job_id
        self.assertTrue(await worker.run_once())
        rp = await self.db.jobs.get(j_perm)
        assert rp is not None
        self.assertEqual(rp.status, "failed")
        self.assertEqual(rp.attempts, 1)
        self.assertEqual(calls["permanent"], 1)

        # 4. Unknown job_type fails cleanly on attempt 1.
        j_unk = (await self.db.jobs.enqueue(user_id=1001, job_type="no_such_type", payload={}, max_attempts=3)).job.job_id
        self.assertTrue(await worker.run_once())
        ru = await self.db.jobs.get(j_unk)
        assert ru is not None
        self.assertEqual(ru.status, "failed")
        self.assertEqual(ru.error_code, "unknown_job_type")

        # 5. Banned user's already-queued job is cancelled before calling handler.
        j_ban = (await self.db.jobs.enqueue(user_id=1002, job_type="banned_job", payload={})).job.job_id
        await self.db.set_banned(1002, True)
        self.assertTrue(await worker.run_once())
        rb = await self.db.jobs.get(j_ban)
        assert rb is not None
        self.assertEqual(rb.status, "cancelled")
        self.assertEqual(rb.error_code, "user_banned")
        self.assertEqual(calls["banned"], 0)

    async def test_queue_capacity_limits_and_backpressure(self) -> None:
        svc = JobSubmissionService(
            self.db,
            max_active_per_user=2,
            max_queued_global=3,
            max_active_global=3,
            max_payload_bytes=4096,
        )
        r1 = await svc.submit_job(user_id=1001, job_type=JOB_TYPE_TEXT_BOOKLET, payload={"raw_text": "one"})
        await svc.submit_job(user_id=1001, job_type=JOB_TYPE_TEXT_BOOKLET, payload={"raw_text": "two"})
        with self.assertRaises(UserJobLimitError) as user_err:
            await svc.submit_job(user_id=1001, job_type=JOB_TYPE_TEXT_BOOKLET, payload={"raw_text": "three"})
        self.assertIsInstance(user_err.exception, QueueFullError)

        # Different user fills the 3rd global queued slot.
        await svc.submit_job(user_id=1002, job_type=JOB_TYPE_TEXT_BOOKLET, payload={"raw_text": "u2-one"})
        with self.assertRaises(QueueCapacityError) as global_err:
            await svc.submit_job(user_id=-5001, job_type=JOB_TYPE_TEXT_BOOKLET, payload={"raw_text": "u3-one"})
        self.assertIsInstance(global_err.exception, LegacyQueueFullError)

        # Cancelling frees both user and global slots immediately.
        await svc.cancel_job(r1.job.job_id, user_id=1001)
        r4 = await svc.submit_job(user_id=1001, job_type=JOB_TYPE_TEXT_BOOKLET, payload={"raw_text": "four"})
        self.assertTrue(r4.created)

        # Oversized payload rejected.
        with self.assertRaises(InvalidJobPayloadError):
            await svc.submit_job(
                user_id=-5001,
                job_type=JOB_TYPE_TEXT_BOOKLET,
                payload={"raw_text": "x" * 5000},
            )

    async def test_idempotency_deduplication_and_concurrent_race(self) -> None:
        # 10 concurrent submissions with identical idempotency_key produce exactly 1 job & 1 submission.
        results = await asyncio.gather(
            *(
                self.db.jobs.enqueue_with_submission(
                    user_id=1001,
                    job_type=JOB_TYPE_TEXT_BOOKLET,
                    submission_kind="text_booklet",
                    filename="same.txt",
                    payload={"raw_text": "same content"},
                    idempotency_key="dup-race-key",
                    max_queued_global=1,
                )
                for _ in range(10)
            )
        )
        created = [r for r in results if r.created]
        deduped = [r for r in results if r.deduplicated]
        self.assertEqual(len(created), 1)
        self.assertEqual(len(deduped), 9)
        self.assertEqual(len({r.job.job_id for r in results}), 1)
        self.assertEqual(await self.db.user_submission_count(1001), 1)

        # on_duplicate='raise' raises DuplicateJobError carrying the existing record.
        with self.assertRaises(DuplicateJobError) as ctx:
            await self.db.jobs.enqueue(
                user_id=1001,
                job_type=JOB_TYPE_TEXT_BOOKLET,
                payload={"raw_text": "same content"},
                idempotency_key="dup-race-key",
                on_duplicate="raise",
            )
        self.assertEqual(ctx.exception.existing.job_id, created[0].job.job_id)

        # Another user can use the exact same idempotency_key independently.
        other = await self.db.jobs.enqueue(
            user_id=1002,
            job_type=JOB_TYPE_TEXT_BOOKLET,
            payload={"raw_text": "other user"},
            idempotency_key="dup-race-key",
        )
        self.assertTrue(other.created)
        self.assertNotEqual(other.job.job_id, created[0].job.job_id)

        # Strict per-user idempotency: even after reaching a terminal state, replaying the
        # same idempotency_key returns the original job instead of duplicating or double-billing.
        await self.db.jobs.cancel(created[0].job.job_id, user_id=1001)
        replay = await self.db.jobs.enqueue(
            user_id=1001,
            job_type=JOB_TYPE_TEXT_BOOKLET,
            payload={"raw_text": "resubmitted"},
            idempotency_key="dup-race-key",
        )
        self.assertFalse(replay.created)
        self.assertTrue(replay.deduplicated)
        self.assertEqual(replay.job.job_id, created[0].job.job_id)

        # Using a new idempotency_key submits a fresh job normally.
        fresh = await self.db.jobs.enqueue(
            user_id=1001,
            job_type=JOB_TYPE_TEXT_BOOKLET,
            payload={"raw_text": "resubmitted"},
            idempotency_key="dup-race-key-v2",
        )
        self.assertTrue(fresh.created)
        self.assertNotEqual(fresh.job.job_id, created[0].job.job_id)

    async def test_large_text_spills_to_private_file_and_cleans_up_on_dedup_or_reject(self) -> None:
        # Admission is priced and reserved atomically (migration 049), so a
        # paying user needs the published booklet tariff on the balance.
        await self.db.add_credit(-5001, 600, note="web starter balance")
        await self.db.add_credit(1001, 600, note="telegram balance")
        inputs_dir = self.tmp / "job_inputs"
        svc = JobSubmissionService(
            self.db,
            max_queued_global=1,
            inline_text_limit_bytes=512,
            max_payload_bytes=4096,
            text_storage_dir=inputs_dir,
        )
        big_text = "متن طولانی درس دانشگاهی " * 120
        r1 = await svc.submit_text_booklet(
            user_id=-5001,
            raw_text=big_text,
            title="جزوه بزرگ",
            idempotency_key="big-1",
        )
        self.assertTrue(r1.created)
        self.assertNotIn("raw_text", r1.job.payload)
        stored = Path(r1.job.payload["storage_path"])
        self.assertTrue(stored.is_file())
        self.assertEqual(len(list(inputs_dir.glob("*.txt"))), 1)

        # Deduplicated retry deletes its temporary file cleanly.
        r_dup = await svc.submit_text_booklet(
            user_id=-5001,
            raw_text=big_text,
            title="جزوه بزرگ",
            idempotency_key="big-1",
        )
        self.assertTrue(r_dup.deduplicated)
        self.assertEqual(len(list(inputs_dir.glob("*.txt"))), 1)

        # Capacity rejection also cleans up its temporary file.
        with self.assertRaises(QueueFullError):
            await svc.submit_text_booklet(
                user_id=1001,
                raw_text=big_text,
                title="دوم",
                idempotency_key="big-2",
            )
        self.assertEqual(len(list(inputs_dir.glob("*.txt"))), 1)

    async def test_graceful_shutdown_drains_fast_job_and_requeues_slow_job(self) -> None:
        real_db = Database(self.db_path)
        await real_db.connect()
        try:
            # Part A: fast in-flight job finishes within grace period; 2nd queued job stays queued.
            fast_started = asyncio.Event()
            release_fast = asyncio.Event()

            async def _fast(ctx: JobContext) -> dict[str, bool]:
                fast_started.set()
                await release_fast.wait()
                return {"done": True}

            reg = JobHandlerRegistry()
            reg.register("fast", _fast)
            j1 = (await real_db.jobs.enqueue(user_id=1001, job_type="fast", payload={})).job.job_id
            j2 = (await real_db.jobs.enqueue(user_id=1001, job_type="fast", payload={})).job.job_id

            w1 = DurableJobWorker(
                real_db,
                reg,
                config=WorkerConfig(concurrency=1, poll_interval_seconds=0.02, shutdown_grace_seconds=3.0),
            )
            await w1.start()
            await asyncio.wait_for(fast_started.wait(), timeout=2.0)
            shut = asyncio.create_task(w1.shutdown(timeout=3.0))
            await asyncio.sleep(0.05)
            release_fast.set()
            await shut

            r1 = await real_db.jobs.get(j1)
            r2 = await real_db.jobs.get(j2)
            assert r1 and r2
            self.assertEqual(r1.status, "completed")
            self.assertEqual(r2.status, "queued")  # NOT claimed after shutdown began!

            # Part B: slow job exceeds grace period -> cancelled & released back to queued with attempt refunded.
            slow_started = asyncio.Event()
            saw_cancel_signal = False

            async def _slow(ctx: JobContext) -> dict[str, bool]:
                nonlocal saw_cancel_signal
                slow_started.set()
                try:
                    await asyncio.sleep(10.0)
                finally:
                    saw_cancel_signal = ctx.cancelled.is_set()
                return {"never": True}

            reg2 = JobHandlerRegistry()
            reg2.register("slow", _slow)
            js = (await real_db.jobs.enqueue(user_id=1001, job_type="slow", payload={}, max_attempts=2)).job.job_id
            w2 = DurableJobWorker(
                real_db,
                reg2,
                config=WorkerConfig(
                    concurrency=1,
                    job_types=("slow",),
                    poll_interval_seconds=0.02,
                    shutdown_grace_seconds=0.08,
                    requeue_on_shutdown=True,
                    refund_attempt_on_shutdown=True,
                ),
            )
            await w2.start()
            await asyncio.wait_for(slow_started.wait(), timeout=2.0)
            await w2.shutdown(timeout=0.08)

            self.assertTrue(saw_cancel_signal)
            rs = await real_db.jobs.get(js)
            assert rs is not None
            self.assertEqual(rs.status, "queued")
            self.assertEqual(rs.attempts, 0)  # refunded!
            self.assertIsNone(rs.worker_id)
            self.assertIsNone(rs.lease_token)
        finally:
            await real_db.close()

    async def test_text_booklet_processor_retry_is_billing_idempotent(self) -> None:
        await self.db.add_credit(-5001, 1000, note="web starter balance")
        settings = make_settings(db_path=self.db_path, temp_dir=self.tmp / "tmp")
        svc = JobSubmissionService.from_settings(self.db, settings)
        enq = await svc.submit_text_booklet(
            user_id=-5001,
            raw_text="مقدمه ای بر الگوریتم ها و ساختمان داده ها برای دانشجویان مهندسی.",
            title="الگوریتم ۱",
            billed_seconds=600,
            output_formats=["pdf", "docx"],
            source="web",
            idempotency_key="web-booklet-1",
            max_attempts=3,
        )
        sub_id = int(enq.job.submission_id or 0)
        from gamas_bot.notes import StructuredNotes, NoteSection
        real_notes = StructuredNotes(
            title="الگوریتم ۱", summary="مقدمهٔ الگوریتم‌ها",
            sections=(NoteSection(heading="مقدمه", paragraphs=("الگوریتم مجموعه‌ای از گام‌های دقیق برای حل مسئله است.",)),),
            key_points=("گام‌های دقیق",),
        )
        attempts = 0

        async def _fake_generate(source, _settings, _session, **kwargs):
            nonlocal attempts
            attempts += 1
            on_stage = kwargs.get("on_stage")
            if on_stage is not None:
                await on_stage("outline")
            if attempts == 1:
                raise LLMTransientError("provider 503 retry please")
            if on_stage is not None:
                await on_stage("merging")
            return real_notes

        processor = TextBookletProcessor(
            settings,
            SimpleNamespace(),  # type: ignore[arg-type]
            generate_fn=_fake_generate,
        )
        reg = JobHandlerRegistry()
        reg.register(JOB_TYPE_TEXT_BOOKLET, processor)
        worker = DurableJobWorker(
            self.db,
            reg,
            config=WorkerConfig(
                concurrency=1,
                retry_policy=RetryPolicy(base_delay_seconds=5.0, max_delay_seconds=30.0, jitter_ratio=0.0),
            ),
        )
        fake_finalized = SimpleNamespace(notes=real_notes)
        from gamas_bot.booklet_output import persist_booklet_outputs
        output_attempts = 0

        async def interrupted_output(*args, **kwargs):
            nonlocal output_attempts
            result = await persist_booklet_outputs(*args, **kwargs)
            output_attempts += 1
            if output_attempts == 1:
                # Simulate worker interruption after file persistence, before completion.
                raise TimeoutError("output worker interrupted")
            return result

        with (
            patch("gamas_bot.booklet_service.finalize", return_value=fake_finalized),
            patch("gamas_bot.booklet_output.persist_booklet_outputs", side_effect=interrupted_output),
        ):
            # Attempt 1 fails transiently AFTER reserving hold (600s).
            self.assertTrue(await worker.run_once())
            mid = await self.db.jobs.get(enq.job.job_id)
            assert mid is not None
            self.assertEqual(mid.status, "retry_wait")
            self.assertEqual(await self.db.available_seconds(-5001), 400)

            # Attempt 2 reuses the open hold (no UNIQUE error, no double reserve!) and settles ONCE.
            self.clock.advance(6.0)
            self.assertTrue(await worker.run_once())
            interrupted = await self.db.jobs.get(enq.job.job_id)
            self.assertEqual(interrupted.status, "retry_wait")
            self.assertEqual(await self.db.ensure_submission_hold(-5001, sub_id, 600), "held")
            pack = await self.db.study_packs.study_pack_get_for_submission(-5001, sub_id)
            self.assertEqual(pack["status"], "processing")
            self.clock.advance(11.0)
            self.assertTrue(await worker.run_once())

        done = await self.db.jobs.get(enq.job.job_id)
        assert done is not None
        self.assertEqual(done.status, "completed")
        self.assertEqual(done.progress, 100)
        result_ref = done.parsed_result_reference()
        self.assertEqual(result_ref["submission_id"], sub_id)
        self.assertEqual(result_ref["hold_state"], "held")
        self.assertEqual(result_ref["billed_seconds"], 600)
        self.assertEqual(await self.db.available_seconds(-5001), 400)  # debited exactly 600s once!

        # Re-checking ensure_submission_hold after settlement returns 'settled' cleanly.
        self.assertEqual(await self.db.ensure_submission_hold(-5001, sub_id, 600), "settled")
        tr = await self.db.transcription(sub_id)
        assert tr is not None
        self.assertIn("الگوریتم ۱", tr["notes_json"])
        sub = await self.db.submission(sub_id)
        assert sub is not None
        self.assertEqual(sub.status, "done")
        pack_id = result_ref["pack_id"]
        assets = await self.db.study_packs.study_pack_assets(-5001, pack_id)
        self.assertEqual({a["kind"] for a in assets}, {"pdf", "docx"})
        self.assertEqual(await self.db.study_packs.study_pack_assets(1002, pack_id), [])
        for kind in ("booklet", "docx"):
            artifact = await self.db.binary_artifact(sub_id, -5001, kind)
            self.assertTrue(artifact["content"])
            self.assertIsNone(await self.db.binary_artifact(sub_id, 1002, kind))

    async def test_unlimited_user_hold_helper(self) -> None:
        await self.db.set_unlimited(1002, True, admin_id=1)
        sub = await self.db.create_submission(1002, "text_booklet", "u.txt")
        self.assertEqual(await self.db.ensure_submission_hold(1002, sub, 600), "unlimited")

    async def test_privacy_in_snapshot_and_logs_and_pruning(self) -> None:
        secret_uid = 987654321
        await self.db.ensure_user(secret_uid)
        with self.assertLogs("gamas_bot.db.jobs", level="INFO") as logs:
            res = await self.db.jobs.enqueue(
                user_id=secret_uid,
                job_type="text_booklet",
                payload={"raw_text": "SECRET_PAYLOAD_TEXT"},
            )
            claimed = await self.db.jobs.claim_next(worker_id="priv-w", lease_seconds=60.0)
            assert claimed is not None and claimed.lease_token is not None
            snap = await self.db.jobs.active_snapshot()
            snap_json = json.dumps(snap)
            self.assertNotIn(str(secret_uid), snap_json)
            self.assertNotIn("SECRET_PAYLOAD_TEXT", snap_json)
            self.assertNotIn(claimed.lease_token, snap_json)
            await self.db.jobs.complete(
                claimed.job_id, worker_id="priv-w", lease_token=claimed.lease_token
            )
        joined = "\n".join(logs.output)
        self.assertNotIn(str(secret_uid), joined)
        self.assertNotIn("SECRET_PAYLOAD_TEXT", joined)
        self.assertNotIn(claimed.lease_token, joined)

        # Prune terminal jobs older than cutoff while preserving recent ones.
        self.clock.advance(86400.0 * 10)
        recent = await self.db.jobs.enqueue(user_id=1001, job_type="text_booklet", payload={"raw_text": "keep"})
        deleted = await self.db.jobs.prune_terminal(older_than_days=7)
        self.assertEqual(deleted, 1)
        self.assertIsNone(await self.db.jobs.get(res.job.job_id))
        self.assertIsNotNone(await self.db.jobs.get(recent.job.job_id))

    async def test_telegram_bot_mirroring_and_shutdown_preserves_web_jobs(self) -> None:
        settings = make_settings(
            db_path=self.db_path,
            temp_dir=self.tmp / "tmp",
            max_queued_jobs=4,
            max_active_jobs=1,
        )
        bot = GamasBot(settings, db=self.db)
        event = FakeJobEvent(chat_id=1001)
        bot.client = event.client
        # Persist an independent web durable job alongside the bot's Telegram queue.
        await self.db.add_credit(-5001, 600, note="web starter balance")
        web_job = await bot.job_service.submit_text_booklet(
            user_id=-5001,
            raw_text="web durable job must survive bot shutdown",
            title="Web Job",
            source="web",
        )
        # Mirror a Telegram job through the bot's admission helper without Telethon objects in payload.
        tg_sub = await self.db.create_submission(1001, "audio", "voice.ogg")
        tg_job = Job(tg_sub, 1001, "audio", "voice.ogg", message=event.message, duration_hint=42.0)
        durable_id = await bot._mirror_durable_enqueue(tg_job)
        self.assertIsNone(durable_id)
        self.assertEqual(await self.db.jobs.list_for_user(1001), [])

        # Submit into legacy queue and shut down bot: Telegram queued job cancels, web durable job survives!
        bot.queue.submit(tg_job)
        await bot.shutdown()

        # Reconnect fresh DB handle because bot.shutdown() closes self.db.
        self.db = Database(self.db_path, clock=self.clock)
        await self.db.connect()
        web_after = await self.db.jobs.get(web_job.job.job_id)
        assert web_after
        self.assertEqual(web_after.status, "queued")
        self.assertEqual(await self.db.jobs.list_for_user(1001), [])

    async def test_telegram_run_job_syncs_durable_mirror_complete_and_fail(self) -> None:
        settings = make_settings(db_path=self.db_path, temp_dir=self.tmp / "tmp")
        bot = GamasBot(settings, db=self.db)
        event_ok = FakeJobEvent(chat_id=1001)
        sub_ok = await self.db.create_submission(1001, "text", "lesson.txt")
        job_ok = Job(sub_ok, 1001, "text", "lesson.txt", message=event_ok.message, meta={"raw_text": "hello"})
        did_ok = await bot._mirror_durable_enqueue(job_ok, raw_text="hello")
        assert did_ok is not None

        async def _ok_text(job, workdir, progress) -> None:
            return None

        with patch.object(bot, "_process_raw_text", side_effect=_ok_text):
            await bot._run_job(job_ok)

        rec_ok = await self.db.jobs.get(did_ok)
        assert rec_ok is not None
        self.assertEqual(rec_ok.status, "completed")
        self.assertEqual(rec_ok.attempts, 1)
        self.assertEqual(rec_ok.parsed_result_reference()["submission_id"], sub_ok)

        event_bad = FakeJobEvent(chat_id=1001)
        sub_bad = await self.db.create_submission(1001, "text", "bad.txt")
        job_bad = Job(sub_bad, 1001, "text", "bad.txt", message=event_bad.message, meta={"raw_text": "oops"})
        did_bad = await bot._mirror_durable_enqueue(job_bad, raw_text="oops")
        assert did_bad is not None

        async def _bad_text(job, workdir, progress) -> None:
            raise ValueError("corrupt text input")

        with patch.object(bot, "_process_raw_text", side_effect=_bad_text):
            await bot._run_job(job_bad)

        rec_bad = await self.db.jobs.get(did_bad)
        assert rec_bad is not None
        self.assertEqual(rec_bad.status, "failed")
        self.assertEqual(rec_bad.attempts, 1)

    async def test_expired_lease_recovery_does_not_admit_media_transcription(self) -> None:
        with self.assertRaisesRegex(InvalidJobPayloadError, "media_transcription"):
            await self.db.jobs.enqueue_with_submission(
                user_id=1001,
                job_type="media_transcription",
                submission_kind="audio",
                filename="partial.mp3",
                payload={"file_name": "partial.mp3", "storage_path": "uploads/partial.mp3"},
                max_attempts=1,
            )
        self.assertEqual(await self.db.jobs.list_for_user(1001), [])

    async def test_transaction_retries_transient_begin_immediate_lock(self) -> None:
        original_execute = self.db.db.execute
        attempts = 0

        async def _flaky_execute(sql, parameters=()):
            nonlocal attempts
            if sql == "BEGIN IMMEDIATE" and attempts < 2:
                attempts += 1
                raise sqlite3.OperationalError("database is locked")
            return await original_execute(sql, parameters)

        with patch.object(self.db.db, "execute", side_effect=_flaky_execute):
            async with self.db._transaction():
                await self.db.db.execute("SELECT 1")
        self.assertEqual(attempts, 2)

