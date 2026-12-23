"""Persistence and timestamp tests for :class:`gamas.asr.db.AsrRepository`.

Every test uses a file-backed database, so writes go through the writer
connection and reads through the separate ``query_only`` WAL connection.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import tempfile
import time
import unittest

from gamas.asr.db import AsrRepository
from gamas.db import Database

USER_ID = 5201
START = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)


def _stamp(value: datetime) -> str:
    return value.isoformat(timespec="microseconds")


class _Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


class AsrRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "gamas.sqlite3"
        self.clock = _Clock()
        await self._open()
        await self.db.ensure_user(USER_ID, "کاربر")

    async def _open(self, *, injected_clock: bool = True) -> None:
        self.db = Database(self.path, clock=self.clock if injected_clock else None)
        await self.db.connect()
        self.addAsyncCleanup(self.db.close)
        self.repo = AsrRepository(self.db)
        self.assertIsNot(self.db.read_db, self.db.db)

    async def _attempt(self, request_id: str = "job:0") -> int:
        return await self.repo.create_attempt(
            submission_id=None,
            user_id=USER_ID,
            upload_id="u1",
            provider="deepgram",
            model=None,
            language="fa",
            request_id=request_id,
        )

    async def _asset(self, name: str = "a.wav", retention_days: int = 0) -> int:
        return await self.repo.create_audio_asset(
            user_id=USER_ID,
            submission_id=None,
            storage_path=name,
            byte_size=10,
            sha256="0" * 64,
            media_type="audio",
            duration_seconds=1.0,
            retention_days=retention_days,
        )

    async def _upload(self, upload_id: str, ttl: int = 3600) -> dict:
        return await self.repo.create_upload(
            upload_id=upload_id,
            user_id=USER_ID,
            filename="a.wav",
            mime_type="audio/wav",
            media_type="audio",
            total_bytes=10,
            chunk_size=1024,
            chunk_count=1,
            content_sha256=None,
            upload_ttl_seconds=ttl,
        )

    # -- identifiers and updates -------------------------------------------
    async def test_attempt_ids_identify_their_own_rows(self) -> None:
        first = await self._attempt("job:0")
        second = await self._attempt("job:1")

        self.assertGreater(first, 0)
        self.assertGreater(second, first)
        for attempt_id, request_id in ((first, "job:0"), (second, "job:1")):
            record = await self.repo.get_attempt(attempt_id)
            self.assertEqual(record["request_id"], request_id)

    async def test_concurrent_inserts_return_distinct_ids(self) -> None:
        import asyncio

        names = [f"{index}.wav" for index in range(12)]
        ids = await asyncio.gather(*(self._asset(name) for name in names))

        self.assertEqual(len(set(ids)), len(names))
        for asset_id, name in zip(ids, names, strict=True):
            record = await self.repo.get_audio_asset(asset_id, USER_ID)
            self.assertEqual(record["storage_path"], name)

    async def test_update_attempt_changes_only_the_target_and_stamps_finish(self) -> None:
        first = await self._attempt("job:0")
        second = await self._attempt("job:1")
        before = await self.repo.get_attempt(first)
        self.clock.now = START + timedelta(minutes=5)

        await self.repo.update_attempt(
            second, status="succeeded", external_job_id="ext-2", finished=True
        )

        updated = await self.repo.get_attempt(second)
        self.assertEqual((updated["status"], updated["external_job_id"]), ("succeeded", "ext-2"))
        self.assertEqual(updated["started_at"], _stamp(START))
        self.assertEqual(updated["finished_at"], _stamp(self.clock.now))
        self.assertEqual(await self.repo.get_attempt(first), before)

    async def test_mark_audio_deleted_changes_only_the_target(self) -> None:
        first = await self._asset("first.wav")
        second = await self._asset("second.wav")
        self.clock.now = START + timedelta(minutes=5)

        await self.repo.mark_audio_deleted(second, by_user_id=USER_ID, reason="user request")

        kept = await self.repo.get_audio_asset(first, USER_ID)
        deleted = await self.repo.get_audio_asset(second, USER_ID)
        self.assertIsNone(kept["deleted_at"])
        self.assertEqual(deleted["created_at"], _stamp(START))
        self.assertEqual(deleted["deleted_at"], _stamp(self.clock.now))
        self.assertEqual(deleted["delete_reason"], "user request")

    async def test_provider_health_updated_at_advances_and_is_never_null(self) -> None:
        initial = await self.repo.health_record("deepgram")
        self.assertEqual((await self.repo.health_record("deepgram"))["updated_at"], initial["updated_at"])
        steps = (
            self.repo.record_provider_failure,
            self.repo.record_provider_success,
        )
        for minutes, record in enumerate(steps, start=1):
            self.clock.now = START + timedelta(minutes=minutes)
            await record("deepgram")
            row = await self.repo.health_record("deepgram")
            self.assertEqual(row["updated_at"], _stamp(self.clock.now))

    # -- retention and expiry ----------------------------------------------
    async def test_upload_expiry_sweep_uses_the_same_clock(self) -> None:
        await self._upload("short", ttl=60)
        await self._upload("long", ttl=3600)

        self.clock.now = START + timedelta(seconds=59)
        self.assertEqual(await self.repo.abandon_expired_uploads(), 0)
        self.clock.now = START + timedelta(seconds=61)
        self.assertEqual(await self.repo.abandon_expired_uploads(), 1)

        self.assertEqual((await self.repo.get_upload("short", USER_ID))["status"], "abandoned")
        self.assertEqual((await self.repo.get_upload("long", USER_ID))["status"], "initiated")

    async def test_audio_retention_sweep_honours_expiry_and_policy(self) -> None:
        temporary = await self._asset("temporary.wav", retention_days=1)
        indefinite = await self._asset("indefinite.wav")

        self.clock.now = START + timedelta(days=1) - timedelta(seconds=1)
        self.assertEqual(await self.repo.sweep_expired_audio(), 0)
        self.clock.now = START + timedelta(days=1, seconds=1)
        self.assertEqual(await self.repo.sweep_expired_audio(), 1)

        record = await self.repo.get_audio_asset(temporary, USER_ID)
        self.assertEqual(record["deleted_at"], _stamp(self.clock.now))
        self.assertIsNone((await self.repo.get_audio_asset(indefinite, USER_ID))["deleted_at"])

    # -- UTC ---------------------------------------------------------------
    @unittest.skipUnless(hasattr(time, "tzset"), "needs time.tzset")
    async def test_timestamps_are_utc_on_a_non_utc_host(self) -> None:
        previous = os.environ.get("TZ")

        def _restore() -> None:
            if previous is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = previous
            time.tzset()

        self.addCleanup(_restore)
        os.environ["TZ"] = "Asia/Tehran"  # UTC+03:30, never equal to UTC
        time.tzset()
        await self.db.close()
        await self._open(injected_clock=False)

        before = datetime.now(timezone.utc)
        upload = await self._upload("tz", ttl=60)
        attempt_id = await self._attempt()
        await self.repo.update_attempt(attempt_id, status="failed", finished=True)
        asset_id = await self._asset(retention_days=1)
        await self.repo.mark_audio_deleted(asset_id)
        health = await self.repo.health_record("deepgram")
        after = datetime.now(timezone.utc)

        attempt = await self.repo.get_attempt(attempt_id)
        asset = await self.repo.get_audio_asset(asset_id, USER_ID)
        stamps = {
            "upload.created_at": upload["created_at"],
            "attempt.started_at": attempt["started_at"],
            "attempt.finished_at": attempt["finished_at"],
            "asset.created_at": asset["created_at"],
            "asset.deleted_at": asset["deleted_at"],
            "health.updated_at": health["updated_at"],
        }
        for name, raw in stamps.items():
            value = datetime.fromisoformat(raw)
            self.assertEqual(value.utcoffset(), timedelta(0), name)
            self.assertTrue(before <= value <= after, f"{name}={raw} is not current UTC")

    # -- durability --------------------------------------------------------
    async def test_rows_and_updates_survive_reopening(self) -> None:
        attempt_id = await self._attempt()
        await self.repo.update_attempt(attempt_id, status="succeeded", finished=True)
        asset_id = await self._asset()
        await self.repo.mark_audio_deleted(asset_id, reason="cleanup")
        attempt = await self.repo.get_attempt(attempt_id)
        asset = await self.repo.get_audio_asset(asset_id, USER_ID)

        await self.db.close()
        await self._open()

        self.assertEqual(await self.repo.get_attempt(attempt_id), attempt)
        self.assertEqual(await self.repo.get_audio_asset(asset_id, USER_ID), asset)
        journal = await self.db.db.execute_fetchall("PRAGMA journal_mode")
        self.assertEqual(list(journal)[0][0], "wal")
        self.assertGreater(await self._attempt("job:1"), attempt_id)


if __name__ == "__main__":
    unittest.main()
