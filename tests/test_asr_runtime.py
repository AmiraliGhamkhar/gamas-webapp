"""Regression tests for the retained server-side ASR upload and audio-prep code.

Real temporary SQLite database and media storage; no network and no binary.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from gamas.asr import prep
from gamas.asr.errors import AsrError
from gamas.asr.local import MODEL, RUNTIMES, VAD
from gamas.asr.service import MediaTranscriptionService
from gamas.asr.storage import MediaStorage
from gamas.db import Database

from tests.support import make_settings, wav_bytes

USER_ID = 4101


class AsrRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = make_settings(
            db_path=self.root / "gamas.sqlite3",
            asr_media_dir=self.root / "media",
            asr_min_free_bytes=0,
            asr_providers=("tinyasr",),
            tinyasr_enabled=True,
            tinyasr_model_dir=self.root / "models",
        )
        for name in (*RUNTIMES, MODEL, VAD):  # presence only; nothing is loaded
            (self.settings.tinyasr_model_dir / name).parent.mkdir(parents=True, exist_ok=True)
            (self.settings.tinyasr_model_dir / name).write_bytes(b"x")
        self.db = Database(self.settings.db_path)
        await self.db.connect()
        self.addAsyncCleanup(self.db.close)
        await self.db.ensure_user(USER_ID, "کاربر")
        await self.db.add_credit(USER_ID, 600, note="test")
        self.storage = MediaStorage(self.settings.asr_media_dir)
        self.service = MediaTranscriptionService(self.db, self.settings, storage=self.storage)

    # -- helpers -----------------------------------------------------------
    async def _committed_upload(self) -> dict:
        data = wav_bytes(2.0)
        created = await self.service.create_upload_session(
            user_id=USER_ID,
            filename="lecture.wav",
            mime_type="audio/wav",
            total_bytes=len(data),
        )
        upload_id = created["upload_id"]
        await self.service.append_chunk(USER_ID, upload_id, 0, data)
        return await self.service.commit_upload(USER_ID, upload_id)

    # -- upload creation ---------------------------------------------------
    async def test_upload_creation_and_commit(self) -> None:
        record = await self._committed_upload()

        self.assertEqual(record["status"], "committed")
        for column in ("created_at", "expires_at", "committed_at"):
            self.assertIsNotNone(datetime.fromisoformat(record[column]).utcoffset(), column)
        self.assertTrue((self.storage.root / record["storage_path"]).is_file())

    # -- dependencies ------------------------------------------------------
    async def test_unavailable_media_worker_raises_a_typed_permanent_error(self) -> None:
        source = self.root / "lecture.wav"
        source.write_bytes(wav_bytes(1.0))
        missing = [str(self.root / "no-such-ffmpeg")]

        with patch.object(prep, "build_extract_command", return_value=missing):
            with self.assertRaises(AsrError) as raised:
                await prep.prepare_audio(source, settings=self.settings, work_dir=self.root / "prep")

        self.assertEqual(raised.exception.error_code, "media_prepare_failed")
        self.assertFalse(raised.exception.transient)

    async def test_over_long_media_is_rejected_before_preparation(self) -> None:
        source = self.root / "lecture.wav"
        source.write_bytes(wav_bytes(2.0))
        settings = make_settings(max_media_duration_seconds=1.0)

        with self.assertRaises(AsrError) as raised:
            await prep.prepare_audio(source, settings=settings, work_dir=self.root / "prep")

        self.assertEqual(raised.exception.error_code, "media_too_long")


if __name__ == "__main__":
    unittest.main()
