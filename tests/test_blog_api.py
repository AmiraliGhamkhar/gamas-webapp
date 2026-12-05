"""Public blog reads only expose currently published content."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from gamas_bot.db import Database
from gamas_bot.webapp_api import make_wsgi_app
from tests.support import make_settings
from tests.test_webapp_api import _call_wsgi


class BlogApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.db = Database(root / "blog.db")
        await self.db.connect()
        for slug, status, published in (
            ("published-story", "published", "2020-01-01T00:00:00+00:00"),
            ("draft-story", "draft", None),
            ("future-story", "published", "2999-01-01T00:00:00+00:00"),
        ):
            await self.db._write(
                "INSERT INTO blog_articles(slug,title,body_text,excerpt,tags_json,status,created_at,updated_at,published_at) "
                "VALUES (?,?,?,?,'[\"study\"]',?,'2020-01-01','2020-01-01',?)",
                (slug, slug, "private draft" if status == "draft" else "public body", "summary", status, published),
            )
        self.app = make_wsgi_app(make_settings(db_path=root / "blog.db", temp_dir=root / "tmp"))

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self.tmp.cleanup()

    async def call(self, method: str, path: str):
        status, body = await asyncio.to_thread(_call_wsgi, self.app, method, path)
        return status, json.loads(body)

    async def test_list_is_public_paginated_and_excludes_drafts(self) -> None:
        status, data = await self.call("GET", "/api/v1/blog?limit=500&offset=0")
        self.assertEqual(status, "200 OK")
        self.assertEqual(data["limit"], 50)
        self.assertEqual(data["total"], 1)
        self.assertEqual([a["slug"] for a in data["articles"]], ["published-story"])
        self.assertEqual(data["articles"][0]["tags"], ["study"])
        self.assertNotIn("body_text", data["articles"][0])
        _, page = await self.call("GET", "/api/v1/blog?limit=1&offset=1")
        self.assertEqual(page["articles"], [])
        self.assertEqual(page["total"], 1)
        _, huge_page = await self.call("GET", "/api/v1/blog?offset=" + "9" * 100)
        self.assertEqual(huge_page["offset"], 1_000_000)

    async def test_detail_and_nonpublic_are_not_disclosed(self) -> None:
        status, data = await self.call("GET", "/api/v1/blog/published-story")
        self.assertEqual(status, "200 OK")
        self.assertEqual(data["article"]["body_text"], "public body")
        for slug in ("draft-story", "future-story", "missing", "INVALID", "a--b"):
            status, _ = await self.call("GET", "/api/v1/blog/" + slug)
            self.assertEqual(status, "404 Not Found")

    async def test_mutations_are_not_public(self) -> None:
        status, _ = await self.call("POST", "/api/v1/blog")
        self.assertEqual(status, "401 Unauthorized")
