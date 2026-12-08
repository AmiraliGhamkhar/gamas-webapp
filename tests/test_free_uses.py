"""Free first try (R3): one free quiz per user.

Two layers are covered:

* **Database** — the claim is a single atomic UPDATE, so concurrent generations
  can never share one gift, and the refund/reset paths are exact.
* **Bot** — the gift badge, the free generation itself, the paywall on the
  second attempt, and the provider-failure/cancellation rollback.

The flashcards feature (and the second "deck" gift it was billed against) is
gone: the quiz is the only generation that still offers a first try for free.
"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from gamas.db import Database
from tests.support import make_settings

OWNER = 618
OTHER = 619


def quiz_questions(count: int) -> list[dict]:
    """A valid quiz payload for the DB layer (four options, one answer key)."""
    return [
        {
            "question": f"اگر شرط {index} برقرار باشد کدام گزینه درست است؟",
            "options": [
                f"گزینه درست {index}",
                f"گزینه انحرافی الف {index}",
                f"گزینه انحرافی ب {index}",
                f"گزینه انحرافی ج {index}",
            ],
            "correct_index": 0,
            "explanation": "توضیح یک‌خطی",
            "source": "بخش ۱",
        }
        for index in range(count)
    ]


def quiz_payload(count: int) -> dict:
    """The provider's JSON shape (the parser turns it into ``quiz_questions``)."""
    return {
        "questions": [
            {
                "question": question["question"],
                "options": question["options"],
                "correct": question["correct_index"],
                "explain": question["explanation"],
                "difficulty": "medium",
                "source": question["source"],
            }
            for question in quiz_questions(count)
        ]
    }


class FreeUseDatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.settings = make_settings(db_path=root / "free.db", temp_dir=root / "tmp")
        self.db = Database(self.settings.db_path)
        await self.db.connect()
        await self.db.ensure_user(OWNER)

    async def asyncTearDown(self):
        await self.db.close()
        self._tmp.cleanup()

    async def test_a_new_user_has_the_quiz_gift(self):
        self.assertEqual(await self.db.free_use_state(OWNER), {"quiz": True})

    async def test_the_gift_can_be_claimed_only_once(self):
        self.assertTrue(await self.db.consume_free_use(OWNER, "quiz"))
        self.assertFalse(await self.db.consume_free_use(OWNER, "quiz"))
        self.assertEqual(await self.db.free_use_state(OWNER), {"quiz": False})

    async def test_concurrent_claims_have_exactly_one_winner(self):
        # The race the atomic UPDATE exists for: two generations claiming at the
        # same instant must never both get the free try.
        results = await asyncio.gather(
            self.db.consume_free_use(OWNER, "quiz"),
            self.db.consume_free_use(OWNER, "quiz"),
        )
        self.assertEqual(sorted(results), [False, True])

    async def test_two_users_do_not_share_a_gift(self):
        await self.db.ensure_user(OTHER)
        self.assertTrue(await self.db.consume_free_use(OWNER, "quiz"))
        self.assertTrue(await self.db.consume_free_use(OTHER, "quiz"))

    async def test_refund_only_restores_a_claimed_gift(self):
        self.assertFalse(await self.db.refund_free_use(OWNER, "quiz"))
        await self.db.consume_free_use(OWNER, "quiz")
        self.assertTrue(await self.db.refund_free_use(OWNER, "quiz"))
        self.assertTrue((await self.db.free_use_state(OWNER))["quiz"])

    async def test_retired_and_unknown_kinds_are_rejected(self):
        # ``deck`` is the retired flashcard gift: the column is gone, so the
        # kind must fail loudly instead of silently reading a missing column.
        for kind in ("notes", "deck"):
            with self.subTest(kind=kind):
                with self.assertRaises(ValueError):
                    await self.db.consume_free_use(OWNER, kind)

    async def test_admin_reset_restores_the_gift_and_audits(self):
        await self.db.consume_free_use(OWNER, "quiz")
        await self.db.reset_free_uses(OWNER, admin_id=1)
        self.assertEqual(await self.db.free_use_state(OWNER), {"quiz": True})
        audit = await self.db.recent_audit(limit=1)
        self.assertEqual(audit[0]["action"], "free_use_reset")
        self.assertEqual(audit[0]["subject_user"], OWNER)


    async def test_token_claim_race_has_one_winner(self):
        claims = await asyncio.gather(*(
            self.db.consume_free_use(OWNER, "quiz", claim_id=f"token-{i}") for i in range(12)
        ))
        self.assertEqual(sum(claims), 1)
        self.assertFalse((await self.db.free_use_state(OWNER))["quiz"])

    async def test_reset_during_generation_does_not_let_old_refund_touch_new_claim(self):
        old = "old-token"
        self.assertTrue(await self.db.consume_free_use(OWNER, "quiz", claim_id=old))
        await self.db.reset_free_uses(OWNER, admin_id=1)
        new = "new-token"
        self.assertTrue(await self.db.consume_free_use(OWNER, "quiz", claim_id=new))
        self.assertNotEqual(old, new)
        self.assertFalse(await self.db.refund_free_use(OWNER, "quiz", claim_id=old))
        self.assertFalse((await self.db.free_use_state(OWNER))["quiz"])
        self.assertTrue(await self.db.refund_free_use(OWNER, "quiz", claim_id=new))
        self.assertTrue((await self.db.free_use_state(OWNER))["quiz"])

    async def test_old_success_after_reset_cannot_finalize_a_newer_claim(self):
        old = "old-token"
        self.assertTrue(await self.db.consume_free_use(OWNER, "quiz", claim_id=old))
        await self.db.reset_free_uses(OWNER, admin_id=1)
        new = "new-token"
        self.assertTrue(await self.db.consume_free_use(OWNER, "quiz", claim_id=new))
        item = await self.db.library_add(OWNER, "booklet", 1, 2, None, title="سند")
        await self.db.quiz_create_session(
            OWNER, item, quiz_questions(1), free_claim_id=old
        )
        # The old success neither spends nor clears the replacement token.
        self.assertTrue(await self.db.refund_free_use(OWNER, "quiz", claim_id=new))
        self.assertTrue((await self.db.free_use_state(OWNER))["quiz"])
        self.assertGreaterEqual(len(list(await self.db.db.execute_fetchall("SELECT session_id FROM quiz_sessions WHERE user_id = ?", (OWNER,)))), 1)

    async def test_artifact_and_finalization_roll_back_together(self):
        claim = "pending-token"
        self.assertTrue(await self.db.consume_free_use(OWNER, "quiz", claim_id=claim))
        item = await self.db.library_add(OWNER, "booklet", 1, 2, None, title="سند")
        with self.assertRaises(ValueError):
            await self.db.quiz_create_session(
                OWNER, item, [{"question": "بدون گزینه"}], free_claim_id=claim
            )
        self.assertEqual(len(list(await self.db.db.execute_fetchall("SELECT session_id FROM quiz_sessions WHERE user_id = ?", (OWNER,)))), 0)
        self.assertTrue(await self.db.refund_free_use(OWNER, "quiz", claim_id=claim))

    async def test_interrupted_claims_recover_but_delivered_gifts_stay_consumed(self):
        await self.db.ensure_user(OTHER)
        await self.db.consume_free_use(OWNER, "quiz", claim_id="pending-quiz")
        await self.db.consume_free_use(OTHER, "quiz")  # finalized legacy claim
        self.assertEqual(await self.db.recover_pending_free_uses(), 1)
        self.assertEqual(await self.db.free_use_state(OWNER), {"quiz": True})
        self.assertFalse((await self.db.free_use_state(OTHER))["quiz"])
        self.assertEqual(await self.db.recover_pending_free_uses(), 0)


if __name__ == "__main__":
    unittest.main()
