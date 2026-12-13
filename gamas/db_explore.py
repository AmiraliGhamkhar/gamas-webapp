"""Explore-feed persistence slice: impressions and answered questions.

The recommendation engine itself (:mod:`gamas.explore_recommender`) reads rows;
this module owns the *writes* the HTTP routes used to inline, so every
``explore_impressions`` write — including the one that accompanies an answer
and feeds the rewards ledger — runs in exactly one place and inside the
transaction the caller started.
"""

from __future__ import annotations

from typing import Any

from .explore_sources import row_source_payload


class ExploreRepository:
    """Single-responsibility persistence slice for Explore interactions."""

    def __init__(self, core: Any) -> None:
        self._core = core

    async def list_recent_impressions(
        self, user_id: int, *, limit: int = 500
    ) -> list[dict[str, Any]]:
        """Recent impressions joined to their topics, newest impression first."""
        rows = await self._core.db.execute_fetchall(
            """
            SELECT i.question_id, i.shown_at, i.signal, q.topic
            FROM explore_impressions i
            JOIN explore_questions q ON q.question_id = i.question_id
            WHERE i.user_id = ?
            ORDER BY i.impression_id DESC
            LIMIT ?
            """,
            (int(user_id), max(1, min(1000, int(limit)))),
        )
        return [dict(r) for r in rows]

    async def approved_candidates(
        self, user_id: int, *, max_candidates: int
    ) -> list[dict[str, Any]]:
        """Approved questions the user has never seen, in id order.

        Seen questions are excluded in SQL — never in a post-filter over a capped
        window — so a question the user already met cannot consume a slot.
        """
        rows = await self._core.db.execute_fetchall(
            """
            SELECT question_id, topic, difficulty, question_text, options_json,
                   created_at, source_type, source_title, source_author,
                   source_institution, source_url, source_year,
                   source_page_or_section, evidence_level, verified_at
            FROM explore_questions
            WHERE status = 'approved'
              AND question_id NOT IN (
                  SELECT question_id FROM explore_impressions WHERE user_id = ?
              )
            ORDER BY question_id ASC
            LIMIT ?
            """,
            (int(user_id), int(max_candidates)),
        )
        return [dict(r) for r in rows]

    async def record_impression(
        self,
        user_id: int,
        question_id: int,
        *,
        dwell_ms: int,
        signal: int,
        shown_at: str,
    ) -> bool:
        """Insert one ``explore_impressions`` row; False when the question is not approved."""

        async with self._core._transaction():
            exists = await self._core.db.execute_fetchall(
                "SELECT 1 FROM explore_questions WHERE question_id = ? AND status = 'approved'",
                (int(question_id),),
            )
            if not exists:
                return False
            await self._core.db.execute(
                """
                INSERT INTO explore_impressions(user_id, question_id, shown_at, dwell_ms, signal)
                VALUES(?, ?, ?, ?, ?)
                """,
                (int(user_id), int(question_id), shown_at, int(dwell_ms), int(signal)),
            )
        return True

    async def answer_question(
        self,
        user_id: int,
        question_id: int,
        chosen_index: int,
        dwell_ms: int,
        *,
        shown_at: str,
    ) -> dict[str, Any] | None:
        """Record one exploration answer and grant points on a correct pick.

        Returns None when the question is missing or unapproved. All rows the
        answer creates (the impression and, on a correct pick, the rewards
        ledger entry) commit atomically in a single transaction.
        """
        rows = await self._core.db.execute_fetchall(
            """
            SELECT correct_index, explanation, source_type,
                   source_title, source_author, source_institution,
                   source_url, source_year, source_page_or_section,
                   evidence_level
            FROM explore_questions
            WHERE question_id = ? AND status = 'approved'
            """,
            (int(question_id),),
        )
        first = next(iter(rows), None)
        if first is None:
            return None
        correct_idx = int(first["correct_index"])
        is_correct = 1 if int(chosen_index) == correct_idx else 0
        now = shown_at
        points_awarded = 0
        async with self._core._transaction():
            await self._core.db.execute(
                """
                INSERT INTO explore_impressions(user_id, question_id, shown_at, dwell_ms, signal, is_correct)
                VALUES(?, ?, ?, ?, 3, ?)
                """,
                (int(user_id), int(question_id), now, max(0, int(dwell_ms)), is_correct),
            )
            if is_correct:
                ref_id = f"explore_q:{int(question_id)}"
                cur = await self._core.db.execute(
                    """
                    INSERT OR IGNORE INTO reward_points_ledger(user_id, delta, reason, ref_id, created_at)
                    VALUES(?, 10, 'explore_correct_answer', ?, ?)
                    """,
                    (int(user_id), ref_id, now),
                )
                if cur.rowcount > 0:
                    points_awarded = 10
        # The citation travels with the answer result too, so a card answered
        # before its feed payload was enriched still renders its source panel.
        source = row_source_payload(dict(first))
        return {
            "is_correct": bool(is_correct),
            "correct_index": correct_idx,
            "explanation": first["explanation"] or "",
            "points_awarded": points_awarded,
            "source": source,
            "verified": source is not None,
        }


def explore_repository(core: Any) -> ExploreRepository:
    return ExploreRepository(core)
