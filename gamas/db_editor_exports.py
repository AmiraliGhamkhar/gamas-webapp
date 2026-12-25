"""Versioned booklet editor exports (migration 062).

Every export job adds a new ``export_no`` for its pack (shared by the formats
it rendered) and never overwrites an earlier export or the pack's original
booklet files. The newest ``keep`` exports of a pack are retained; older ones
are deleted in the same transaction that adds the new one, so a crash can never
leave a pack without its newest complete export. A retried job reuses its own
``export_no`` (keyed by ``job_id``), so a retry never creates a duplicate.

Bytes stay in this private SQLite store; reads always re-check ownership of the
non-deleted pack.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from typing import Any

from .db_core import iso

#: Hard bounds of the retention setting ``BOOKLET_EXPORT_KEEP``.
MIN_EXPORT_KEEP = 1
MAX_EXPORT_KEEP = 50
DEFAULT_EXPORT_KEEP = 5

_OWNED_PACK = (
    "SELECT 1 FROM study_packs p WHERE p.pack_id = ? AND p.user_id = ? AND p.deleted_at IS NULL"
)
_META = "export_id, pack_id, export_no, format, job_id, filename, content_type, byte_size, sha256, created_at"


@dataclass(frozen=True)
class ExportFile:
    format: str
    filename: str
    content_type: str
    content: bytes


def versioned_filename(filename: str, export_no: int) -> str:
    """``جزوه - X.pdf`` → ``جزوه - X - ویرایش 3.pdf`` (the number is the export's)."""
    stem, dot, ext = filename.rpartition(".")
    if not dot or not stem:
        stem, ext = filename, ""
    suffix = f" - ویرایش {int(export_no)}"
    return f"{stem}{suffix}.{ext}" if ext else f"{stem}{suffix}"


def _file_dict(row: Any) -> dict[str, Any]:
    return {
        "export_id": int(row["export_id"]), "format": str(row["format"]),
        "filename": str(row["filename"]), "content_type": str(row["content_type"]),
        "byte_size": int(row["byte_size"]), "sha256": str(row["sha256"]),
    }


def group_exports(rows: list[Any]) -> list[dict[str, Any]]:
    """Rows (newest first) grouped into one entry per ``export_no``."""
    grouped: dict[int, dict[str, Any]] = {}
    for row in rows:
        number = int(row["export_no"])
        entry = grouped.setdefault(number, {
            "export_no": number, "job_id": str(row["job_id"]),
            "created_at": str(row["created_at"]), "files": [],
        })
        entry["files"].append(_file_dict(row))
    return list(grouped.values())


class ExportRepository:
    def __init__(self, core: Any) -> None:
        self._core = core

    async def _fetch(self, sql: str, params: tuple[Any, ...]) -> list[Any]:
        return list(await self._core.db.execute_fetchall(sql, params))

    async def add_export(
        self, user_id: int, pack_id: int, *, job_id: str, files: list[ExportFile], keep: int,
    ) -> tuple[int, list[int]]:
        """Store one export's files; returns ``(export_no, pruned_export_nos)``."""
        keep = max(MIN_EXPORT_KEEP, min(MAX_EXPORT_KEEP, int(keep)))
        now = iso(self._core._now())
        async with self._core._transaction():
            if not await self._fetch(_OWNED_PACK, (int(pack_id), int(user_id))):
                raise LookupError("pack not found")
            previous = await self._fetch(
                "SELECT export_no FROM booklet_exports WHERE pack_id = ? AND job_id = ? LIMIT 1",
                (int(pack_id), str(job_id)),
            )
            if previous:
                number = int(previous[0]["export_no"])
            else:
                rows = await self._fetch(
                    "SELECT COALESCE(MAX(export_no), 0) + 1 AS n FROM booklet_exports WHERE pack_id = ?",
                    (int(pack_id),),
                )
                number = int(rows[0]["n"])
            for item in files:
                await self._core.db.execute(
                    "INSERT INTO booklet_exports(pack_id, user_id, export_no, format, job_id, filename, "
                    "content_type, byte_size, sha256, content, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(pack_id, export_no, format) DO UPDATE SET filename = excluded.filename, "
                    "content_type = excluded.content_type, byte_size = excluded.byte_size, "
                    "sha256 = excluded.sha256, content = excluded.content",
                    (int(pack_id), int(user_id), number, item.format, str(job_id),
                     versioned_filename(item.filename, number),
                     item.content_type, len(item.content), hashlib.sha256(item.content).hexdigest(),
                     item.content, now),
                )
            pruned = await self._prune_locked(pack_id, keep)
        return number, pruned

    async def _prune_locked(self, pack_id: int, keep: int) -> list[int]:
        rows = await self._fetch(
            "SELECT DISTINCT export_no FROM booklet_exports WHERE pack_id = ? ORDER BY export_no DESC",
            (int(pack_id),),
        )
        stale = [int(row["export_no"]) for row in rows[keep:]]
        if stale:
            await self._core.db.execute(
                "DELETE FROM booklet_exports WHERE pack_id = ? AND export_no <= ?",
                (int(pack_id), max(stale)),
            )
        return stale

    async def list_exports(self, user_id: int, pack_id: int) -> list[dict[str, Any]]:
        rows = await self._fetch(
            f"SELECT {_META} FROM booklet_exports e WHERE e.pack_id = ? AND e.user_id = ? "
            f"AND EXISTS ({_OWNED_PACK}) ORDER BY e.export_no DESC, e.format",
            (int(pack_id), int(user_id), int(pack_id), int(user_id)),
        )
        return group_exports(rows)

    async def export_file(self, user_id: int, pack_id: int, export_id: int) -> dict[str, Any] | None:
        rows = await self._fetch(
            f"SELECT {_META}, content FROM booklet_exports e WHERE e.export_id = ? AND e.pack_id = ? "
            f"AND e.user_id = ? AND EXISTS ({_OWNED_PACK})",
            (int(export_id), int(pack_id), int(user_id), int(pack_id), int(user_id)),
        )
        if not rows:
            return None
        return {**_file_dict(rows[0]), "export_no": int(rows[0]["export_no"]),
                "content": bytes(rows[0]["content"])}
