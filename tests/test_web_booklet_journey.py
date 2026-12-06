"""Cookie/CSRF API → real queue/worker/core boundary → files → Library download."""
import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from gamas_bot.booklet.fallback import deterministic_fallback_notes
from gamas_bot.db import Database
from gamas_bot.job_service import TextBookletProcessor, JOB_TYPE_TEXT_BOOKLET
from gamas_bot.job_worker import DurableJobWorker, JobHandlerRegistry
from gamas_bot.webapp_api import make_wsgi_app
from tests.support import make_settings
from tests.test_web_auth import Browser, RecordingSender, REG_BODY

TEXT = "الگوریتم مجموعه‌ای از گام‌های دقیق برای حل مسئله است. ترتیب گام‌ها اهمیت دارد."


class WebBookletJourneyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = make_settings(db_path=Path(self.tmp.name) / "db.sqlite", temp_dir=Path(self.tmp.name) / "tmp")
        self.app = make_wsgi_app(self.settings, otp_sender=RecordingSender())
        self.browser = Browser(self.app)
        self.browser.get("/api/v1/auth/session")
        response = self.browser.post("/api/v1/auth/register", REG_BODY)
        self.user_id = response.json["user"]["user_id"]

    def tearDown(self):
        self.tmp.cleanup()

    def database(self, action):
        async def run():
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                return await action(db)
            finally:
                await db.close()
        return asyncio.run(run())

    def fund(self):
        self.database(lambda db: db.add_credit(self.user_id, 1800, note="test credits"))

    def submit(self, **overrides):
        return self.browser.post("/api/v1/jobs", {
            "raw_text": TEXT, "title": "الگوریتم", "output_formats": ["pdf", "docx"],
            "idempotency_key": "journey", **overrides,
        })

    def test_cookie_user_full_journey_and_private_outputs(self):
        self.fund()
        created = self.submit(user_id=999, billed_seconds=0)
        self.assertEqual(created.code, 201)
        job_id = created.json["job"]["job_id"]
        self.assertEqual(created.json["job"]["reserved_seconds"], 600)
        self.assertEqual(self.submit().json["job"]["job_id"], job_id)
        stages = []

        async def work(db):
            # Offline generation collaborator: source-preserving engine fallback.
            # Real service/finalizer/renderers/persistence/billing are not mocked.
            async def generate(source, settings, session, **kwargs):
                await kwargs["on_stage"]("structuring")
                running = await db.jobs.get(job_id, user_id=self.user_id)
                stages.append((running.status, running.stage))
                return deterministic_fallback_notes(source.text, title="الگوریتم")
            registry = JobHandlerRegistry()
            registry.register(JOB_TYPE_TEXT_BOOKLET, TextBookletProcessor(
                self.settings, SimpleNamespace(), structure_transcript_fn=generate,
            ))
            await DurableJobWorker(db, registry).run_once()
        self.database(work)
        self.assertIn(("running", "structuring"), stages)
        restored = Browser(self.app)
        restored.cookies = dict(self.browser.cookies)
        result = restored.get(f"/api/v1/jobs/{job_id}")
        job = result.json["job"]
        self.assertEqual(job["status"], "completed")
        self.assertIsNotNone(job["started_at"])
        self.assertIsNotNone(job["finished_at"])
        self.assertNotIn("raw_text", job)
        pack_id = job["result_reference"]["pack_id"]
        packs = restored.get("/api/v1/library").json["packs"]
        self.assertIn(pack_id, [p["pack_id"] for p in packs])
        pack = restored.get(f"/api/v1/library/{pack_id}").json
        self.assertEqual(pack["pack"]["status"], "ready")
        self.assertEqual({a["kind"] for a in pack["assets"]}, {"pdf", "docx"})
        other = Browser(self.app)
        other.get("/api/v1/auth/session")
        other.post("/api/v1/auth/register", {**REG_BODY, "email": "other@example.com"})
        for path in (f"/api/v1/jobs/{job_id}", f"/api/v1/library/{pack_id}"):
            self.assertEqual(other.get(path).code, 404)
        for action in ("cancel", "retry"):
            self.assertEqual(other.post(f"/api/v1/jobs/{job_id}/{action}").code, 404)
        self.assertEqual(other.get("/api/v1/jobs").json["jobs"], [])
        for asset in pack["assets"]:
            path = f"/api/v1/library/{pack_id}/download/{asset['asset_id']}"
            download = restored.get(path)
            self.assertEqual(download.code, 200)
            self.assertTrue(download.body)
            self.assertEqual(other.get(path).code, 404)
        self.assertEqual(self.browser.post(f"/api/v1/jobs/{job_id}/retry").code, 409)

    def test_validation_credit_csrf_and_cancel(self):
        self.assertEqual(self.submit().code, 402)
        self.assertEqual(self.submit(raw_text="a" * 1_048_577).code, 413)
        self.fund()
        for bad in ({"raw_text": ""}, {"title": {}}, {"language": "invalid"},
                    {"output_formats": []}, {"output_formats": ["html"]},
                    {"idempotency_key": "x" * 300}, {"idempotency_key": " retry:forged"},
                    {"raw_text": "\ud800"}):
            self.assertEqual(self.submit(**bad).code, 400)
        self.assertEqual(self.browser.post("/api/v1/jobs", {"raw_text": TEXT}, with_csrf=False).code, 403)
        self.assertEqual(Browser(self.app).get("/api/v1/jobs").code, 401)
        job_id = self.submit().json["job"]["job_id"]
        cancelled = self.browser.post(f"/api/v1/jobs/{job_id}/cancel")
        self.assertEqual(cancelled.json["job"]["status"], "cancelled")
        self.assertEqual(self.browser.post(f"/api/v1/jobs/{job_id}/retry").code, 409)
        self.assertEqual(self.database(lambda db: db.available_seconds(self.user_id)), 1800)

    def test_queue_capacity_and_duplicate_when_full(self):
        self.fund()
        self.app = make_wsgi_app(replace(self.settings, max_queued_jobs=1), otp_sender=RecordingSender())
        self.browser.app = self.app
        first = self.submit()
        self.assertEqual(first.code, 201)
        self.assertEqual(self.submit().code, 200)
        full = self.submit(idempotency_key="another")
        self.assertEqual(full.code, 429)
        self.assertEqual(full.json["error"], "queue_capacity")

    def test_large_transcript_is_stored_privately_not_in_queue_json(self):
        self.fund()
        text = TEXT * 2000
        created = self.submit(raw_text=text)
        self.assertEqual(created.code, 201)
        record = self.database(lambda db: db.jobs.get(created.json["job"]["job_id"]))
        self.assertNotIn("raw_text", record.payload)
        path = Path(record.payload["storage_path"])
        self.assertEqual(path.read_text(encoding="utf-8"), text)
        if os.name != "nt":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(str(path), json.dumps(created.json))

    def test_failed_transient_manual_retry_is_new_idempotent_admission(self):
        self.fund()
        job_id = self.submit().json["job"]["job_id"]
        async def fail(db):
            job = await db.jobs.claim_next(worker_id="test-worker", lease_seconds=60)
            await db.jobs.fail(job.job_id, worker_id="test-worker", lease_token=job.lease_token,
                                      error_code="timeout", safe_error_message="زمان پردازش پایان یافت", close_submission=True)
        self.database(fail)
        failed = self.browser.get(f"/api/v1/jobs/{job_id}").json["job"]
        self.assertTrue(failed["can_retry"])
        first = self.browser.post(f"/api/v1/jobs/{job_id}/retry")
        self.assertEqual(first.code, 201)
        second = self.browser.post(f"/api/v1/jobs/{job_id}/retry")
        self.assertEqual(second.code, 200)
        self.assertEqual(first.json["job"]["job_id"], second.json["job"]["job_id"])
        self.assertNotEqual(first.json["job"]["job_id"], job_id)
        self.assertEqual(self.database(lambda db: db.available_seconds(self.user_id)), 1200)
