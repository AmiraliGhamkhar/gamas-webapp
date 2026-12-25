"""Question-generator grounding: normalization, language rule, thresholds,
quality reporting, configuration and the offline evaluation harness.

Everything here is offline: recorded model outputs in
``tests/fixtures/question_grounding`` replace the model.
"""

from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
from unittest import mock

import pytest

from gamas import config
from gamas.llm_profiles import task_output_tokens, task_request_timeout
from gamas.question_gen import SourceSection, validate_item
from gamas.question_grounding import (
    GroundingThresholds,
    compact_form,
    evidence_in_section,
    grounding_form,
    is_acceptable_language,
    is_persian_text,
    quality_report,
    rejection_summary_fa,
    supported,
)
from gamas.web.helpers import job_payload
from scripts import eval_question_grounding as harness
from tests.support import make_settings

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "question_grounding"
SECTION_TEXT = (
    "ماده وراثتی بیشتر جانداران DNA است که از دو رشتهٔ مکمل ساخته شده است. "
    "pH طبیعی خون انسان حدود ۷٫۴ است و کاهش آن به اسیدوز می‌انجامد."
)


# ------------------------------------------------------------ normalization


@pytest.mark.parametrize(
    ("variant", "canonical"),
    [
        ("كتاب يك", "کتاب یک"),  # Arabic kaf/yeh
        ("می‌شود", "می شود"),  # ZWNJ
        ("مُسْتَقِيم", "مستقیم"),  # harakat
        ("اندازهٔ", "اندازه"),  # hamza above
        ("ﻛﺘﺎﺏ", "کتاب"),  # presentation forms
        ("۱۲٫۵", "12.5"),  # Persian digits and decimal separator
        ("٣٤", "34"),  # Arabic-Indic digits
        ("علـــم", "علم"),  # tatweel
        ("\u200fDNA\u200e", "dna"),  # bidi marks, case
    ],
)
def test_grounding_form_folds_spelling_variants(variant: str, canonical: str) -> None:
    assert grounding_form(variant) == grounding_form(canonical)
    assert grounding_form(grounding_form(variant)) == grounding_form(variant)


def test_compact_form_ignores_spacing_and_zwnj() -> None:
    assert compact_form("می‌انجامد") == compact_form("می انجامد") == compact_form("میانجامد")


@pytest.mark.parametrize(
    "evidence",
    [
        "ماده وراثتي بيشتر جانداران DNA است كه از دو رشته مكمل ساخته شده است.",
        "pH طبیعی خون انسان حدود 7.4 است و کاهش آن به اسیدوز می انجامد",
        "ماده وراثتیِ بیشترِ جانداران DNA است",
    ],
)
def test_normalized_evidence_is_found_verbatim(evidence: str) -> None:
    assert evidence_in_section(evidence, SECTION_TEXT)


def test_evidence_threshold_controls_paraphrases() -> None:
    paraphrase = "ماده ژنتیکی اغلب موجودات DNA است که از دو رشتهٔ مکمل ساخته شده است."
    assert not evidence_in_section(paraphrase, SECTION_TEXT, match=0.85)
    assert evidence_in_section(paraphrase, SECTION_TEXT, match=0.75)
    assert not evidence_in_section("DNA است", SECTION_TEXT)  # too short to quote


def test_answer_support_threshold_and_technical_tokens() -> None:
    assert supported("pH 7.4", SECTION_TEXT, share=0.6)
    assert supported("دو رشتهٔ موازی", SECTION_TEXT, share=0.6)  # 2/3
    assert not supported("دو رشتهٔ موازی", SECTION_TEXT, share=0.7)
    assert supported("2x", "مشتق تابع x^2 برابر 2x است.", share=0.6)
    assert not supported("RNA", SECTION_TEXT, share=0.6)


# ----------------------------------------------------------------- language


@pytest.mark.parametrize(
    "text",
    ["O(n log n)", "DNA", "pH 7.4", "x^2", "42", "kx + C", "Bellman-Ford", "Dijkstra",
     "۷٫۴", "میتوکندری", "الگوریتم با پیچیدگی O(n log n)", "HbA1c", "mg/dL"],
)
def test_technical_and_persian_options_are_acceptable(text: str) -> None:
    assert is_acceptable_language(text)


@pytest.mark.parametrize(
    "text",
    ["binary search tree", "The cell membrane", "deoxyribonucleic acid",
     "It performs O(n^2) comparisons", "Москва это столица", "—", ""],
)
def test_foreign_phrases_are_rejected_for_a_persian_booklet(text: str) -> None:
    assert not is_acceptable_language(text)


def test_non_persian_booklet_relaxes_the_option_rule() -> None:
    assert is_acceptable_language("binary search tree", persian_source=False)
    assert not is_acceptable_language("  ", persian_source=False)


def test_persian_prose_rule_ignores_technical_tokens() -> None:
    assert is_persian_text("پیچیدگی O(n log n) برای n داده")
    assert not is_persian_text("What is O(n log n)?")
    assert not is_persian_text("The algorithm is fast است")


def test_validate_item_accepts_technical_options_and_rejects_english() -> None:
    section = SourceSection(1, "پیچیدگی", "پیچیدگی زمانی مرتب‌سازی ادغامی برابر O(n log n) است.")
    raw = {
        "type": "mcq", "section_id": 1, "stem": "پیچیدگی مرتب‌سازی ادغامی چیست؟",
        "options": [{"text": t, "correct": i == 0} for i, t in
                    enumerate(["O(n log n)", "O(n^2)", "O(n)", "O(1)"])],
        "explanation": "طبق متن.", "evidence": "پیچيدگي زماني مرتب سازي ادغامي برابر O(n log n) است",
    }
    accepted = validate_item(raw, sections={1: section}, difficulty="easy", explanations=True)
    assert not isinstance(accepted, str), accepted
    english = {**raw, "options": [{"text": t, "correct": i == 0} for i, t in enumerate(
        ["O(n log n)", "quick sort is unstable", "heap sort uses memory", "bubble sort wins"])]}
    assert validate_item(english, sections={1: section}, difficulty="easy", explanations=True) == "not_persian"
    strict = GroundingThresholds(evidence_match=1.0)
    paraphrased = {**raw, "evidence": "پیچیدگی زمانی مرتب‌سازی سریع برابر O(n log n) است"}
    assert validate_item(paraphrased, sections={1: section}, difficulty="easy", explanations=True,
                         thresholds=strict) == "evidence_not_in_source"


# --------------------------------------------------------------- thresholds


@pytest.mark.parametrize("value", [0.0, -0.1, 1.01, 85, float("nan"), float("inf")])
def test_thresholds_outside_the_unit_interval_are_refused(value: float) -> None:
    with pytest.raises(ValueError):
        GroundingThresholds(evidence_match=value)
    with pytest.raises(ValueError):
        GroundingThresholds(answer_overlap=value)


def test_thresholds_follow_settings() -> None:
    settings = make_settings(question_evidence_match=0.9, question_answer_overlap=0.5)
    assert GroundingThresholds.from_settings(settings) == GroundingThresholds(0.9, 0.5)
    assert GroundingThresholds.from_settings(object()) == GroundingThresholds()


# ---------------------------------------------------------------- reporting


def test_summary_matches_the_editor_wording() -> None:
    assert rejection_summary_fa(8, {"evidence_not_in_source": 2}) == (
        "۸ سؤال پذیرفته شد، ۲ سؤال به دلیل نبود شاهد در متن رد شد"
    )
    assert rejection_summary_fa(5, {}) == "۵ سؤال پذیرفته شد"
    many = rejection_summary_fa(0, {
        "evidence_not_in_source": 3, "not_persian": 2, "duplicate_stem": 1,
        "mcq_option_count": 1, "no_questions_array": 4,
    })
    assert many == (
        "هیچ سؤالی پذیرفته نشد، ۳ سؤال به دلیل نبود شاهد در متن، "
        "۲ سؤال به دلیل زبان غیرفارسی و ۲ سؤال به دلایل دیگر رد شد"
    )


def test_quality_report_counts_items_not_malformed_responses() -> None:
    report = quality_report(2, {"no_questions_array": 1, "not_persian": 2, "stem_invalid": 0})
    assert report == {
        "accepted": 2, "rejected": 2, "rejected_by_reason": {"not_persian": 2},
        "invalid_responses": 1,
        "summary": "۲ سؤال پذیرفته شد، ۲ سؤال به دلیل زبان غیرفارسی رد شد",
    }


def _record(status: str, result: str | None):
    return mock.Mock(
        status=status, job_id="j", job_type="question_generation", stage=status, progress=100,
        progress_message="", attempts=1, max_attempts=3, error_code=None, safe_error_message=None,
        submission_id=1, created_at="t", updated_at="t", finished_at="t", started_at="t",
        reserved_seconds=0, billing_status="released",
        parsed_result_reference=mock.Mock(return_value=None if result is None else json.loads(result)),
    )


def test_job_payload_exposes_quality_but_no_internals() -> None:
    quality = {"accepted": 1, "rejected": 0, "rejected_by_reason": {}, "invalid_responses": 0, "summary": "s"}
    done = job_payload(_record("completed", '{"pack_id": 3, "quality": %s, "billed_seconds": 5}'
                               % json.dumps(quality)))
    assert done["result_reference"] == {"pack_id": 3, "quality": quality}
    failed = job_payload(_record("failed", '{"pack_id": 3, "quality": %s}' % json.dumps(quality)))
    assert failed["result_reference"] == {"quality": quality}
    assert job_payload(_record("failed", '{"path": "/secret"}'))["result_reference"] is None
    assert job_payload(_record("running", '{"quality": {}}'))["result_reference"] is None


# ------------------------------------------------------------ configuration


def test_question_settings_parse_and_validate_at_startup() -> None:
    with mock.patch.dict(os.environ, {"QUESTION_EVIDENCE_MATCH": "0.9", "QUESTION_ANSWER_OVERLAP": "0.5"},
                         clear=True):
        settings = config.from_env(env_file="/nonexistent")
    assert (settings.question_evidence_match, settings.question_answer_overlap) == (0.9, 0.5)
    assert not [d for d in config.check_web_diagnostics(settings) if "QUESTION_" in d.message]
    for name in ("QUESTION_EVIDENCE_MATCH", "QUESTION_ANSWER_OVERLAP"):
        for bad in ("85", "0", "-1"):
            with mock.patch.dict(os.environ, {name: bad}, clear=True):
                with pytest.raises(ValueError, match=name):
                    config.from_web_env(env_file="/nonexistent")


def test_question_budget_beyond_the_deadline_is_advisory() -> None:
    settings = replace(make_settings(), question_max_output_tokens=32_768, question_request_timeout=30.0)
    found = [d for d in config.check_diagnostics(settings) if "QUESTION_MAX_OUTPUT_TOKENS" in d.message]
    assert len(found) == 1 and found[0].advisory and config.is_advisory(found[0].message)


def test_question_task_budget_and_deadline() -> None:
    settings = replace(make_settings(), question_max_output_tokens=2048, question_request_timeout=0.0,
                       note_request_timeout=240.0)
    assert task_output_tokens(settings, "QUESTION_GENERATION", 8192) == 2048
    assert task_output_tokens(settings, "QUIZ_GENERATION", 8192) == 8192
    assert task_request_timeout(settings, "QUESTION_GENERATION") == 240.0
    tuned = replace(settings, question_request_timeout=90.0)
    assert task_request_timeout(tuned, "question_generation") == 90.0
    assert task_request_timeout(tuned, "BOOKLET_GENERATION") == 240.0


# ------------------------------------------------------- evaluation harness


def test_fixtures_match_their_recorded_expectations_at_default_thresholds() -> None:
    paths = sorted(FIXTURES.glob("*.json"))
    assert len(paths) >= 2
    report = harness.evaluate(paths, GroundingThresholds())
    assert report.mismatches == []
    outcomes = {item.outcome for item in report.items}
    assert {"accepted", "evidence_not_in_source", "not_persian", "answer_not_in_source",
            "duplicate_stem", "stem_invalid"} <= outcomes
    accepted = [item for item in report.items if item.outcome == "accepted"]
    assert len(accepted) == 11
    assert report.to_dict()["quality"]["invalid_responses"] == 1


def test_thresholds_change_the_harness_outcome() -> None:
    report = harness.evaluate(sorted(FIXTURES.glob("*.json")), GroundingThresholds(0.75, 0.7))
    flipped = {item.label: item.outcome for item in report.mismatches}
    assert flipped == {
        "evidence paraphrase 10/13 tokens: below the 0.85 default": "accepted",
        "answer overlap 2/3: passes the 0.6 default only": "answer_not_in_source",
    }


def test_harness_cli(capsys: pytest.CaptureFixture[str]) -> None:
    assert harness.main(["--check"]) == 0
    assert "mismatches against expected: 0" in capsys.readouterr().out
    assert harness.main(["--check", "--json", "--answer-overlap", "0.7"]) == 1
    assert '"answer_not_in_source"' in capsys.readouterr().out
    with pytest.raises(SystemExit):
        harness.main(["--evidence-match", "85"])
