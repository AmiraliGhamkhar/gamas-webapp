"""Characterization (golden) tests for ``gamas.notes_typst`` — Phase 6.

These tests pin the *generated Typst source string* byte-for-byte (SHA-256
digest + length) across a matrix of inputs: Persian/RTL text, Latin
parentheticals, emphasis spans, LTR vs Persian formulas, tables (caption /
ragged / single-column / empty), definitions, callouts, steps, glossary,
practice questions, practical tips, every optional section on/off, TOC
trigger conditions, title truncation/escaping edge cases, and ZWNJ/digits.

They need no ``typst`` binary: only the source string is asserted. They were
written against the unmodified ``_preamble`` / ``render_typst_source`` and
must pass unchanged after the Phase 6 split of ``_preamble`` into section
builders. Any digest change means the refactor altered output.
"""

from __future__ import annotations

import hashlib

import pytest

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
from gamas.notes_typst import _preamble, render_typst_source


def _digest(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _sec(**kw: object) -> NoteSection:
    base: dict[str, object] = {"heading": "فصل نمونه", "paragraphs": ("متن نمونه.",)}
    base.update(kw)
    return NoteSection(**base)  # type: ignore[arg-type]


def _full_section() -> NoteSection:
    return NoteSection(
        heading="مبانی **مهم**",
        paragraphs=(
            "متن با **تأکید** و (Insulin Resistance) و https://example.com/a//b و # $ * _ < > @ ~ ` [ ]",
        ),
        bullets=("نکتهٔ اول", "نکتهٔ دوم"),
        definitions=(
            NoteDefinition("تعرفه", "مبلغ محاسبه.", "Tariff"),
            NoteDefinition("رسیدگی", "بررسی اسناد."),
        ),
        examples=("مثال یک.", "مثال دو."),
        steps=("گام یک", "گام دو"),
        formulas=("BMI = weight / height^2", "شاخص تودهٔ بدنی برابر است با وزن"),
        key_points=("کلید یک", "کلید دو"),
        table=NoteTable(
            caption="جدول مقایسه",
            headers=["عنوان", "مقدار", "وضعیت"],
            rows=[["خدمت", "۳۰۰", "تأیید"], ["بیمه", "۱۰۰"]],
        ),
        tables=(NoteTable(headers=["ستون"], rows=[["الف"], ["ب"]]),),
        callouts=(
            NoteCallout("تأکید استاد", "متن تأکید"),
            NoteCallout("هشدار", "متن هشدار"),
            NoteCallout("نکته", "متن نکته"),
            NoteCallout("یادآوری", "متن یادآوری"),
            NoteCallout("ناشناخته", "متن ناشناخته"),
        ),
        source_locators=("صفحهٔ ۳", "اسلاید ۵"),
    )


def _full_notes() -> StructuredNotes:
    return StructuredNotes(
        title="عنوان کامل",
        subtitle="زیرعنوان",
        summary="خلاصهٔ کامل.",
        sections=(_full_section(), _sec(heading="فصل دوم")),
        key_points=("نکتهٔ کلیدی جزوه",),
        glossary=(
            GlossaryEntry("تعرفه", "قاعدهٔ قیمت", "Tariff"),
            GlossaryEntry("رسیدگی", "بررسی"),
        ),
        learning_objectives=("هدف یک", "هدف دو"),
        review_questions=("سؤال مرور یک", "سؤال مرور دو"),
        practice_questions=(
            PracticeQuestion("سؤال تمرین؟", "پاسخ تمرین.", "تشریحی"),
            PracticeQuestion("سؤال بدون پاسخ؟", "", ""),
        ),
        practical_tips=(
            PracticalTip("نکتهٔ آزمونی", "مبنای منبع", "آزمونی"),
            PracticalTip("نکتهٔ کاربردی", "مبنای منبع", "کاربردی"),
        ),
        common_mistakes=("خطای رایج یک",),
        final_review=("مرور پایانی یک",),
    )


# (case name, notes, expected sha256, expected length)
RENDER_CASES: list[tuple[str, StructuredNotes, str, int]] = [
    ("minimal_empty", StructuredNotes(title="جزوهٔ نمونه"),
     "7151eaae914390597f7436802c66bbfa0d8908990c5c55f6fc0563baa0743b5d", 16574),
    ("empty_title", StructuredNotes(title=""),
     "c84a94d2c6c6e7482748d3fdb323a85b39752ccf9a56c15c679acf83ca91302b", 16571),
    ("single_section", StructuredNotes(title="عنوان", sections=(_sec(),)),
     "57529a69465cf02b14db30af6d990b63b82f336a7cbc9ffe36b948e3c2ddd339", 16887),
    ("full", _full_notes(),
     "93e7b4ad917f8183da1c70f81fc1b4029ee789c4c03f7c9514d96ccb6225671f", 22436),
    ("no_optional", StructuredNotes(title="بدون اختیاری", sections=(_sec(),)),
     "e5a5e4604300bb6c7676179dcedf7c4d2e7abcc8bb56a68a0b745d2c81379abc", 16908),
    ("toc_via_glossary", StructuredNotes(title="ت", sections=(_sec(),), glossary=(GlossaryEntry("الف", "ب"),)),
     "df3bd322db4746accdbedf93b9bfc66e1cb6547bcf54e53cf6d034431a366dc9", 17755),
    ("toc_via_practice", StructuredNotes(title="ت", sections=(_sec(),), practice_questions=(PracticeQuestion("س؟", "پ."),)),
     "9ea847683ed198284272d9dddbbdf7c44c8e60d0b9c7c5a53dab432b622f0322", 17261),
    ("toc_via_two_sections", StructuredNotes(title="ت", sections=(_sec(), _sec(heading="دوم"))),
     "be18597dc0c8e42c5443f4af1b9bcf76f6c8fdfeedff7673ee147506c202039f", 17026),
    ("latin_emphasis_specials", StructuredNotes(title="ت", sections=(_sec(paragraphs=("**بولد** و (Metformin) و (O(n log n)) و # $ * _ < > @ ~ ` [ ] و https://x.y//z",)),)),
     "8038129292ee63660971106358e04e7f57832d31c2b0de7288e07df137473dd4", 17018),
    ("ltr_formula", StructuredNotes(title="ت", sections=(_sec(formulas=("E = mc^2",)),)),
     "979790c321b056019de9be818b4b8cbe7ff944bb83e8941cc6911015ca8c2e3a", 16959),
    ("persian_formula", StructuredNotes(title="ت", sections=(_sec(formulas=("فرمول فارسی است",)),)),
     "d504b5ff4a753400d502a115e7c4d8e8ec3cf9f2caa24069aab01fe512e96607", 16967),
    ("table_ragged", StructuredNotes(title="ت", sections=(_sec(table=NoteTable(caption="کپشن", headers=["الف", "ب"], rows=[["۱", "۲", "۳"], ["۴"]])),)),
     "a1427ae0d54217c9a254e784b2aaa73dd70d23384fdc4144df8110c461f89cc0", 18018),
    ("table_single_col", StructuredNotes(title="ت", sections=(_sec(table=NoteTable(headers=["تنها"], rows=[["الف"]])),)),
     "ad819020aa94a9f462469b5acf74f18c26907bfd4246e9d5d077a0983ec64c02", 17538),
    ("table_no_headers", StructuredNotes(title="ت", sections=(_sec(table=NoteTable(headers=[], rows=[])),)),
     "bc32b05d2b384007ef0eb73da48552766b1470e4a4d66aee7156e99ea1d6ef44", 17472),
    ("definitions", StructuredNotes(title="ت", sections=(_sec(definitions=(NoteDefinition("اصطلاح", "تعریف.", "Term"), NoteDefinition("اصطلاح۲", "تعریف۲."))),)),
     "7e88aa044ace2a2609a19a0b14c2e573f4fe231f690df9dc740a2a3c117ac180", 17162),
    ("callouts", StructuredNotes(title="ت", sections=(_sec(callouts=(NoteCallout("هشدار", "متن"), NoteCallout("غریب", "متن۲"))),)),
     "ab2f92f1e4e962dca15238be253ba7e2c8d8c6de6b89b21cd8d9a244cbd4a60e", 16937),
    ("steps_examples", StructuredNotes(title="ت", sections=(_sec(steps=("گام ۱",), examples=("مثال ۱",), key_points=("کلید ۱",)),)),
     "eec88413b2bfb4191588d81f61d5ae53485ac048bfb8fc85ed381bd7e28112f7", 17063),
    ("glossary", StructuredNotes(title="ت", glossary=(GlossaryEntry("الف", "تعریف الف", "Alpha"), GlossaryEntry("ب", "تعریف ب"))),
     "c8fcd79ffa3e7bcff63e440deaac5319d33f047117ceff4c8dbaf56912750aa3", 17695),
    ("practice", StructuredNotes(title="ت", practice_questions=(PracticeQuestion("س۱؟", "پ۱.", "تستی"), PracticeQuestion("س۲؟"))),
     "b4871d8f86cd6db68f6b96fd1e82b8796e44277693106d1bacf9ffb1dbc90472", 17018),
    ("tips", StructuredNotes(title="ت", practical_tips=(PracticalTip("متن آزمونی", "مبنا", "آزمونی"), PracticalTip("متن عادی", "مبنا", "کاربردی"))),
     "78408548f2742e5fec783e93c62ff52e772f13f65004dc5f37961d18b913b170", 16677),
    ("long_title", StructuredNotes(title="ط" * 100),
     "0cafa2509f4ad50907784974bc173622ceeb40981db68ebf8957a3b0f5487aa3", 16795),
    ("title_specials", StructuredNotes(title='عنوان "نقل" \\ خط\nجدید **بولد**'),
     "190022cbf741701b62d6f6672efac6c8cafe84afd5866eb33a9700b1bad88fbc", 16668),
    ("locators", StructuredNotes(title="ت", sections=(_sec(source_locators=("صفحهٔ ۱", "صفحهٔ ۲")),)),
     "2e44f37cdfee5867c83a527997cd43206ea6c4ce521cab46974b6f292a064e6d", 16895),
    ("summary_only", StructuredNotes(title="ت", summary="فقط خلاصه.", learning_objectives=("هدف",), key_points=("کلید",), review_questions=("مرور",), common_mistakes=("خطا",), final_review=("پایانی",)),
     "4d13d05ceb1f25422d9d520f7347790de00f70a5c4037b4aa7937acc385a5f2d", 17570),
    ("empty_paragraphs", StructuredNotes(title="ت", sections=(NoteSection(heading="خالی", paragraphs=("", "   ")),)),
     "a89a348a8fb3bbea96a972a53ab384a07acd6887aba62b2d9864b53557b4fda5", 16853),
    ("zwnj_digits", StructuredNotes(title="می‌خواهم ۱۲۳", sections=(_sec(paragraphs=("می‌خواهم بدانم ۴۵۶",)),)),
     "d64fa016206d41615812074a2303ad706823e0232e8186dfb0f8c92d923fc21b", 16916),
]


@pytest.mark.parametrize("name,notes,expected_digest,expected_len", RENDER_CASES, ids=[c[0] for c in RENDER_CASES])
def test_render_typst_source_is_byte_identical(name: str, notes: StructuredNotes, expected_digest: str, expected_len: int) -> None:
    source = render_typst_source(notes)
    assert _digest(source) == expected_digest, f"case {name}: Typst source changed"
    assert len(source) == expected_len, f"case {name}: Typst source length changed"
    assert source.endswith("\n")
    assert source.startswith('#set document(title: "')


# (title, expected sha256, expected length)
PREAMBLE_CASES: list[tuple[str, str, int]] = [
    ("", "cf07e9df099a798ab05b725d98bccc237f5c5740b288c1cda9aac70baea8f678", 14928),
    ("جزوهٔ کلاس", "1ac271ad450ba434f35039da38733f1ad2056ff73920da85536a1f933f99d2d8", 14938),
    ("عنوان ساده", "52fbf368900253a76e314cbd1e3fa5b1f0d97afbafab321a192c992bf6909c25", 14938),
    ('با "نقل" و \\', "8bcdc7987662227045be4d5a561c3e5d5dd5ac1be0fba275637fc2bb25add195", 14948),
    ("ط" * 100, "8dc084e4bb85d843356628212161f42e9ef67cdc6c671cf2bd1e2ff08d9688e2", 15072),
    ("عنوان\nچندخطی **بولد**", "59de5a14a5e181ded121e27a3e16c12c520038ee3863fb7d9f161be92547e2cc", 14952),
    ("A" * 54, "ceda3e4a7b96a365fe7c298db2c1ebbf6f45e9aa395005f1867c5a0765f732d6", 15026),
    ("A" * 55, "f96de13eff0d2ce232d120872e91051c1588e18016b891e349964a5b5f0ffe74", 15027),
]


@pytest.mark.parametrize("title,expected_digest,expected_len", PREAMBLE_CASES)
def test_preamble_is_byte_identical(title: str, expected_digest: str, expected_len: int) -> None:
    source = _preamble(title)
    assert _digest(source) == expected_digest
    assert len(source) == expected_len
    # Structural invariants of the preamble (order matters for the split).
    assert source.startswith('#set document(title: "')
    assert "#let callout-specs = (" in source
    assert "#let tip-specs = (" in source
    assert "#set page(" in source
    assert "#let gamas-qa(" in source
    assert source.index("#let callout-specs") < source.index("#let tip-specs")
    assert source.index("#let tip-specs") < source.index("#set text(")
    assert source.index("#set page(") < source.index("#let gamas-chapter(")


def test_preamble_empty_title_falls_back_to_default() -> None:
    assert 'title: "جزوهٔ کلاس"' in _preamble("")
    assert 'title: "جزوهٔ کلاس"' in _preamble("   ")


def test_preamble_truncates_running_title_at_54_chars() -> None:
    source = _preamble("A" * 100)
    assert "A" * 54 in source
    assert "A" * 55 not in source.split("body-header")[1].split("GAMAS")[0]


def test_render_is_deterministic() -> None:
    notes = _full_notes()
    assert render_typst_source(notes) == render_typst_source(notes)


def test_render_toc_only_when_triggered() -> None:
    without = render_typst_source(StructuredNotes(title="ت", sections=(_sec(),)))
    assert "#outline(title: none" not in without
    with_glossary = render_typst_source(
        StructuredNotes(title="ت", sections=(_sec(),), glossary=(GlossaryEntry("الف", "ب"),))
    )
    assert "#outline(title: none" in with_glossary
