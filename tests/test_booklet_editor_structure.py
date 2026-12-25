"""Booklet editor completeness: sections, tables, versioned exports, rate limit.

Uses the real WSGI app, repositories, worker and renderers (see
``tests/test_question_generator.py`` for the shared harness).
"""

from __future__ import annotations

import unittest
from unittest import mock

from gamas.booklet_editor import (
    MAX_TABLE_CELL_CHARS,
    MAX_TABLE_COLUMNS,
    section_tables,
    validate_tables,
    with_tables,
)
from gamas.db_editor_exports import versioned_filename
from gamas.question_gen import QuestionInputError
from gamas.question_jobs import BookletExportProcessor
from tests.test_question_generator import EditorHarness, docx_xml
from tests.test_web_auth import REG_BODY

TABLE = {"caption": "مقایسه", "headers": ["روش", "پیچیدگی"],
         "rows": [["ادغامی", "ان لگ ان"], ["حبابی", "ان دو"]]}


class TableModelTests(unittest.TestCase):
    def test_validate_refuses_overflow_and_malformed_tables(self):
        self.assertEqual(validate_tables([TABLE])[0]["rows"][1], ["حبابی", "ان دو"])
        cases = {
            "invalid_table": [{**TABLE, "rows": [["فقط یک"]]}],
            "table_header_required": [{**TABLE, "headers": ["روش", "  "]}],
            "table_empty": [{**TABLE, "rows": []}],
            "table_too_large": [{"headers": ["h"] * (MAX_TABLE_COLUMNS + 1),
                                 "rows": [["x"] * (MAX_TABLE_COLUMNS + 1)]}],
            "field_too_long": [{**TABLE, "rows": [["x" * (MAX_TABLE_CELL_CHARS + 1), "y"]]}],
        }
        for code, raw in cases.items():
            with self.subTest(code=code), self.assertRaises(QuestionInputError) as caught:
                validate_tables(raw)
            self.assertEqual(caught.exception.code, code)
        with self.assertRaises(QuestionInputError):
            validate_tables([TABLE] * 11)

    def test_tables_replace_legacy_and_v4_keys_and_keep_other_fields(self):
        extra = '{"table": {"headers": ["a"], "rows": [["1"]]}, "formulas": ["E = mc2"]}'
        self.assertEqual(section_tables(extra), [{"caption": "", "headers": ["a"], "rows": [["1"]]}])
        updated = with_tables(extra, validate_tables([TABLE]))
        self.assertEqual(section_tables(updated)[0]["caption"], "مقایسه")
        self.assertIn("E = mc2", updated)
        self.assertNotIn('"table"', updated)
        self.assertEqual(section_tables(with_tables(updated, [])), [])

    def test_versioned_filename(self):
        self.assertEqual(versioned_filename("جزوه - X.pdf", 3), "جزوه - X - ویرایش 3.pdf")
        self.assertEqual(versioned_filename("noext", 2), "noext - ویرایش 2")


class SectionStructureTests(EditorHarness):
    def sections(self):
        return self.browser.get(f"{self.base}/editor").json["sections"]

    def add(self, heading, after=None, browser=None):
        body = {"heading": heading, "body_md": "متن"}
        if after is not None:
            body["after_section_id"] = after
        return self.send("POST", f"{self.base}/sections", body, browser=browser)

    def test_add_reorder_and_delete_sections(self):
        first = self.sections()
        anchor = first[0]["section_id"]
        created = self.add("بخش تازه", after=anchor)
        self.assertEqual(created.code, 201, created.json)
        new = created.json["section"]
        self.assertEqual((new["position"], new["version"], new["tables"]), (1, 1, []))
        ids = [row["section_id"] for row in self.sections()]
        self.assertEqual(ids[:2], [anchor, new["section_id"]])
        self.assertEqual([row["position"] for row in self.sections()], list(range(len(ids))))
        at_start = self.add("آغاز")
        self.assertEqual(at_start.json["section"]["position"], 0)
        self.assertEqual(self.add("x", after=999_999).code, 400)
        self.assertEqual(self.send("POST", f"{self.base}/sections", {"heading": ""}).code, 400)

        ids = [row["section_id"] for row in self.sections()]
        moved = self.send("POST", f"{self.base}/sections/reorder", {"section_ids": list(reversed(ids))})
        self.assertEqual(moved.code, 200, moved.json)
        self.assertEqual([row["section_id"] for row in moved.json["sections"]], list(reversed(ids)))
        self.assertEqual({row["version"] for row in moved.json["sections"] if row["section_id"] == anchor}, {1})
        self.assertEqual(self.send("POST", f"{self.base}/sections/reorder", {"section_ids": ids[:1]}).code, 409)
        self.assertEqual(self.send("POST", f"{self.base}/sections/reorder", {"section_ids": []}).code, 400)

        question = self.send("POST", f"{self.base}/questions", {
            "qtype": "short_answer", "stem": "پرسش؟", "answer": "پاسخ", "section_id": new["section_id"]})
        self.assertEqual(question.code, 201, question.json)
        path = f"{self.base}/sections/{new['section_id']}"
        self.assertEqual(self.send("DELETE", path).code, 400)
        self.assertEqual(self.send("DELETE", f"{path}?version=7").code, 409)
        other = self._register({**REG_BODY, "email": "intruder@example.com"})
        self.assertEqual(self.send("DELETE", f"{path}?version=1", browser=other).code, 404)
        self.assertEqual(self.add("نفوذ", browser=other).code, 404)
        deleted = self.send("DELETE", f"{path}?version=1")
        self.assertEqual((deleted.code, deleted.json["detached_questions"]), (200, 1))
        remaining = self.sections()
        self.assertNotIn(new["section_id"], [row["section_id"] for row in remaining])
        self.assertEqual([row["position"] for row in remaining], list(range(len(remaining))))
        kept = self.browser.get(f"{self.base}/editor").json["questions"]
        self.assertEqual([(q["stem"], q["section_id"]) for q in kept], [("پرسش؟", None)])

        for row in remaining[:-1]:
            self.assertEqual(self.send("DELETE", f"{self.base}/sections/{row['section_id']}?version=1").code, 200)
        last = remaining[-1]
        refused = self.send("DELETE", f"{self.base}/sections/{last['section_id']}?version=1")
        self.assertEqual((refused.code, refused.json["error"]), (409, "last_section"))

    def test_section_count_is_bounded(self):
        count = len(self.sections())
        with mock.patch("gamas.db_editor.MAX_SECTIONS_PER_PACK", count + 1):
            self.assertEqual(self.add("یکی").code, 201)
            refused = self.add("دیگری")
        self.assertEqual((refused.code, refused.json["error"]), (409, "section_limit"))

    def test_table_edits_are_versioned_bounded_and_exported(self):
        section = self.sections()[0]
        path = f"{self.base}/sections/{section['section_id']}"
        body = {"heading": section["heading"], "body_md": section["body_md"], "version": 1,
                "tables": [TABLE]}
        saved = self.send("PUT", path, body)
        self.assertEqual(saved.code, 200, saved.json)
        self.assertEqual((saved.json["section"]["tables"], saved.json["section"]["version"]), ([TABLE], 2))
        grown = {**TABLE, "headers": [*TABLE["headers"], "یادداشت"],
                 "rows": [[*TABLE["rows"][0], "پایدار"], [*TABLE["rows"][1], "ساده"], ["سریع", "ان لگ ان", "میانگین"]]}
        saved = self.send("PUT", path, {**body, "version": 2, "tables": [grown]})
        self.assertEqual(saved.json["section"]["tables"][0]["rows"][2], ["سریع", "ان لگ ان", "میانگین"])
        self.assertEqual(self.send("PUT", path, {**body, "version": 2}).code, 409)
        too_wide = {"headers": ["h"] * 13, "rows": [["x"] * 13]}
        refused = self.send("PUT", path, {**body, "version": 3, "tables": [too_wide]})
        self.assertEqual((refused.code, refused.json["error"]), (400, "table_too_large"))
        # Saving heading/body only keeps the tables.
        kept = self.send("PUT", path, {"heading": "عنوان", "body_md": section["body_md"], "version": 3})
        self.assertEqual(kept.json["section"]["tables"][0]["headers"][2], "یادداشت")

        exported = self.send("POST", f"{self.base}/export", {"output_formats": ["docx"]})
        self.assertEqual(exported.code, 201, exported.json)
        self.run_worker({"booklet_export": BookletExportProcessor(self.settings)})
        latest = self.browser.get(f"{self.base}/exports").json["latest"]
        content = self.browser.get(f"{self.base}/exports/{latest['files'][0]['export_id']}/download").body
        xml = docx_xml(content)
        for text in ("یادداشت", "میانگین", "پایدار"):
            self.assertIn(text, xml)


class ExportHistoryTests(EditorHarness):
    settings_overrides = {"booklet_export_keep": 2}

    def export(self, formats):
        created = self.send("POST", f"{self.base}/export", {"output_formats": formats})
        self.assertEqual(created.code, 201, created.json)
        self.run_worker({"booklet_export": BookletExportProcessor(self.settings)})
        job = self.browser.get(f"/api/v1/jobs/{created.json['job']['job_id']}").json["job"]
        self.assertEqual(job["status"], "completed", job)
        return job

    def original_docx(self):
        pack = self.browser.get(f"/api/v1/library/{self.pack_id}").json["pack"]

        async def read(db):
            row = await db.binary_artifact(pack["submission_id"], self.user_id, "docx")
            return row["content"]
        return self.database(read)

    def test_exports_are_new_versions_with_pruning_and_private_downloads(self):
        self.browser.get(f"{self.base}/editor")
        original = self.original_docx()
        self.assertEqual(self.browser.get(f"{self.base}/exports").json,
                         {"exports": [], "latest": None, "keep": 2})
        first = self.export(["docx", "pdf"])
        self.assertEqual((first["result_reference"]["export_no"], first["result_reference"]["pruned_exports"]), (1, []))
        section = self.browser.get(f"{self.base}/editor").json["sections"][0]
        self.send("PUT", f"{self.base}/sections/{section['section_id']}",
                  {"heading": "نسخهٔ دوم", "body_md": section["body_md"], "version": section["version"]})
        self.export(["docx"])
        third = self.export(["docx"])
        self.assertEqual(third["result_reference"]["pruned_exports"], [1])

        listing = self.browser.get(f"{self.base}/exports").json
        self.assertEqual([item["export_no"] for item in listing["exports"]], [3, 2])
        self.assertEqual(listing["latest"]["export_no"], 3)
        newest = listing["latest"]["files"][0]
        self.assertEqual(newest["format"], "docx")
        self.assertTrue(newest["filename"].endswith(" - ویرایش 3.docx"), newest["filename"])
        download = self.browser.get(f"{self.base}/exports/{newest['export_id']}/download")
        self.assertEqual(download.code, 200)
        headers = dict(download.headers)
        self.assertEqual(headers["Cache-Control"], "private, no-store")
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertIn("نسخهٔ دوم", docx_xml(download.body))
        # The pack's own booklet file is never replaced by an editor export.
        self.assertEqual(self.original_docx(), original)
        self.assertEqual(self.browser.get(f"/api/v1/library/{self.pack_id}").json["pack"]["status"], "ready")

        other = self._register({**REG_BODY, "email": "intruder@example.com"})
        self.assertEqual(other.get(f"{self.base}/exports/{newest['export_id']}/download").code, 404)
        self.assertEqual(other.get(f"{self.base}/exports").code, 404)
        self.assertEqual(self.browser.get(f"{self.base}/exports/999999/download").code, 404)


class EditorRateLimitTests(EditorHarness):
    settings_overrides = {"editor_writes_per_minute": 3}

    def test_writes_over_budget_get_429_with_retry_after(self):
        section = self.browser.get(f"{self.base}/editor").json["sections"][0]
        path = f"{self.base}/sections/{section['section_id']}"
        version = section["version"]
        for _ in range(3):
            saved = self.send("PUT", path, {"heading": "h", "body_md": "b", "version": version})
            self.assertEqual(saved.code, 200, saved.json)
            version = saved.json["section"]["version"]
        limited = self.send("PUT", path, {"heading": "h", "body_md": "b", "version": version})
        self.assertEqual((limited.code, limited.json["error"]), (429, "rate_limited"))
        retry = int(dict(limited.headers)["Retry-After"])
        self.assertTrue(1 <= retry <= 60)
        self.assertEqual(limited.json["retry_after"], retry)
        self.assertEqual(self.send("POST", f"{self.base}/sections", {"heading": "x"}).code, 429)
        # Reads are not charged, and another user has their own budget.
        self.assertEqual(self.browser.get(f"{self.base}/editor").code, 200)
        other = self._register({**REG_BODY, "email": "second@example.com"})
        self.assertEqual(self.send("POST", f"{self.base}/sections", {"heading": "x"}, browser=other).code, 404)


class RetryAfterTests(unittest.TestCase):
    def test_local_window_reports_seconds_until_room(self):
        from gamas.web.limiters import SlidingWindowLimiter

        now = [100.0]
        limiter = SlidingWindowLimiter(2, 60, clock=lambda: now[0])
        self.assertTrue(limiter.allow("u"))
        now[0] = 110.0
        self.assertTrue(limiter.allow("u"))
        self.assertFalse(limiter.allow("u"))
        now[0] = 130.5
        self.assertEqual(limiter.retry_after("u"), 30)
        self.assertEqual(limiter.retry_after("other"), 1)
