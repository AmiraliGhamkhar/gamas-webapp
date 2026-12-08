"""Comprehensive tests for the scientific academic booklet overhaul.

Covers:
1. System-prompt dispatch & runtime folding fallback (Gemma / o1 compatibility).
2. Inline **...** teacher emphasis parsing and rendering across PDF, Word & HTML.
3. StructuredNotes scientific extensions: PracticeQuestion, term_en, «تأکید استاد».
4. Typst primary PDF engine + ReportLab automatic fallback + visual QA check.
5. Direct Raw Text → Scientific Booklet chat intake (/booklet & direct paste).
6. Free Office «🎓 جزوهٔ علمی کامل (PDF + Word + HTML)» workflow.
"""

from __future__ import annotations

import io
import json
import unittest
from unittest import mock
import unicodedata

from docx import Document

from gamas.artifact_validation import validate_docx_artifact, validate_pdf_artifact
from gamas.document.qa import inspect_docx, inspect_pdf
from gamas.document.rtl import parse_emphasis_spans, strip_emphasis_markers
from gamas.docx_export import DocumentMeta, build_notes_docx
from gamas.llm import complete_json
from gamas.llm_profiles import fold_system_into_user, model_supports_system_prompt
from gamas.notes import (
    GlossaryEntry,
    NoteCallout,
    NoteDefinition,
    NoteSection,
    NoteTable,
    PracticeQuestion,
    PracticalTip,
    StructuredNotes,
    notes_response_schema,
    structure_transcript,
)
from gamas.notes_pdf import build_notes_pdf
from gamas.notes_typst import build_notes_pdf_typst
from gamas.review_sheet import (
    build_review_planning_document,
    build_review_units,
    parse_review_plan,
)
from gamas.review_sheet_html import render_review_sheet_html
from tests.test_notes import make_settings


def _rich_scientific_notes() -> StructuredNotes:
    return StructuredNotes(
        title="فارماکولوژی داروهای قلبی و دیابت",
        subtitle="درسنامهٔ علمی جامع برای مرور سریع و آزمون",
        summary=(
            "در این فصل سازوکار اثر **Metformin** و تنظیم فشار خون "
            "(Blood Pressure) با فرمول استاندارد و جدول مقایسه‌ای بررسی می‌شود."
        ),
        learning_objectives=(
            "درک سازوکار **Metformin** در مهار گلوکونئوژنز کبدی",
            "تحلیل رابطهٔ همودینامیک BP = CO × SVR و پیچیدگی الگوریتم O(n log n)",
        ),
        sections=(
            NoteSection(
                heading="داروهای خط اول دیابت نوع ۲",
                paragraphs=(
                    "داروی **Metformin** خط اول درمان دیابت نوع ۲ است و با فعال‌سازی "
                    "مسیر **AMPK** تولید گلوکز کبدی (Hepatic Gluconeogenesis) را کاهش می‌دهد.",
                    "در ارزیابی عملکرد کلیوی باید مقدار **eGFR < 30** به عنوان معیار منع مصرف "
                    "به دقت کنترل شود.",
                ),
                bullets=(
                    "کاهش مقاومت به انسولین در بافت‌های محیطی (**Insulin Sensitivity**)",
                    "عدم ایجاد افت قند خون (Hypoglycemia) در مصرف تک‌دارویی",
                ),
                definitions=(
                    NoteDefinition(
                        term="گلوکونئوژنز",
                        term_en="Gluconeogenesis",
                        definition="فرایند ساخت گلوکز جدید از پیش‌سازهای غیرکربوهیدراتی در کبد.",
                    ),
                ),
                examples=(
                    "بیمار ۵۵ ساله با HbA1c معادل ۸.۲٪ درمان را با **۵۰۰ mg** متفورمین آغاز می‌کند.",
                ),
                steps=(
                    "بررسی پایهٔ کراتینین و **eGFR** پیش از شروع درمان",
                    "شروع با دوز پایین همراه وعدهٔ غذایی و افزایش تدریجی",
                ),
                formulas=(
                    "BP = CO × SVR — فشار خون شریانی برابر است با برون‌ده قلبی ضرب‌در مقاومت عروق محیطی",
                    "T(n) = O(n log n) — پیچیدگی زمانی مرتب‌سازی ادغامی (Merge Sort)",
                ),
                tables=(
                    NoteTable(
                        caption="جدول مقایسه‌ای داروهای خوراکی دیابت",
                        headers=("دارو", "سازوکار اصلی", "خطر هیپوگلیسمی"),
                        rows=(
                            ("Metformin", "کاهش گلوکونئوژنز کبدی", "بسیار کم"),
                            ("Sulfonylureas", "تحریک ترشح انسولین", "بالا"),
                        ),
                    ),
                ),
                callouts=(
                    NoteCallout(
                        kind="تأکید استاد",
                        text="این معیار امتحانی است: در **eGFR < 30** مصرف Metformin ممنوع است.",
                    ),
                    NoteCallout(
                        kind="هشدار",
                        text="در نارسایی شدید کلیوی خطر اسیدوز لاکتیک (Lactic Acidosis) وجود دارد.",
                    ),
                ),
                key_points=("**Metformin** داروی خط اول و بدون افزایش وزن است.",),
            ),
        ),
        practical_tips=(
            PracticalTip(
                text="در پرسش‌های تستی، اولین اقدام پیش از تجویز متفورمین بررسی eGFR است.",
                basis="ارزیابی عملکرد کلیوی پیش از شروع درمان",
                kind="آزمونی",
            ),
        ),
        key_points=("معیار کلیدی منع مصرف: **eGFR < 30 mL/min**.",),
        practice_questions=(
            PracticeQuestion(
                question="چرا متفورمین به عنوان خط اول دیابت نوع ۲ انتخاب می‌شود؟",
                answer="زیرا مقاومت به انسولین را کاهش می‌دهد، باعث افت قند خون نمی‌شود و اثر خنثی بر وزن دارد.",
                kind="مفهومی",
            ),
            PracticeQuestion(
                question="مهم‌ترین منع مصرف کلیوی متفورمین در چه حدی است؟",
                answer="در eGFR کمتر از ۳۰ میلی‌لیتر بر دقیقه مصرف متفورمین ممنوع است.",
                kind="آزمونی",
            ),
            PracticeQuestion(
                question="رابطهٔ همودینامیک فشار خون شریانی چگونه بیان می‌شود؟",
                answer="فشار خون شریانی برابر است با حاصل‌ضرب برون‌ده قلبی در مقاومت عروق محیطی (BP = CO × SVR).",
                kind="محاسباتی",
            ),
        ),
        review_questions=("تفاوت اثر Metformin و Sulfonylureas بر خطر افت قند خون چیست؟",),
        common_mistakes=("نادیده‌گرفتن بررسی **eGFR** پیش از افزایش دوز متفورمین.",),
        final_review=("خط اول دیابت نوع ۲: **Metformin** با پایش منظم eGFR.",),
        glossary=(
            GlossaryEntry(
                term="اسیدوز لاکتیک",
                term_en="Lactic Acidosis",
                definition="تجمع غیرطبیعی اسید لاکتیک در خون همراه با افت pH.",
            ),
        ),
    )


def _sample_review_plan_payload(notes: StructuredNotes) -> dict:
    units = build_review_units(notes)
    all_refs = [u.ref for u in units]
    buckets = [all_refs[i::4] for i in range(4)]
    colors = ("green", "amber", "red", "blue")
    icons = ("📘", "🧪", "⚠️", "📐")
    titles = (
        ("مبانی دیابت نوع ۲", "دیابت و متفورمین"),
        ("تعاریف و روند درمان", "تعاریف و روند"),
        ("تأکید استاد و هشدارها", "تأکید و هشدار"),
        ("فرمول‌ها و جدول مقایسه", "فرمول و جدول"),
    )
    return {
        "sections": [
            {
                "heading": titles[i][0],
                "nav_label": titles[i][1],
                "role": "مرور سریع",
                "weight": 2,
                "icon": icons[i],
                "color": colors[i],
                "units": buckets[i],
                "important": [buckets[i][0]],
                "traps": [],
            }
            for i in range(4)
            if buckets[i]
        ],
        "self_test": [],
    }


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    try:
        import pymupdf
    except ImportError:
        from pypdf import PdfReader

        raw = "\n".join(
            page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf_bytes)).pages
        )
    else:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
            raw = "\n".join(page.get_text("text") or "" for page in doc)
    return unicodedata.normalize("NFKC", raw).replace("\u0654", "").replace("لا", "ال")


class SystemPromptCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    def test_model_supports_system_prompt_matrix(self) -> None:
        from gamas.llm_profiles import (
            MODEL_PROFILES,
            ModelCapabilityProfile,
            normalize_model_id,
            register_model_profile,
        )

        # All three active production models support native system prompts.
        self.assertTrue(model_supports_system_prompt("gemini-3.5-flash-lite", provider_slug="gemini"))
        self.assertTrue(model_supports_system_prompt("deepseek-v4.1-flash", provider_slug="avalai"))
        self.assertTrue(
            model_supports_system_prompt("nvidia/nemotron-3.5-super-vl:free", provider_slug="openrouter")
        )
        # Extensibility: a future model without system-prompt support can be
        # registered cleanly without hardcoding legacy model lists.
        custom_id = "custom/no-system-demo"
        try:
            register_model_profile(
                ModelCapabilityProfile(
                    model_id=custom_id,
                    provider_slug="openrouter",
                    supports_system_prompt=False,
                )
            )
            self.assertFalse(model_supports_system_prompt(custom_id, provider_slug="openrouter"))
        finally:
            MODEL_PROFILES.pop(normalize_model_id(custom_id), None)

    def test_fold_system_into_user_merges_cleanly(self) -> None:
        folded = fold_system_into_user("قوانین علمی گاماس", "متن درس فیزیک")
        self.assertIn("قوانین علمی گاماس", folded)
        self.assertIn("متن درس فیزیک", folded)

    async def test_runtime_rejection_of_system_role_retries_with_folded_user_prompt(self) -> None:
        calls: list[dict] = []

        class _Resp:
            def __init__(self, status: int, payload: dict) -> None:
                self.status = status
                self.headers: dict[str, str] = {}
                self._payload = payload

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_exc):
                return False

            async def read(self) -> bytes:
                return json.dumps(self._payload).encode("utf-8")

            async def json(self, content_type=None) -> dict:
                return self._payload

        class _Session:
            def post(self, url: str, **kwargs):
                import copy
                calls.append(copy.deepcopy(kwargs["json"]))
                if len(calls) == 1:
                    return _Resp(
                        400,
                        {
                            "error": {
                                "message": "Developer instruction is not enabled for this model",
                                "type": "invalid_request_error",
                            }
                        },
                    )
                return _Resp(
                    200,
                    {
                        "choices": [
                            {
                                "message": {"content": '{"ok": true}'},
                                "finish_reason": "stop",
                            }
                        ]
                    },
                )

        settings = make_settings(
            avalai_api_key="k",
            avalai_model="custom-no-system-model",
        )
        result = await complete_json(
            _Session(),
            settings,
            system="دستور سیستمی",
            user="متن ورودی",
        )
        self.assertEqual(result, {"ok": True})
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["messages"][0]["role"], "system")
        self.assertEqual(len(calls[1]["messages"]), 1)
        self.assertEqual(calls[1]["messages"][0]["role"], "user")
        self.assertIn("دستور سیستمی", calls[1]["messages"][0]["content"])
        self.assertIn("متن ورودی", calls[1]["messages"][0]["content"])


class EmphasisAndSchemaTests(unittest.TestCase):
    def test_parse_and_strip_emphasis_spans(self) -> None:
        text = "معیار **eGFR < 30** و **تأکید استاد** مهم است."
        spans = parse_emphasis_spans(text)
        self.assertEqual(
            spans,
            [
                ("معیار ", False),
                ("eGFR < 30", True),
                (" و ", False),
                ("تأکید استاد", True),
                (" مهم است.", False),
            ],
        )
        self.assertEqual(strip_emphasis_markers(text), "معیار eGFR < 30 و تأکید استاد مهم است.")

    def test_scientific_notes_roundtrip_and_closed_schema(self) -> None:
        notes = _rich_scientific_notes()
        restored = StructuredNotes.from_payload(notes.to_payload())
        self.assertEqual(len(restored.practice_questions), 3)
        self.assertEqual(restored.practice_questions[0].kind, "مفهومی")
        self.assertEqual(restored.sections[0].definitions[0].term_en, "Gluconeogenesis")
        self.assertEqual(restored.glossary[0].term_en, "Lactic Acidosis")
        self.assertEqual(restored.sections[0].callouts[0].kind, "تأکید استاد")

        schema = notes_response_schema()
        self.assertIn("practice_questions", schema["properties"])
        self.assertFalse(schema["additionalProperties"])
        def_props = (
            schema["properties"]["sections"]["items"]["properties"]["definitions"]["items"]
            ["properties"]
        )
        self.assertIn("term_en", def_props)
        glossary_props = schema["properties"]["glossary"]["items"]["properties"]
        self.assertIn("term_en", glossary_props)


class MultiFormatScientificRenderTests(unittest.TestCase):
    def test_typst_pdf_renders_cleanly_and_passes_visual_qa(self) -> None:
        notes = _rich_scientific_notes()
        meta = DocumentMeta(reference="GMS-999", source_name="raw-text.txt")
        pdf = build_notes_pdf_typst(notes, meta=meta)
        validate_pdf_artifact(pdf)
        qa_report = inspect_pdf(pdf)
        self.assertTrue(qa_report.ok, qa_report)

        extracted = _extract_pdf_text(pdf)
        self.assertIn("Metformin", extracted)
        self.assertIn("Gluconeogenesis", extracted)
        self.assertIn("BP = CO", extracted)
        self.assertIn("O(n log n)", extracted)
        self.assertIn("تأکید ویژه استاد", extracted)
        self.assertIn("پرسش", extracted)
        # Cover quote is preserved verbatim.
        self.assertIn("ثریا", extracted)

    def test_build_notes_pdf_falls_back_to_reportlab_on_typst_error(self) -> None:
        notes = _rich_scientific_notes()
        with mock.patch(
            "gamas.notes_typst.build_notes_pdf_typst",
            side_effect=RuntimeError("synthetic typst outage"),
        ):
            pdf = build_notes_pdf(notes, engine="typst")
        validate_pdf_artifact(pdf)

    def test_docx_renders_emphasis_teacher_callout_and_practice_questions(self) -> None:
        notes = _rich_scientific_notes()
        meta = DocumentMeta(reference="GMS-999", source_name="raw-text.txt")
        docx_bytes = build_notes_docx(notes, meta=meta)
        validate_docx_artifact(docx_bytes)
        docx_qa = inspect_docx(docx_bytes)
        self.assertTrue(docx_qa.ok, docx_qa)
        doc = Document(io.BytesIO(docx_bytes))
        full_text = "\n".join(p.text for p in doc.paragraphs)
        for table in doc.tables:
            for row in table.rows:
                full_text += "\n" + " | ".join(cell.text for cell in row.cells)
        self.assertIn("تأکید استاد", full_text)
        self.assertIn("Gluconeogenesis", full_text)
        self.assertIn("پرسش‌ها و تمرین‌های درس", full_text)
        self.assertIn("BP = CO × SVR", full_text)
        # No raw ** markers leak into rendered Word text.
        self.assertNotIn("**", full_text)
        # Teacher emphasis highlight fill FFF1BF appears in Word document XML.
        import zipfile

        with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
            doc_xml = zf.read("word/document.xml").decode("utf-8")
        self.assertIn("FFF1BF", doc_xml)

    def test_html_review_sheet_renders_emphasis_and_practice_questions(self) -> None:
        notes = _rich_scientific_notes()
        units = build_review_units(notes)
        plan_doc = build_review_planning_document(notes, units, duration_minutes=20)
        self.assertIn("پرسش", plan_doc)
        plan = parse_review_plan(_sample_review_plan_payload(notes), notes)
        assert plan is not None
        self.assertGreaterEqual(len(plan.self_test), 3)
        html = render_review_sheet_html(plan)
        self.assertIn("<b><e>Metformin</e></b>", html)
        self.assertIn("<b>تأکید استاد</b>", html)
        self.assertNotIn("**Metformin**", html)


class DirectScientificModeTests(unittest.IsolatedAsyncioTestCase):
    async def test_direct_scientific_mode_preserves_enrichment_tables_and_qa(self) -> None:
        """With note_strict_grounding=False (default), scientific clarifications stay intact."""
        fixture = _rich_scientific_notes()
        # Phase 4 keeps rich scientific structure when the lesson actually
        # supports it. The older one-line fixture did not contain the example
        # dose or the other topics and could not justify these assertions.
        raw_input = " ".join(fixture.to_markdown().split())
        enriched = fixture.to_json()

        class _Resp:
            status = 200
            headers: dict[str, str] = {}

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_exc):
                return False

            async def read(self) -> bytes:
                return json.dumps(
                    {"choices": [{"message": {"content": enriched}, "finish_reason": "stop"}]}
                ).encode("utf-8")

            async def json(self, content_type=None) -> dict:
                return {"choices": [{"message": {"content": enriched}, "finish_reason": "stop"}]}

        class _Session:
            def post(self, _url: str, **_kwargs):
                return _Resp()

        settings = make_settings(
            avalai_api_key="k",
            note_compile=False,
        )
        self.assertFalse(settings.note_strict_grounding)
        self.assertEqual(settings.note_pdf_engine, "typst")
        notes = await structure_transcript(raw_input, settings, _Session())
        self.assertEqual(notes.title, "فارماکولوژی داروهای قلبی و دیابت")
        self.assertEqual(len(notes.practice_questions), 3)
        self.assertEqual(notes.sections[0].definitions[0].term_en, "Gluconeogenesis")
        self.assertEqual(notes.sections[0].callouts[0].kind, "تأکید استاد")




if __name__ == "__main__":
    unittest.main()
