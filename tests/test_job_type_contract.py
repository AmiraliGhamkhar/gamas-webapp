"""One durable-job contract: application, handlers, routes and SQL triggers agree."""

from __future__ import annotations

from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from gamas.db import MIGRATIONS_DIR, Database
from gamas.db_jobs import SUPPORTED_JOB_TYPES, InvalidJobPayloadError, UnsupportedJobTypeError
from gamas.job_service import (
    PAYLOAD_VALIDATORS,
    JobSubmissionService,
    TextBookletProcessor,
    assert_handler_coverage,
    register_default_handlers,
)
from gamas.job_worker import DurableJobWorker, JobHandlerRegistry, WorkerConfig
from gamas.web.paths import known_api_path

from tests.support import make_settings

USER_ID = 6301
SUPPORTED = {
    "text_booklet", "media_transcription", "document_ingestion",
    "question_generation", "booklet_export",
}
RETIRED = ("presentation_booklet", "document_booklet")
NEW_MIGRATIONS = (
    "055_text_booklet_only_admission.sql",
    "056_media_transcription_admission.sql",
    "059_booklet_editor_questions.sql",
    "063_document_ingestion_job_type.sql",
    "064_fk_indexes.sql",  # indexes 059 tables, so it cannot run on a pre-059 schema
)


class _Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "gamas.sqlite3"

    async def _open(self) -> Database:
        db = Database(self.path)
        await db.connect()
        self.addAsyncCleanup(db.close)
        await db.ensure_user(USER_ID, "کاربر")
        return db

    async def _count(self, db: Database, table: str) -> int:
        rows = await db.read_db.execute_fetchall(f"SELECT COUNT(*) FROM {table}")
        return int(list(rows)[0][0])


class JobTypeContractTests(_Base):
    def _registry(self) -> JobHandlerRegistry:
        registry = JobHandlerRegistry()
        register_default_handlers(registry, settings=make_settings(), http_session=None)
        return registry

    def test_validators_and_handlers_cover_exactly_the_supported_types(self) -> None:
        registry = self._registry()

        self.assertEqual(SUPPORTED_JOB_TYPES, SUPPORTED)
        self.assertEqual(set(PAYLOAD_VALIDATORS), SUPPORTED_JOB_TYPES)
        self.assertEqual(set(registry.registered_types()), SUPPORTED_JOB_TYPES)
        self.assertIsInstance(registry.get("text_booklet").handler, TextBookletProcessor)

    def test_missing_handler_or_validator_is_detected(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "text_booklet"):
            assert_handler_coverage(JobHandlerRegistry())

        async def _handler(_ctx):
            return None

        unvalidated = JobHandlerRegistry()
        unvalidated.register("text_booklet", _handler)
        with self.assertRaisesRegex(RuntimeError, "text_booklet"):
            assert_handler_coverage(unvalidated)

    def test_dead_submitters_are_gone_and_media_routes_are_known(self) -> None:
        for name in ("submit_media_job", "submit_presentation_job", "submit_document_job"):
            self.assertFalse(hasattr(JobSubmissionService, name), name)
        for path in (
            "/api/v1/media/uploads",
            "/api/v1/media/transcribe",
            "/api/v1/media/info",
            "/api/v1/media/uploads/abc/commit",
            "/api/v1/media/jobs/a1/transcript",
        ):
            self.assertTrue(known_api_path(path), path)

    async def test_unsupported_types_are_rejected_before_any_sql(self) -> None:
        db = await self._open()
        service = JobSubmissionService(db)
        statements: list[str] = []
        await db.db.set_trace_callback(statements.append)

        for job_type in (*RETIRED, "", "TEXT"):
            for attempt in (
                db.jobs.enqueue(user_id=USER_ID, job_type=job_type, payload={}),
                db.jobs.enqueue_with_submission(
                    user_id=USER_ID, job_type=job_type, submission_kind="x", filename="x"
                ),
                service.submit_job(user_id=USER_ID, job_type=job_type, payload={}),
                service.submit_job(
                    user_id=USER_ID, job_type=job_type, payload={}, validate_builtin=False
                ),
            ):
                with self.assertRaises(UnsupportedJobTypeError):
                    await attempt

        await db.db.set_trace_callback(None)
        self.assertFalse([s for s in statements if s.lstrip().upper().startswith("INSERT")])
        self.assertTrue(issubclass(UnsupportedJobTypeError, InvalidJobPayloadError))

    async def test_invalid_payload_leaves_no_rows_or_hold(self) -> None:
        db = await self._open()
        await db.add_credit(USER_ID, 10_000, note="test")

        with self.assertRaises(InvalidJobPayloadError):
            await JobSubmissionService(db).submit_job(
                user_id=USER_ID, job_type="text_booklet", payload={}, create_submission=True
            )

        for table in ("jobs", "submissions", "holds"):
            self.assertEqual(await self._count(db, table), 0, table)

    async def test_text_booklet_admission_is_idempotent_and_reserves_once(self) -> None:
        db = await self._open()
        await db.add_credit(USER_ID, 10_000, note="test")
        service = JobSubmissionService(db)

        first = await service.submit_text_booklet(
            user_id=USER_ID, raw_text="متن درس", idempotency_key="k1"
        )
        again = await service.submit_text_booklet(
            user_id=USER_ID, raw_text="متن درس", idempotency_key="k1"
        )

        self.assertEqual(first.job.job_id, again.job.job_id)
        self.assertTrue(again.deduplicated)
        self.assertEqual(first.job.billing_status, "reserved")
        for table in ("jobs", "submissions", "holds"):
            self.assertEqual(await self._count(db, table), 1, table)

    async def test_triggers_accept_exactly_the_supported_types(self) -> None:
        db = await self._open()
        insert = (
            "INSERT INTO jobs(job_id, user_id, job_type, source, status, stage, payload, "
            "priority, attempts, max_attempts, available_at, progress, progress_message, "
            "created_at, updated_at) VALUES (?, ?, ?, 'web', 'queued', 'queued', '{}', 0, 0, 1, "
            "'2026-01-01', 0, '', '2026-01-01', '2026-01-01')"
        )
        accepted = set()
        for job_type in (*sorted(SUPPORTED_JOB_TYPES), *RETIRED, "anything_else"):
            try:
                await db._write(insert, (f"j-{job_type}", USER_ID, job_type))
            except sqlite3.IntegrityError as exc:
                self.assertIn("unsupported durable job type", str(exc))
            else:
                accepted.add(job_type)
        self.assertEqual(accepted, SUPPORTED_JOB_TYPES)

        for job_type in RETIRED:
            with self.assertRaises(sqlite3.IntegrityError):
                await db._write("UPDATE jobs SET job_type = ? WHERE job_id = 'j-text_booklet'", (job_type,))


class LegacyMediaJobUpgradeTests(_Base):
    async def test_queued_media_job_survives_migration_and_never_strands_credit(self) -> None:
        # Build a database as an earlier release left it: schema up to 054,
        # one admitted media job holding a reservation, its upload now gone.
        previous = self.root / "migrations"
        shutil.copytree(MIGRATIONS_DIR, previous)
        for name in NEW_MIGRATIONS:
            (previous / name).unlink()
        with patch("gamas.db.MIGRATIONS_DIR", previous):
            old = await self._open()
            await old.add_credit(USER_ID, 600, note="test")
            legacy = await old.jobs.enqueue_with_submission(
                user_id=USER_ID,
                job_type="media_transcription",
                submission_kind="media_transcription",
                filename="lecture.wav",
                payload={"upload_id": "u1", "consent_external": True},
                reserved_seconds=600,
            )
            await old.close()

        db = await self._open()  # applies 055, 056, 059, 063 and 064
        kept = await db.jobs.get(legacy.job.job_id)
        self.assertEqual((kept.status, kept.billing_status), ("queued", "reserved"))

        settings = make_settings(db_path=self.path, asr_media_dir=self.root / "media")
        registry = JobHandlerRegistry()
        register_default_handlers(registry, settings=settings, http_session=None)
        worker = DurableJobWorker(db, registry, config=WorkerConfig(concurrency=1))
        self.assertTrue(await worker.run_once())

        ended = await db.jobs.get(legacy.job.job_id)
        self.assertEqual(
            (ended.status, ended.error_code, ended.billing_status),
            ("failed", "missing_input_file", "released"),
        )
        # The released credit funds a new job.
        fresh = await JobSubmissionService(db).submit_text_booklet(user_id=USER_ID, raw_text="متن")
        self.assertEqual(fresh.job.billing_status, "reserved")

    async def test_worker_still_dispatches_text_booklet(self) -> None:
        db = await self._open()
        await db.add_credit(USER_ID, 600, note="test")
        result = await JobSubmissionService(db).submit_text_booklet(user_id=USER_ID, raw_text="متن")
        seen: list[str] = []

        async def _handler(ctx):
            seen.append(ctx.job_id)
            return {}

        registry = JobHandlerRegistry()
        registry.register("text_booklet", _handler)
        worker = DurableJobWorker(db, registry, config=WorkerConfig(concurrency=1))

        self.assertTrue(await worker.run_once())
        self.assertEqual(seen, [result.job.job_id])
        self.assertEqual((await db.jobs.get(result.job.job_id)).status, "completed")


if __name__ == "__main__":
    unittest.main()
