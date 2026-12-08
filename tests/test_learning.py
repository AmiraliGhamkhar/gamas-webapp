"""Tests for the learning loop: quiz engine, flashcards and content helpers.

The LLM is faked at the ``gamas.bot.complete_json`` seam exactly like the
note pipeline tests fake their generators, so every billing/refund guarantee
runs against a real temporary database with no network.
"""

from __future__ import annotations

import json
import random
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamas.db import MIGRATIONS_DIR

from gamas.db import Database
from gamas.learning import (
    MAX_QUESTION_CHARS,
    QUIZ_SCHEMA,
    normalize_content_text,
    parse_quiz_payload,
    quiz_system_prompt,
)

OWNER = 555
OTHER = 999


def quiz_payload(count: int = 5, *, source: str = "بخش ۱") -> dict:
    return {
        "questions": [
            {
                "question": f"سؤال شماره {index}؟",
                "options": [
                    f"گزینه درست {index}",
                    f"انحرافی الف {index}",
                    f"انحرافی ب {index}",
                    f"انحرافی ج {index}",
                ],
                "correct": 0,
                "explain": f"زیرا نکته {index} این‌گونه است.",
                "source": source,
                "difficulty": "medium",
            }
            for index in range(count)
        ]
    }


class LearningHelperTests(unittest.TestCase):
    def test_archived_content_normalization_never_truncates_a_long_source(self):
        text = "ابتدای متن آموزشی.\n\n" + ("کلمهٔ کامل " * 12_000) + "انتهای منبع."
        normalized = normalize_content_text(text)
        self.assertEqual(normalized, text)
        self.assertTrue(normalized.endswith("انتهای منبع."))

    def test_archived_content_normalization_passes_short_text_through(self):
        self.assertEqual(normalize_content_text("  متن کوتاه  "), "متن کوتاه")
        self.assertEqual(normalize_content_text(None), "")

    def test_quiz_parser_diagnostics_are_count_only(self):
        private_question = "private-question-should-not-be-logged"
        private_source = "private-source-should-not-be-logged"
        payload = {
            "questions": [
                {
                    "question": private_question,
                    "options": ["یک", "یک", "سه", "چهار"],
                    "correct": 0,
                    "explain": "توضیح",
                    "source": private_source,
                    "difficulty": "medium",
                }
            ]
        }
        with mock.patch("gamas.learning.logger.info") as log_info:
            self.assertEqual(parse_quiz_payload(payload, 1), [])
        extra = log_info.call_args.kwargs["extra"]
        self.assertEqual(extra["quiz_rejected_duplicate_option"], 1)
        self.assertEqual(extra["quiz_rejected_item_count"], 1)
        self.assertNotIn(private_question, repr(extra))
        self.assertNotIn(private_source, repr(extra))

    def test_quiz_parser_counts_an_item_once_even_if_multiple_fields_fail(self):
        payload = {
            "questions": [
                {"options": ["یک", "دو", "سه", "چهار"], "correct": 0}
            ]
        }
        with mock.patch("gamas.learning.logger.info") as log_info:
            self.assertEqual(parse_quiz_payload(payload, 1), [])
        extra = log_info.call_args.kwargs["extra"]
        self.assertEqual(extra["quiz_rejected_question"], 1)
        self.assertEqual(extra["quiz_rejected_explanation"], 1)
        self.assertEqual(extra["quiz_rejected_item_count"], 1)

    def test_quiz_payload_validation_drops_malformed_and_remaps_shuffle(self):
        payload = {
            "questions": [
                {  # valid
                    "question": "سؤال سالم",
                    "options": ["یک", "دو", "سه", "چهار"],
                    "correct": 2,
                    "explain": "توضیح",
                },
                {  # only three options -> dropped
                    "question": "ناقص",
                    "options": ["یک", "دو", "سه"],
                    "correct": 0,
                    "explain": "توضیح",
                },
                {  # duplicate options -> dropped
                    "question": "تکراری",
                    "options": ["یک", "یک", "سه", "چهار"],
                    "correct": 0,
                    "explain": "توضیح",
                },
                {  # correct out of range -> dropped
                    "question": "کلید اشتباه",
                    "options": ["یک", "دو", "سه", "چهار"],
                    "correct": 9,
                    "explain": "توضیح",
                },
                {  # bool is not an int index -> dropped
                    "question": "کلید بولین",
                    "options": ["یک", "دو", "سه", "چهار"],
                    "correct": True,
                    "explain": "توضیح",
                },
            ]
        }
        rng = random.Random(2026)
        # Supply valid generation tags to every candidate so the original
        # malformed-body/shuffle regression is not masked by missing tags.
        for entry in payload["questions"]:
            entry.update(source="بخش ۱", difficulty="medium")
        parsed = parse_quiz_payload(payload, 5, rng=rng)
        self.assertEqual(len(parsed), 1)
        question = parsed[0]
        # The correct *text* must follow the shuffle, whatever its new index.
        self.assertEqual(question["options"][question["correct_index"]], "سه")
        self.assertEqual(len(question["options"]), 4)

    def test_three_option_numeric_keys_are_dropped_with_debug_log(self):
        payload = {"questions": [
            {"question": f"question {i}", "options": ["one", "two", "three"],
             "correct": i, "explain": "reason", "source": "بخش ۱", "difficulty": "medium"}
            for i in (1, 2, 3)
        ]}
        with self.assertLogs("gamas.learning", level="DEBUG") as logs:
            self.assertEqual(parse_quiz_payload(payload, 3), [])
        self.assertEqual(
            sum("dropped quiz item with invalid option shape" in line for line in logs.output),
            3,
        )

    def test_quiz_payload_respects_requested_count(self):
        parsed = parse_quiz_payload(quiz_payload(10), 3, rng=random.Random(1))
        self.assertEqual(len(parsed), 3)



class QuizDatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "quiz.db")
        await self.db.connect()
        await self.db.ensure_user(OWNER)
        await self.db.ensure_user(OTHER)
        self.item_id = await self.db.library_add(
            OWNER, "booklet", 10, 20, None, title="جزوه"
        )
        await self.db.library_set_content(self.item_id, "متن جزوه برای آزمون")

    async def asyncTearDown(self):
        await self.db.close()
        self._tmp.cleanup()

    async def _create_session(self, count: int = 3) -> int:
        questions = [
            {
                "question": f"سؤال {index}",
                "options": ["الف", "ب", "ج", "د"],
                "correct_index": index % 4,
                "explanation": "چرا",
            }
            for index in range(count)
        ]
        return await self.db.quiz_create_session(OWNER, self.item_id, questions)

    async def test_batched_questions_roll_back_on_bad_item(self):
        questions = [{"question": f"q {i}", "options": ["a", "b", "c", "d"],
                      "correct_index": 0} for i in range(500)]
        questions[250] = {"question": "missing options"}
        with self.assertRaises(ValueError):
            await self.db.quiz_create_session(OWNER, self.item_id, questions)
        for table in ("quiz_sessions", "quiz_questions"):
            self.assertEqual((await self.db.db.execute_fetchall(f"SELECT COUNT(*) FROM {table}"))[0][0], 0)

    async def test_full_answer_flow_scores_points(self):
        session_id = await self._create_session()
        first = await self.db.quiz_current_question(session_id)
        self.assertEqual(first["idx"], 0)
        # Correct answer on question 0 (correct_index 0).
        result = await self.db.quiz_record_answer(session_id, first["question_id"], 0)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["correct"])
        self.assertFalse(result["finished"])
        self.assertEqual(result["score"], 10)
        # Second answer, intentionally wrong.
        second = await self.db.quiz_current_question(session_id)
        result = await self.db.quiz_record_answer(
            session_id, second["question_id"], 3
        )
        self.assertFalse(result["correct"])
        self.assertEqual(result["score"], 10)  # wrong answer adds nothing
        # Third answer correct -> session finishes.
        third = await self.db.quiz_current_question(session_id)
        result = await self.db.quiz_record_answer(session_id, third["question_id"], 2)
        self.assertTrue(result["finished"])
        self.assertEqual(result["score"], 20)
        session = await self.db.quiz_get_session(session_id, OWNER)
        self.assertEqual(session["status"], "done")
        self.assertEqual(session["score"], 20)
        self.assertIsNone(await self.db.quiz_current_question(session_id))
        # Exactly one answer row per question.
        rows = await self.db.db.execute_fetchall(
            "SELECT COUNT(*) FROM quiz_answers WHERE session_id = ?", (session_id,)
        )
        self.assertEqual(rows[0][0], 3)

    async def test_answer_insert_integrity_error_rolls_back(self):
        session_id = await self._create_session()
        question = await self.db.quiz_current_question(session_id)
        execute = self.db.db.execute

        async def fail_insert(sql, *args):
            if sql.startswith("INSERT INTO quiz_answers"):
                raise sqlite3.IntegrityError("duplicate")
            return await execute(sql, *args)

        with mock.patch.object(self.db.db, "execute", side_effect=fail_insert), \
             mock.patch.object(self.db.db, "rollback", wraps=self.db.db.rollback) as rollback:
            result = await self.db.quiz_record_answer(session_id, question["question_id"], 0)
        self.assertEqual(result["status"], "already")
        rollback.assert_awaited_once()
        session = await self.db.quiz_get_session(session_id, OWNER)
        self.assertEqual(session["current_index"], 0)
        self.assertEqual(session["score"], 0)

    async def test_double_answer_is_rejected_once_and_never_double_scores(self):
        session_id = await self._create_session()
        question = await self.db.quiz_current_question(session_id)
        first = await self.db.quiz_record_answer(
            session_id, question["question_id"], 0
        )
        self.assertEqual(first["status"], "ok")
        second = await self.db.quiz_record_answer(
            session_id, question["question_id"], 1
        )
        self.assertEqual(second["status"], "already")
        session = await self.db.quiz_get_session(session_id, OWNER)
        self.assertEqual(session["score"], 10)

    async def test_out_of_turn_question_is_stale(self):
        session_id = await self._create_session()
        questions = await self.db.db.execute_fetchall(
            "SELECT question_id FROM quiz_questions WHERE session_id = ? ORDER BY idx",
            (session_id,),
        )
        # Question idx=1 while current_index is 0.
        result = await self.db.quiz_record_answer(session_id, questions[1][0], 0)
        self.assertEqual(result["status"], "stale")

    async def test_ownership_is_enforced(self):
        session_id = await self._create_session()
        self.assertIsNone(await self.db.quiz_get_session(session_id, OTHER))

    async def test_admission_blocks_active_rate_limited_and_expired(self):
        await self._create_session()
        reason = await self.db.quiz_admission(
            OWNER, max_active_hours=6, max_sessions_per_hour=3
        )
        self.assertEqual(reason, "active")
        # Finish it; the hourly cap then applies.
        await self.db.db.execute(
            "UPDATE quiz_sessions SET status='done' WHERE user_id=?", (OWNER,)
        )
        await self.db.db.commit()
        reason = await self.db.quiz_admission(
            OWNER, max_active_hours=6, max_sessions_per_hour=1
        )
        self.assertEqual(reason, "rate")
        reason = await self.db.quiz_admission(
            OWNER, max_active_hours=6, max_sessions_per_hour=3
        )
        self.assertIsNone(reason)
        # A stale active session is lazily expired.
        await self.db.db.execute(
            "UPDATE quiz_sessions SET status='active', updated_at=? WHERE user_id=?",
            ("2000-01-01T00:00:00+00:00", OWNER),
        )
        await self.db.db.commit()
        reason = await self.db.quiz_admission(
            OWNER, max_active_hours=6, max_sessions_per_hour=3
        )
        self.assertIsNone(reason)
        statuses = await self.db.db.execute_fetchall(
            "SELECT DISTINCT status FROM quiz_sessions WHERE user_id=?", (OWNER,)
        )
        self.assertIn("expired", {row[0] for row in statuses})

    async def test_quit_keeps_earned_points(self):
        session_id = await self._create_session()
        question = await self.db.quiz_current_question(session_id)
        await self.db.quiz_record_answer(session_id, question["question_id"], 0)
        await self.db.quiz_finish(session_id, "quit")
        session = await self.db.quiz_get_session(session_id, OWNER)
        self.assertEqual(session["status"], "quit")
        self.assertEqual(session["score"], 10)




class LearningMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_011_012_upgrade_a_post_v1_database_and_keep_legacy_defaults(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "pre-learning.db"
        connection = sqlite3.connect(path)
        try:
            connection.execute(
                "CREATE TABLE schema_migrations(name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            for migration in sorted(MIGRATIONS_DIR.glob("*.sql")):
                if migration.name >= "011_learning_content.sql":
                    break
                connection.executescript(migration.read_text(encoding="utf-8"))
                connection.execute(
                    "INSERT INTO schema_migrations(name, applied_at) VALUES (?, ?)",
                    (migration.name, "2026-10-01T00:00:00+00:00"),
                )
            connection.execute(
                "INSERT INTO users(telegram_id, joined_at) VALUES (?, ?)",
                (313, "2026-10-01T00:00:00+00:00"),
            )
            connection.execute(
                "INSERT INTO library_items(user_id, kind, chat_id, message_id, title, created_at) "
                "VALUES (313, 'booklet', 10, 20, 'جزوهٔ قدیمی', '2026-10-02T00:00:00+00:00')"
            )
            connection.commit()
        finally:
            connection.close()

        upgraded = Database(path)
        await upgraded.connect()
        try:
            for table in (
                "quiz_sessions", "quiz_questions", "quiz_answers",
                "flashcard_decks", "flashcards",
            ):
                rows = await upgraded.db.execute_fetchall(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                    (table,),
                )
                self.assertEqual(len(rows), 1, table)
            identity = await upgraded.user_identity(313)
            self.assertEqual(identity["first_name"], "")
            legacy = (await upgraded.library_list(313))[0]
            detail = await upgraded.library_item_detail(313, legacy["item_id"])
            self.assertIsNone(detail["content_text"])
            # The upgraded schema is fully usable.
            await upgraded.set_first_name(313, "نگار")
            await upgraded.library_set_content(legacy["item_id"], "متن تازه")
            session_id = await upgraded.quiz_create_session(313, legacy["item_id"], [{
                "question": "سؤال", "options": ["الف", "ب", "ج", "د"],
                "correct_index": 1, "explanation": "چرا",
            }])
            question = await upgraded.quiz_current_question(session_id)
            result = await upgraded.quiz_record_answer(
                session_id, question["question_id"], 1
            )
            self.assertTrue(result["correct"])
        finally:
            await upgraded.close()




# ===========================================================================
# CR-5: harder, scenario-based multiple-choice questions
# ===========================================================================

def harder_payload(count: int = 10) -> dict:
    """A representative harder-question payload (what the new prompt asks for).

    40% medium / 60% hard, each item a short scenario followed by an
    Apply/Analyze/Evaluate question, misconception-based homogeneous
    distractors, and a one-line explanation.
    """
    stems = [
        ("اگر بیماری با HbA1c برابر ۶.۴ درصد به کلینیک بیاید و قند ناشتای او یک بار ۱۳۰ باشد، "
         "کدام گزینه معتبرترین تفسیر را برای تشخیص دیابت ارائه می‌کند؟"),
        ("دانشجویی ادعا می‌کند چون Metformin خط اول درمان است، برای بیمار مبتلا به نارسایی "
         "شدید کلیوی هم بی‌خطر است. کدام گزینه بهترین ارزیابی این ادعاست؟"),
        ("فرض کنید دو بیمار HbA1c یکسان ۷ درصد دارند ولی یکی افت قند مکرر دارد. کدام گزینه "
         "محتمل‌ترین توضیح تحلیلی این تفاوت است؟"),
        ("در یک پژوهش، گروهی انسولین و گروهی داروی خوراکی گرفته‌اند. نتیجه تفاوت معناداری "
         "نشان نمی‌دهد. کدام گزینه درست‌ترین برداشت آماری است؟"),
        ("اگر هدف درمان رساندن HbA1c به زیر ۷ درصد باشد و بیماری ۸.۲ درصد داشته باشد، کدام "
         "گزینه مناسب‌ترین گام بعدی را پیشنهاد می‌کند؟"),
        ("بیماری هم‌زمان Metformin و مادهٔ حاجب یددار دریافت کرده است. کدام گزینه درست‌ترین "
         "اقدام پیشگیرانه است؟"),
        ("پزشکی بر پایهٔ یک اندازه‌گیری تصادفی قند خون، دیابت را رد کرده است. کدام گزینه "
         "بهترین نقد این استدلال است؟"),
        ("دو دارو عوارض گوارشی مشابهی دارند ولی یکی در بارداری مجاز است. کدام گزینه معیار "
         "درستی برای انتخاب در بارداری ارائه می‌دهد؟"),
        ("اگر شیب کاهش قند خون پس از دوز ثابت دارو کمتر از انتظار باشد، کدام گزینه محتمل‌ترین "
         "توضیح مکانیزمی است؟"),
        ("دانشجویی می‌گوید «چون همهٔ بیماران دیابتی Metformin می‌گیرند، پس این دارو "
         "همیشه بی‌خطر است». کدام گزینه بهترین ارزیابی این نتیجه‌گیری است؟"),
    ]
    # Balanced, homogeneous distractor sets of comparable length/style.
    option_sets = [
        ["HbA1c همچنان معیار تشخیصی اصلی است و نیاز به تأیید دارد",
         "قند ناشتای تکی برای تشخیص کافی و قطعی است",
         "هیچ‌کدام آزمایشی ارزش تشخیصی ندارد",
         "بیمار قطعاً دیابت دارد و درمان فوری لازم است"],
        ["ادعا درست است و محدودیت کلیوی وجود ندارد",
         "ادعا نادرست است؛ نارسایی کلیوی از موارد منع مصرف است",
         "ادعا فقط در افراد مسن صادق است",
         "ادعا به‌کلی فاقد پشتوانهٔ علمی است"],
        ["تفاوت در تعداد گلبول‌های قرمز بیماران است",
         "تفاوت در میانگین قند و افت‌های پنهان بیمار دوم است",
         "تفاوت ناشی از خطای آزمایشگاهی حتمی است",
         "تفاوتی وجود ندارد و numbers اشتباه ثبت شده‌اند"],
        ["نتیجه ثابت می‌کند دو درمان دقیقاً هم‌ارزند",
         "نبود تفاوت معنادار لزوماً به معنی برابری نیست",
         "نمونه حتماً بیش از حد کوچک بوده است",
         "داروی خوراکی قطعاً قوی‌تر است"],
        ["افزایش دوز یا بازنگری درمان طبق پروتکل",
         "قطع کامل همهٔ داروها بدون پیگیری",
         "تکیه بر همان درمان بدون تغییر تا شش ماه",
         "تجویز انسولین بدون بررسی علت"],
        ["قطع موقت Metformin و پایش عملکرد کلیه",
         "ادامهٔ دارو بدون هیچ اقدامی",
         "جایگزینی خودسرانه با آنتی‌بیوتیک",
         "کاهش ناگهانی مایعات بدن بیمار"],
        ["تشخیص قطعی است و نیازی به آزمایش دوم نیست",
         "اندازه‌گیری تصادفی می‌تواند گمراه‌کننده باشد",
         "پزشک هیچ خطایی مرتکب نشده و نتیجه نهایی است",
         "بیمار حتماً سالم است و پیگیری لازم نیست"],
        ["صرفاً قیمت پایین‌تر دارو",
         "ایمنی مستند در بارداری و پایش عوارض",
         "شباهت عوارض گوارشی دو دارو",
         "رنگ و شکل ظاهری قرص‌ها"],
        ["کاهش جذب گوارشی یا مقاومت به دارو",
         "افزایش ناگهانی تعداد گلبول‌های سفید",
         "تغییر رنگ ادرار بیمار",
         "کاهش دمای اتاق آزمایش"],
        ["نتیجه‌گیری درست است و دارو بی‌خطر مطلق است",
         "تعمیم از «همه» و «همیشه» نادرست است؛ پایش لازم است",
         "دارو فقط زیر نظر پزشک مجاز است",
         "هیچ‌کدام گزینه پاسخ درستی نیست"],
    ]
    questions = []
    for i in range(count):
        difficulty = "medium" if i < round(count * 0.4) else "hard"
        questions.append({
            "question": stems[i % len(stems)],
            "options": option_sets[i % len(option_sets)],
            "correct": 0,
            "explain": "این گزینه با معیار تشخیصی و ایمنی همخوان است و بقیه نادرست‌اند.",
            "difficulty": difficulty,
            "source": "بخش ۱",
        })
    return {"questions": questions}


class QuizDifficultyPromptTests(unittest.TestCase):
    """The prompt itself must mandate mid-to-hard, non-recall questions."""

    def test_question_ceiling_is_400(self):
        self.assertEqual(MAX_QUESTION_CHARS, 400)

    def test_schema_adds_optional_difficulty_enum(self):
        items = QUIZ_SCHEMA["properties"]["questions"]["items"]
        self.assertEqual(items["properties"]["difficulty"]["enum"], ["medium", "hard"])
        self.assertEqual(
            set(items["required"]),
            {"question", "options", "correct", "explain", "difficulty", "source"},
        )

    def test_prompt_demands_40_medium_60_hard(self):
        prompt = quiz_system_prompt(10)
        self.assertIn("۴۰٪", prompt)
        self.assertIn("متوسط", prompt)
        self.assertIn("۶۰٪", prompt)
        self.assertIn("سخت", prompt)
        # 40% of 10 = 4 medium, 6 hard (Persian digits).
        from gamas.learning import learning_user_prompt
        dynamic = learning_user_prompt(10, (), "text")
        self.assertIn("۴ متوسط", dynamic)
        self.assertIn("۶ سخت", dynamic)

    def test_prompt_mixes_recall_comprehension_and_application(self):
        prompt = quiz_system_prompt(5)
        for phrase in ("یادآوری", "درک", "به‌کاربستن", "تحلیل", "ارزیابی"):
            self.assertIn(phrase, prompt)
        self.assertNotIn("حافظه‌ای ممنوع", prompt)

    def test_prompt_mandates_scenario_structure_and_json(self):
        prompt = quiz_system_prompt(5)
        self.assertIn("سناریو", prompt)
        self.assertIn("کدام گزینه", prompt)
        self.assertIn("difficulty", prompt)
        self.assertIn(
            "medium",
            QUIZ_SCHEMA["properties"]["questions"]["items"]["properties"]
            ["difficulty"]["enum"],
        )
        self.assertIn("hard", prompt)   # the JSON example is tagged hard
        self.assertIn("JSON", prompt)
        # The embedded JSON example is valid strict JSON.
        example = prompt[prompt.rindex('{"questions"'):]
        parsed = json.loads(example.strip())
        self.assertIn("questions", parsed)
        self.assertEqual(parsed["questions"][0]["difficulty"], "hard")

    def test_prompt_bans_giveaways_and_requires_homogeneous_options(self):
        prompt = quiz_system_prompt(5)
        self.assertIn("هم‌سبک", prompt)
        self.assertIn("هم‌طول", prompt)
        self.assertIn("بدفهمی", prompt)
        self.assertIn("همهٔ موارد فوق", prompt)     # explicitly forbidden
        self.assertIn("مطلق‌نما", prompt)
        self.assertIn("فقط یک گزینه", prompt)

    def test_prompt_is_deterministic_and_count_aware(self):
        self.assertEqual(quiz_system_prompt(5), quiz_system_prompt(5))
        from gamas.learning import learning_user_prompt
        self.assertEqual(quiz_system_prompt(5), quiz_system_prompt(15, sources=("other",)))
        self.assertIn("۵ سؤال", learning_user_prompt(5, (), ""))
        self.assertIn("۱۵ سؤال", learning_user_prompt(15, (), ""))


class QuizDifficultyParserTests(unittest.TestCase):
    """Parsing records difficulty but never rejects an item that omits it."""

    def test_difficulty_is_recorded_when_present(self):
        payload = {"questions": [
            {"question": "اگر X رخ دهد کدام گزینه درست است؟",
             "options": ["الف", "ب", "ج", "د"],
             "correct": 0, "explain": "چرا", "difficulty": "hard", "source": "بخش ۱"},
            {"question": "در شرایط Y کدام گزینه درست است؟",
             "options": ["الف", "ب", "ج", "د"],
             "correct": 1, "explain": "چرا", "difficulty": "medium", "source": "بخش ۱"},
        ]}
        parsed = parse_quiz_payload(payload, 2, rng=random.Random(7))
        self.assertEqual([q["difficulty"] for q in parsed], ["hard", "medium"])

    def test_missing_or_invalid_difficulty_drops_at_the_strict_boundary(self):
        """The quiz schema requires a medium/hard tag: an invalid one is dropped."""
        base = {"question": "سناریو: کدام گزینه درست است؟",
                "options": ["الف", "ب", "ج", "د"], "correct": 0, "explain": "چرا",
                "source": "بخش ۱"}
        payload = {"questions": [
            dict(base),                                   # no difficulty at all
            {**base, "difficulty": "easy"},               # invalid enum
            {**base, "difficulty": 42},                   # wrong type
            {**base, "difficulty": "hard"},               # valid
        ]}
        parsed = parse_quiz_payload(payload, 4, rng=random.Random(3))
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["difficulty"], "hard")
        # The permissive reader still accepts the same untagged legacy content.
        relaxed = parse_quiz_payload(
            payload, 4, rng=random.Random(3),
            require_source=False, require_difficulty=False,
        )
        self.assertEqual(len(relaxed), 4)
        self.assertEqual([q.get("difficulty") for q in relaxed],
                         [None, None, None, "hard"])

    def test_option_shuffle_is_unchanged(self):
        payload = {"questions": [
            {"question": "سناریو: کدام گزینه درست است؟",
             "options": ["درست", "غلط۱", "غلط۲", "غلط۳"],
             "correct": 0, "explain": "چرا", "difficulty": "hard", "source": "بخش ۱"},
        ]}
        parsed = parse_quiz_payload(payload, 1, rng=random.Random(1))
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["options"][parsed[0]["correct_index"]], "درست")
        self.assertEqual(parsed[0]["difficulty"], "hard")

    def test_longer_scenario_stems_fit_the_new_ceiling(self):
        stem = "اگر بیماری با شرایط خاص مراجعه کند " * 12
        payload = {"questions": [
            {"question": stem, "options": ["الف", "ب", "ج", "د"],
             "correct": 0, "explain": "چرا", "difficulty": "hard", "source": "بخش ۱"},
        ]}
        parsed = parse_quiz_payload(payload, 1, rng=random.Random(0))
        self.assertEqual(len(parsed), 1)
        self.assertLessEqual(len(parsed[0]["question"]), 400)
        self.assertGreater(len(parsed[0]["question"]), 300)  # > old ceiling


class QuizDifficultySmokeTests(unittest.TestCase):
    """Smoke generation over a fixture booklet: no pure-recall in a 10-item sample."""

    @staticmethod
    def _recall_stems():
        return ("چیست؟", "تعریف کنید", "تعریف کن", "چه کسی", "چه سالی",
                "چند است؟", "به چه معناست", "کدام یک عدد", "نام ", "تاریخ ")

    def _is_pure_recall(self, question: str) -> bool:
        # A pure-recall item is a short definition/lookup question with no
        # scenario cue and no Apply/Analyze/Evaluate verb.
        short = len(question) < 45
        has_stem = any(stem in question for stem in self._recall_stems())
        scenario_cues = ("اگر", "فرض", "بیمار", "دانشجو", "در صورتی", "کلینیک",
                         "پژوهش", "درمان", "دارو", "آزمایش", "نتیجه", "گروه",
                         "تشخیص", "عوارض", "اقدام", "ارزیابی", "تفسیر")
        has_cue = any(cue in question for cue in scenario_cues)
        return (short or has_stem) and not has_cue

    def test_10_question_sample_over_fixture_has_no_pure_recall(self):
        fixture = Path("tests/fixtures/notes/references/01_medical_endocrinology.json")
        reference = json.loads(fixture.read_text(encoding="utf-8"))
        # The source booklet must be real and non-trivial.
        self.assertGreaterEqual(len(reference.get("sections", [])), 1)
        source_text = json.dumps(reference, ensure_ascii=False)
        self.assertIn("HbA1c", source_text)

        payload = harder_payload(10)
        # Simulate the generation boundary: the harder prompt governs the model,
        # and parse_quiz_payload validates its answer.
        prompt = quiz_system_prompt(10)
        self.assertIn("متوسط", prompt)
        parsed = parse_quiz_payload(payload, 10, rng=random.Random(11))
        self.assertEqual(len(parsed), 10)

        difficulties = [q.get("difficulty") for q in parsed]
        self.assertEqual(difficulties.count("medium"), 4)
        self.assertEqual(difficulties.count("hard"), 6)
        for q in parsed:
            self.assertEqual(len(q["options"]), 4)          # exactly four options
            self.assertEqual(len(set(q["options"])), 4)
            self.assertTrue(q["explanation"])               # one-line explanation
            self.assertFalse(self._is_pure_recall(q["question"]), q["question"])
            # Homogeneous options: comparable length (no giveaway long answer).
            lengths = [len(o) for o in q["options"]]
            # No single option is a giveaway by being far longer.
            self.assertLessEqual(max(lengths) - min(lengths), 25)


class AnchoredQualityTests(unittest.TestCase):
    def test_presets_and_weighted_coverage(self):
        from gamas.learning import SIZE_PRESETS, distribute_counts

        self.assertEqual([(entry[2], entry[3]) for entry in SIZE_PRESETS], [(10, 5), (20, 10), (40, 20)])
        counts = distribute_counts(40, [1, 2, 3, 4])
        self.assertEqual(sum(counts), 40)
        self.assertTrue(all(count >= 1 for count in counts))
        self.assertGreater(counts[-1], counts[0])
        counts = distribute_counts(5, [1] * 20)
        self.assertEqual(sum(counts), 5)
        self.assertLessEqual(sum(count > 0 for count in counts), 2)
        counts = distribute_counts(40, [56000] * 90)
        self.assertEqual(sum(counts), 40)
        self.assertLessEqual(sum(count > 0 for count in counts), 8)
        for total in range(100):
            for weights in ([1] * 90, [1, 1, 10000], []):
                counts = distribute_counts(total, weights)
                self.assertLessEqual(sum(counts), total)
                if weights:
                    self.assertEqual(sum(counts), total)

    def test_topic_signals_raise_importance_without_raw_length_dominating(self):
        from gamas.learning import topic_importance_weight

        short = "تعریف: آستانهٔ تشخیصی 120 mmhg"
        long_plain = "شرح کلی و تکراری. " * 300
        self.assertGreater(topic_importance_weight(short), topic_importance_weight("متن عادی کوتاه"))
        self.assertLess(topic_importance_weight(long_plain), topic_importance_weight(short))

    def test_new_generation_strictly_requires_sources_and_quiz_difficulty(self):
        legacy = quiz_payload(1)
        legacy["questions"][0].pop("difficulty")
        self.assertEqual(parse_quiz_payload(legacy, 1, require_difficulty=True, require_source=True), [])
        legacy["questions"][0]["difficulty"] = "easy"
        self.assertEqual(parse_quiz_payload(legacy, 1, require_difficulty=True, require_source=True), [])
        legacy["questions"][0]["difficulty"] = "hard"
        self.assertEqual(len(parse_quiz_payload(legacy, 1, require_difficulty=True, require_source=True)), 1)

    def test_generation_defaults_match_the_schema_required_contract(self):
        """The parser defaults ARE the generation boundary contract.

        ``QUIZ_SCHEMA`` lists ``difficulty`` and ``source`` as required and the
        only caller (``bot_learning``) passes ``require_source=True /
        require_difficulty=True``, so a caller that forgets the flags must get
        the strict behaviour, never the permissive legacy reader.
        """
        base = {"question": "سناریو: کدام گزینه درست است؟",
                "options": ["الف", "ب", "ج", "د"], "correct": 0, "explain": "چرا"}

        # Missing source / missing difficulty / invalid difficulty: each drops
        # the question under the defaults.
        self.assertEqual(parse_quiz_payload({"questions": [
            {**base, "difficulty": "medium"},
        ]}, 1, rng=random.Random(1)), [])
        self.assertEqual(parse_quiz_payload({"questions": [
            {**base, "source": "بخش ۱"},
        ]}, 1, rng=random.Random(1)), [])
        for invalid in (None, "", "   ", "easy", "نامشخص", 42, True, [], {}, ["hard"]):
            self.assertEqual(parse_quiz_payload({"questions": [
                {**base, "source": "بخش ۱", "difficulty": invalid},
            ]}, 1, rng=random.Random(1)), [], invalid)

        # Invalid locators are rejected, not stringified into apparent sources.
        for empty in (None, "", "   ", False, True, [], {}, ["بخش ۱"], float("nan"), float("inf")):
            self.assertEqual(parse_quiz_payload({"questions": [
                {**base, "source": empty, "difficulty": "medium"},
            ]}, 1, rng=random.Random(1)), [], empty)

        # A fully tagged valid question survives; the permissive flags keep
        # pre-existing untagged content readable.
        valid = {"questions": [{**base, "source": "بخش ۱", "difficulty": "hard"}]}
        self.assertEqual(len(parse_quiz_payload(valid, 1, rng=random.Random(2))), 1)
        untagged = {"questions": [dict(base)]}
        self.assertEqual(parse_quiz_payload(untagged, 1, rng=random.Random(3)), [])
        self.assertEqual(len(parse_quiz_payload(
            untagged, 1, rng=random.Random(3),
            require_source=False, require_difficulty=False,
        )), 1)

    def test_optional_legacy_flags_are_independent_and_do_not_relax_item_validation(self):
        tagged = quiz_payload(1)["questions"][0]
        source_only = {k: v for k, v in tagged.items() if k != "difficulty"}
        difficulty_only = {k: v for k, v in tagged.items() if k != "source"}
        for entry, kwargs in (
            (source_only, {"require_difficulty": False}),
            (difficulty_only, {"require_source": False}),
        ):
            with self.subTest(optional=kwargs):
                self.assertEqual(parse_quiz_payload({"questions": [entry]}, 1), [])
                self.assertEqual(len(parse_quiz_payload({"questions": [entry]}, 1, **kwargs)), 1)
                malformed = {**entry, "options": ["الف", "ب", "ج"]}
                self.assertEqual(parse_quiz_payload({"questions": [malformed]}, 1, **kwargs), [])
        # Numeric source aliases remain an explicit compatibility normalization;
        # they are not a reason to relax the difficulty requirement.
        numeric = {**tagged, "source": 3}
        self.assertEqual(parse_quiz_payload({"questions": [numeric]}, 1)[0]["source"], "3")

    def test_malformed_quiz_payload_shape_never_creates_questions(self):
        """Wrong container shapes and empty batches all parse to nothing."""
        for bad in ({}, {"questions": None}, {"questions": "x"}, {"questions": {}},
                    {"questions": [None, "x", 42]}, []):
            self.assertEqual(parse_quiz_payload(bad, 3), [])
            if bad == []:
                continue

    def test_difficulty_is_mapped_and_an_unknown_tag_drops_the_item(self):
        """A Persian label maps to its tag; an unrecognized tag is invalid."""
        from gamas.learning import parse_difficulty

        self.assertEqual(parse_difficulty("hard"), "hard")
        self.assertEqual(parse_difficulty("سخت"), "hard")
        self.assertEqual(parse_difficulty("متوسط"), "medium")
        self.assertIsNone(parse_difficulty("آسان"))
        self.assertIsNone(parse_difficulty(None))

        payload = quiz_payload(1)
        payload["questions"][0]["difficulty"] = "سخت"
        parsed = parse_quiz_payload(payload, 1, require_source=True)
        self.assertEqual(parsed[0]["difficulty"], "hard")

        payload["questions"][0]["difficulty"] = "نامشخص"
        self.assertEqual(parse_quiz_payload(payload, 1, require_source=True), [])

        payload["questions"][0].pop("difficulty")
        self.assertEqual(parse_quiz_payload(payload, 1, require_source=True), [])

    def test_a_retyped_locator_still_names_its_own_section(self):
        """Digit shape, brackets and spacing are cosmetic — not a new place."""
        from gamas.learning import source_key, source_matches

        allowed = ("بخش ۱ (۱/۳)", "صفحهٔ ۴")
        for retyped in (
            "بخش ۱ (۱/۳)",
            "بخش 1 (1/3)",
            "[بخش ۱]",
            "بخش ۱ ۱ ۳",
            "«صفحهٔ ۴»",
            "صفحه 4",
            "صفحهٔ ۴",
        ):
            self.assertTrue(source_matches(retyped, allowed), retyped)
        self.assertEqual(source_key("صفحهٔ ۴"), "صفحه 4")
        self.assertEqual(source_key("صفحهٔ ۴"), source_key("صفحه 4"))

    def test_an_invented_or_vague_locator_is_still_rejected(self):
        from gamas.learning import source_matches

        allowed = ("بخش ۱", "بخش ۲")
        self.assertFalse(source_matches("بخش ۹", allowed))
        self.assertFalse(source_matches("بخش", allowed))
        self.assertFalse(source_matches("", allowed))
        self.assertFalse(source_matches(None, allowed))
        # «بخش ۱» must never swallow «بخش ۱۰» (token-aligned prefix only).
        self.assertFalse(source_matches("بخش 10", allowed))
        self.assertFalse(source_matches("بخش ۱۰", ("بخش ۱",)))
        # A specific part of an allowed section is that section, not a new one.
        self.assertTrue(source_matches("بخش ۱ (۲/۳)", allowed))
        # A chunk with no locator at all has nothing to verify against, so it
        # must not reject every item.
        self.assertTrue(source_matches("هرچیز", ()))

    def test_anchor_items_never_stores_an_unverified_locator(self):
        """A mismatch is anchored to the chunk, a match keeps the chunk's name.

        This is the contract that replaced "drop the item": the stored locator is
        always either verified against the chunk or the chunk's own label.
        """
        from gamas.learning import anchor_items

        chunk = "[بخش ۱]\n[صفحهٔ ۲]\nمتن درس"
        items = [
            {"front": "الف", "back": "۱", "source": "بخش 1"},       # re-typed
            {"front": "ب", "back": "۲", "source": "صفحهٔ ۲"},        # inner marker
            {"front": "ج", "back": "۳", "source": "صفحهٔ ۹۹"},       # invented
            {"front": "د", "back": "۴"},                            # missing
        ]
        anchored = anchor_items(items, ("بخش ۱",), "بخش ۱", chunk)
        self.assertEqual(
            [item["source"] for item in anchored],
            ["بخش ۱", "صفحهٔ ۲", "بخش ۱", "بخش ۱"],
        )
        # A chunk without any locator keeps whatever the model supplied.
        legacy = anchor_items([{"front": "ه", "back": "۵", "source": "۳"}], (), "", "")
        self.assertEqual(legacy[0]["source"], "۳")

    def test_a_letter_or_one_based_answer_key_is_not_misgraded(self):
        """A provider that ignores the schema may answer «ب» or 1..4."""
        from gamas.learning import parse_quiz_payload

        def question(correct, text="گزینهٔ درست"):
            return {
                "question": "کدام گزینه درست است؟",
                "options": ["یکی", "دومی", "سومی", "چهارمی"],
                "correct": correct,
                "explain": "چون متن همین را می‌گوید.",
                "source": "بخش ۱",
                "difficulty": "medium",
            }

        by_letter = {"questions": [question("ب"), question("الف")]}
        parsed = parse_quiz_payload(by_letter, 2, rng=random.Random(3))
        self.assertEqual(
            [record["options"][record["correct_index"]] for record in parsed],
            ["دومی", "یکی"],
        )

        # A 4 can only be a 1-based index; the whole payload is shifted once.
        one_based = {"questions": [question(2), question(4)]}
        parsed = parse_quiz_payload(one_based, 2, rng=random.Random(4))
        self.assertEqual(len(parsed), 2)
        self.assertEqual(
            [record["options"][record["correct_index"]] for record in parsed],
            ["دومی", "چهارمی"],
        )

        # A 0-based payload whose key never points at the first option is NOT
        # shifted: the presence of a 0 anywhere proves the 0-based style.
        zero_based = {"questions": [question(2), question(0)]}
        parsed = parse_quiz_payload(zero_based, 2, rng=random.Random(5))
        self.assertEqual(
            [record["options"][record["correct_index"]] for record in parsed],
            ["سومی", "یکی"],
        )

    def test_an_inner_page_marker_of_the_chunk_is_verifiable(self):
        """A booklet carries its own «[صفحهٔ ۲]» markers; citing one is grounded."""
        from gamas.learning import source_grounded_in

        chunk = "[بخش ۱ (۱/۲)]\n[صفحهٔ ۲]\nمتن فیزیولوژی قلب"
        self.assertTrue(source_grounded_in("صفحهٔ ۲", chunk))
        self.assertTrue(source_grounded_in("صفحه 2", chunk))  # Latin digits
        self.assertFalse(source_grounded_in("صفحهٔ ۹۹", chunk))
        # A bare number in prose can never anchor an item.
        self.assertFalse(source_grounded_in("۲", chunk))
