"""Regression tests for security, correctness, and stability fixes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import gc
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from gamas.capacity import LoopCooldownRegistry
from gamas.db import Database
from gamas.payment_gateway import PaymentGatewayConfigError, payment_gateway_from_env
from gamas.web.context import session_cookie_flags


class PonytailSecurityAndDbFixTests(unittest.IsolatedAsyncioTestCase):
    def test_production_gateway_requires_callback_base_url(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                "GAMAS_ENV": "production",
                "GAMAS_PAYMENT_PROVIDER": "zarinpal",
                "ZARINPAL_MERCHANT_ID": "12345678-1234-1234-1234-123456789012",
            },
            clear=True,
        ):
            with self.assertRaises(PaymentGatewayConfigError):
                payment_gateway_from_env()

        with mock.patch.dict(
            os.environ,
            {
                "GAMAS_ENV": "production",
                "GAMAS_PAYMENT_PROVIDER": "zarinpal",
                "ZARINPAL_MERCHANT_ID": "12345678-1234-1234-1234-123456789012",
                "GAMAS_PAYMENT_CALLBACK_BASE_URL": "https://gamas.ir",
            },
            clear=True,
        ):
            gw = payment_gateway_from_env()
            self.assertIsNotNone(gw)

    def test_forwarded_proto_gated_when_trusted_proxies_configured(self) -> None:
        with mock.patch.dict(os.environ, {"GAMAS_TRUSTED_PROXIES": "10.0.0.1"}, clear=False):
            secure_untrusted, _ = session_cookie_flags(
                {"REMOTE_ADDR": "203.0.113.5", "HTTP_X_FORWARDED_PROTO": "https"}
            )
            secure_trusted, _ = session_cookie_flags(
                {"REMOTE_ADDR": "10.0.0.1", "HTTP_X_FORWARDED_PROTO": "https"}
            )
            self.assertFalse(secure_untrusted)
            self.assertTrue(secure_trusted)

    async def test_loop_cooldown_registry_releases_gc_owners(self) -> None:
        reg = LoopCooldownRegistry()

        class _Owner:
            pass

        owner = _Owner()
        reg.set(owner, "route-a", 30.0)
        self.assertGreater(reg.remaining(owner, "route-a"), 0.0)
        del owner
        gc.collect()
        fresh = _Owner()
        self.assertEqual(reg.remaining(fresh, "route-a"), 0.0)

    async def test_db_payment_idempotency_receipt_and_clock_fixes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            now = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
            db = Database(Path(tmp) / "test.sqlite3", clock=lambda: now)
            await db.connect()
            try:
                await db.sync_plans(
                    [
                        {
                            "code": "p1",
                            "title": "Pack 1",
                            "price": 10000,
                            "credits": 600,
                            "validity_days": 30,
                            "active": True,
                            "sort_order": 1,
                        }
                    ]
                )
                await db.ensure_user(101, first_name="Ali")
                order, _ = await db.create_card_order(101, "p1", idempotency_key="same-key")
                with self.assertRaisesRegex(ValueError, "idempotency_key_plan_mismatch"):
                    await db.create_gateway_order(
                        101, "p1", provider="zarinpal", idempotency_key="same-key"
                    )

                pid = int(order["payment_id"])
                self.assertTrue(
                    await db.set_payment_receipt(pid, "r1.jpg", 101, receipt_hash="h1")
                )
                # Overwrite rejected once receipt_path is already set
                self.assertFalse(
                    await db.set_payment_receipt(pid, "r2.jpg", 101, receipt_hash="h2")
                )

                # forget_receipts writes no audit row when no payment matches
                cleared = await db.forget_receipts(["nonexistent.jpg"])
                self.assertEqual(cleared, 0)

                # all_payments clamps negative limit
                rows = await db.all_payments(limit=-1, offset=-5)
                self.assertEqual(len(rows), 1)

                # active_credit_expiry uses injected clock rather than SQLite wall clock
                await db.add_credit(101, 600, note="test", validity_days=5)
                expiry = await db.active_credit_expiry(101)
                self.assertIsNotNone(expiry)
                now = now + timedelta(days=10)
                self.assertIsNone(await db.active_credit_expiry(101))
            finally:
                await db.close()


class PrincipalHardeningUpgradeTests(unittest.IsolatedAsyncioTestCase):
    def test_polarity_contradiction_in_booklet_and_questions(self) -> None:
        from gamas.booklet.evidence.semantic import prose_claim_evidence
        from gamas.question_gen import SourceSection, validate_item
        from gamas.textnorm import has_negation, polarity_contradicts

        self.assertTrue(has_negation("مصرف این دارو در بارداری مجاز نیست."))
        self.assertFalse(has_negation("مصرف این دارو در بارداری مجاز است."))
        self.assertTrue(
            polarity_contradicts(
                "مصرف این دارو در بارداری مجاز است.",
                "مصرف این دارو در بارداری مجاز نیست.",
            )
        )
        # Non-negation words starting with ن must not trigger false positives
        self.assertFalse(has_negation("نیاز به نرم‌افزار جدید و نکته مهم در این بخش است."))

        source = "مصرف این دارو در دوران بارداری مجاز نیست و باید از آن پرهیز شود."
        notes = {
            "sections": [
                {
                    "heading": "داروشناسی",
                    "paragraphs": [
                        "مصرف این دارو در دوران بارداری مجاز است و توصیه می‌شود."
                    ],
                }
            ]
        }
        findings = prose_claim_evidence(source, notes)
        self.assertTrue(findings, "Polarity flip in booklet prose must be flagged")
        self.assertEqual(findings[0].risk, "high")

        sections = {
            1: SourceSection(
                section_id=1,
                heading="داروشناسی",
                text=source,
            )
        }
        bad_tf = {
            "type": "true_false",
            "section_id": 1,
            "stem": "مصرف این دارو در دوران بارداری مجاز است.",
            "is_true": True,
            "evidence": "مصرف این دارو در دوران بارداری مجاز نیست",
            "explanation": "طبق متن درس مصرف آن مجاز است.",
        }
        self.assertEqual(
            validate_item(bad_tf, sections=sections, difficulty="medium", explanations=True),
            "polarity_contradiction",
        )
        good_tf = {**bad_tf, "is_true": False}
        result = validate_item(good_tf, sections=sections, difficulty="medium", explanations=True)
        self.assertFalse(isinstance(result, str), f"Expected valid False item, got {result}")

    async def test_run_command_enforces_output_cap_and_rlimits(self) -> None:
        import sys
        from gamas.media import MediaToolError, run_command

        code, out, _err = await run_command(
            [sys.executable, "-c", "print('hello')"],
            timeout=10,
            max_output_bytes=4096,
        )
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "hello")

        with self.assertRaises(MediaToolError):
            await run_command(
                [sys.executable, "-c", "print('A' * 20000)"],
                timeout=10,
                max_output_bytes=1024,
            )

    def test_pdf_persian_presentation_forms_and_visual_bidi_repair(self) -> None:
        from gamas.doc_extract import _repair_pdf_persian_bidi

        # Normal logical Persian passes untouched
        logical = "الگوریتم مرتب‌سازی سریع در عمل کارآمد است."
        self.assertEqual(_repair_pdf_persian_bidi(logical), logical)

        # Visual-order reversed line with Arabic Presentation Forms (e.g. «تسا» + «رد»)
        visual_line = "\uFE95\uFEB4\uFE8E \uFEAD\uFEA9 123 \uFE91\uFEAE\uFE8E\uFEF4"
        repaired = _repair_pdf_persian_bidi(visual_line)
        self.assertIn("است", repaired)
        self.assertIn("در", repaired)
        self.assertIn("123", repaired)

    async def test_explore_smooth_discovery_has_no_negative_cliff(self) -> None:
        from datetime import datetime, timezone
        from gamas.explore_recommender import recommend_explore_page

        now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)

        class _FakeExplore:
            async def list_recent_impressions(self, _uid: int):
                return [
                    {"topic": "physics", "signal": 3, "shown_at": now.isoformat()},
                ]

            async def approved_candidates(self, _uid: int, max_candidates: int = 5000):
                return [
                    {
                        "question_id": 1,
                        "topic": "physics",
                        "difficulty": "easy",
                        "question_text": "Q1",
                        "options_json": '["A","B"]',
                        "created_at": now.isoformat(),
                        "evidence_level": "textbook",
                        "source_title": "Halliday",
                    },
                    {
                        "question_id": 2,
                        "topic": "chemistry",
                        "difficulty": "easy",
                        "question_text": "Q2",
                        "options_json": '["A","B"]',
                        "created_at": now.isoformat(),
                        "evidence_level": "textbook",
                        "source_title": "Atkins",
                    },
                ]

        class _FakeDb:
            explore = _FakeExplore()

        page = await recommend_explore_page(_FakeDb(), 1, limit=2, now=now)
        self.assertEqual(page.items[0]["topic"], "physics")
        self.assertGreater(
            page.items[0]["explain"]["score"],
            page.items[1]["explain"]["score"],
        )
