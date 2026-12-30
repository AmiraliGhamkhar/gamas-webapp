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
     "da618bb89ce548c59dd535a8d627a4c5539006271615a15b80bf27cc32ba8180", 21100),
    ("empty_title", StructuredNotes(title=""),
     "15da6212716d9751bf053f4ea8510d715f8756f8c5ee35a782ae9b27166c7d0a", 21097),
    ("single_section", StructuredNotes(title="عنوان", sections=(_sec(),)),
     "13a12e5393c5756df89f6df2061bfc24b335da06f869bd9cd3cbc88458ee597f", 21507),
    ("full", _full_notes(),
     "a766def6d06c01469cf623dbe0aa3a0288f25b81b19303fc96bcd35eddeb5f32", 31609),
    ("no_optional", StructuredNotes(title="بدون اختیاری", sections=(_sec(),)),
     "519587654997bb198a96cd37d8e6916d92b31e41371ff162393a7290bb1ebf93", 21528),
    ("toc_via_glossary", StructuredNotes(title="ت", sections=(_sec(),), glossary=(GlossaryEntry("الف", "ب"),)),
     "08916558cb77c37e819bf040054aeb402785634979a82e47b06e1e3030115d52", 25099),
    ("toc_via_practice", StructuredNotes(title="ت", sections=(_sec(),), practice_questions=(PracticeQuestion("س؟", "پ."),)),
     "2730f37c8429f9df25b3dd506b3e2feabfb3964cecc5c9b325b5b7b42f8e1a59", 24605),
    ("toc_via_two_sections", StructuredNotes(title="ت", sections=(_sec(), _sec(heading="دوم"))),
     "f73b3b65622a101b20a5ab3e4cb6c5c23504b6bdd124d7f884940bc2d7c6723f", 25244),
    ("latin_emphasis_specials", StructuredNotes(title="ت", sections=(_sec(paragraphs=("**بولد** و (Metformin) و (O(n log n)) و # $ * _ < > @ ~ ` [ ] و https://x.y//z",)),)),
     "0979e74560b94211cb31a7ef44b058e25eb8d160bc6766c8bb83bd9d3b25d12b", 21638),
    ("ltr_formula", StructuredNotes(title="ت", sections=(_sec(formulas=("E = mc^2",)),)),
     "f0af41e654f06e2e0d7622e2c20f3701175f8816fed7e31b23cc43d7c773d65b", 21618),
    ("persian_formula", StructuredNotes(title="ت", sections=(_sec(formulas=("فرمول فارسی است",)),)),
     "4ab1123057f865c3b62fa62637ead9cf85f9be0513c3bb55eb521cf10132c7d4", 21626),
    ("table_ragged", StructuredNotes(title="ت", sections=(_sec(table=NoteTable(caption="کپشن", headers=["الف", "ب"], rows=[["۱", "۲", "۳"], ["۴"]])),)),
     "ad7b5d798522d940093b01939fc291722ce5b601b668ea4afd310facff820523", 22748),
    ("table_single_col", StructuredNotes(title="ت", sections=(_sec(table=NoteTable(headers=["تنها"], rows=[["الف"]])),)),
     "6a3ca25f4bd419afcb194a1a9869e9106331257c4c0f632db999703f10218980", 22268),
    ("table_no_headers", StructuredNotes(title="ت", sections=(_sec(table=NoteTable(headers=[], rows=[])),)),
     "4184333322274cb13b7b14252ea48294ab149eca6f4671a345961fbb70499ef3", 22202),
    ("definitions", StructuredNotes(title="ت", sections=(_sec(definitions=(NoteDefinition("اصطلاح", "تعریف.", "Term"), NoteDefinition("اصطلاح۲", "تعریف۲."))),)),
     "e10474ca57c188462154248c0ab0a7a03cd0b936031180a5f0d112d3ab9556e5", 21892),
    ("callouts", StructuredNotes(title="ت", sections=(_sec(callouts=(NoteCallout("هشدار", "متن"), NoteCallout("غریب", "متن۲"))),)),
     "2d0b1e85691ca73d7d253900575cf43051ea125c10c1b4cb8e27e11b380749e7", 21593),
    ("steps_examples", StructuredNotes(title="ت", sections=(_sec(steps=("گام ۱",), examples=("مثال ۱",), key_points=("کلید ۱",)),)),
     "9ebca9ad80880f00c5c776008ae758a1d5519f15b1345b6c72074a0790fc5a45", 21777),
    ("glossary", StructuredNotes(title="ت", glossary=(GlossaryEntry("الف", "تعریف الف", "Alpha"), GlossaryEntry("ب", "تعریف ب"))),
     "3276fee0499548a07f647f60f67a9bacd0e5ccc11eb23ee9651a588db8987f51", 24929),
    ("practice", StructuredNotes(title="ت", practice_questions=(PracticeQuestion("س۱؟", "پ۱.", "تستی"), PracticeQuestion("س۲؟"))),
     "9673b64bda5277ff8e9efecf22edeae1ffa3766a8382a4ea989a1103f7fe184d", 24252),
    ("tips", StructuredNotes(title="ت", practical_tips=(PracticalTip("متن آزمونی", "مبنا", "آزمونی"), PracticalTip("متن عادی", "مبنا", "کاربردی"))),
     "38a8cc98da7d784633b441db87570da00e608942e2ef5281ecb87d13cbd010e8", 21239),
    ("long_title", StructuredNotes(title="ط" * 100),
     "f0899420ec973718c30a86cba4b508315d77333c7a0e1a1a96eee7537624778a", 21321),
    ("title_specials", StructuredNotes(title='عنوان "نقل" \\ خط\nجدید **بولد**'),
     "9146f4d7b46558d741e10046c052a942d996ab205166b20c0ff39a288a909fde", 21192),
    ("locators", StructuredNotes(title="ت", sections=(_sec(source_locators=("صفحهٔ ۱", "صفحهٔ ۲")),)),
     "fbe138bc0d190dcc809f71e0211f4584294d61953cc4a68f8918f63c3113cec0", 21515),
    ("summary_only", StructuredNotes(title="ت", summary="فقط خلاصه.", learning_objectives=("هدف",), key_points=("کلید",), review_questions=("مرور",), common_mistakes=("خطا",), final_review=("پایانی",)),
     "cad3aed7752ade6f9d4bc79b6b8280ec644bd24dd4328b30426b25e9f04aad00", 22352),
    ("empty_paragraphs", StructuredNotes(title="ت", sections=(NoteSection(heading="خالی", paragraphs=("", "   ")),)),
     "f6949660ee30f37e97c7d259e4ce6809a6c2ea3a8583cf3cb324517befff9936", 21473),
    ("zwnj_digits", StructuredNotes(title="می‌خواهم ۱۲۳", sections=(_sec(paragraphs=("می‌خواهم بدانم ۴۵۶",)),)),
     "b9df88f06934712b9af0af09d07d32c2442dfd0a10d76469489a2b69170e6226", 21536),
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
    ("", "0cf79bd07092d9f26a671e49b1cca232bbe77c82b2681df7ffc717a97e3f4316", 19209),
    ("جزوهٔ کلاس", "1b64dacbbdc4fc55ffca8bd731af1572690711e4817ef668812474d700b54ef3", 19219),
    ("عنوان ساده", "15f07f70e1e9052bfc094041b0639b63f721a838af9fdc0a83b1d2a2d1ad7373", 19219),
    ('با "نقل" و \\', "743102a1827f0abd63c5972b482c5192f3a50640ab38ad26732af85734181d70", 19227),
    ("ط" * 100, "6734b3893362413352145938f7240ef2bdc57362a028d319249157f40f6e2a81", 19353),
    ("عنوان\nچندخطی **بولد**", "c3b6662a4edfce6ceb4a37ad093a7a560d7473f1eb51a9b452f42ea8337ec198", 19233),
    ("A" * 54, "2b71203a663e7033c81310ad03ee76706a54fb62fb5b1733d17404176c1eba63", 19307),
    ("A" * 55, "21ac924846c77c0f0192d4e26109d038332df55dc186a981520968d908a71c40", 19308),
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


def test_steps_markup_strips_duplicate_leading_numbers() -> None:
    from gamas.notes_typst import _strip_leading_step_number

    assert _strip_leading_step_number("۱. تعریف موجودیت‌ها") == "تعریف موجودیت‌ها"
    assert _strip_leading_step_number("2) ترسیم روابط") == "ترسیم روابط"
    assert _strip_leading_step_number("مرحله ۳: اعتبارسنجی مدل") == "اعتبارسنجی مدل"
    assert _strip_leading_step_number("بدون شماره") == "بدون شماره"
    assert _strip_leading_step_number("۱.") == "۱."
