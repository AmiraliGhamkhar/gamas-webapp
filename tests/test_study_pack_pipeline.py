"""Study Pack linkage, reference asset serving, and historical backfill tests."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from gamas.db import Database
from gamas.webapp_api import make_wsgi_app
from tests.support import make_settings
from tests.test_webapp_api import _call_wsgi, create_web_session_headers


class QuizPackLinkTests(unittest.IsolatedAsyncioTestCase):
    """Questions carry the pack they were generated from; Review can group them."""

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.db = Database(root / "quiz.db")
        await self.db.connect()
        await self.db.ensure_user(101, "Alice")
        await self.db.ensure_user(202, "Bob")

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    @staticmethod
    def _questions() -> list[dict]:
        return [
            {
                "question": f"سؤال {index}",
                "options": ["الف", "ب", "ج", "د"],
                "correct_index": index % 4,
                "explanation": "چرا",
            }
            for index in range(3)
        ]

    async def test_quiz_session_records_the_pack_of_its_source(self) -> None:
        submission = await self.db.create_submission(101, "audio", "a.wav")
        pack_id = await self.db.study_packs.study_pack_ensure(
            101,
            submission_id=submission,
            title="درس شبکه",
            source_type="audio",
            source_filename="a.wav",
        )
        item_id = await self.db.library_add(
            101, "booklet", 0, 0, submission, title="درس شبکه", artifact_kind="submission_source"
        )
        await self.db.study_packs.study_pack_set_source_item(101, pack_id, item_id)

        session_id = await self.db.quiz_create_session(101, item_id, self._questions())
        session = await self.db.quiz_get_session(session_id, 101)
        assert session is not None
        self.assertEqual(int(session["pack_id"]), pack_id)

        # Delivered rows of the same submission resolve to the same pack.
        delivered = await self.db.library_add(
            101, "quiz", 0, 0, submission, title="آزمون", artifact_kind="quiz_html"
        )
        linked = await self.db.study_packs.study_pack_get_for_item(101, delivered)
        assert linked is not None
        self.assertEqual(int(linked["pack_id"]), pack_id)

    async def test_historical_source_without_a_pack_still_creates_a_session(self) -> None:
        item_id = await self.db.library_add(101, "booklet", 0, 0, title="قدیمی")
        session_id = await self.db.quiz_create_session(101, item_id, self._questions())
        session = await self.db.quiz_get_session(session_id, 101)
        assert session is not None
        self.assertIsNone(session["pack_id"])

    async def test_a_pack_of_another_user_is_never_linked(self) -> None:
        submission = await self.db.create_submission(202, "audio", "b.wav")
        await self.db.study_packs.study_pack_ensure(
            202, submission_id=submission, title="کاربر دیگر", source_type="audio"
        )
        # Alice's own row, the same submission number space, different owner.
        item_id = await self.db.library_add(101, "booklet", 0, 0, title="مال من")
        session_id = await self.db.quiz_create_session(101, item_id, self._questions())
        session = await self.db.quiz_get_session(session_id, 101)
        assert session is not None
        self.assertIsNone(session["pack_id"])


class ReferenceAssetApiTests(unittest.IsolatedAsyncioTestCase):
    """Reference assets are served from their owner's store, never copied."""

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.settings = make_settings(
            db_path=root / "refs.db", temp_dir=root / "tmp"
        )
        self.db = Database(self.settings.db_path)
        await self.db.connect()
        self.alice = await create_web_session_headers(self.db, 101, "Alice")
        self.bob = await create_web_session_headers(self.db, 202, "Bob")
        await self.db.close()
        self.app = make_wsgi_app(
            self.settings, private_assets_dir=root / "private_assets"
        )

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_transcript_and_artifact_references_are_served_to_the_owner_only(self) -> None:
        text = "سلام دوستان. امروز درس شبکه است."
        db = Database(self.settings.db_path)
        await db.connect()
        try:
            submission = await db.create_submission(101, "audio", "a.wav")
            await db.save_transcription(submission, "speechmatics", text, "")
            await db.binary_artifact_upsert(
                submission,
                101,
                "booklet",
                filename="جزوه.pdf",
                content_type="application/pdf",
                content=b"%PDF-1.4 booklet",
            )
            pack_id = await db.study_packs.study_pack_ensure(
                101, submission_id=submission, title="درس شبکه", source_type="audio"
            )
            transcript_asset = await db.study_packs.study_asset_add(
                pack_id,
                101,
                kind="transcript",
                title="متن خام",
                storage_path="",
                mime_type="text/plain; charset=utf-8",
                byte_size=len(text.encode("utf-8")),
                source_kind="transcription",
                source_ref=str(submission),
            )
            pdf_asset = await db.study_packs.study_asset_add(
                pack_id,
                101,
                kind="pdf",
                title="جزوه",
                storage_path="",
                mime_type="application/pdf",
                byte_size=len(b"%PDF-1.4 booklet"),
                source_kind="artifact",
                source_ref=f"{submission}:booklet",
            )
            assets = await db.study_packs.study_pack_assets(101, pack_id)
        finally:
            await db.close()

        self.assertEqual({asset["kind"] for asset in assets}, {"transcript", "pdf"})

        alice = self.alice
        bob = self.bob

        # The list endpoint describes references without leaking their target.
        status, body = await asyncio.to_thread(
            _call_wsgi,
            self.app,
            "GET",
            f"/api/v1/library/{pack_id}/assets",
            headers=alice,
        )
        self.assertTrue(status.startswith("200"))
        listed = json.loads(body)["assets"]
        self.assertEqual({item["kind"] for item in listed}, {"transcript", "pdf"})
        for item in listed:
            self.assertNotIn("source_ref", item)
            self.assertNotIn("storage_path", item)

        status, body = await asyncio.to_thread(
            _call_wsgi,
            self.app,
            "GET",
            f"/api/v1/library/{pack_id}/download/{transcript_asset}",
            headers=alice,
        )
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body.decode("utf-8"), text)

        status, body = await asyncio.to_thread(
            _call_wsgi,
            self.app,
            "GET",
            f"/api/v1/library/{pack_id}/download/{pdf_asset}",
            headers=alice,
        )
        self.assertTrue(status.startswith("200"))
        self.assertEqual(body, b"%PDF-1.4 booklet")

        # Another user can neither read the asset nor its pack.
        status, _ = await asyncio.to_thread(
            _call_wsgi,
            self.app,
            "GET",
            f"/api/v1/library/{pack_id}/download/{pdf_asset}",
            headers=bob,
        )
        self.assertTrue(status.startswith("404"))

    async def test_a_dangling_reference_is_a_404_not_a_crash(self) -> None:
        db = Database(self.settings.db_path)
        await db.connect()
        try:
            pack_id = await db.study_packs.study_pack_create(101, "بدون فایل")
            asset_id = await db.study_packs.study_asset_add(
                pack_id,
                101,
                kind="transcript",
                title="متن",
                storage_path="",
                source_kind="transcription",
                source_ref="999999",
            )
        finally:
            await db.close()
        status, _ = await asyncio.to_thread(
            _call_wsgi,
            self.app,
            "GET",
            f"/api/v1/library/{pack_id}/download/{asset_id}",
            headers=self.alice,
        )
        self.assertTrue(status.startswith("404"))


class BackfillTests(unittest.IsolatedAsyncioTestCase):
    """Historical library rows map to packs once, and only once."""

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.db = Database(root / "backfill.db")
        await self.db.connect()
        await self.db.ensure_user(101, "Alice")

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def test_backfill_dry_run_then_live_is_idempotent(self) -> None:
        submission = await self.db.create_submission(101, "audio", "a.wav")
        first = await self.db.library_add(
            101,
            "booklet",
            0,
            0,
            submission,
            title="جزوهٔ اول",
            delivered=True,
            artifact_kind="submission_source",
        )
        await self.db.library_add(
            101,
            "booklet",
            0,
            0,
            submission,
            title="جزوهٔ اول",
            delivered=True,
            artifact_kind="booklet",
        )
        await self.db.library_add(101, "quiz", 0, 0, title="فایل تعاملی", delivered=True)

        dry = await self.db.study_packs.backfill_from_library(dry_run=True)
        self.assertEqual(dry["scanned"], 2)
        self.assertEqual(dry["created"], 0)
        self.assertEqual(dry["pending"], 2)
        self.assertEqual(await self.db.study_packs.study_pack_list(101), [])

        live = await self.db.study_packs.backfill_from_library(dry_run=False)
        self.assertEqual(live["created"], 1)
        self.assertEqual(live["skipped"], 1)

        again = await self.db.study_packs.backfill_from_library(dry_run=False)
        self.assertEqual(again["created"], 0)

        packs = await self.db.study_packs.study_pack_list(101)
        self.assertEqual(len(packs), 1)
        self.assertEqual(packs[0]["status"], "ready")
        self.assertEqual(int(packs[0]["source_item_id"]), first)
        self.assertEqual(int(packs[0]["submission_id"]), submission)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
