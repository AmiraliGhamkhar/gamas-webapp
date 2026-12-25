"""Explore bank seeding statements, for :mod:`gamas.explore_seed`.

Every function takes the caller's :class:`WriteSession`: the whole seed run
(retire legacy rows, insert new bank items, backfill source metadata) is one
``BEGIN IMMEDIATE`` transaction, and a dry run raises inside it to roll back.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .persistence.errors import Row
from .persistence.session import WriteSession


async def explore_seed_legacy_candidates(tx: WriteSession) -> list[Row]:
    return await tx.rows(
        "SELECT question_id, question_text FROM explore_questions "
        "WHERE status = 'approved' AND created_by IS NULL AND seed_key IS NULL",
    )


async def explore_seed_old_seeded(tx: WriteSession) -> list[Row]:
    return await tx.rows(
        "SELECT question_id, seed_key FROM explore_questions "
        "WHERE status = 'approved' AND created_by IS NULL AND seed_key IS NOT NULL",
    )


async def explore_seed_reject(tx: WriteSession, question_id: int) -> None:
    await tx.execute(
        "UPDATE explore_questions SET status = 'rejected' WHERE question_id = ?",
        (question_id,),
    )


async def explore_seed_existing_keys(tx: WriteSession) -> list[Row]:
    return await tx.rows(
        "SELECT seed_key FROM explore_questions WHERE seed_key IS NOT NULL",
    )


async def explore_seed_existing_texts(tx: WriteSession) -> list[Row]:
    return await tx.rows("SELECT question_id, question_text FROM explore_questions")


async def explore_seed_insert(tx: WriteSession, params: Sequence[Any]) -> None:
    """Add one approved curated question; ``params`` follow the column list."""
    await tx.execute(
        """
        INSERT INTO explore_questions(
            topic, difficulty, question_text, options_json,
            correct_index, explanation, status, created_by, created_at,
            seed_key, source_type, source_title, source_author,
            source_institution, source_url, source_year,
            source_page_or_section, evidence_level, verified_at, updated_at
        ) VALUES (
            ?, 'easy', ?, ?, ?, ?, 'approved', NULL, ?, ?,
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        )
        """,
        tuple(params),
    )


async def explore_seed_backfill_sources(
    tx: WriteSession, params: Sequence[Any]
) -> int:
    """Fill only empty source columns of one curated row; returns rows changed."""
    result = await tx.execute(
        """
        UPDATE explore_questions SET
            source_type = COALESCE(NULLIF(source_type, ''), ?),
            source_title = COALESCE(NULLIF(source_title, ''), ?),
            source_author = COALESCE(NULLIF(source_author, ''), ?),
            source_institution = COALESCE(NULLIF(source_institution, ''), ?),
            source_url = COALESCE(NULLIF(source_url, ''), ?),
            source_year = COALESCE(NULLIF(source_year, ''), ?),
            source_page_or_section = COALESCE(
                NULLIF(source_page_or_section, ''), ?),
            evidence_level = COALESCE(NULLIF(evidence_level, ''), ?),
            verified_at = COALESCE(NULLIF(verified_at, ''), ?),
            updated_at = ?
        WHERE seed_key = ?
          AND (source_title IS NULL OR source_title = '')
        """,
        tuple(params),
    )
    return max(int(result.rowcount or 0), 0)
