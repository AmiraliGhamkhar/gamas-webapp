"""Regression tests for workflow, recovery, and transfer edge cases."""

from __future__ import annotations

import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamas.db import Database

OWNER = 9101
OTHER = 9102


class LearningChargeRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(self.root / "charges.sqlite3")
        await self.db.connect()
        await self.db.ensure_user(OWNER)
        await self.db.ensure_user(OTHER)
        await self.db.add_credit(OWNER, 2_000, note="initial", validity_days=30)
        self.item_id = await self.db.library_add(OWNER, "booklet", OWNER, 1, title="درس")

    async def asyncTearDown(self):
        await self.db.close()
        self.temp.cleanup()

    async def test_restart_refunds_only_unsaved_paid_attempts_exactly_once(self):
        await self.db.spend_seconds(OWNER, 300, "fc-pending:1", operation_id="pending")
        await self.db.spend_seconds(OWNER, 200, "quiz-pending:1", operation_id="saved")
        quiz_id = await self.db.quiz_create_session(
            OWNER, self.item_id,
            [{"question": "پرسش", "options": ["a", "b", "c", "d"],
              "correct_index": 0, "explanation": "پاسخ"}],
            paid_charge_id="saved",
        )
        self.assertEqual(await self.db.available_seconds(OWNER), 1_500)
        await self.db.close()
        await self.db.connect()
        self.assertEqual(await self.db.recover_pending_learning_charges(), 1)
        self.assertEqual(await self.db.recover_pending_learning_charges(), 0)
        self.assertEqual(await self.db.available_seconds(OWNER), 1_800)
        self.assertIsNotNone(await self.db.quiz_get_session(quiz_id, OWNER))
        rows = await self.db.db.execute_fetchall(
            "SELECT operation_id, status FROM learning_charges ORDER BY operation_id"
        )
        self.assertEqual([(r[0], r[1]) for r in rows],
                         [("pending", "refunded"), ("saved", "finalized")])

    async def test_concurrent_refund_and_recovery_are_exactly_once_and_owner_scoped(self):
        await self.db.spend_seconds(OWNER, 300, "fc-pending:1", operation_id="one")
        self.assertFalse(await self.db.refund_learning_charge(OTHER, "one"))
        await asyncio.gather(
            self.db.refund_learning_charge(OWNER, "one"),
            self.db.refund_learning_charge(OWNER, "one"),
            self.db.recover_pending_learning_charges(),
        )
        self.assertEqual(await self.db.available_seconds(OWNER), 2_000)
        rows = await self.db.db.execute_fetchall(
            "SELECT COUNT(*) FROM ledger WHERE user_id = ? AND note LIKE 'refund:%'", (OWNER,)
        )
        self.assertEqual(rows[0][0], 1)

    async def test_artifact_and_paid_finalization_commit_or_rollback_together(self):
        await self.db.spend_seconds(OWNER, 300, "quiz-pending:1", operation_id="quiz")
        with self.assertRaises(ValueError):
            await self.db.quiz_create_session(
                OWNER, self.item_id, [{"question": "بدون گزینه"}], paid_charge_id="quiz"
            )
        self.assertEqual(await self.db.library_count_kind(OWNER, "quiz"), 0)
        self.assertEqual(await self.db.recover_pending_learning_charges(), 1)
        with self.assertRaises(ValueError):
            await self.db.quiz_create_session(
                OWNER, self.item_id,
                [{"question": "بازپرداخت‌شده", "options": ["a", "b", "c", "d"],
                  "correct_index": 0}],
                paid_charge_id="quiz",
            )
        self.assertEqual(await self.db.library_count_kind(OWNER, "quiz"), 0)
        self.assertEqual(await self.db.available_seconds(OWNER), 2_000)

    async def test_prorata_refund_failure_rolls_back_artifact_and_credit(self):
        for kind in ("quiz",):
            with self.subTest(kind=kind):
                prior_refunds = (await self.db.db.execute_fetchall(
                    "SELECT COUNT(*) FROM ledger WHERE note LIKE 'refund:%'"
                ))[0][0]
                await self.db.spend_seconds(OWNER, 300, kind, operation_id=kind)
                # Phase 5: the refund body lives on the billing repository;
                # the facade only delegates, so the seam to patch is there.
                refund = self.db._billing._refund_debit_locked

                # ``_refund`` binds the real method now, without consuming the
                # first positional argument the mock forwards to us.
                async def fail_after_credit(*args, _refund=refund, **kwargs):
                    await _refund(*args, **kwargs)
                    raise sqlite3.OperationalError("simulated failure after credit")

                with mock.patch.object(
                    self.db._billing, "_refund_debit_locked", side_effect=fail_after_credit
                ):
                    with self.assertRaises(sqlite3.OperationalError):
                        await self.db.quiz_create_session(
                            OWNER, self.item_id,
                            [{"question": "q", "options": ["a", "b", "c", "d"],
                              "correct_index": 0}],
                            paid_charge_id=kind, refund_seconds_value=100,
                        )
                for table in ("quiz_sessions", "quiz_questions"):
                    rows = await self.db.db.execute_fetchall(f"SELECT COUNT(*) FROM {table}")
                    self.assertEqual(rows[0][0], 0)
                self.assertEqual((await self.db.db.execute_fetchall(
                    "SELECT COUNT(*) FROM ledger WHERE note LIKE 'refund:%'"
                ))[0][0], prior_refunds)
                self.assertEqual((await self.db.db.execute_fetchall(
                    "SELECT status FROM learning_charges WHERE operation_id=?", (kind,)
                ))[0][0], "pending")
                self.assertTrue(await self.db.refund_learning_charge(OWNER, kind))
                self.assertEqual(await self.db.available_seconds(OWNER), 2000)

    async def test_duplicate_operation_id_never_creates_a_second_debit(self):
        await self.db.spend_seconds(OWNER, 300, "first", operation_id="same")
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.spend_seconds(OWNER, 300, "second", operation_id="same")
        self.assertEqual(await self.db.available_seconds(OWNER), 1_700)
        rows = await self.db.db.execute_fetchall("SELECT COUNT(*) FROM ledger WHERE kind = 'debit'")
        self.assertEqual(rows[0][0], 1)


















class DocumentChunkingRegressionTests(unittest.TestCase):
    def test_optimized_split_matches_original_on_varied_whitespace(self):
        import random

        from gamas.doc_extract import _split_paragraphs

        def original(text, limit):
            text = text.strip()
            if not text:
                return []
            if len(text) <= limit:
                return [text]
            pieces = []
            while len(text) > limit:
                window = text[:limit]
                cut = window.rfind("\n\n")
                if cut < limit // 2:
                    cut = window.rfind("\n")
                if cut < limit // 2:
                    cut = window.rfind(" ")
                if cut < limit // 2:
                    cut = limit
                pieces.append(text[:cut].strip())
                text = text[cut:].strip()
            if text:
                pieces.append(text)
            return [piece for piece in pieces if piece]

        rng = random.Random(42)
        for _ in range(200):
            text = "".join(rng.choice("الف ب ج\n\t\u00a0") for _ in range(rng.randrange(1, 900)))
            limit = rng.randrange(64, 180)
            self.assertEqual(_split_paragraphs(text, limit), original(text, limit))

    def test_long_section_keeps_all_words_and_source_locators(self):
        from gamas.doc_extract import DocSection, chunk_sections

        text = "آغاز " + "متن درسی " * 150_000 + "پایان"
        chunks = chunk_sections([DocSection("صفحهٔ ۱", "", text)], max_chars=6000)
        self.assertGreater(len(chunks), 100)
        self.assertTrue(all(len(chunk.text) <= 6000 and chunk.sources for chunk in chunks))
        bodies = " ".join(chunk.text.split("\n", 1)[1] for chunk in chunks)
        self.assertEqual(bodies.split(), text.split())




class ExtractedSizeLimitTests(unittest.TestCase):
    def test_separator_overhead_is_included_in_the_stored_text_limit(self):
        from gamas.doc_extract import DocExtractError, DocSection, extract_document

        sections = (DocSection("1", "", "a" * 10), DocSection("2", "", "b" * 10))
        with mock.patch("gamas.doc_extract.MAX_EXTRACTED_DOCUMENT_CHARS", 20), \
             mock.patch("gamas.doc_extract._pdf_sections", return_value=(sections, 2)), \
             self.assertRaises(DocExtractError):
            extract_document(Path("unused.pdf"), "pdf")

    def test_pdf_word_and_presentations_reject_oversized_text(self):
        from gamas.doc_extract import DocExtractError, extract_document
        from tests.test_doc_extract import make_docx_bytes, make_pdf_bytes, make_pptx_bytes

        with tempfile.TemporaryDirectory() as root, mock.patch(
            "gamas.doc_extract.MAX_EXTRACTED_DOCUMENT_CHARS", 20
        ):
            for name, source_type, payload in (
                ("large.pdf", "pdf", make_pdf_bytes()),
                ("large.docx", "docx", make_docx_bytes()),
                ("large.pptx", "pptx", make_pptx_bytes()),
            ):
                path = Path(root) / name
                path.write_bytes(payload)
                with self.subTest(name=name), self.assertRaisesRegex(DocExtractError, "چند بخش"):
                    extract_document(path, source_type)


