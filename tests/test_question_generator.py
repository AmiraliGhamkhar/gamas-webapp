"""Question generator and booklet editor: validation, API, durable jobs, billing.

The LLM is replaced by a deterministic fake that reads the real prompt (so the
section ids and quoted evidence come from the stored booklet); everything else
(queue, worker, ledger, repositories, renderers) is the real code.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import unittest

from gamas.booklet.fallback import deterministic_fallback_notes
from gamas.booklet_editor import export_notes, parse_body_md, section_body_md, seeds_from_notes
from gamas.db import Database
from gamas.job_service import JOB_TYPE_TEXT_BOOKLET, TextBookletProcessor
from gamas.job_worker import DurableJobWorker, JobHandlerRegistry
from gamas.question_gen import (
    QUESTION_PRICE_SECONDS,
    QuestionInputError,
    SourceSection,
    build_prompt,
    parse_generation_request,
    validate_item,
    validate_items,
    validate_manual_question,
)
from gamas.question_jobs import BookletExportProcessor, QuestionGenerationProcessor
from gamas.web.paths import known_api_path
from gamas.webapp_api import make_wsgi_app
from tests.support import make_settings
from tests.test_web_auth import REG_BODY, Browser, RecordingSender, call

SENTENCE_A = "الگوریتم مجموعه‌ای از گام‌های دقیق برای حل مسئله است."
SENTENCE_B = "مرتب‌سازی ادغامی پیچیدگی زمانی ان لگاریتم ان دارد."
TEXT = (
    f"{SENTENCE_A} ترتیب گام‌ها در الگوریتم اهمیت زیادی دارد.\n\n"
    f"پیچیدگی زمانی نشان می‌دهد که زمان اجرای الگوریتم با اندازهٔ ورودی رشد می‌کند. {SENTENCE_B}"
)
SECTION = SourceSection(7, "الگوریتم", TEXT)


def mcq(section_id: int = 7, *, correct=(True, False, False, False), options=None, stem="الگوریتم چیست؟"):
    texts = options or [
        "مجموعه‌ای از گام‌های دقیق برای حل مسئله",
        "نوعی زبان برنامه‌نویسی",
        "یک قطعهٔ سخت‌افزاری",
        "یک پایگاه داده",
    ]
    return {
        "type": "mcq", "section_id": section_id, "stem": stem,
        "options": [{"text": t, "correct": c} for t, c in zip(texts, correct, strict=False)],
        "explanation": "طبق متن، الگوریتم گام‌های دقیق حل مسئله است.",
        "evidence": SENTENCE_A,
    }


def short(section_id: int = 7, answer="ان لگاریتم ان", stem="پیچیدگی زمانی مرتب‌سازی ادغامی چیست؟"):
    return {"type": "short_answer", "section_id": section_id, "stem": stem, "answer": answer,
            "explanation": "در متن آمده است.", "evidence": SENTENCE_B}


class ValidationTests(unittest.TestCase):
    def check(self, raw, explanations=True):
        return validate_item(raw, sections={7: SECTION}, difficulty="medium", explanations=explanations)

    def test_valid_items_of_every_type(self):
        item = self.check(mcq())
        self.assertEqual((item.qtype, item.correct_index, len(item.options)), ("mcq", 0, 4))
        self.assertEqual(self.check(short()).answer, "ان لگاریتم ان")
        tf = self.check({"type": "true_false", "section_id": 7, "stem": "الگوریتم گام‌های دقیق دارد.",
                         "is_true": True, "explanation": "درست است.", "evidence": SENTENCE_A})
        self.assertEqual((tf.options, tf.correct_index), (("درست", "نادرست"), 0))
        fill = self.check({**short(stem="مرتب‌سازی ادغامی پیچیدگی زمانی ____ دارد."), "type": "fill_blank"})
        self.assertEqual(fill.qtype, "fill_blank")
        essay = self.check({**short(answer="الگوریتم مجموعه‌ای از گام‌های دقیق برای حل مسئله است و ترتیب گام‌ها اهمیت دارد."),
                            "type": "essay", "stem": "اهمیت ترتیب گام‌ها در الگوریتم را شرح دهید."})
        self.assertEqual(essay.qtype, "essay")

    def test_invalid_items_are_rejected_with_reason(self):
        cases = {
            "mcq_correct_count": mcq(correct=(True, True, False, False)),
            "mcq_option_count": mcq(options=["الف", "ب", "ج"], correct=(True, False, False)),
            "mcq_duplicate_options": mcq(options=["گام‌های دقیق حل مسئله"] * 2 + ["ب ب", "ج ج"]),
            "unknown_section": mcq(section_id=99),
            "evidence_not_in_source": {**mcq(), "evidence": "این جمله در متن منبع وجود ندارد اصلاً."},
            "answer_not_in_source": short(answer="شبکهٔ عصبی کانولوشنی"),
            "stem_invalid": mcq(stem="What is an algorithm?"),
            "blank_missing": {**short(), "type": "fill_blank"},
            "explanation_invalid": {**mcq(), "explanation": ""},
            "true_false_missing": {"type": "true_false", "section_id": 7, "stem": "الگوریتم دقیق است.",
                                   "evidence": SENTENCE_A, "explanation": "درست"},
        }
        for reason, raw in cases.items():
            with self.subTest(reason=reason):
                self.assertEqual(self.check(raw), reason)
        self.assertEqual(self.check({**mcq(), "explanation": ""}, explanations=False).explanation, "")

    def test_counts_duplicates_and_unrequested_types(self):
        stems: set[str] = set()
        outcome = validate_items(
            {"questions": [mcq(), mcq(), short(), {"bad": 1}]}, sections={7: SECTION},
            wanted={"mcq": 2}, difficulty="hard", explanations=True, existing_stems=stems,
        )
        self.assertEqual(len(outcome.accepted), 1)
        self.assertEqual(outcome.reasons, {"duplicate_stem": 1, "unrequested_type": 1, "unknown_type": 1})
        self.assertEqual(outcome.accepted[0].difficulty, "hard")

    def test_request_parsing_refuses_bad_input(self):
        good = parse_generation_request({"counts": {"mcq": 3, "essay": 0}, "difficulty": "easy"}, pack_id=4)
        self.assertEqual((good.counts, good.total, good.explanations), ({"mcq": 3}, 3, True))
        for body, code in (
            ({"counts": {}}, "counts_required"),
            ({"counts": {"poem": 1}}, "unknown_question_type"),
            ({"counts": {"mcq": 21}}, "count_too_large"),
            ({"counts": {"mcq": 20, "essay": 20, "short_answer": 1}}, "count_too_large"),
            ({"counts": {"mcq": True}}, "invalid_count"),
            ({"counts": {"mcq": 1}, "difficulty": "x"}, "invalid_difficulty"),
            ({"counts": {"mcq": 1}, "explanations": "yes"}, "invalid_explanations"),
            ({"counts": {"mcq": 1}, "section_ids": ["1"]}, "invalid_section_ids"),
        ):
            with self.subTest(code=code), self.assertRaises(QuestionInputError) as caught:
                parse_generation_request(body, pack_id=4)
            self.assertEqual(caught.exception.code, code)

    def test_manual_question_rules(self):
        fields = validate_manual_question({"qtype": "true_false", "stem": "جمله", "correct_index": 1})
        self.assertEqual(fields["options"], ["درست", "نادرست"])
        for body in ({"qtype": "mcq", "stem": "س", "options": ["a", "b", "c", "d"], "correct_index": 4},
                     {"qtype": "mcq", "stem": "س", "options": ["a", "a", "c", "d"], "correct_index": 0},
                     {"qtype": "short_answer", "stem": ""},
                     {"qtype": "essay", "stem": "س" * 501}):
            with self.assertRaises(QuestionInputError):
                validate_manual_question(body)

    def test_prompt_is_source_grounded(self):
        system, user = build_prompt([SECTION], {"mcq": 2}, difficulty="hard", explanations=False)
        self.assertIn('<section id="7">', user)
        self.assertIn(SENTENCE_B, user)
        self.assertIn("دشوار", user)
        self.assertIn("خالی بگذار", user)
        self.assertTrue(system)

    def test_body_markdown_round_trip_and_export(self):
        section = {"heading": "ب", "paragraphs": ["پاراگراف یک", "پاراگراف دو"], "bullets": ["نکته"],
                   "formulas": ["E = mc2"]}
        body = section_body_md(section)
        self.assertEqual(parse_body_md(body), (["پاراگراف یک", "پاراگراف دو"], ["نکته"]))
        notes_json = json.dumps({"title": "ت", "sections": [section]}, ensure_ascii=False)
        seed = seeds_from_notes(notes_json)[0]
        self.assertEqual(json.loads(seed.extra_json), {"formulas": ["E = mc2"]})
        notes = export_notes(notes_json, [{"position": 0, "heading": "عنوان تازه", "body_md": "متن تازه\n\n- گلوله",
                                           "extra_json": seed.extra_json}],
                             [{"qtype": "mcq", "stem": "سؤال؟", "options": ["یک", "دو", "سه", "چهار"],
                               "correct_index": 1, "answer": "", "explanation": "چون"}])
        self.assertEqual(notes.sections[0].heading, "عنوان تازه")
        self.assertEqual(notes.sections[0].formulas, ("E = mc2",))
        self.assertIn("ب) دو", notes.practice_questions[-1].answer)


def docx_xml(content: bytes) -> str:
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return archive.read("word/document.xml").decode("utf-8")


class FakeModel:
    """Answers from the real prompt: first round partly invalid, then valid."""

    def __init__(self, *, invalid_first: bool = True, valid: bool = True) -> None:
        self.calls = 0
        self.invalid_first = invalid_first
        self.valid = valid

    async def __call__(self, *, system: str, user: str, schema: dict) -> dict:
        self.calls += 1
        section_id = int(re.search(r'<section id="(\d+)">', user).group(1))
        if not self.valid:
            return {"questions": [mcq(section_id, correct=(True, True, False, False))]}
        wanted = {m.group(1): int(m.group(2)) for m in re.finditer(r'type="(\w+)"\): (\d+)', user)}
        items = []
        for index in range(wanted.get("mcq", 0)):
            items.append(mcq(section_id, stem=f"کدام گزینه الگوریتم را درست تعریف می‌کند؟ ({index + self.calls * 10})"))
        for index in range(wanted.get("short_answer", 0)):
            items.append(short(section_id, stem=f"پیچیدگی زمانی مرتب‌سازی ادغامی چیست؟ ({index + self.calls * 10})"))
        if self.invalid_first and self.calls == 1 and items:
            items[0] = {**items[0], "evidence": "جمله‌ای ساختگی که هرگز در متن نیامده است."}
        return {"questions": items}


class EditorHarness(unittest.TestCase):
    """A registered user with one structured booklet; no tests of its own."""

    settings_overrides: dict = {}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.settings = make_settings(db_path=root / "db.sqlite", temp_dir=root / "tmp",
                                      **self.settings_overrides)
        self.app = make_wsgi_app(self.settings, otp_sender=RecordingSender())
        self.browser = self._register(REG_BODY)
        self.user_id = self._last_user
        self.database(lambda db: db.add_credit(self.user_id, 1800, note="test credits"))
        self.pack_id = self._make_booklet()
        self.base = f"/api/v1/booklets/{self.pack_id}"

    def tearDown(self):
        self.tmp.cleanup()

    def _register(self, body):
        browser = Browser(self.app)
        browser.get("/api/v1/auth/session")
        self._last_user = browser.post("/api/v1/auth/register", body).json["user"]["user_id"]
        return browser

    def database(self, action):
        async def run():
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                return await action(db)
            finally:
                await db.close()
        return asyncio.run(run())

    def run_worker(self, handlers):
        async def work(db):
            registry = JobHandlerRegistry()
            for job_type, handler in handlers.items():
                registry.register(job_type, handler)
            await DurableJobWorker(db, registry).run_once()
        self.database(work)

    def _make_booklet(self) -> int:
        created = self.browser.post("/api/v1/jobs", {"raw_text": TEXT, "title": "الگوریتم",
                                                     "output_formats": ["docx"]})
        job_id = created.json["job"]["job_id"]

        async def generate(source, settings, session, **kwargs):
            return deterministic_fallback_notes(source.text, title="الگوریتم")
        self.run_worker({JOB_TYPE_TEXT_BOOKLET: TextBookletProcessor(
            self.settings, SimpleNamespace(), structure_transcript_fn=generate)})
        return self.browser.get(f"/api/v1/jobs/{job_id}").json["job"]["result_reference"]["pack_id"]

    def send(self, method, path, body=None, *, browser=None, csrf=True):
        who = browser or self.browser
        headers = {"X-CSRF-Token": who.csrf} if csrf else {}
        return call(self.app, method, path, body=body, cookies=who.cookies, headers=headers)

    def balance(self):
        return self.database(lambda db: db.available_seconds(self.user_id))


class EditorJourneyTests(EditorHarness):
    def test_paths_are_known(self):
        for suffix in ("editor", "export", "questions", "questions/reorder", "questions/generate",
                       "sections/3", "questions/9", "questions/9/regenerate", "sections",
                       "sections/reorder", "exports", "exports/4/download"):
            self.assertTrue(known_api_path(f"/api/v1/booklets/5/{suffix}"), suffix)
        self.assertFalse(known_api_path("/api/v1/booklets/5/other"))

    def test_section_editing_with_optimistic_concurrency(self):
        editor = self.browser.get(f"{self.base}/editor").json
        section = editor["sections"][0]
        self.assertIn(SENTENCE_A, section["body_md"])
        self.assertEqual(editor["limits"]["price_per_question_seconds"], QUESTION_PRICE_SECONDS)
        self.assertEqual(editor["limits"]["price_per_question_credits"], 5)
        path = f"{self.base}/sections/{section['section_id']}"
        saved = self.send("PUT", path, {"heading": "مقدمه", "body_md": TEXT + "\n\n- نکتهٔ تازه", "version": 1})
        self.assertEqual(saved.code, 200, saved.json)
        self.assertEqual(saved.json["section"]["version"], 2)
        stale = self.send("PUT", path, {"heading": "دیگر", "body_md": "x", "version": 1})
        self.assertEqual(stale.code, 409)
        self.assertEqual(stale.json["current"]["heading"], "مقدمه")
        self.assertEqual(self.send("PUT", path, {"heading": "", "body_md": "x", "version": 2}).code, 400)
        self.assertEqual(self.send("PUT", path, {"heading": "h", "body_md": "x" * 40_001, "version": 2}).code, 400)
        self.assertEqual(self.send("PUT", path, {"heading": "h", "body_md": "x", "version": 2}, csrf=False).code, 403)
        other = self._register({**REG_BODY, "email": "other@example.com"})
        self.assertEqual(other.get(f"{self.base}/editor").code, 404)
        self.assertEqual(self.send("PUT", path, {"heading": "h", "body_md": "x", "version": 2}, browser=other).code, 404)

    def test_generation_job_is_grounded_bounded_and_billed_per_question(self):
        self.browser.get(f"{self.base}/editor")
        before = self.balance()
        self.assertEqual(self.send("POST", f"{self.base}/questions/generate", {"counts": {"mcq": 99}}).code, 400)
        created = self.send("POST", f"{self.base}/questions/generate",
                            {"counts": {"mcq": 2, "short_answer": 1}, "difficulty": "hard",
                             "idempotency_key": "generate-1"})
        self.assertEqual(created.code, 201, created.json)
        self.assertEqual(created.json["price_seconds"], 3 * QUESTION_PRICE_SECONDS)
        self.assertEqual(created.json["price_credits"], 15)
        self.assertEqual(self.send("POST", f"{self.base}/questions/generate",
                                   {"counts": {"mcq": 2, "short_answer": 1}, "difficulty": "hard",
                                    "idempotency_key": "generate-1"}).code, 200)
        model = FakeModel()
        self.run_worker({"question_generation": QuestionGenerationProcessor(
            self.settings, SimpleNamespace(), complete_json_fn=model)})
        self.assertEqual(model.calls, 2)  # one invalid item re-requested once
        job = self.browser.get(f"/api/v1/jobs/{created.json['job']['job_id']}").json["job"]
        self.assertEqual(job["status"], "completed", job)
        self.assertEqual(job["result_reference"]["generated"], 3)
        quality = job["result_reference"]["quality"]
        self.assertEqual((quality["accepted"], quality["rejected"]), (3, 1))
        self.assertEqual(quality["rejected_by_reason"], {"evidence_not_in_source": 1})
        self.assertEqual(quality["summary"], "۳ سؤال پذیرفته شد، ۱ سؤال به دلیل نبود شاهد در متن رد شد")
        questions = self.browser.get(f"{self.base}/editor").json["questions"]
        self.assertEqual([q["qtype"] for q in questions].count("mcq"), 2)
        self.assertTrue(all(q["difficulty"] == "hard" and q["section_id"] for q in questions))
        self.assertEqual(before - self.balance(), 3 * QUESTION_PRICE_SECONDS)

    def test_invalid_model_output_fails_and_releases_credit(self):
        self.browser.get(f"{self.base}/editor")
        before = self.balance()
        created = self.send("POST", f"{self.base}/questions/generate", {"counts": {"mcq": 1}})
        model = FakeModel(valid=False)
        self.run_worker({"question_generation": QuestionGenerationProcessor(
            self.settings, SimpleNamespace(), complete_json_fn=model)})
        self.assertEqual(model.calls, 3)
        job = self.browser.get(f"/api/v1/jobs/{created.json['job']['job_id']}").json["job"]
        self.assertEqual((job["status"], job["error_code"]), ("failed", "question_quality"))
        self.assertEqual(job["result_reference"], {"quality": {
            "accepted": 0, "rejected": 3, "rejected_by_reason": {"mcq_correct_count": 3},
            "invalid_responses": 0,
            "summary": "هیچ سؤالی پذیرفته نشد، ۳ سؤال به دلیل گزینه‌های نامعتبر رد شد",
        }})
        self.assertEqual(self.balance(), before)
        self.assertEqual(self.browser.get(f"{self.base}/editor").json["questions"], [])

    def test_manual_question_crud_reorder_regenerate_and_export(self):
        self.browser.get(f"{self.base}/editor")
        first = self.send("POST", f"{self.base}/questions", {
            "qtype": "mcq", "stem": "الگوریتم چیست؟", "difficulty": "easy",
            "options": ["گام‌های دقیق", "زبان", "سخت‌افزار", "داده"], "correct_index": 0})
        self.assertEqual(first.code, 201, first.json)
        second = self.send("POST", f"{self.base}/questions", {
            "qtype": "short_answer", "stem": "پیچیدگی ادغامی؟", "answer": "ان لگاریتم ان"})
        q1, q2 = first.json["question"], second.json["question"]
        edited = self.send("PUT", f"{self.base}/questions/{q1['question_id']}",
                           {**q1, "correct_index": 1, "explanation": "توضیح تازه"})
        self.assertEqual((edited.code, edited.json["question"]["correct_index"]), (200, 1))
        self.assertEqual(self.send("PUT", f"{self.base}/questions/{q1['question_id']}", q1).code, 409)
        order = self.send("POST", f"{self.base}/questions/reorder", {"question_ids": [q2["question_id"], q1["question_id"]]})
        self.assertEqual([q["question_id"] for q in order.json["questions"]], [q2["question_id"], q1["question_id"]])
        self.assertEqual(self.send("POST", f"{self.base}/questions/reorder", {"question_ids": [q1["question_id"]]}).code, 409)

        regen = self.send("POST", f"{self.base}/questions/{q2['question_id']}/regenerate", {})
        self.assertEqual(regen.code, 201, regen.json)
        self.assertEqual(regen.json["price_seconds"], QUESTION_PRICE_SECONDS)
        self.run_worker({"question_generation": QuestionGenerationProcessor(
            self.settings, SimpleNamespace(), complete_json_fn=FakeModel(invalid_first=False))})
        replaced = [q for q in self.browser.get(f"{self.base}/editor").json["questions"]
                    if q["question_id"] == q2["question_id"]][0]
        self.assertEqual((replaced["origin"], replaced["version"]), ("generated", 2))

        other = self._register({**REG_BODY, "email": "intruder@example.com"})
        self.assertEqual(self.send("DELETE", f"{self.base}/questions/{q1['question_id']}", browser=other).code, 404)
        exported = self.send("POST", f"{self.base}/export", {"output_formats": ["docx"]})
        self.assertEqual(exported.code, 201, exported.json)
        self.run_worker({"booklet_export": BookletExportProcessor(self.settings)})
        job = self.browser.get(f"/api/v1/jobs/{exported.json['job']['job_id']}").json["job"]
        self.assertEqual(job["status"], "completed", job)
        pack = self.browser.get(f"/api/v1/library/{self.pack_id}").json
        self.assertEqual(pack["pack"]["status"], "ready")

        exports = self.browser.get(f"{self.base}/exports").json
        self.assertEqual(exports["latest"]["export_no"], 1)
        export_id = exports["latest"]["files"][0]["export_id"]
        content = self.browser.get(f"{self.base}/exports/{export_id}/download").body
        self.assertIn("توضیح تازه", docx_xml(content))
        deleted = self.send("DELETE", f"{self.base}/questions/{q1['question_id']}")
        self.assertEqual(deleted.code, 200)
        self.assertEqual(self.send("DELETE", f"{self.base}/questions/{q1['question_id']}").code, 404)


if __name__ == "__main__":
    unittest.main()
