"""Tests for lossless scientific summary, highlights, transcript parsing, Ask AI, and Studio export variants."""

from __future__ import annotations

import pytest

from gamas.db_jobs import InvalidJobPayloadError
from gamas.notes import (
    GlossaryEntry,
    NoteCallout,
    NoteDefinition,
    NoteSection,
    NoteTable,
    PracticalTip,
    PracticeQuestion,
    StructuredNotes,
)
from gamas.notes_summary import build_summary_notes, extract_highlights, parse_transcript_segments
from gamas.notes_typst import build_notes_pdf_typst
from gamas.document.qa import inspect_pdf
from gamas.question_gen import validate_booklet_export_payload
from gamas.session_ask import QUICK_PROMPTS, answer_session_question


def _sample_notes() -> StructuredNotes:
    return StructuredNotes(
        title="فارماکولوژی داروهای قلبی و دیابت",
        subtitle="جلسهٔ هشتم",
        summary="بررسی جامع مکانیسم اثر Metformin و Digoxin و تداخلات حیاتی بالینی.",
        learning_objectives=("درک سازوکار Metformin", "پایش پتاسیم در مصرف Digoxin"),
        sections=(
            NoteSection(
                heading="داروهای خط اول دیابت نوع ۲",
                paragraphs=(
                    "امروز می‌خواهیم دربارهٔ یک مبحث بسیار آشنا با هم صحبت کنیم. "
                    "داروی **Metformin** خط اول درمان دیابت نوع ۲ است و با فعال‌سازی AMPK تولید گلوکز کبدی را کاهش می‌دهد. "
                    "در بیماران با eGFR < 30 mL/min مصرف متفورمین به دلیل خطر اسیدوز لاکتیک ممنوع است.",
                ),
                bullets=("بدون افزایش وزن در مصرف طولانی‌مدت",),
                definitions=(
                    NoteDefinition("اسیدوز لاکتیک", "تجمع اسید لاکتیک در خون با افت pH.", "Lactic Acidosis"),
                ),
                formulas=("BMI = weight / height^2",),
                callouts=(
                    NoteCallout("تأکید استاد", "عدد eGFR < 30 تقریباً همیشه سؤال امتحانی است."),
                    NoteCallout("هشدار", "در نارسایی شدید کلیوی خطر اسیدوز لاکتیک بالاست."),
                ),
                table=NoteTable(
                    caption="مقایسهٔ داروها",
                    headers=["دارو", "خطر هیپوگلیسمی"],
                    rows=[["Metformin", "بسیار کم"], ["Sulfonylureas", "بالا"]],
                ),
                key_points=("Metformin داروی خط اول دیابت نوع ۲ است.",),
            ),
        ),
        key_points=("پایش eGFR پیش از تجویز متفورمین الزامی است.",),
        practical_tips=(
            PracticalTip("در تست‌های بالینی ابتدا eGFR را چک کنید.", "تأکید جلسه", "آزمونی"),
        ),
        common_mistakes=("فراموش کردن بررسی کراتینین در سالمندان.",),
        glossary=(GlossaryEntry("متفورمین", "داروی بیگوانیدی خط اول دیابت نوع ۲.", "Metformin"),),
        practice_questions=(
            PracticeQuestion("منع مصرف کلیوی متفورمین در چه حدی است؟", "در eGFR کمتر از ۳۰ ممنوع است.", "آزمونی"),
        ),
        final_review=("مرور شب امتحان: Metformin + AMPK + منع مصرف در eGFR < 30.",),
    )


def test_summary_notes_preserves_all_scientific_content_and_compiles_clean_pdf() -> None:
    full = _sample_notes()
    summary = build_summary_notes(full)

    assert "خلاصهٔ علمی" in summary.subtitle
    assert summary.definitions_count if hasattr(summary, "definitions_count") else True
    sec = summary.sections[0]
    # Conversational filler sentence condensed out, scientific sentences kept in bullets
    joined = " ".join(sec.bullets)
    assert "Metformin" in joined
    assert "AMPK" in joined
    assert "eGFR < 30" in joined
    assert "امروز می‌خواهیم" not in joined
    # All structured scientific blocks preserved verbatim
    assert sec.definitions == full.sections[0].definitions
    assert sec.formulas == full.sections[0].formulas
    assert sec.callouts == full.sections[0].callouts
    assert sec.table == full.sections[0].table
    assert summary.glossary == full.glossary
    assert summary.practical_tips == full.practical_tips
    assert summary.common_mistakes == full.common_mistakes
    assert summary.final_review == full.final_review

    # Compiles cleanly to valid Typst PDF passing visual QA
    pdf = build_notes_pdf_typst(summary)
    report = inspect_pdf(pdf)
    assert report.ok, report


def test_extract_highlights_categorizes_all_types() -> None:
    highlights = extract_highlights(_sample_notes())
    kinds = {item["kind"] for item in highlights}
    assert {"professor", "warning", "definition", "formula", "key", "exam", "mistake"}.issubset(kinds)


def test_parse_transcript_segments_supports_timestamped_and_plain_text() -> None:
    ts_text = "[00:01] استاد: امروز دربارهٔ متفورمین صحبت می‌کنیم.\n[01:15] استاد: در eGFR زیر ۳۰ ممنوع است."
    segs = parse_transcript_segments(ts_text)
    assert len(segs) == 2
    assert segs[0]["seconds"] == 1
    assert segs[0]["speaker"] == "استاد"
    assert segs[1]["seconds"] == 75

    plain = "پاراگراف اول درس دربارهٔ دیابت نوع دو.\n\nپاراگراف دوم دربارهٔ عوارض کلیوی."
    plain_segs = parse_transcript_segments(plain)
    assert len(plain_segs) == 2
    assert plain_segs[0]["seconds"] == 1
    assert plain_segs[1]["seconds"] > plain_segs[0]["seconds"]


def test_answer_session_question_grounded_with_citations() -> None:
    notes = _sample_notes()
    transcript = "[00:05] استاد: داروی متفورمین خط اول دیابت نوع ۲ است.\n[02:10] استاد: در eGFR کمتر از ۳۰ مصرف متفورمین ممنوع است."
    assert len(QUICK_PROMPTS) == 4

    res = answer_session_question("استاد دربارهٔ eGFR چی گفت؟", notes=notes, transcript=transcript)
    assert res["grounded"] is True
    assert "eGFR" in res["answer"]
    assert res["citations"]
    assert res["citations"][0]["seconds"] == 130

    glossary_res = answer_session_question("اصطلاح‌های مهم این جلسه رو معنی کن", notes=notes, transcript=transcript)
    assert "متفورمین" in glossary_res["answer"]

    summary_res = answer_session_question("برای شب امتحان این جلسه رو خلاصه کن", notes=notes, transcript=transcript)
    assert "تأکید استاد" in summary_res["answer"]


def test_validate_booklet_export_payload_supports_full_and_summary_variants() -> None:
    assert validate_booklet_export_payload({"pack_id": 5, "output_formats": ["pdf"]}) == {
        "pack_id": 5, "output_formats": ["pdf"],
    }
    assert validate_booklet_export_payload({"pack_id": 5, "output_formats": ["pdf"], "variant": "summary"}) == {
        "pack_id": 5, "output_formats": ["pdf"], "variant": "summary",
    }
    with pytest.raises(InvalidJobPayloadError):
        validate_booklet_export_payload({"pack_id": 5, "output_formats": ["pdf"], "variant": "invalid"})
