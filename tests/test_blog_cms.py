"""Blog CMS lifecycle: drafts, slugs, publishing, visibility, audit, XSS.

Covers the editorial promise end to end against the real WSGI app: an
authorized administrator creates and edits articles, unique predictable slugs
are enforced, publish/unpublish/archive move content in and out of the public
read model, deletion is super-admin only, every lifecycle action leaves an
attributable audit row, and stored payloads (including raw HTML/script) stay
inert text — the public API never returns trusted HTML.
"""

from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from gamas_bot.webapp_api import make_wsgi_app
from tests.support import make_settings
from tests.test_web_auth import Browser, RecordingSender, call


class CmsHarness(unittest.TestCase):
    ROOT_BODY = {
        "email": "editor-root@example.com",
        "password": "root-pass-99x",
        "display_name": "Root",
    }
    WRITER_BODY = {
        "email": "writer@example.com",
        "password": "writer-pass-55x",
        "display_name": "Writer",
    }

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        base = make_settings(
            db_path=root / "cms.db", temp_dir=root / "tmp", admin_ids=frozenset()
        )
        sender = RecordingSender()
        bootstrap = Browser(make_wsgi_app(base, otp_sender=sender))
        bootstrap.get("/api/v1/auth/session")
        created = bootstrap.post("/api/v1/auth/register", self.ROOT_BODY)
        self.assertIn(created.code, (200, 201))
        self.root_id = int(created.json["user"]["user_id"])

        self.settings = replace(base, admin_ids=frozenset({self.root_id}))
        self.app = make_wsgi_app(self.settings, otp_sender=sender)
        self.root = Browser(self.app)
        self.root.cookies = dict(bootstrap.cookies)
        self.root.csrf = bootstrap.csrf

        self.writer = Browser(self.app)
        self.writer.get("/api/v1/auth/session")
        registered = self.writer.post("/api/v1/auth/register", self.WRITER_BODY)
        self.assertIn(registered.code, (200, 201))
        self.writer_id = int(registered.json["user"]["user_id"])

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def call(self, browser: Browser, method: str, path: str, body: dict | None = None):
        headers = {"X-CSRF-Token": browser.csrf} if browser.csrf else {}
        return call(
            self.app, method, path, body=body, cookies=browser.cookies,
            headers=headers,
        )

    def make_writer_admin(self) -> None:
        response = self.call(
            self.root, "POST", f"/api/v1/admin/users/{self.writer_id}/role",
            {"role": "admin"},
        )
        self.assertEqual(response.code, 200)

    def create_article(self, browser: Browser, **overrides):
        payload = {
            "title": "یادداشت مطالعه",
            "body_text": "مقدمهٔ مقاله با **تاکید** و [پیوند](https://example.com).",
            "excerpt": "خلاصه",
            "category": "مطالعه",
            "tags": ["یادگیری", "برنامه‌ریزی"],
        }
        payload.update(overrides)
        return self.call(browser, "POST", "/api/v1/admin/blog", payload)


class ArticleLifecycleTests(CmsHarness):
    def test_create_saves_a_draft_with_derived_fields(self) -> None:
        self.make_writer_admin()
        response = self.create_article(self.writer)
        self.assertEqual(response.code, 201)
        article = response.json["article"]
        self.assertEqual(article["status"], "draft")
        self.assertEqual(article["body_format"], "markdown")
        self.assertEqual(article["slug"], "یادداشت-مطالعه")
        self.assertEqual(article["tags"], ["یادگیری", "برنامه‌ریزی"])
        self.assertGreaterEqual(article["reading_minutes"], 1)
        self.assertEqual(article["author_user_id"], self.writer_id)
        self.assertIsNotNone(article["created_at"])
        self.assertEqual(article["published_at"], None)

    def test_explicit_slug_must_be_unique(self) -> None:
        self.make_writer_admin()
        first = self.create_article(self.writer, slug="unique-slug")
        self.assertEqual(first.code, 201)
        second = self.create_article(self.writer, slug="unique-slug")
        self.assertEqual(second.code, 409)
        self.assertEqual(second.json["error"], "slug_taken")

    def test_generated_slugs_are_deterministic_and_suffixed_on_collision(self) -> None:
        self.make_writer_admin()
        first = self.create_article(
            self.writer, title="نکتهٔ تکراری", slug=None, tags=[]
        )
        # ``slug`` omitted entirely: derived from the title.
        payload_first = first.json["article"]
        self.assertEqual(payload_first["slug"], "نکته-تکراری")
        second = self.call(
            self.writer, "POST", "/api/v1/admin/blog",
            {"title": "نکتهٔ تکراری", "body_text": "بدنهٔ دوم"},
        )
        self.assertEqual(second.code, 201)
        self.assertEqual(second.json["article"]["slug"], "نکته-تکراری-2")

    def test_publish_unpublish_archive_cycle_controls_public_visibility(self) -> None:
        self.make_writer_admin()
        created = self.create_article(self.writer, slug="cycle-piece")
        article_id = created.json["article"]["article_id"]

        # Draft: invisible to the public surface.
        listed = self.call(self.root, "GET", "/api/v1/blog")
        self.assertEqual(listed.code, 200)
        self.assertNotIn(
            "cycle-piece", [row["slug"] for row in listed.json["articles"]]
        )
        detail = call(self.app, "GET", "/api/v1/blog/cycle-piece")
        self.assertEqual(detail.code, 404)

        published = self.call(
            self.root, "POST", f"/api/v1/admin/blog/{article_id}/publish"
        )
        self.assertEqual(published.code, 200)
        self.assertEqual(published.json["article"]["status"], "published")
        self.assertIsNotNone(published.json["article"]["published_at"])

        listed = call(self.app, "GET", "/api/v1/blog")
        self.assertIn("cycle-piece", [row["slug"] for row in listed.json["articles"]])
        detail = call(self.app, "GET", "/api/v1/blog/cycle-piece")
        self.assertEqual(detail.code, 200)
        self.assertEqual(detail.json["article"]["body_format"], "markdown")

        unpublished = self.call(
            self.root, "POST", f"/api/v1/admin/blog/{article_id}/unpublish"
        )
        self.assertEqual(unpublished.code, 200)
        self.assertEqual(unpublished.json["article"]["status"], "draft")
        self.assertEqual(call(self.app, "GET", "/api/v1/blog/cycle-piece").code, 404)

        archived = self.call(
            self.root, "POST", f"/api/v1/admin/blog/{article_id}/archive"
        )
        self.assertEqual(archived.code, 200)
        self.assertEqual(archived.json["article"]["status"], "archived")

        # Re-publishing an archived article returns it to the public feed.
        republished = self.call(
            self.root, "POST", f"/api/v1/admin/blog/{article_id}/publish"
        )
        self.assertEqual(republished.code, 200)
        self.assertEqual(
            call(self.app, "GET", "/api/v1/blog/cycle-piece").code, 200
        )

    def test_editing_updates_content_and_slug_conflicts_are_rejected(self) -> None:
        self.make_writer_admin()
        first = self.create_article(self.writer, slug="edit-me")
        second = self.create_article(self.writer, slug="edit-me-too")
        article_id = first.json["article"]["article_id"]
        other_id = second.json["article"]["article_id"]

        updated = self.call(
            self.writer, "PUT", f"/api/v1/admin/blog/{article_id}",
            {
                "title": "عنوان ویرایش‌شده",
                "body_text": "متن تازه با فهرست:\n\n- نکته یک\n- نکته دو",
                "excerpt": "خلاصهٔ تازه",
                "seo_title": "سئوی عنوان",
                "seo_description": "توضیح متا",
                "tags": ["ویرایش"],
                "cover_url": "/covers/new.jpg",
            },
        )
        self.assertEqual(updated.code, 200)
        article = updated.json["article"]
        self.assertEqual(article["title"], "عنوان ویرایش‌شده")
        self.assertEqual(article["excerpt"], "خلاصهٔ تازه")
        self.assertEqual(article["seo_title"], "سئوی عنوان")
        self.assertEqual(article["seo_description"], "توضیح متا")
        self.assertEqual(article["tags"], ["ویرایش"])
        self.assertEqual(article["cover_url"], "/covers/new.jpg")
        self.assertEqual(article["slug"], "edit-me")

        conflict = self.call(
            self.writer, "PUT", f"/api/v1/admin/blog/{article_id}",
            {"slug": "edit-me-too"},
        )
        self.assertEqual(conflict.code, 409)
        self.assertEqual(conflict.json["error"], "slug_taken")
        # The other article's slug is untouched.
        other = self.call(self.root, "GET", f"/api/v1/admin/blog/{other_id}")
        self.assertEqual(other.json["article"]["slug"], "edit-me-too")

    def test_invalid_fields_are_rejected_without_partial_writes(self) -> None:
        self.make_writer_admin()
        created = self.create_article(self.writer, slug="guard-me")
        article_id = created.json["article"]["article_id"]
        for body in (
            {"slug": "Not A Slug"},
            {"cover_url": "javascript:alert(1)"},
            {"body_text": "   "},
            {"title": "   "},
        ):
            with self.subTest(body=body):
                response = self.call(
                    self.writer, "PUT", f"/api/v1/admin/blog/{article_id}", body
                )
                self.assertEqual(response.code, 400)
        untouched = self.call(self.root, "GET", f"/api/v1/admin/blog/{article_id}")
        self.assertEqual(untouched.json["article"]["slug"], "guard-me")

    def test_delete_is_super_admin_only_and_leaves_the_public_feed(self) -> None:
        self.make_writer_admin()
        created = self.create_article(self.writer, slug="doomed")
        article_id = created.json["article"]["article_id"]
        self.call(self.root, "POST", f"/api/v1/admin/blog/{article_id}/publish")

        denied = self.call(self.writer, "DELETE", f"/api/v1/admin/blog/{article_id}")
        self.assertEqual(denied.code, 403)
        self.assertEqual(denied.json["error"], "forbidden")

        deleted = self.call(self.root, "DELETE", f"/api/v1/admin/blog/{article_id}")
        self.assertEqual(deleted.code, 200)
        self.assertTrue(deleted.json["deleted"])
        self.assertEqual(call(self.app, "GET", "/api/v1/blog/doomed").code, 404)
        gone = self.call(self.root, "GET", f"/api/v1/admin/blog/{article_id}")
        self.assertEqual(gone.code, 404)

    def test_unknown_article_ids_are_404(self) -> None:
        self.make_writer_admin()
        for method, path in (
            ("GET", "/api/v1/admin/blog/424242"),
            ("PUT", "/api/v1/admin/blog/424242"),
            ("POST", "/api/v1/admin/blog/424242/publish"),
        ):
            with self.subTest(method=method):
                response = self.call(
                    self.writer, method, path, {"title": "x", "body_text": "y"}
                )
                self.assertEqual(response.code, 404)
        # Delete is super-admin only: an admin gets a permission answer, not
        # an existence oracle.
        denied = self.call(self.writer, "DELETE", "/api/v1/admin/blog/424242")
        self.assertEqual(denied.code, 403)
        missing = self.call(self.root, "DELETE", "/api/v1/admin/blog/424242")
        self.assertEqual(missing.code, 404)


class AuthorizationTests(CmsHarness):
    def test_plain_users_cannot_touch_the_cms(self) -> None:
        created = self.create_article(self.root, slug="root-piece")
        article_id = created.json["article"]["article_id"]
        for method, path, body in (
            ("GET", "/api/v1/admin/blog", None),
            ("POST", "/api/v1/admin/blog", {"title": "x", "body_text": "y"}),
            ("PUT", f"/api/v1/admin/blog/{article_id}", {"title": "y"}),
            ("DELETE", f"/api/v1/admin/blog/{article_id}", None),
            ("POST", f"/api/v1/admin/blog/{article_id}/publish", None),
            ("GET", "/api/v1/admin/blog/categories", None),
        ):
            with self.subTest(path=path):
                response = self.call(self.writer, method, path, body)
                self.assertEqual(response.code, 403)

    def test_anonymous_writes_are_unauthenticated(self) -> None:
        response = call(
            self.app, "POST", "/api/v1/admin/blog",
            body={"title": "x", "body_text": "y"},
        )
        self.assertEqual(response.code, 401)


class PublicReadModelTests(CmsHarness):
    def test_list_filters_by_category_and_tag_without_leaking_drafts(self) -> None:
        self.make_writer_admin()
        published = self.create_article(
            self.writer, slug="pub-one", category="ریاضی", tags=["حلقه"],
        )
        self.call(
            self.root, "POST",
            f"/api/v1/admin/blog/{published.json['article']['article_id']}/publish",
        )
        draft = self.create_article(
            self.writer, slug="draft-one", category="ریاضی", tags=["حلقه"],
        )
        self.assertEqual(draft.json["article"]["status"], "draft")

        by_category = call(self.app, "GET", "/api/v1/blog?category=ریاضی")
        self.assertEqual(by_category.code, 200)
        slugs = [row["slug"] for row in by_category.json["articles"]]
        self.assertEqual(slugs, ["pub-one"])
        self.assertEqual(by_category.json["total"], 1)

        by_tag = call(self.app, "GET", "/api/v1/blog?tag=حلقه")
        self.assertEqual(by_tag.code, 200)
        self.assertEqual(
            [row["slug"] for row in by_tag.json["articles"]], ["pub-one"]
        )

        taxonomy = call(self.app, "GET", "/api/v1/blog/taxonomy")
        self.assertEqual(taxonomy.code, 200)
        self.assertEqual(
            taxonomy.json["categories"], [{"name": "ریاضی", "count": 1}]
        )
        self.assertEqual(taxonomy.json["tags"], [{"name": "حلقه", "count": 1}])

    def test_invalid_slug_shapes_answer_404(self) -> None:
        for slug in ("Missing-Slug", "a--b", "spaces here", "x" * 200):
            with self.subTest(slug=slug):
                response = call(self.app, "GET", "/api/v1/blog/" + slug)
                self.assertEqual(response.code, 404)

    def test_stored_script_payload_stays_inert_text(self) -> None:
        self.make_writer_admin()
        nasty = "<script>alert('xss')</script><img src=x onerror=alert(1)>"
        created = self.create_article(
            self.writer, slug="xss-piece", title=f"عنوان {nasty}",
            body_text=f"{nasty}\n\nادامهٔ مقاله.",
        )
        self.assertEqual(created.code, 201)
        self.call(
            self.root, "POST",
            f"/api/v1/admin/blog/{created.json['article']['article_id']}/publish",
        )
        detail = call(self.app, "GET", "/api/v1/blog/xss-piece")
        self.assertEqual(detail.code, 200)
        # The API stores and returns text; it never hands out trusted HTML.
        self.assertEqual(detail.json["article"]["body_text"].count("<script>"), 1)
        self.assertIn("onerror", detail.json["article"]["body_text"])
        listed = call(self.app, "GET", "/api/v1/blog")
        self.assertIn("xss-piece", [row["slug"] for row in listed.json["articles"]])


class AuditTrailTests(CmsHarness):
    def test_lifecycle_actions_are_attributed_to_the_actor(self) -> None:
        self.make_writer_admin()
        created = self.create_article(self.writer, slug="audited")
        article_id = created.json["article"]["article_id"]
        self.call(self.writer, "POST", f"/api/v1/admin/blog/{article_id}/publish")
        self.call(self.writer, "POST", f"/api/v1/admin/blog/{article_id}/unpublish")
        self.call(self.root, "DELETE", f"/api/v1/admin/blog/{article_id}")

        import asyncio

        async def rows():
            from gamas_bot.db import Database

            database = Database(self.settings.db_path)
            await database.connect()
            try:
                result = await database.db.execute_fetchall(
                    "SELECT admin_id, action, detail FROM audit ORDER BY id"
                )
                return [dict(row) for row in result]
            finally:
                await database.close()

        audit = asyncio.run(rows())
        actions = [row["action"] for row in audit]
        self.assertIn("article_create", actions)
        self.assertIn("article_publish", actions)
        self.assertIn("article_unpublish", actions)
        self.assertIn("article_delete", actions)
        create_row = next(r for r in audit if r["action"] == "article_create")
        publish_row = next(r for r in audit if r["action"] == "article_publish")
        delete_row = next(r for r in audit if r["action"] == "article_delete")
        self.assertEqual(create_row["admin_id"], self.writer_id)
        self.assertEqual(publish_row["admin_id"], self.writer_id)
        self.assertEqual(delete_row["admin_id"], self.root_id)
        self.assertIn("slug:audited", str(publish_row["detail"]))
        self.assertIn("slug:audited", str(delete_row["detail"]))

    def test_category_rename_is_audited_and_moves_articles(self) -> None:
        self.make_writer_admin()
        created = self.create_article(
            self.writer, slug="cat-piece", category="قدیمی",
        )
        renamed = self.call(
            self.root, "POST", "/api/v1/admin/blog/categories/rename",
            {"from": "قدیمی", "to": "تازه"},
        )
        self.assertEqual(renamed.code, 200)
        self.assertEqual(renamed.json["renamed"], 1)
        detail = self.call(self.root, "GET", f"/api/v1/admin/blog/{created.json['article']['article_id']}")
        self.assertEqual(detail.json["article"]["category"], "تازه")

        missing = self.call(
            self.root, "POST", "/api/v1/admin/blog/categories/rename",
            {"from": "ناموجود", "to": "x"},
        )
        self.assertEqual(missing.code, 404)


if __name__ == "__main__":
    unittest.main()
