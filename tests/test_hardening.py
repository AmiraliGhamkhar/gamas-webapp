"""Regression tests for the audit hardening pass.

Every case here failed (or would have failed) before the corresponding fix:
blank rendered pages counted as a lost delivery, an unbounded per-user queue,
a formerly unmetered Free Office loop, dangling receipt references, cooldown skips
reported as transcription failures, a hedged race that swallowed unexpected
exceptions, a renderer that raised on a wide table row, ignored tariff
overrides, and a tip cap that reordered the model's advice.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from gamas import config, maintenance, stt
from gamas.db import Database, TooManyActiveJobsError
from gamas.docx_export import DocumentMeta, build_notes_docx
from gamas.notes import (
    MAX_PRACTICAL_TIPS,
    NoteSection,
    NoteTable,
    PracticalTip,
    StructuredNotes,
    gate_notes,
)
from tests.support import make_settings


class _DbHarness(unittest.IsolatedAsyncioTestCase):
    """A test harness over a real temporary database."""

    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.settings = make_settings(
            db_path=root / "hardening.db",
            temp_dir=root / "tmp",
            receipt_dir=root / "receipts",
        )
        self.settings.temp_dir.mkdir(parents=True, exist_ok=True)
        self.settings.receipt_dir.mkdir(parents=True, exist_ok=True)
        self.db = Database(self.settings.db_path)
        await self.db.connect()
        self.user_id = 909
        await self.db.ensure_user(self.user_id)

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()


# ---------------------------------------------------------------------------
# Admission control
# ---------------------------------------------------------------------------


class AdmissionTests(_DbHarness):
    async def test_create_submission_enforces_the_per_user_active_limit(self):
        first = await self.db.create_submission(
            self.user_id, "audio", "a.wav", active_limit=1
        )
        with self.assertRaises(TooManyActiveJobsError):
            await self.db.create_submission(
                self.user_id, "audio", "b.wav", active_limit=1
            )
        await self.db.set_submission_status(first, "done")
        second = await self.db.create_submission(
            self.user_id, "audio", "c.wav", active_limit=1
        )
        self.assertGreater(second, first)


# ---------------------------------------------------------------------------
# Receipt bookkeeping
# ---------------------------------------------------------------------------


class ReceiptBookkeepingTests(_DbHarness):
    async def test_expired_receipt_is_unreferenced_and_audited(self):
        await self.db.sync_plans([
            {"code": "paid_5h_30d", "hours": 5, "price": 50000, "validity_days": 30},
        ])
        payment_id = await self.db.create_payment(self.user_id, "paid_5h_30d")
        path = str(self.settings.receipt_dir / "receipt-1-abc.jpg")
        Path(path).write_bytes(b"jpeg")
        self.assertTrue(await self.db.set_payment_receipt(payment_id, path))
        self.assertEqual(await self.db.forget_receipts([path]), 1)
        payment = await self.db.payment(payment_id)
        assert payment is not None
        self.assertIsNone(payment["receipt_path"])
        actions = [row["action"] for row in await self.db.recent_audit(10)]
        self.assertIn("receipt_expired", actions)

    async def test_receipt_cleanup_uses_utc_timestamps(self):
        path = self.settings.receipt_dir / "receipt-utc-old.jpg"
        path.write_bytes(b"jpeg")
        os.utime(path, (1, 1))
        with mock.patch("gamas.maintenance.datetime", wraps=datetime) as clock:
            await maintenance.cleanup_receipts(self.db, self.settings)
        clock.now.assert_called_once_with(timezone.utc)
        clock.fromtimestamp.assert_called_once_with(1.0, timezone.utc)
        self.assertFalse(path.exists())

    async def test_retention_never_deletes_a_receipt_still_awaiting_review(self):
        await self.db.sync_plans([
            {"code": "paid_5h_30d", "hours": 5, "price": 50000, "validity_days": 30},
        ])
        payment_id = await self.db.create_payment(self.user_id, "paid_5h_30d")
        path = Path(self.settings.receipt_dir / "receipt-1-old.jpg")
        path.write_bytes(b"jpeg")
        os.utime(path, (1, 1))
        await self.db.set_payment_receipt(payment_id, str(path), user_id=self.user_id)
        await maintenance.cleanup_receipts(self.db, self.settings)
        self.assertTrue(path.exists())
        self.assertEqual((await self.db.payment(payment_id))["status"], "pending_review")

        await self.db.review_payment(payment_id, True, 1)
        await maintenance.cleanup_receipts(self.db, self.settings)
        self.assertFalse(path.exists())
        self.assertIsNone((await self.db.payment(payment_id))["receipt_path"])


# ---------------------------------------------------------------------------
# Speech-to-text
# ---------------------------------------------------------------------------


class SttSkipTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        stt.reset_cooldowns()

    def tearDown(self) -> None:
        stt.reset_cooldowns()

    def test_largest_upload_is_the_biggest_configured_ceiling(self):
        settings = make_settings(
            stt_providers=("openai_compatible",),
            stt_openai_api_key="key",
            stt_openai_base_url="https://example.test/v1",
        )
        self.assertEqual(
            stt.largest_configured_upload(settings), settings.stt_openai_max_upload
        )
        both = make_settings(stt_providers=("openai_compatible", "deepgram"))
        self.assertEqual(stt.largest_configured_upload(both), config.DEEPGRAM_MAX_UPLOAD)

    async def test_a_cooldown_only_chain_is_reported_as_temporary(self):
        settings = make_settings(stt_providers=("speechmatics",))
        stt._set_cooldown("speechmatics", 60)
        audio = Path(tempfile.gettempdir()) / "gamas-hardening-audio.wav"
        audio.write_bytes(b"x")
        with self.assertRaises(stt.STTTransientError) as ctx:
            await stt.transcribe(audio, settings, session=object())
        self.assertIn("Speechmatics", str(ctx.exception))


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


class DocxRobustnessTests(unittest.TestCase):
    def test_a_row_wider_than_the_header_does_not_crash(self):
        section = NoteSection(
            heading="بخش",
            paragraphs=("متن",),
            table=NoteTable(("الف", "ب"), (("۱", "۲", "۳"),)),
        )
        payload = build_notes_docx(
            StructuredNotes(sections=(section,)), meta=DocumentMeta(reference="GMS-1")
        )
        self.assertTrue(payload.startswith(b"PK"))


# ---------------------------------------------------------------------------
# Configuration and note selection
# ---------------------------------------------------------------------------


class TariffOverrideTests(unittest.TestCase):
    def test_an_ignored_override_is_reported_at_startup(self):
        with mock.patch.dict(os.environ, {"PLAN_3_PRICE_TOMAN": "0"}, clear=False):
            settings = config.from_env(env_file="/nonexistent")
        problems = "\n".join(config.check(settings))
        self.assertIn("PLAN_3_PRICE_TOMAN=0", problems)


class ChunkCapTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_pathological_chunk_count_is_refused_instead_of_billed(self):
        from gamas.notes import StructuringError, structure_transcript

        settings = make_settings(
            note_chunk_chars=200, note_context_tokens=200_000, note_enable_deterministic_fallback=False,
        )
        document = "\n\n".join(f"جملهٔ شمارهٔ {index} دربارهٔ درس." for index in range(4000))
        with self.assertRaises(StructuringError):
            await structure_transcript(document, settings, session=object())


class TipSelectionTests(unittest.TestCase):
    def test_the_models_own_tip_order_survives_the_cap(self):
        source = (
            "متن منبع دربارهٔ مبحث اصلی. "
            "این توضیح طولانی‌تر دربارهٔ همان مبحث در متن منبع آمده است. "
        )
        short_basis = "متن منبع دربارهٔ مبحث اصلی"
        long_basis = "این توضیح طولانی‌تر دربارهٔ همان مبحث در متن منبع آمده است"
        tips = tuple(
            PracticalTip(f"نکتهٔ {index}", short_basis if index == 0 else long_basis, "کاربردی")
            for index in range(MAX_PRACTICAL_TIPS + 2)
        )
        notes = StructuredNotes(
            sections=(NoteSection("بخش", paragraphs=(source,)),),
            practical_tips=tips,
        )
        gated, _report = gate_notes(notes, source, strict=True)
        self.assertEqual(
            [tip.text for tip in gated.practical_tips],
            [f"نکتهٔ {index}" for index in range(MAX_PRACTICAL_TIPS)],
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
