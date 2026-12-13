"""Blog repository: public published reads plus the administrative write model.

Public reads only ever expose rows that satisfy :data:`_PUBLIC` — a
``published`` status with a non-future timestamp — on both the list and the
detail path, so a draft, an archived article or a scheduled timestamp can
never leak. The administrative half implements the full lifecycle (create,
edit, publish, unpublish, archive, delete) with unique predictable slugs,
field validation and an audit row written inside the same transaction as the
change, so every sensitive action is attributable and cannot be observed
half-applied.

Article bodies are stored as Markdown (``body_format = 'markdown'``) or as
legacy plain text. Fields are text, never trusted HTML: the client renders
Markdown through its allowlist renderer and escapes everything else, so
storing a payload such as ``<script>`` is inert by construction.
"""

from __future__ import annotations
from .errors import GamasError

import json
import math
import re
import sqlite3
import unicodedata
from typing import Any

from .db_core import _rows, iso

# Both public routes use the same publication condition. Invalid or future
# timestamps cannot make an article public. Fields are text, not trusted HTML.
_PUBLIC = "status = 'published' AND julianday(published_at) <= julianday('now')"
_FIELDS = (
    "slug, title, excerpt, category, tags_json, cover_url, reading_minutes, "
    "seo_title, seo_description, author_name, published_at, updated_at"
)
_ADMIN_FIELDS = (
    "article_id, slug, title, body_text, body_format, excerpt, category, "
    "tags_json, cover_url, reading_minutes, seo_title, seo_description, "
    "author_name, author_user_id, status, created_at, updated_at, published_at"
)

_STATUSES = ("draft", "published", "archived")
#: ``\w`` with Unicode covers Persian letters; slugs stay URL-safe because
#: percent-encoding handles non-ASCII and the client always encodes them.
_SLUG_RE = re.compile(r"[0-9a-z\u0600-\u06ff]+(?:-[0-9a-z\u0600-\u06ff]+)*")
_TITLE_MAX = 200
_EXCERPT_MAX = 600
_BODY_MAX = 400_000
_CATEGORY_MAX = 80
_TAG_MAX = 40
_TAG_LIMIT = 12
_SEO_TITLE_MAX = 200
_SEO_DESC_MAX = 300
_SLUG_MAX = 160


class BlogError(GamasError):
    """Stable machine code plus the HTTP status the route should answer."""

    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


_SLUG_CHAR_RE = re.compile(r"[0-9a-z\u0600-\u06ff]")


def slugify(title: str) -> str:
    """A predictable slug from a title matching :data:`_SLUG_RE`.

    Persian letters (U+0600–U+06FF) and ASCII alphanumerics stay intact;
    accented Latin letters fold to ASCII base letters (e.g. ``é`` → ``e``);
    all other characters collapse into single hyphens so generated slugs are
    always reachable on ``GET /api/v1/blog/<slug>``. An empty result falls
    back to ``article``.
    """
    normalized = unicodedata.normalize("NFKC", str(title or "")).lower()
    parts: list[str] = []
    current: list[str] = []
    for ch in normalized:
        if unicodedata.category(ch) == "Mn":
            # Drop combining marks (e.g. Persian hamza-above ٔ in نکتهٔ) without splitting the word.
            continue
        if _SLUG_CHAR_RE.fullmatch(ch):
            current.append(ch)
            continue
        # Fold accented Latin letters (e.g. café -> cafe) to ASCII base chars
        # without decomposing Persian/Arabic letters into combining marks.
        decomposed = unicodedata.normalize("NFKD", ch)
        ascii_base = "".join(c for c in decomposed if "a" <= c <= "z" or "0" <= c <= "9")
        if ascii_base:
            current.append(ascii_base)
        elif current:
            parts.append("".join(current))
            current = []
    if current:
        parts.append("".join(current))
    slug = "-".join(parts)[:_SLUG_MAX].strip("-")
    return slug or "article"


#: ZWNJ/ZWJ are format characters but essential to Persian orthography
#: («برنامه‌ریزی»); every other control/format character is stripped so an
#: article can never smuggle bidi overrides or terminal escapes into readers'
#: screens.
_SAFE_FORMAT = {"‌", "‍"}


def _kept(ch: str) -> bool:
    category = unicodedata.category(ch)
    if category == "Cc":
        return False
    if category == "Cf" and ch not in _SAFE_FORMAT:
        return False
    return True


def _single_line(value: Any, max_len: int, *, required: bool = False) -> str:
    text = " ".join(str(value if value is not None else "").split())
    text = "".join(ch for ch in text if _kept(ch))
    if required and not text:
        raise BlogError("invalid_title" if max_len == _TITLE_MAX else "invalid_field")
    return text[:max_len]


def _body_text(value: Any) -> str:
    text = str(value if value is not None else "")
    text = "".join(ch for ch in text if _kept(ch) or ch in "\n\t")
    if not text.strip():
        raise BlogError("invalid_body")
    return text[:_BODY_MAX]


def _validate_slug(value: Any) -> str:
    slug = str(value if value is not None else "").strip().lower()
    if not slug or len(slug) > _SLUG_MAX or not _SLUG_RE.fullmatch(slug):
        raise BlogError("invalid_slug")
    return slug


def _validate_cover(value: Any) -> str | None:
    raw = str(value if value is not None else "").strip()
    if not raw:
        return None
    if (
        len(raw) > 1000
        or raw.startswith("//")
        or not (raw.startswith("https://") or raw.startswith("http://") or raw.startswith("/"))
    ):
        raise BlogError("invalid_cover_url")
    return raw


def _validate_tags(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise BlogError("invalid_tags")
    tags: list[str] = []
    for item in value:
        tag = _single_line(item, _TAG_MAX)
        if tag and tag not in tags:
            tags.append(tag)
        if len(tags) >= _TAG_LIMIT:
            break
    return tags


def _reading_minutes(body: str) -> int:
    words = len(str(body).split())
    return max(1, int(math.ceil(words / 200.0)))


def _article(row: Any) -> dict[str, Any]:
    result = dict(row)
    try:
        tags = json.loads(result.pop("tags_json"))
    except (TypeError, ValueError):
        tags = []
    result["tags"] = tags if isinstance(tags, list) and all(isinstance(t, str) for t in tags) else []
    return result


def _tag_clause(tag: str) -> tuple[str, str]:
    """Portable membership test for a tags_json array (no JSON1 dependency)."""
    needle = (
        json.dumps(str(tag), ensure_ascii=False)
        .strip('"')
        .replace("\\", "\\\\")
        .replace("%", r"\%")
        .replace("_", r"\_")
    )
    return "tags_json LIKE ? ESCAPE '\\'", f'%"{needle}"%'


class BlogRepository:
    def __init__(self, core: Any) -> None:
        self._core = core

    # ------------------------------------------------------------- public read
    async def list_published(
        self,
        *,
        limit: int,
        offset: int,
        category: str | None = None,
        tag: str | None = None,
    ) -> dict[str, Any]:
        limit = max(1, min(50, int(limit)))
        offset = max(0, min(1_000_000, int(offset)))
        where, params = _PUBLIC, []
        if category:
            where += " AND category = ?"
            params.append(_single_line(category, _CATEGORY_MAX))
        if tag:
            clause, needle = _tag_clause(str(tag))
            where += f" AND {clause}"
            params.append(needle)
        rows = await _rows(
            self._core.read_db,
            f"SELECT {_FIELDS} FROM blog_articles WHERE {where} "
            "ORDER BY julianday(published_at) DESC, article_id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        totals = await _rows(
            self._core.read_db,
            f"SELECT COUNT(*) FROM blog_articles WHERE {where}",
            params,
        )
        return {"articles": [_article(row) for row in rows], "limit": limit,
                "offset": offset, "total": int(totals[0][0])}

    async def published_by_slug(self, slug: str) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            f"SELECT {_FIELDS}, body_text, body_format FROM blog_articles "
            f"WHERE {_PUBLIC} AND slug = ?",
            (str(slug),),
        )
        return _article(rows[0]) if rows else None

    async def taxonomy(self) -> dict[str, Any]:
        """Categories and tags of *published* articles with live counts."""
        category_rows = await _rows(
            self._core.read_db,
            f"SELECT category, COUNT(*) FROM blog_articles WHERE {_PUBLIC} "
            "AND category <> '' GROUP BY category ORDER BY COUNT(*) DESC, category",
        )
        tag_rows = await _rows(
            self._core.read_db,
            f"SELECT tags_json FROM blog_articles WHERE {_PUBLIC}",
        )
        counts: dict[str, int] = {}
        for row in tag_rows:
            try:
                tags = json.loads(row[0])
            except (TypeError, ValueError):
                continue
            if not isinstance(tags, list):
                continue
            for tag in tags:
                if isinstance(tag, str) and tag:
                    counts[tag] = counts.get(tag, 0) + 1
        tags = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return {
            "categories": [
                {"name": str(row[0]), "count": int(row[1])} for row in category_rows
            ],
            "tags": [{"name": name, "count": count} for name, count in tags],
        }

    # ---------------------------------------------------------- admin read
    async def admin_list(
        self, *, status: str | None = None, query: str | None = None,
        limit: int = 25, offset: int = 0,
    ) -> dict[str, Any]:
        limit = max(1, min(100, int(limit)))
        offset = max(0, min(1_000_000, int(offset)))
        where, params = "1 = 1", []
        if status:
            if status not in _STATUSES:
                raise BlogError("invalid_status")
            where += " AND status = ?"
            params.append(status)
        if query:
            token = _single_line(query, 120)
            if token:
                where += " AND (title LIKE ? ESCAPE '\\' OR slug LIKE ? ESCAPE '\\')"
                escaped = token.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
                params.extend([f"%{escaped}%", f"%{escaped}%"])
        rows = await _rows(
            self._core.read_db,
            f"SELECT {_ADMIN_FIELDS} FROM blog_articles WHERE {where} "
            "ORDER BY updated_at DESC, article_id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        totals = await _rows(
            self._core.read_db,
            f"SELECT COUNT(*) FROM blog_articles WHERE {where}",
            params,
        )
        status_rows = await _rows(
            self._core.read_db,
            "SELECT status, COUNT(*) FROM blog_articles GROUP BY status",
        )
        return {
            "articles": [_article(row) for row in rows],
            "limit": limit,
            "offset": offset,
            "total": int(totals[0][0]),
            "counts": {str(row[0]): int(row[1]) for row in status_rows},
        }

    async def admin_get(self, article_id: int) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            f"SELECT {_ADMIN_FIELDS} FROM blog_articles WHERE article_id = ?",
            (int(article_id),),
        )
        return _article(rows[0]) if rows else None

    # -------------------------------------------------------------- writes
    async def _slug_available(self, slug: str, *, excluding: int | None = None) -> bool:
        query = "SELECT 1 FROM blog_articles WHERE slug = ?"
        params: list[Any] = [slug]
        if excluding is not None:
            query += " AND article_id != ?"
            params.append(int(excluding))
        rows = await _rows(self._core.db, query, params)
        return not rows

    async def _unique_slug(self, title: str, requested: Any, *, excluding: int | None = None) -> str:
        if requested:
            slug = _validate_slug(requested)
            if not await self._slug_available(slug, excluding=excluding):
                raise BlogError("slug_taken", 409)
            return slug
        base = slugify(title)
        candidate = base
        suffix = 2
        while not await self._slug_available(candidate, excluding=excluding):
            candidate = f"{base}-{suffix}"
            suffix += 1
            if suffix > 10_000:
                raise BlogError("slug_conflict", 409)
        return candidate

    async def create(
        self,
        payload: dict[str, Any],
        *,
        actor_id: int,
        author_name: str = "",
    ) -> dict[str, Any]:
        title = _single_line(payload.get("title"), _TITLE_MAX, required=True)
        body = _body_text(payload.get("body_text"))
        now = iso(self._core._now())
        excerpt = _single_line(payload.get("excerpt"), _EXCERPT_MAX)
        category = _single_line(payload.get("category"), _CATEGORY_MAX)
        tags = _validate_tags(payload.get("tags"))
        cover = _validate_cover(payload.get("cover_url"))
        seo_title = _single_line(payload.get("seo_title"), _SEO_TITLE_MAX)
        seo_desc = _single_line(payload.get("seo_description"), _SEO_DESC_MAX)
        author = _single_line(payload.get("author_name") or author_name, 120)
        minutes = _reading_minutes(body)
        requested_slug = payload.get("slug")
        try:
            async with self._core._transaction():
                slug = await self._unique_slug(title, requested_slug)
                cursor = await self._core.db.execute(
                    "INSERT INTO blog_articles(slug, title, body_text, body_format, "
                    "excerpt, category, tags_json, cover_url, reading_minutes, "
                    "seo_title, seo_description, author_name, author_user_id, "
                    "status, created_at, updated_at, published_at) "
                    "VALUES (?, ?, ?, 'markdown', ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                    "'draft', ?, ?, NULL)",
                    (
                        slug, title, body, excerpt, category, json.dumps(tags, ensure_ascii=False),
                        cover, minutes, seo_title, seo_desc, author,
                        int(actor_id), now, now,
                    ),
                )
                article_id = int(cursor.lastrowid or 0)
                await self._core.db.execute(
                    "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                    "VALUES (?, 'article_create', ?, NULL, ?)",
                    (int(actor_id), f"slug:{slug}", now),
                )
        except sqlite3.IntegrityError as exc:
            raise BlogError("slug_taken", 409) from exc
        created = await self.admin_get(article_id)
        assert created is not None
        return created

    async def update(
        self, article_id: int, payload: dict[str, Any], *, actor_id: int
    ) -> dict[str, Any] | None:
        current = await self.admin_get(article_id)
        if current is None:
            return None
        sets: list[str] = []
        params: list[Any] = []
        if "title" in payload:
            title = _single_line(payload.get("title"), _TITLE_MAX, required=True)
            sets.append("title = ?")
            params.append(title)
        if "body_text" in payload:
            body = _body_text(payload.get("body_text"))
            sets.append("body_text = ?")
            params.append(body)
            sets.append("reading_minutes = ?")
            params.append(_reading_minutes(body))
        requested_slug_present = "slug" in payload and payload.get("slug") is not None
        requested_slug = payload.get("slug") if requested_slug_present else None
        for column, maximum in (
            ("excerpt", _EXCERPT_MAX),
            ("category", _CATEGORY_MAX),
            ("seo_title", _SEO_TITLE_MAX),
            ("seo_description", _SEO_DESC_MAX),
            ("author_name", 120),
        ):
            if column in payload:
                sets.append(f"{column} = ?")
                params.append(_single_line(payload.get(column), maximum))
        if "tags" in payload:
            sets.append("tags_json = ?")
            params.append(json.dumps(_validate_tags(payload.get("tags")), ensure_ascii=False))
        if "cover_url" in payload:
            sets.append("cover_url = ?")
            params.append(_validate_cover(payload.get("cover_url")))
        if not sets and not requested_slug_present:
            return current
        now = iso(self._core._now())
        try:
            async with self._core._transaction():
                tx_sets = list(sets)
                tx_params = list(params)
                if requested_slug_present:
                    slug = await self._unique_slug(
                        str(payload.get("title") or current["title"]),
                        requested_slug,
                        excluding=int(article_id),
                    )
                    tx_sets.append("slug = ?")
                    tx_params.append(slug)
                tx_sets.append("updated_at = ?")
                tx_params.append(now)
                tx_params.append(int(article_id))
                cursor = await self._core.db.execute(
                    f"UPDATE blog_articles SET {', '.join(tx_sets)} WHERE article_id = ?",
                    tx_params,
                )
                if cursor.rowcount != 1:
                    return None
                await self._core.db.execute(
                    "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                    "VALUES (?, 'article_update', ?, NULL, ?)",
                    (int(actor_id), f"id:{int(article_id)}", now),
                )
        except sqlite3.IntegrityError as exc:
            raise BlogError("slug_taken", 409) from exc
        updated = await self.admin_get(article_id)
        return updated

    async def set_status(
        self, article_id: int, status: str, *, actor_id: int
    ) -> dict[str, Any] | None:
        if status not in _STATUSES:
            raise BlogError("invalid_status")
        current = await self.admin_get(article_id)
        if current is None:
            return None
        now = iso(self._core._now())
        action = {
            "published": "article_publish",
            "draft": "article_unpublish",
            "archived": "article_archive",
        }[status]
        # Every publish stamps a fresh publication time, so re-publishing an
        # article predictably moves it back to the top of the public feed.
        published_at = now if status == "published" else current["published_at"]
        async with self._core._transaction():
            await self._core.db.execute(
                "UPDATE blog_articles SET status = ?, published_at = ?, "
                "updated_at = ? WHERE article_id = ?",
                (status, published_at, now, int(article_id)),
            )
            await self._core.db.execute(
                "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                "VALUES (?, ?, ?, NULL, ?)",
                (int(actor_id), action, f"slug:{current['slug']}", now),
            )
        updated = await self.admin_get(article_id)
        return updated

    async def delete(self, article_id: int, *, actor_id: int) -> bool:
        current = await self.admin_get(article_id)
        if current is None:
            return False
        now = iso(self._core._now())
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                "DELETE FROM blog_articles WHERE article_id = ?", (int(article_id),)
            )
            if cursor.rowcount != 1:
                return False
            await self._core.db.execute(
                "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                "VALUES (?, 'article_delete', ?, NULL, ?)",
                (int(actor_id), f"slug:{current['slug']}", now),
            )
        return True

    async def categories_admin(self) -> list[dict[str, Any]]:
        """Every category with article/published counts (admin view)."""
        rows = await _rows(
            self._core.read_db,
            "SELECT category, COUNT(*), "
            "SUM(CASE WHEN status = 'published' THEN 1 ELSE 0 END) "
            "FROM blog_articles WHERE category <> '' "
            "GROUP BY category ORDER BY COUNT(*) DESC, category",
        )
        return [
            {"name": str(row[0]), "article_count": int(row[1]),
             "published_count": int(row[2] or 0)}
            for row in rows
        ]

    async def rename_category(
        self, old_name: str, new_name: str, *, actor_id: int
    ) -> int:
        source = _single_line(old_name, _CATEGORY_MAX)
        target = _single_line(new_name, _CATEGORY_MAX)
        if not source or not target:
            raise BlogError("invalid_category")
        if source == target:
            return 0
        now = iso(self._core._now())
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                "UPDATE blog_articles SET category = ?, updated_at = ? "
                "WHERE category = ?",
                (target, now, source),
            )
            changed = int(cursor.rowcount or 0)
            if changed:
                await self._core.db.execute(
                    "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                    "VALUES (?, 'category_rename', ?, NULL, ?)",
                    (int(actor_id), f"{source} -> {target} ({changed})", now),
                )
        return changed
