"""Published blog read model; draft writes are deliberately not exposed."""

from __future__ import annotations

import json
from typing import Any

from .db_core import _rows

# Both routes use the same publication condition. Invalid or future timestamps
# cannot make an article public. Fields are text, not trusted HTML.
_PUBLIC = "status = 'published' AND julianday(published_at) <= julianday('now')"
_FIELDS = (
    "slug, title, excerpt, category, tags_json, cover_url, reading_minutes, "
    "seo_title, seo_description, author_name, published_at, updated_at"
)


def _article(row: Any) -> dict[str, Any]:
    result = dict(row)
    try:
        tags = json.loads(result.pop("tags_json"))
    except (TypeError, ValueError):
        tags = []
    result["tags"] = tags if isinstance(tags, list) and all(isinstance(t, str) for t in tags) else []
    return result


class BlogRepository:
    def __init__(self, core: Any) -> None:
        self._core = core

    async def list_published(self, *, limit: int, offset: int) -> dict[str, Any]:
        limit = max(1, min(50, int(limit)))
        offset = max(0, min(1_000_000, int(offset)))
        rows = await _rows(
            self._core.read_db,
            f"SELECT {_FIELDS} FROM blog_articles WHERE {_PUBLIC} "
            "ORDER BY julianday(published_at) DESC, article_id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        totals = await _rows(self._core.read_db, f"SELECT COUNT(*) FROM blog_articles WHERE {_PUBLIC}")
        return {"articles": [_article(row) for row in rows], "limit": limit,
                "offset": offset, "total": int(totals[0][0])}

    async def published_by_slug(self, slug: str) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            f"SELECT {_FIELDS}, body_text FROM blog_articles WHERE {_PUBLIC} AND slug = ?",
            (slug,),
        )
        return _article(rows[0]) if rows else None
