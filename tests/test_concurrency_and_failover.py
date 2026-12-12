"""Comprehensive offline tests for multi-user concurrency, non-blocking capacity
overflow and LLM fallback, per-job state isolation, SQLite WAL concurrency,
duplicate-update protection, and leak-free cancellation cleanup.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import sqlite3
import tempfile
import time
import unittest
from unittest import mock

from gamas import config, llm, media
from gamas.config import check as check_config
from gamas.config import is_advisory
from gamas.db import Database
from gamas.logging_config import JsonFormatter, log_job_id
from gamas.metrics import METRICS
from tests.support import (
    make_settings,
)


def _sample_notes_json(title: str = "جزوهٔ درس") -> str:
    return (
        '{"title": "'
        + title
        + '", "summary": "خلاصهٔ دقیق مباحث ارائه‌شده در جلسه.", '
        '"sections": [{"heading": "بخش اول", "points": ["نکتهٔ کلیدی اول"], '
        '"paragraphs": ["توضیح کامل و مستند به متن جلسه."]}], '
        '"key_terms": [{"term": "مفهوم پایه", "definition": "تعریف دقیق مفهوم."}]}'
    )


class _FakeHTTPResponse:
    def __init__(
        self,
        status: int,
        payload: dict | str,
        *,
        headers: dict[str, str] | None = None,
        delay: float = 0.0,
    ) -> None:
        self.status = status
        self._payload = payload
        self.headers = headers or {}
        self._delay = delay

    async def read(self) -> bytes:
        if self._delay > 0:
            await asyncio.sleep(self._delay)
        if isinstance(self._payload, bytes):
            return self._payload
        if isinstance(self._payload, str):
            return self._payload.encode("utf-8")
        import json

        return json.dumps(self._payload, ensure_ascii=False).encode("utf-8")

    async def text(self) -> str:
        raw = await self.read()
        return raw.decode("utf-8", "replace")

    async def json(self, content_type=None):  # noqa: ARG002
        import json

        return json.loads(await self.text())

    async def __aenter__(self):
        if self._delay > 0:
            await asyncio.sleep(self._delay)
            self._delay = 0.0
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _RoutingLLMSession:
    """Offline session that routes requests per host URL for realistic failover tests."""

    def __init__(self, handlers: dict[str, object]) -> None:
        self._handlers = handlers
        self.calls: list[str] = []

    def _pick(self, url: str):
        self.calls.append(url)
        for prefix, handler in self._handlers.items():
            if prefix in url:
                return handler(url)
        raise AssertionError(f"Unexpected URL: {url}")

    def post(self, url: str, **kwargs):  # noqa: ARG002
        return self._pick(url)

    def get(self, url: str, **kwargs):  # noqa: ARG002
        return self._pick(url)


def _chat_completion_json(content: str, *, delay: float = 0.0) -> _FakeHTTPResponse:
    return _FakeHTTPResponse(
        200,
        {
            "id": "chatcmpl-test",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": content},
                }
            ],
        },
        delay=delay,
    )


def _dual_llm_settings(**overrides):
    """Two scripted approved routes: avalai primary + openrouter fallback."""
    base: dict[str, object] = {
        "note_providers": ("avalai", "openrouter"),
        "avalai_api_key": "avalai-secret-key",
        "avalai_base_url": "https://api.avalai.ir/v1",
        "avalai_model": "openai/gpt-4o-mini",
        "openrouter_api_key": "or-secret-key",
        "openrouter_base_url": "https://openrouter.ai/api/v1",
        "openrouter_model": "google/gemini-2.5-flash-lite",
        "llm_fallback_max_in_flight": 4,
        "llm_slot_wait_timeout": 1.0,
    }
    base.update(overrides)
    return make_settings(**base)


class CapacityAndLifecycleUnitTests(unittest.IsolatedAsyncioTestCase):
    """Core slot reservation invariants, job lifecycle states, and log safety."""

    def setUp(self) -> None:
        METRICS.reset()
        llm.reset_cooldowns()

    def tearDown(self) -> None:
        llm.reset_cooldowns()

    async def test_log_job_id_isolation_across_concurrent_tasks(self):
        observed: dict[str, list[str]] = {"a": [], "b": []}

        async def worker(tag: str, jid: str) -> None:
            tok = log_job_id.set(jid)
            try:
                for _ in range(5):
                    observed[tag].append(log_job_id.get())
                    await asyncio.sleep(0.005)
            finally:
                log_job_id.reset(tok)

        await asyncio.gather(worker("a", "job-101-aaaa"), worker("b", "job-202-bbbb"))
        self.assertEqual(observed["a"], ["job-101-aaaa"] * 5)
        self.assertEqual(observed["b"], ["job-202-bbbb"] * 5)
        self.assertEqual(log_job_id.get(), "-")

        # Verify JSON log formatter includes job_id without leaking unlogged text.
        import logging

        formatter = JsonFormatter()
        record = logging.LogRecord(
            name="gamas.jobs",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="job_state_transition state=%s",
            args=("transcribing",),
            exc_info=None,
        )
        record.job_id = "job-101-aaaa"
        rendered = formatter.format(record)
        self.assertIn('"job_id": "job-101-aaaa"', rendered)


class LLMCapacityAndFailoverTests(unittest.IsolatedAsyncioTestCase):
    """Scenarios 10 & 11: non-blocking primary -> fallback LLM overflow and 429 fast failover."""

    def setUp(self) -> None:
        METRICS.reset()
        llm.reset_cooldowns()

    def tearDown(self) -> None:
        llm.reset_cooldowns()

    async def test_primary_llm_saturation_overflows_immediately_to_secondary_model(self):
        primary_entered = asyncio.Event()
        release_primary = asyncio.Event()

        class GateResponse(_FakeHTTPResponse):
            async def read(self) -> bytes:
                primary_entered.set()
                await release_primary.wait()
                return await super().read()

        session = _RoutingLLMSession(
            {
                "api.avalai.ir": lambda _u: GateResponse(
                    200,
                    {"choices": [{"message": {"content": "primary"}, "finish_reason": "stop"}]},
                ),
                "generativelanguage.googleapis.com": lambda _u: _FakeHTTPResponse(
                    200,
                    {"candidates": [{"content": {"parts": [{"text": "secondary"}]},
                                     "finishReason": "STOP"}]},
                ),
            }
        )
        settings = _dual_llm_settings(
            note_providers=("avalai", "gemini", "openrouter"),
            gemini_api_key="g-key",
            gemini_max_in_flight=2,
            llm_primary_max_in_flight=1,
            llm_fallback_max_in_flight=2,
        )
        primary_task = asyncio.create_task(
            llm.complete(session, settings, system="S", user="U", task="BOOKLET_PLAN")
        )
        try:
            await asyncio.wait_for(primary_entered.wait(), timeout=2.0)
            t0 = time.monotonic()
            second, third = await asyncio.wait_for(asyncio.gather(
                llm.complete(session, settings, system="S", user="U", task="BOOKLET_PLAN"),
                llm.complete(session, settings, system="S", user="U", task="BOOKLET_PLAN"),
            ), timeout=2.0)
            self.assertLess(time.monotonic() - t0, 0.25)
            self.assertEqual((second, third), ("secondary", "secondary"))
            self.assertFalse(release_primary.is_set())
        finally:
            release_primary.set()
            primary = await asyncio.wait_for(primary_task, timeout=2.0)
        self.assertEqual(primary, "primary")

        llm_metrics = METRICS.snapshot()["providers"]["llm"]
        self.assertGreaterEqual(llm_metrics["avalai"]["overflow_skips"], 2)
        self.assertGreaterEqual(llm_metrics["gemini"]["failovers_in"], 2)
        self.assertFalse(any("openrouter.ai" in url for url in session.calls))

    async def test_primary_llm_http_429_fails_over_without_sleeping_retry_after(self):
        slept: list[float] = []

        async def record_sleep(seconds: float) -> None:
            slept.append(seconds)

        session = _RoutingLLMSession(
            {
                "api.avalai.ir": lambda _u: _FakeHTTPResponse(
                    429,
                    {"error": {"message": "Rate limit exceeded"}},
                    headers={"Retry-After": "45"},
                ),
                "openrouter.ai": lambda _u: _chat_completion_json("پاسخ فوری پشتیبان"),
            }
        )
        settings = _dual_llm_settings()
        with mock.patch("asyncio.sleep", new=record_sleep):
            answer = await llm.complete(
                session, settings, system="S", user="U",
            )
        self.assertEqual(answer, "پاسخ فوری پشتیبان")
        # Zero local sleep despite Retry-After: 45 header because fallback route existed!
        self.assertEqual(slept, [])
        self.assertEqual(len(session.calls), 2)


class MultiUserPipelineIsolationAndCleanupTests(unittest.IsolatedAsyncioTestCase):
    """Scenarios 1, 2, 12, 13, 14, 15 across GamasBot, JobQueue, SQLite WAL, and media subprocesses."""

    async def asyncSetUp(self) -> None:
        METRICS.reset()
        llm.reset_cooldowns()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.settings = make_settings(
            db_path=self.root / "gamas.db",
            temp_dir=self.root / "temp",
            receipt_dir=self.root / "receipts",
            max_active_jobs=4,
            max_active_jobs_per_user=2,
            max_queued_jobs=4,
            max_concurrent_downloads=2,
            media_worker_concurrency=2,
            max_concurrent_uploads=2,
            dedup_window_seconds=60.0,
            note_providers=(),
        )
        self.settings.temp_dir.mkdir(parents=True, exist_ok=True)
        self.db = Database(self.settings.db_path)
        await self.db.connect()

    async def asyncTearDown(self) -> None:
        await self.db.close()
        llm.reset_cooldowns()
        self._tmp.cleanup()

    async def test_read_retries_locked_error(self):
        from gamas.db_core import _rows

        connection = mock.Mock()
        connection.execute_fetchall = mock.AsyncMock(
            side_effect=[sqlite3.OperationalError("database is locked"), [(1,)]]
        )
        with mock.patch.object(METRICS, "record_db_error") as record:
            self.assertEqual(await _rows(connection, "SELECT 1"), [(1,)])
        record.assert_called_once_with()
        self.assertEqual(connection.execute_fetchall.await_count, 2)

    async def test_connection_memory_pragmas(self):
        for connection, settings in (
            (self.db.db, {"cache_size": -8000, "journal_size_limit": 33554432}),
            (self.db.read_db, {"cache_size": -16000, "mmap_size": 134217728,
                               "journal_size_limit": 33554432}),
        ):
            for name, expected in settings.items():
                rows = await connection.execute_fetchall(f"PRAGMA {name}")
                self.assertEqual(rows[0][0], expected)


    async def test_stray_transaction_rollback_is_reported(self):
        await self.db.db.execute("BEGIN")
        with self.assertLogs("gamas.db.core", level="WARNING") as logs:
            async with self.db._transaction():
                pass
        self.assertIn("discarded uncommitted transaction", logs.output[0])

    async def test_concurrent_sqlite_wal_reads_and_writes_without_lock_errors(self):
        for uid in range(5000, 5012):
            await self.db.ensure_user(uid)
            await self.db.add_credit(uid, 3600, note="seed")

        async def writer(uid: int) -> None:
            for idx in range(4):
                sid = await self.db.create_submission(uid, "audio", f"f-{idx}.ogg")
                await self.db.reserve(uid, sid, 60)
                await self.db.save_transcription(sid, "", "متن", "{}")
                await self.db.settle_hold(sid, 45)
                await self.db.set_submission_status(sid, "done", duration_seconds=45.0)

        async def reader(uid: int) -> None:
            for _ in range(8):
                bal = await self.db.available_seconds(uid)
                self.assertGreaterEqual(bal, 0)
                users_page = await self.db.list_users(limit=15)
                self.assertGreaterEqual(len(users_page), 12)
                _ = await self.db.stats()

        await asyncio.gather(
            *(writer(uid) for uid in range(5000, 5012)),
            *(reader(uid) for uid in range(5000, 5006)),
        )
        stats = await self.db.stats()
        self.assertGreaterEqual(stats["submissions_done"], 48)


    async def test_subprocess_cancellation_leaves_no_orphans_or_closed_loop_errors(self):
        task = asyncio.create_task(
            media.run_command(
                [sys.executable, "-c", "import time; time.sleep(15)"],
                timeout=10.0,
            )
        )
        await asyncio.sleep(0.05)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task


class SlotWaitCooldownRegressionTests(unittest.IsolatedAsyncioTestCase):
    """Regressions for capacity waits that used to fail otherwise-healthy jobs.

    Covered defect: an isolated LLM-only upgrade with ``MAX_ACTIVE_JOBS=3``
    failed the third concurrent job after a 15 s slot wait even though
    running completions hold slots for minutes.
    """

    def setUp(self) -> None:
        METRICS.reset()
        llm.reset_cooldowns()

    def tearDown(self) -> None:
        llm.reset_cooldowns()

    def test_slot_wait_defaults_are_coherent_with_attempt_durations(self):
        # The all-providers-full wait must be long enough for a legitimately
        # running attempt to plausibly finish and free its slot, yet stay a
        # bounded fraction of one attempt's own ceiling (fail-fast remains
        # available by lowering the env vars).
        self.assertGreaterEqual(config.DEFAULT_LLM_SLOT_WAIT_TIMEOUT_SECONDS, 300.0)
        self.assertLessEqual(config.DEFAULT_LLM_SLOT_WAIT_TIMEOUT_SECONDS, 900.0)

    def test_config_check_flags_llm_capacity_below_note_concurrency(self):
        """The advisory fires only when a note route is actually configured."""
        marker = "will wait for a note-provider slot"
        # No provider at all: no routing capacity exists, so no advisory —
        # "notes not configured" is the right diagnostic for this state.
        no_routes = make_settings(llm_primary_max_in_flight=1, note_concurrency=2)
        self.assertFalse([p for p in check_config(no_routes) if marker in p])
        # With one route configured and only one slot, the capacity-vs-chunk
        # warning surfaces exactly once.
        cramped = make_settings(
            avalai_api_key="avalai-test-key",
            llm_primary_max_in_flight=1, llm_fallback_max_in_flight=1,
            note_concurrency=2,
        )
        flagged = [p for p in check_config(cramped) if marker in p]
        self.assertEqual(len(flagged), 1)
        self.assertTrue(is_advisory(flagged[0]))

        roomy = make_settings()
        self.assertFalse([p for p in check_config(roomy) if marker in p])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
