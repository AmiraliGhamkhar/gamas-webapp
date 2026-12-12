"""Regressions for the large-audio hardening pass (audit findings F-1 … F-10).

Each test here pins one failure mode of a long lecture (hours of audio, a
booklet far larger than one note request, a multi-gigabyte upload) that the
default-size test suite never reaches:

* F-1 — the compile and repair passes silently skipped a booklet larger than
  one request, so a 3-hour lecture lost the editorial pass entirely;
* F-2 — the text fallback needed ≤ 40 pages, so a 3-hour lecture could not be
  delivered as text at all.

The provider is a scripted session: map answers are fixtures, and a compile or
repair answer echoes the booklet it was sent, so the acceptance gates are
exercised on honest content instead of on hand-written shapes.
"""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from gamas import config, maintenance, notes as notes_module
from gamas.db import Database, iso, utc_now
from gamas.notes import NoteSection, structure_transcript
from tests.support import make_settings

class _FakeResponse:
    def __init__(self, status, payload):
        self.status = status
        self.headers = {}
        self._payload = payload

    async def read(self):
        return json.dumps(self._payload).encode()

    async def json(self, content_type=None):
        return self._payload


class _AsyncCM:
    def __init__(self, value):
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, *_exc):
        return False


class EchoSession:
    """Scripted map answers and no-op editorial proposals."""

    def __init__(self, map_answers):
        # Concurrent maps may arrive in a different order after SQLite quota
        # acquisition. Bind each answer to the requested part, not arrival
        # order, so compile/no-compile runs receive the same synthetic content.
        self.map_answers = dict(enumerate(map_answers, start=1))
        self.calls: list[str] = []

    def post(self, url, **kwargs):
        user = kwargs["json"]["messages"][1]["content"]
        self.calls.append(user)
        if user.startswith('{"level":'):
            content = "{}"  # well-formed synthesis with no edits
        else:
            position = re.search(r"\(بخش (\d+) از \d+\):", user)
            index = int(position.group(1)) if position else 1
            content = self.map_answers.pop(index)
        return _AsyncCM(_FakeResponse(200, {
            "choices": [{"message": {"content": content}, "finish_reason": "stop"}]
        }))


def big_notes_json(title: str) -> str:
    """A valid map answer with several sections, large enough to matter."""
    title = title.translate(str.maketrans("0123456789", "abcdefghij"))
    payload = {
        "title": title,
        "summary": f"خلاصهٔ نسبتاً طولانی برای بخش {title} از درس.",
        "sections": [
            {
                "heading": f"بخش {number} از {title}",
                "paragraphs": [
                    f"پاراگراف {paragraph} از بخش {number} با توضیح کامل و محتوای آموزشی یکتای {title}."
                    for paragraph in ("اول", "دوم")
                ],
                "bullets": [f"نکتهٔ مهم بخش {number} از {title}"],
            }
            for number in ("اول", "دوم", "سوم")
        ],
        "key_points": ["نکتهٔ کلیدی"],
    }
    return json.dumps(payload, ensure_ascii=False)


def long_lecture_document(topics: int) -> str:
    return "\n\n".join(
        f"موضوع {index}: " + "جمله‌های بسیار زیاد برای پر کردن حجم. " * 20
        for index in range(topics)
    )


class GroupedCompileTests(unittest.IsolatedAsyncioTestCase):
    """F-1a: a merged booklet over the compile budget is compiled in groups."""

    async def merged_sections(self, document: str, chunks: int) -> tuple[NoteSection, ...]:
        """The deterministic merge's complete section content (no compile pass)."""
        settings = make_settings(avalai_api_key="avalai-test-key", note_chunk_chars=400, note_compile=False)
        session = EchoSession([big_notes_json(f"جزوهٔ {i}") for i in range(chunks)])
        baseline = await structure_transcript(document, settings, session)
        self.assertFalse(any(call.startswith('{"level":') for call in session.calls))
        return baseline.sections

    async def test_a_booklet_above_the_budget_is_compiled_in_whole_section_groups(self):
        from gamas.transcript import split_transcript

        settings = make_settings(avalai_api_key="avalai-test-key", note_chunk_chars=400, note_compile=True)
        document = long_lecture_document(6)
        chunks = split_transcript(document, 400)
        self.assertGreater(len(chunks), 1)
        expected = await self.merged_sections(document, len(chunks))
        budget = 9000
        session = EchoSession([big_notes_json(f"جزوهٔ {i}") for i in range(len(chunks))])

        with mock.patch.object(notes_module, "COMPILE_HARD_MAX_CHARS", budget):
            notes = await structure_transcript(document, settings, session)

        requests = [call for call in session.calls if call.startswith('{"level":')]
        for request in requests:
            self.assertLessEqual(len(request), budget)
        levels = [json.loads(request)["level"] for request in requests]
        self.assertGreater(levels.count("topic_group"), 1)
        self.assertIn("chapter", levels)
        self.assertEqual(levels[-1], "final")
        # Every merged section survives: grouping never drops or splits one.
        self.assertEqual(len(notes.sections), len(expected))
        self.assertEqual(notes.sections, expected)

    async def test_a_section_that_cannot_fit_alone_is_delivered_verbatim_with_a_warning(self):
        from gamas.transcript import split_transcript

        settings = make_settings(avalai_api_key="avalai-test-key", note_chunk_chars=400, note_compile=True)
        document = long_lecture_document(4)
        chunks = split_transcript(document, 400)
        expected = await self.merged_sections(document, len(chunks))
        session = EchoSession([big_notes_json(f"جزوهٔ {i}") for i in range(len(chunks))])

        with mock.patch.object(notes_module, "COMPILE_HARD_MAX_CHARS", 20):
            with self.assertLogs("gamas.booklet_synthesis", level="INFO") as logs:
                notes = await structure_transcript(document, settings, session)

        self.assertFalse(any(call.startswith('{"level":') for call in session.calls))
        self.assertEqual(len(notes.sections), len(expected))
        self.assertEqual(notes.sections, expected)
        self.assertTrue(
            any("kept input" in line and "capacity" in line for line in logs.output),
            logs.output,
        )









class MediaTimeoutAdvisoryTests(unittest.TestCase):
    """F-9: a media deadline too short for a multi-hour lecture is reported."""

    def test_a_short_media_timeout_is_reported(self):
        problems = config.check(
            make_settings(media_timeout=300.0, presentation_max_total_duration=21_600.0)
        )
        self.assertTrue(
            any("MEDIA_TIMEOUT" in problem for problem in problems), problems
        )

    def test_the_shipped_default_media_timeout_is_accepted(self):
        problems = config.check(
            make_settings(media_timeout=3_600.0, presentation_max_total_duration=21_600.0)
        )
        self.assertFalse(
            any("MEDIA_TIMEOUT" in problem for problem in problems), problems
        )


class TranscriptRetentionTests(unittest.IsolatedAsyncioTestCase):
    """F-10: finished transcripts expire; in-flight ones are never touched."""

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.settings = make_settings(
            db_path=root / "retention.db",
            temp_dir=root / "tmp",
            receipt_dir=root / "receipts",
            transcript_retention_days=30,
        )
        self.settings.temp_dir.mkdir(parents=True, exist_ok=True)
        self.db = Database(self.settings.db_path)
        await self.db.connect()
        self.user_id = 505
        await self.db.ensure_user(self.user_id)

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def transcript(self, *, status: str, age_days: int) -> int:
        submission = await self.db.create_submission(self.user_id, "audio", "a.wav")
        await self.db.save_transcription(submission, "engine", "متن", "{}")
        await self.db.set_submission_status(submission, status)
        await self.db._write(
            "UPDATE transcriptions SET created_at = ? WHERE submission_id = ?",
            (iso(utc_now() - timedelta(days=age_days)), submission),
        )
        return submission

    async def test_expired_finished_transcripts_are_deleted_and_audited(self):
        old_done = await self.transcript(status="done", age_days=40)
        old_failed = await self.transcript(status="failed", age_days=40)
        # ``partial`` is terminal too: the booklet failed after the raw
        # transcript was delivered, so its retained text expires as well.
        old_partial = await self.transcript(status="partial", age_days=40)
        in_flight = await self.transcript(status="processing", age_days=40)
        fresh = await self.transcript(status="done", age_days=1)

        removed = await maintenance.cleanup_transcripts(self.db, self.settings.transcript_retention_days)

        self.assertEqual(removed, 3)
        self.assertIsNone(await self.db.transcription(old_done))
        self.assertIsNone(await self.db.transcription(old_failed))
        self.assertIsNone(await self.db.transcription(old_partial))
        # An in-flight job's row is the only copy of work being delivered.
        self.assertIsNotNone(await self.db.transcription(in_flight))
        self.assertIsNotNone(await self.db.transcription(fresh))
        audit = await self.db.recent_audit(limit=5)
        self.assertTrue(
            any(row["action"] == "transcript_expired" for row in audit), audit
        )

    async def test_optional_retention_preserves_live_data_and_points(self):
        old = iso(utc_now() - timedelta(days=40))
        item = await self.db.library_add(self.user_id, "booklet", 1, 2, None, title="source")
        async def document(digest, library_item_id):
            doc, _ = await self.db.document_add(
                self.user_id, file_msg_ref="1:1", title="doc", source_type="pdf",
                page_count=1, sha256=digest, text="text", chunks_json="[]",
                library_item_id=library_item_id,
            )
            await self.db._write("UPDATE documents SET created_at=? WHERE id=?", (old, doc))
            return doc
        orphan = await document("orphan", None)
        live = await document("live", item)
        question = [{"question": "q", "options": ["a", "b", "c", "d"], "correct_index": 0}]
        terminal = await self.db.quiz_create_session(self.user_id, item, question)
        active = await self.db.quiz_create_session(self.user_id, item, question)
        current = await self.db.quiz_current_question(terminal)
        await self.db.quiz_record_answer(terminal, current["question_id"], 0)
        await self.db._write("UPDATE quiz_sessions SET updated_at=? WHERE session_id IN (?,?)", (old, terminal, active))
        await self.db.add_credit(self.user_id, 1000, note="grant")
        done = await self.db.create_submission(self.user_id, "audio", "a")
        running = await self.db.create_submission(self.user_id, "audio", "b")
        await self.db.reserve(self.user_id, done, 100)
        await self.db.release_hold(done, "test")
        await self.db.reserve(self.user_id, running, 100)
        await self.db._write("UPDATE holds SET released_at=? WHERE submission_id=?", (old, done))
        await self.db.audit(0, "old", "metadata")
        await self.db._write("UPDATE audit SET created_at=? WHERE action='old'", (old,))
        before = await maintenance.cleanup_retained_data(self.db, self.settings)
        self.assertEqual(before, {"documents": 0, "learning": 0, "audit": 0, "holds": 0})
        for kind in ("documents", "learning", "audit", "holds"):
            self.assertEqual(await self.db.expire_retained_data(kind, 30), 1)
        self.assertIsNone(await self.db.document_get(self.user_id, orphan))
        self.assertIsNotNone(await self.db.document_get(self.user_id, live))
        self.assertIsNone(await self.db.quiz_get_session(terminal, self.user_id))
        self.assertIsNotNone(await self.db.quiz_get_session(active, self.user_id))
        self.assertEqual((await self.db.db.execute_fetchall("SELECT submission_id FROM holds"))[0][0], running)
        self.assertEqual(await self.db.available_seconds(self.user_id), 900)
        self.assertEqual((await self.db.db.execute_fetchall("SELECT COUNT(*) FROM hold_allocations WHERE submission_id=?", (done,)))[0][0], 0)
        await self.db.maintenance(optimize=True)

    async def test_retention_deletes_only_one_bounded_batch(self):
        ids = [await self.transcript(status="done", age_days=40) for _ in range(5)]
        in_flight = await self.transcript(status="processing", age_days=40)
        self.assertEqual(await self.db.expire_transcriptions(older_than_days=30, batch=2), 2)
        remaining = [sid for sid in ids if await self.db.transcription(sid) is not None]
        self.assertEqual(len(remaining), 3)
        self.assertIsNotNone(await self.db.transcription(in_flight))
        self.assertEqual(await self.db.expire_transcriptions(older_than_days=30, batch=2), 2)
        self.assertEqual(await self.db.expire_transcriptions(older_than_days=30, batch=2), 1)
        self.assertEqual(await self.db.expire_transcriptions(older_than_days=30, batch=2), 0)

    async def test_retention_off_keeps_every_row(self):
        old_done = await self.transcript(status="done", age_days=4000)
        self.assertEqual(await maintenance.cleanup_transcripts(self.db, 0), 0)
        self.assertIsNotNone(await self.db.transcription(old_done))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
