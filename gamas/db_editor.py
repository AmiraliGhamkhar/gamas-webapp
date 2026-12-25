"""Booklet editor persistence: editable sections and review questions.

Every method takes the acting ``user_id`` and checks it against the owning,
non-deleted Study Pack inside the same statement, so a guessed ``pack_id``,
``section_id`` or ``question_id`` of another user behaves exactly like a
missing row. Writes use optimistic concurrency: an edit names the ``version``
it was based on and a stale version is reported as a conflict, never applied.
"""

from __future__ import annotations

import json
from typing import Any

from .booklet_editor import seeds_from_notes
from .db_core import iso
from .question_gen import GeneratedQuestion, options_json

#: Hard cap on stored questions per booklet; more is refused, never trimmed.
MAX_QUESTIONS_PER_PACK = 500

_SECTION_COLUMNS = "section_id, pack_id, position, heading, body_md, extra_json, version, updated_at"
_QUESTION_COLUMNS = (
    "question_id, pack_id, section_id, position, qtype, difficulty, stem, options_json, "
    "correct_index, answer, explanation, origin, version, updated_at"
)
_OWNED_PACK = (
    "SELECT 1 FROM study_packs p WHERE p.pack_id = ? AND p.user_id = ? AND p.deleted_at IS NULL"
)


class QuestionLimitError(Exception):
    """The booklet already holds :data:`MAX_QUESTIONS_PER_PACK` questions."""


def section_dict(row: Any) -> dict[str, Any]:
    return {
        "section_id": int(row["section_id"]), "pack_id": int(row["pack_id"]),
        "position": int(row["position"]), "heading": str(row["heading"]),
        "body_md": str(row["body_md"]), "extra_json": str(row["extra_json"]),
        "version": int(row["version"]), "updated_at": str(row["updated_at"]),
    }


def question_dict(row: Any) -> dict[str, Any]:
    try:
        options = json.loads(str(row["options_json"] or "[]"))
    except ValueError:
        options = []
    return {
        "question_id": int(row["question_id"]), "pack_id": int(row["pack_id"]),
        "section_id": int(row["section_id"]) if row["section_id"] is not None else None,
        "position": int(row["position"]), "qtype": str(row["qtype"]),
        "difficulty": str(row["difficulty"]), "stem": str(row["stem"]),
        "options": [str(item) for item in options] if isinstance(options, list) else [],
        "correct_index": int(row["correct_index"]) if row["correct_index"] is not None else None,
        "answer": str(row["answer"]), "explanation": str(row["explanation"]),
        "origin": str(row["origin"]), "version": int(row["version"]),
        "updated_at": str(row["updated_at"]),
    }


class EditorRepository:
    def __init__(self, core: Any) -> None:
        self._core = core

    def _now(self) -> str:
        return iso(self._core._now())

    async def _fetch(self, sql: str, params: tuple[Any, ...]) -> list[Any]:
        return list(await self._core.db.execute_fetchall(sql, params))

    async def owned_pack(self, user_id: int, pack_id: int) -> dict[str, Any] | None:
        rows = await self._fetch(
            "SELECT pack_id, title, status, submission_id FROM study_packs "
            "WHERE pack_id = ? AND user_id = ? AND deleted_at IS NULL",
            (int(pack_id), int(user_id)),
        )
        return dict(rows[0]) if rows else None

    async def _notes_json(self, submission_id: Any) -> str | None:
        if submission_id is None:
            return None
        rows = await self._fetch(
            "SELECT notes_json FROM transcriptions WHERE submission_id = ?", (int(submission_id),)
        )
        value = rows[0]["notes_json"] if rows else None
        return str(value) if value else None

    async def booklet_notes_json(self, user_id: int, pack_id: int) -> str | None:
        pack = await self.owned_pack(user_id, pack_id)
        return await self._notes_json(pack["submission_id"]) if pack else None

    # ------------------------------------------------------------ sections

    async def list_sections(self, user_id: int, pack_id: int) -> list[dict[str, Any]]:
        rows = await self._fetch(
            f"SELECT {_SECTION_COLUMNS} FROM booklet_sections s "
            f"WHERE s.pack_id = ? AND s.user_id = ? AND EXISTS ({_OWNED_PACK}) "
            "ORDER BY s.position",
            (int(pack_id), int(user_id), int(pack_id), int(user_id)),
        )
        return [section_dict(row) for row in rows]

    async def ensure_sections(self, user_id: int, pack_id: int) -> list[dict[str, Any]] | None:
        """The pack's editable sections, seeded once; ``None`` when not editable."""
        pack = await self.owned_pack(user_id, pack_id)
        if pack is None:
            return None
        existing = await self.list_sections(user_id, pack_id)
        if existing:
            return existing
        notes_json = await self._notes_json(pack["submission_id"])
        seeds = seeds_from_notes(notes_json) if notes_json else []
        if not seeds:
            return None
        now = self._now()
        async with self._core._transaction():
            for seed in seeds:
                await self._core.db.execute(
                    "INSERT OR IGNORE INTO booklet_sections(pack_id, user_id, position, heading, "
                    "body_md, extra_json, version, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)",
                    (int(pack_id), int(user_id), seed.position, seed.heading, seed.body_md,
                     seed.extra_json, now, now),
                )
        return await self.list_sections(user_id, pack_id)

    async def update_section(
        self, user_id: int, pack_id: int, section_id: int, *,
        heading: str, body_md: str, expected_version: int,
    ) -> tuple[str, dict[str, Any] | None]:
        """``("ok"|"conflict"|"not_found", row)``; conflict returns the current row."""
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                "UPDATE booklet_sections SET heading = ?, body_md = ?, version = version + 1, "
                "updated_at = ? WHERE section_id = ? AND pack_id = ? AND user_id = ? "
                f"AND version = ? AND EXISTS ({_OWNED_PACK})",
                (heading, body_md, self._now(), int(section_id), int(pack_id), int(user_id),
                 int(expected_version), int(pack_id), int(user_id)),
            )
            changed = cursor.rowcount
        current = await self._section(user_id, pack_id, section_id)
        if current is None:
            return "not_found", None
        return ("ok" if changed else "conflict"), current

    async def _section(self, user_id: int, pack_id: int, section_id: int) -> dict[str, Any] | None:
        rows = await self._fetch(
            f"SELECT {_SECTION_COLUMNS} FROM booklet_sections s WHERE s.section_id = ? "
            f"AND s.pack_id = ? AND s.user_id = ? AND EXISTS ({_OWNED_PACK})",
            (int(section_id), int(pack_id), int(user_id), int(pack_id), int(user_id)),
        )
        return section_dict(rows[0]) if rows else None

    # ----------------------------------------------------------- questions

    async def list_questions(self, user_id: int, pack_id: int) -> list[dict[str, Any]]:
        rows = await self._fetch(
            f"SELECT {_QUESTION_COLUMNS} FROM booklet_questions q "
            f"WHERE q.pack_id = ? AND q.user_id = ? AND EXISTS ({_OWNED_PACK}) "
            "ORDER BY q.position, q.question_id",
            (int(pack_id), int(user_id), int(pack_id), int(user_id)),
        )
        return [question_dict(row) for row in rows]

    async def question(self, user_id: int, pack_id: int, question_id: int) -> dict[str, Any] | None:
        rows = await self._fetch(
            f"SELECT {_QUESTION_COLUMNS} FROM booklet_questions q WHERE q.question_id = ? "
            f"AND q.pack_id = ? AND q.user_id = ? AND EXISTS ({_OWNED_PACK})",
            (int(question_id), int(pack_id), int(user_id), int(pack_id), int(user_id)),
        )
        return question_dict(rows[0]) if rows else None

    async def _valid_section_id(self, user_id: int, pack_id: int, section_id: Any) -> int | None:
        if section_id is None:
            return None
        rows = await self._fetch(
            "SELECT section_id FROM booklet_sections WHERE section_id = ? AND pack_id = ? AND user_id = ?",
            (int(section_id), int(pack_id), int(user_id)),
        )
        if not rows:
            raise ValueError("unknown_section")
        return int(section_id)

    async def _next_position_locked(self, pack_id: int, adding: int) -> int:
        rows = await self._fetch(
            "SELECT COUNT(*) AS n, COALESCE(MAX(position) + 1, 0) AS next_pos "
            "FROM booklet_questions WHERE pack_id = ?",
            (int(pack_id),),
        )
        if int(rows[0]["n"]) + adding > MAX_QUESTIONS_PER_PACK:
            raise QuestionLimitError()
        return int(rows[0]["next_pos"])

    async def question_ids_for_job(self, user_id: int, pack_id: int, job_id: str) -> list[int]:
        """Questions an earlier attempt of ``job_id`` already stored (replay guard)."""
        rows = await self._fetch(
            "SELECT question_id FROM booklet_questions WHERE pack_id = ? AND user_id = ? "
            "AND job_id = ? ORDER BY position, question_id",
            (int(pack_id), int(user_id), str(job_id)),
        )
        return [int(row["question_id"]) for row in rows]

    async def question_count(self, pack_id: int) -> int:
        rows = await self._fetch("SELECT COUNT(*) AS n FROM booklet_questions WHERE pack_id = ?", (int(pack_id),))
        return int(rows[0]["n"])

    async def create_question(
        self, user_id: int, pack_id: int, fields: dict[str, Any], *, section_id: Any = None,
    ) -> dict[str, Any] | None:
        if await self.owned_pack(user_id, pack_id) is None:
            return None
        section = await self._valid_section_id(user_id, pack_id, section_id)
        now = self._now()
        async with self._core._transaction():
            position = await self._next_position_locked(pack_id, 1)
            cursor = await self._core.db.execute(
                "INSERT INTO booklet_questions(pack_id, user_id, section_id, position, qtype, "
                "difficulty, stem, options_json, correct_index, answer, explanation, origin, "
                "version, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'manual', 1, ?, ?)",
                (int(pack_id), int(user_id), section, position, fields["qtype"], fields["difficulty"],
                 fields["stem"], options_json(fields["options"]), fields["correct_index"],
                 fields["answer"], fields["explanation"], now, now),
            )
            question_id = int(cursor.lastrowid or 0)
        return await self.question(user_id, pack_id, question_id)

    async def update_question(
        self, user_id: int, pack_id: int, question_id: int, fields: dict[str, Any], *,
        expected_version: int, section_id: Any = None, keep_section: bool = True,
    ) -> tuple[str, dict[str, Any] | None]:
        current = await self.question(user_id, pack_id, question_id)
        if current is None:
            return "not_found", None
        section = current["section_id"] if keep_section else await self._valid_section_id(
            user_id, pack_id, section_id
        )
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                "UPDATE booklet_questions SET qtype = ?, difficulty = ?, stem = ?, options_json = ?, "
                "correct_index = ?, answer = ?, explanation = ?, section_id = ?, "
                "version = version + 1, updated_at = ? "
                "WHERE question_id = ? AND pack_id = ? AND user_id = ? AND version = ?",
                (fields["qtype"], fields["difficulty"], fields["stem"], options_json(fields["options"]),
                 fields["correct_index"], fields["answer"], fields["explanation"], section,
                 self._now(), int(question_id), int(pack_id), int(user_id), int(expected_version)),
            )
            changed = cursor.rowcount
        latest = await self.question(user_id, pack_id, question_id)
        if latest is None:
            return "not_found", None
        return ("ok" if changed else "conflict"), latest

    async def delete_question(self, user_id: int, pack_id: int, question_id: int) -> bool:
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                "DELETE FROM booklet_questions WHERE question_id = ? AND pack_id = ? AND user_id = ? "
                f"AND EXISTS ({_OWNED_PACK})",
                (int(question_id), int(pack_id), int(user_id), int(pack_id), int(user_id)),
            )
            return bool(cursor.rowcount)

    async def reorder_questions(
        self, user_id: int, pack_id: int, ordered_ids: list[int]
    ) -> list[dict[str, Any]] | None:
        """Apply a full new order; ``None`` when the id set is not the current set."""
        async with self._core._transaction():
            rows = await self._fetch(
                "SELECT question_id FROM booklet_questions WHERE pack_id = ? AND user_id = ? "
                f"AND EXISTS ({_OWNED_PACK})",
                (int(pack_id), int(user_id), int(pack_id), int(user_id)),
            )
            current = {int(row["question_id"]) for row in rows}
            if current != set(ordered_ids) or len(ordered_ids) != len(current):
                return None
            now = self._now()
            for position, question_id in enumerate(ordered_ids):
                await self._core.db.execute(
                    "UPDATE booklet_questions SET position = ?, updated_at = ? "
                    "WHERE question_id = ? AND position <> ?",
                    (position, now, int(question_id), position),
                )
        return await self.list_questions(user_id, pack_id)

    # ------------------------------------------------ generated questions

    async def insert_generated(
        self, user_id: int, pack_id: int, items: list[GeneratedQuestion], *, job_id: str,
    ) -> list[int]:
        """Append generated questions in one transaction; refuses past the cap."""
        ids: list[int] = []
        now = self._now()
        async with self._core._transaction():
            if not await self._fetch(_OWNED_PACK, (int(pack_id), int(user_id))):
                raise LookupError("pack not found")
            position = await self._next_position_locked(pack_id, len(items))
            for offset, item in enumerate(items):
                cursor = await self._core.db.execute(
                    "INSERT INTO booklet_questions(pack_id, user_id, section_id, position, qtype, "
                    "difficulty, stem, options_json, correct_index, answer, explanation, origin, "
                    "job_id, version, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'generated', ?, 1, ?, ?)",
                    (int(pack_id), int(user_id), item.section_id, position + offset, item.qtype,
                     item.difficulty, item.stem, options_json(item.options), item.correct_index,
                     item.answer, item.explanation, job_id, now, now),
                )
                ids.append(int(cursor.lastrowid or 0))
        return ids

    async def replace_generated(
        self, user_id: int, pack_id: int, question_id: int, item: GeneratedQuestion, *, job_id: str,
    ) -> bool:
        """Regenerate one question in place (version bump keeps editors honest)."""
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                "UPDATE booklet_questions SET qtype = ?, difficulty = ?, stem = ?, options_json = ?, "
                "correct_index = ?, answer = ?, explanation = ?, section_id = ?, origin = 'generated', "
                "job_id = ?, version = version + 1, updated_at = ? "
                "WHERE question_id = ? AND pack_id = ? AND user_id = ? "
                f"AND EXISTS ({_OWNED_PACK})",
                (item.qtype, item.difficulty, item.stem, options_json(item.options), item.correct_index,
                 item.answer, item.explanation, item.section_id, job_id, self._now(),
                 int(question_id), int(pack_id), int(user_id), int(pack_id), int(user_id)),
            )
            return bool(cursor.rowcount)
