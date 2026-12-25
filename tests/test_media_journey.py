"""Cookie/CSRF API → upload → durable worker → booklet → Library download.

Real routes, SQLite, private storage, PyAV audio preparation, billing and
renderers. Only the speech providers and the LLM are fakes: no network, no
model files, no credentials.
"""

from __future__ import annotations

import asyncio
import io
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from gamas.asr import jobs as asr_jobs
from gamas.asr.errors import AmbiguousOutcomeError, AsrError, TranscriptionFailedError
from gamas.asr.local import MODEL, RUNTIMES, VAD, LocalSlot
from gamas.asr.models import Word, transcript_from_words
from gamas.booklet.fallback import deterministic_fallback_notes
from gamas.db import Database
from gamas.job_service import JOB_TYPE_MEDIA_TRANSCRIPTION, validate_media_transcription_payload
from gamas.job_worker import DurableJobWorker, JobHandlerRegistry
from gamas.webapp_api import make_wsgi_app
from tests.support import make_settings, wav_bytes
from tests.test_web_auth import REG_BODY, Browser, RecordingSender, _Response

SPOKEN = "الگوریتم مجموعه‌ای از گام‌های دقیق برای حل مسئله است. ترتیب گام‌ها اهمیت دارد."
CHUNK = 1024 * 1024
AUDIO = wav_bytes(40.0)  # two chunks


class FakeProvider:
    def __init__(self, error: AsrError | None = None) -> None:
        self.calls = 0
        self.error = error

    async def transcribe(self, audio_path, **kwargs):
        self.calls += 1
        assert audio_path.is_file()
        if self.error:
            raise self.error
        words = [Word(text=word) for word in SPOKEN.split()]
        return SimpleNamespace(
            transcript=transcript_from_words(words, language="fa"),
            external_job_id=None,
            final_cost_cents=None,
        )


class MediaJourneyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        models = root / "models"
        for name in (*RUNTIMES, MODEL, VAD):  # presence only; inference is faked
            (models / name).parent.mkdir(parents=True, exist_ok=True)
            (models / name).write_bytes(b"x")
        self.settings = make_settings(
            db_path=root / "db.sqlite",
            temp_dir=root / "tmp",
            asr_media_dir=root / "media",
            asr_min_free_bytes=0,
            asr_chunk_size_bytes=CHUNK,
            asr_providers=("tinyasr", "deepgram"),
            tinyasr_enabled=True,
            tinyasr_model_dir=models,
            deepgram_enabled=True,
            deepgram_api_key="test-key-not-real",
            asr_allow_external_transfer=True,
        )
        self.local = FakeProvider()
        self.external = FakeProvider()
        self.app = make_wsgi_app(self.settings, otp_sender=RecordingSender())
        self.browser, self.user_id = self.register(REG_BODY["email"])
        self.fund(self.user_id)

    # -- helpers ---------------------------------------------------------
    def register(self, email):
        browser = Browser(self.app)
        browser.get("/api/v1/auth/session")
        response = browser.post("/api/v1/auth/register", {**REG_BODY, "email": email})
        return browser, response.json["user"]["user_id"]

    def database(self, action):
        async def run():
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                return await action(db)
            finally:
                await db.close()

        return asyncio.run(run())

    def fund(self, user_id, seconds=1800):
        self.database(lambda db: db.add_credit(user_id, seconds, note="test"))

    def balance(self):
        return self.database(lambda db: db.available_seconds(self.user_id))

    def reconfigure(self, **changes):
        self.settings = replace(self.settings, **changes)
        self.app = make_wsgi_app(self.settings, otp_sender=RecordingSender())
        self.browser.app = self.app

    def put(self, upload_id, index, data, *, browser=None, csrf=True):
        browser = browser or self.browser
        status = []
        environ = {
            "REQUEST_METHOD": "PUT",
            "PATH_INFO": f"/api/v1/media/uploads/{upload_id}/chunks/{index}",
            "QUERY_STRING": "",
            "CONTENT_LENGTH": str(len(data)),
            "CONTENT_TYPE": "application/octet-stream",
            "wsgi.input": io.BytesIO(data),
            "wsgi.url_scheme": "http",
            "HTTP_COOKIE": "; ".join(f"{k}={v}" for k, v in browser.cookies.items()),
        }
        if csrf:
            environ["HTTP_X_CSRF_TOKEN"] = browser.csrf
        body = b"".join(self.app(environ, lambda s, h, e=None: status.append((s, h))))
        return _Response(status[0][0], status[0][1], body)

    def create(self, data=AUDIO, filename="lecture.wav", **overrides):
        return self.browser.post("/api/v1/media/uploads", {
            "filename": filename, "mime_type": "audio/wav", "total_bytes": len(data), **overrides,
        })

    def upload(self, data=AUDIO):
        created = self.create(data)
        self.assertEqual(created.code, 201, created.body)
        upload_id = created.json["upload_id"]
        for index in range(created.json["chunk_count"]):
            self.assertEqual(self.put(upload_id, index, data[index * CHUNK:(index + 1) * CHUNK]).code, 200)
        committed = self.browser.post(f"/api/v1/media/uploads/{upload_id}/commit", {})
        self.assertEqual(committed.code, 200, committed.body)
        return upload_id

    def transcribe(self, upload_id, **overrides):
        return self.browser.post("/api/v1/media/transcribe", {
            "upload_id": upload_id, "title": "الگوریتم", "language": "fa",
            "output_formats": ["pdf", "docx"], **overrides,
        })

    def submit(self, **overrides):
        response = self.transcribe(self.upload(), **overrides)
        self.assertEqual(response.code, 200, response.body)
        return response.json["job"]["job_id"]

    def work(self, *, notes_error=None, release=None):
        async def run(db):
            async def generate(source, settings, session, **kwargs):
                if notes_error:
                    raise notes_error
                return deterministic_fallback_notes(source.text, title="الگوریتم")

            registry = JobHandlerRegistry()
            registry.register(
                JOB_TYPE_MEDIA_TRANSCRIPTION,
                asr_jobs.MediaTranscriptionProcessor(
                    self.settings, SimpleNamespace(), structure_transcript_fn=generate,
                    adapters={"tinyasr": self.local, "deepgram": self.external},
                ),
                validator=validate_media_transcription_payload,
            )
            if release:
                asyncio.get_running_loop().call_later(0.5, release)
            await DurableJobWorker(db, registry).run_once()

        self.database(run)

    def job(self, job_id):
        return self.browser.get(f"/api/v1/jobs/{job_id}").json["job"]

    # -- the journey -----------------------------------------------------
    def test_audio_to_booklet_to_library_downloads(self):
        info = self.browser.get("/api/v1/media/info").json
        self.assertTrue(info["local_available"])
        self.assertNotIn("deepgram", str(info))
        created = self.create()
        self.assertEqual((created.code, created.json["chunk_count"]), (201, 2))
        upload_id = created.json["upload_id"]
        self.assertEqual(self.put(upload_id, 0, AUDIO[:CHUNK]).code, 200)
        self.assertEqual(self.put(upload_id, 0, AUDIO[:CHUNK]).code, 200)  # lost response
        self.assertEqual(self.put(upload_id, 1, AUDIO[CHUNK:]).json["received_bytes"], len(AUDIO))
        for _ in range(2):  # commit is replay-safe
            self.assertEqual(self.browser.post(f"/api/v1/media/uploads/{upload_id}/commit", {}).code, 200)
        first = self.transcribe(upload_id)
        self.assertEqual(first.code, 200, first.body)
        job_id = first.json["job"]["job_id"]
        self.assertEqual(first.json["job"]["reserved_seconds"], 600)
        again = self.transcribe(upload_id)
        self.assertEqual((again.json["job"]["job_id"], again.json["deduplicated"]), (job_id, True))
        transcript = f"/api/v1/media/jobs/{job_id}/transcript"
        self.assertEqual(self.browser.get(transcript).code, 404)

        self.work()

        job = self.job(job_id)
        self.assertEqual(job["status"], "completed", job)
        self.assertEqual((self.local.calls, self.external.calls), (1, 0))
        self.assertEqual(self.browser.get(transcript).json["text"], SPOKEN)
        pack_id = job["result_reference"]["pack_id"]
        pack = self.browser.get(f"/api/v1/library/{pack_id}").json
        self.assertEqual(pack["pack"]["status"], "ready")
        self.assertEqual({a["kind"] for a in pack["assets"]}, {"pdf", "docx"})
        for asset in pack["assets"]:
            download = self.browser.get(f"/api/v1/library/{pack_id}/download/{asset['asset_id']}")
            self.assertEqual(download.code, 200)
            self.assertTrue(download.body)
        self.assertEqual(len(self.browser.get("/api/v1/library").json["packs"]), 1)
        self.assertEqual(self.balance(), 1200)

    def test_english_speech_still_produces_a_persian_booklet(self):
        job_id = self.submit(language="en")
        self.work()
        self.assertEqual(self.job(job_id)["status"], "completed", self.job(job_id))

    # -- upload validation -----------------------------------------------
    def test_session_and_chunk_validation(self):
        self.assertEqual(self.create(filename="notes.exe").json["error"], "unsupported_media_type")
        self.assertEqual(
            self.create(total_bytes=self.settings.asr_max_file_size_bytes + 1).json["error"],
            "file_too_large",
        )
        self.assertEqual(self.create(total_bytes="12").code, 400)
        upload_id = self.create().json["upload_id"]
        self.assertEqual(self.put(upload_id, 0, b"short").json["error"], "invalid_chunk")
        self.assertEqual(self.put(upload_id, 9, AUDIO[:CHUNK]).json["error"], "invalid_chunk")
        self.assertEqual(self.put(upload_id, 0, AUDIO[:CHUNK], csrf=False).code, 403)
        self.put(upload_id, 0, AUDIO[:CHUNK])
        incomplete = self.browser.post(f"/api/v1/media/uploads/{upload_id}/commit", {})
        self.assertEqual(incomplete.code, 400)
        self.assertEqual(self.transcribe(upload_id).json["error"], "upload_not_committed")
        self.assertEqual(Browser(self.app).get("/api/v1/media/info").code, 401)

    def test_a_file_that_is_not_media_is_rejected_at_commit(self):
        junk = b"not audio at all" * 100
        upload_id = self.create(junk).json["upload_id"]
        self.put(upload_id, 0, junk)
        response = self.browser.post(f"/api/v1/media/uploads/{upload_id}/commit", {})
        self.assertEqual((response.code, response.json["error"]), (400, "unreadable_media"))
        self.assertEqual(list((self.settings.asr_media_dir / "committed").rglob("*.wav")), [])

    def test_insufficient_credit_is_refused_before_upload(self):
        other, _ = self.register("poor@example.com")
        self.browser = other
        response = self.create()
        self.assertEqual(response.code, 402, response.body)

    def test_unsubmitted_uploads_are_capped(self):
        first, second, third = (self.create().json["upload_id"] for _ in range(3))
        self.assertEqual(self.put(first, 0, AUDIO[:CHUNK]).code, 409)
        self.assertEqual(self.put(second, 0, AUDIO[:CHUNK]).code, 200)
        self.assertEqual(self.put(third, 0, AUDIO[:CHUNK]).code, 200)

    def test_another_user_cannot_touch_the_upload_job_or_transcript(self):
        upload_id = self.upload()
        owner = self.browser
        self.browser, _ = self.register("other@example.com")
        self.fund(self.database(lambda db: _last_user(db)))
        self.assertEqual(self.put(upload_id, 0, AUDIO[:CHUNK]).code, 404)
        for action in ("commit", "abandon"):
            self.assertEqual(self.browser.post(f"/api/v1/media/uploads/{upload_id}/{action}", {}).code, 404)
        self.assertEqual(self.transcribe(upload_id).code, 404)
        other, self.browser = self.browser, owner
        job_id = self.transcribe(upload_id).json["job"]["job_id"]
        self.work()
        self.assertEqual(other.get(f"/api/v1/media/jobs/{job_id}/transcript").code, 404)
        self.assertEqual(other.get(f"/api/v1/jobs/{job_id}").code, 404)

    def test_submitted_upload_cannot_be_abandoned(self):
        upload_id = self.upload()
        self.transcribe(upload_id)
        response = self.browser.post(f"/api/v1/media/uploads/{upload_id}/abandon", {})
        self.assertEqual(response.code, 409)

    def test_queue_capacity(self):
        self.reconfigure(max_queued_jobs=1)
        self.submit()
        full = self.transcribe(self.upload())
        self.assertEqual((full.code, full.json["error"]), (429, "queue_capacity"))
        self.assertEqual(self.balance(), 1200)

    # -- consent and provider policy -------------------------------------
    def test_external_only_requires_an_explicit_boolean_consent(self):
        self.reconfigure(tinyasr_enabled=False, asr_providers=("deepgram",))
        upload_id = self.upload()
        for consent in ({}, {"external_consent": "true"}, {"external_consent": False}):
            self.assertEqual(self.transcribe(upload_id, **consent).json["error"], "consent_required")
        self.assertEqual(self.balance(), 1800)
        response = self.transcribe(upload_id, external_consent=True)
        self.work()
        self.assertEqual(self.job(response.json["job"]["job_id"])["status"], "completed")
        self.assertEqual((self.local.calls, self.external.calls), (0, 1))

    def test_nothing_configured_is_reported_before_upload(self):
        self.reconfigure(tinyasr_enabled=False, asr_providers=())
        info = self.browser.get("/api/v1/media/info").json
        # Documents need no recognition, so the upload area itself stays open.
        self.assertEqual((info["available"], info["media_available"]), (True, False))
        response = self.create()
        self.assertEqual((response.code, response.json["error"]), (503, "provider_not_configured"))

    def test_consent_does_not_move_media_off_the_host_while_local_is_free(self):
        job_id = self.submit(external_consent=True)
        self.work()
        self.assertEqual(self.job(job_id)["status"], "completed")
        self.assertEqual((self.local.calls, self.external.calls), (1, 0))

    def test_busy_local_model_uses_the_external_provider_with_consent(self):
        job_id = self.submit(external_consent=True)
        slot = LocalSlot(self.settings.asr_media_dir)
        self.assertTrue(slot.try_acquire())
        self.addCleanup(slot.release)
        self.work()
        self.assertEqual(self.job(job_id)["status"], "completed")
        self.assertEqual((self.local.calls, self.external.calls), (0, 1))

    def test_busy_local_model_without_consent_waits(self):
        job_id = self.submit()
        slot = LocalSlot(self.settings.asr_media_dir)
        self.assertTrue(slot.try_acquire())
        self.addCleanup(slot.release)
        with patch.object(asr_jobs, "_SLOT_POLL_SECONDS", 0.05):
            self.work(release=slot.release)
        self.assertEqual(self.job(job_id)["status"], "completed")
        self.assertEqual((self.local.calls, self.external.calls), (1, 0))

    def test_local_failure_falls_back_only_with_consent(self):
        self.local.error = AsrError("boom", transient=False, error_code="transcription_failed")
        refused = self.submit()
        self.work()
        job = self.job(refused)
        self.assertEqual((job["status"], self.external.calls), ("failed", 0))
        self.assertEqual(self.balance(), 1800)  # reservation released
        accepted = self.submit(external_consent=True)
        self.work()
        self.assertEqual(self.job(accepted)["status"], "completed")
        self.assertEqual(self.external.calls, 1)

    def test_ambiguous_external_outcome_is_never_resubmitted(self):
        self.reconfigure(tinyasr_enabled=False, asr_providers=("deepgram",))
        self.external.error = AmbiguousOutcomeError("deepgram")
        job_id = self.submit(external_consent=True)
        self.work()
        self.assertEqual(self.job(job_id)["status"], "failed")
        self.assertEqual(self.external.calls, 1)

    def test_transient_provider_failure_retries_and_stays_safe(self):
        self.local.error = AsrError(
            "upstream secret detail", error_code="http_transport", safe_message="خطای موقت."
        )
        job_id = self.submit()
        self.work()
        job = self.job(job_id)
        self.assertEqual((job["status"], job["safe_error_message"]), ("retry_wait", "خطای موقت."))
        self.assertNotIn("secret", str(job))

    def test_permanent_failure_releases_credit_and_is_not_retryable(self):
        self.local.error = TranscriptionFailedError("no", safe_message="ناموفق.")
        job_id = self.submit()
        self.work()
        self.assertFalse(self.job(job_id)["can_retry"])
        self.assertEqual(self.balance(), 1800)

    def test_manual_retry_after_booklet_failure(self):
        job_id = self.submit()

        async def fail(db):
            job = await db.jobs.claim_next(worker_id="w", lease_seconds=60)
            await db.jobs.fail(job.job_id, worker_id="w", lease_token=job.lease_token,
                               error_code="timeout", safe_error_message="زمان تمام شد",
                               close_submission=True)

        self.database(fail)
        self.assertTrue(self.job(job_id)["can_retry"])
        retried = self.browser.post(f"/api/v1/jobs/{job_id}/retry")
        self.assertEqual(retried.code, 201, retried.body)
        new_id = retried.json["job"]["job_id"]
        self.work()
        self.assertEqual(self.job(new_id)["status"], "completed", self.job(new_id))
        self.assertEqual(self.balance(), 1200)

    def test_stored_transcript_is_reused_by_a_later_attempt(self):
        job_id = self.submit()
        self.work(notes_error=ConnectionError("llm down"))
        self.assertEqual(self.job(job_id)["status"], "retry_wait")
        self.database(lambda db: db.jobs._core._write(
            "UPDATE jobs SET available_at = '2000-01-01T00:00:00+00:00' WHERE job_id = ?", (job_id,)
        ))
        self.work()
        self.assertEqual(self.job(job_id)["status"], "completed", self.job(job_id))
        self.assertEqual(self.local.calls, 1)


async def _last_user(db):
    cursor = await db.db.execute("SELECT MAX(telegram_id) FROM users")
    return (await cursor.fetchone())[0]


if __name__ == "__main__":
    unittest.main()
