"""Characterization matrix for Global Outline validation.

Every malformed outline must be refused before generation with a stable
message; a valid outline is returned unchanged. This matrix pins all 30 cases
(after Phase 6 split the validator into chapter/topic checks).
"""
from __future__ import annotations

import json

import pytest

from gamas.booklet.outline import validate_outline


def good(refs):
    return {"title": "درس", "chapters": [{"id": "c1", "title": "فصل", "topics": [
        {"id": f"t{i}", "title": "موضوع", "description": "شرح", "source_unit_ids": [ref],
         "required_dimensions": [], "key_terms": [], "important_numbers": [], "dependencies": []}
        for i, ref in enumerate(refs)]}]}

EXPECTED_IDS = ("u0-10", "u10-20")
def topic(**kw):
    base = {"id": "t1", "title": "موضوع", "description": "شرح", "source_unit_ids": ["u0-10", "u10-20"],
            "required_dimensions": [], "key_terms": [], "important_numbers": [], "dependencies": []}
    base.update(kw)
    return base

def chapter(**kw):
    base = {"id": "c1", "title": "فصل", "topics": [topic()]}
    base.update(kw)
    return base

def wrap(**kw):
    base = {"title": "درس", "chapters": [chapter()]}
    base.update(kw)
    return base

cases = {
 "valid": good(EXPECTED_IDS),
 "valid_two_topics": {"title": "درس", "chapters": [chapter(topics=[topic(id="t1", source_unit_ids=["u0-10"], title="الف", description="x"), topic(id="t2", source_unit_ids=["u10-20"], title="ب", description="y", dependencies=["t1"])])]},
 "not_dict": ["x"],
 "extra_key": {**wrap(), "extra": 1},
 "missing_chapters": {"title": "درس"},
 "blank_title": {"title": "  ", "chapters": [chapter()]},
 "title_not_str": {"title": 5, "chapters": [chapter()]},
 "no_chapters": {"title": "درس", "chapters": []},
 "chapters_not_list": {"title": "درس", "chapters": {}},
 "bad_chapter": {"title": "درس", "chapters": ["x"]},
 "chapter_extra_key": {"title": "درس", "chapters": [{**chapter(), "x": 1}]},
 "chapter_blank_id": {"title": "درس", "chapters": [chapter(id=" ")]},
 "chapter_dup_id": {"title": "درس", "chapters": [chapter(), chapter(topics=[topic(id="t9", source_unit_ids=["u0-10", "u10-20"])])]},
 "chapter_blank_title": {"title": "درس", "chapters": [chapter(title=" ")]},
 "chapter_no_topics": {"title": "درس", "chapters": [chapter(topics=[])]},
 "topic_not_dict": {"title": "درس", "chapters": [chapter(topics=["x"])]},
 "topic_missing_key": {"title": "درس", "chapters": [chapter(topics=[{k: v for k, v in topic().items() if k != "key_terms"}])]},
 "topic_extra_key": {"title": "درس", "chapters": [chapter(topics=[{**topic(), "x": 1}])]},
 "topic_blank_id": {"title": "درس", "chapters": [chapter(topics=[topic(id=" ")])]},
 "topic_dup_id": {"title": "درس", "chapters": [chapter(topics=[topic(id="t1", source_unit_ids=["u0-10"], title="ا", description="x"), topic(id="t1", source_unit_ids=["u10-20"], title="ب", description="y")])]},
 "topic_blank_title": {"title": "درس", "chapters": [chapter(topics=[topic(title=" ")])]},
 "topic_blank_desc": {"title": "درس", "chapters": [chapter(topics=[topic(description="")])]},
 "topic_no_source": {"title": "درس", "chapters": [chapter(topics=[topic(source_unit_ids=[])])]},
 "topic_bad_dims": {"title": "درس", "chapters": [chapter(topics=[topic(required_dimensions=["x", 5])])]},
 "topic_bad_terms": {"title": "درس", "chapters": [chapter(topics=[topic(key_terms="x")])]},
 "topic_bad_numbers": {"title": "درس", "chapters": [chapter(topics=[topic(important_numbers=[None])])]},
 "topic_bad_deps": {"title": "درس", "chapters": [chapter(topics=[topic(dependencies=[True])])]},
 "dep_not_earlier": {"title": "درس", "chapters": [chapter(topics=[topic(id="t1", source_unit_ids=["u0-10", "u10-20"], dependencies=["t2"])])]},
 "coverage_missing": {"title": "درس", "chapters": [chapter(topics=[topic(source_unit_ids=["u0-10"])])]},
 "coverage_reordered": {"title": "درس", "chapters": [chapter(topics=[topic(source_unit_ids=["u10-20", "u0-10"])])]},
 "coverage_duplicate": {"title": "درس", "chapters": [chapter(topics=[topic(source_unit_ids=["u0-10", "u0-10"])])]},
}


EXPECTED = json.loads(r"""{
 "bad_chapter": "ValueError: invalid outline chapter",
 "blank_title": "ValueError: invalid outline title",
 "chapter_blank_id": "ValueError: invalid outline chapter fields",
 "chapter_blank_title": "ValueError: invalid outline chapter fields",
 "chapter_dup_id": "ValueError: invalid outline chapter fields",
 "chapter_extra_key": "ValueError: invalid outline chapter",
 "chapter_no_topics": "ValueError: invalid outline chapter fields",
 "chapters_not_list": "ValueError: outline has no chapters",
 "coverage_duplicate": "ValueError: outline does not cover source units exactly once in order",
 "coverage_missing": "ValueError: outline does not cover source units exactly once in order",
 "coverage_reordered": "ValueError: outline does not cover source units exactly once in order",
 "dep_not_earlier": "ValueError: outline dependency is not an earlier topic",
 "extra_key": "ValueError: invalid outline title",
 "missing_chapters": "ValueError: invalid outline title",
 "no_chapters": "ValueError: outline has no chapters",
 "not_dict": "ValueError: invalid outline title",
 "title_not_str": "ValueError: invalid outline title",
 "topic_bad_deps": "ValueError: invalid outline dependencies",
 "topic_bad_dims": "ValueError: invalid outline required_dimensions",
 "topic_bad_numbers": "ValueError: invalid outline important_numbers",
 "topic_bad_terms": "ValueError: invalid outline key_terms",
 "topic_blank_desc": "ValueError: invalid outline topic fields",
 "topic_blank_id": "ValueError: invalid outline topic fields",
 "topic_blank_title": "ValueError: invalid outline topic fields",
 "topic_dup_id": "ValueError: invalid outline topic fields",
 "topic_extra_key": "ValueError: invalid outline topic",
 "topic_missing_key": "ValueError: invalid outline topic",
 "topic_no_source": "ValueError: outline topic has no source",
 "topic_not_dict": "ValueError: invalid outline topic",
 "valid": "ok",
 "valid_two_topics": "ok"
}""")

CASES = {
    "valid": lambda: good(EXPECTED_IDS),
    "valid_two_topics": lambda: {"title": "درس", "chapters": [chapter(topics=[
        topic(id="t1", source_unit_ids=["u0-10"], title="الف", description="x"),
        topic(id="t2", source_unit_ids=["u10-20"], title="ب", description="y", dependencies=["t1"])])]},
    "not_dict": lambda: ["x"],
    "extra_key": lambda: {**wrap(), "extra": 1},
    "missing_chapters": lambda: {"title": "درس"},
    "blank_title": lambda: {"title": "  ", "chapters": [chapter()]},
    "title_not_str": lambda: {"title": 5, "chapters": [chapter()]},
    "no_chapters": lambda: {"title": "درس", "chapters": []},
    "chapters_not_list": lambda: {"title": "درس", "chapters": {}},
    "bad_chapter": lambda: {"title": "درس", "chapters": ["x"]},
    "chapter_extra_key": lambda: {"title": "درس", "chapters": [{**chapter(), "x": 1}]},
    "chapter_blank_id": lambda: {"title": "درس", "chapters": [chapter(id=" ")]},
    "chapter_dup_id": lambda: {"title": "درس", "chapters": [chapter(), chapter(topics=[
        topic(id="t9", source_unit_ids=["u0-10", "u10-20"])])]},
    "chapter_blank_title": lambda: {"title": "درس", "chapters": [chapter(title=" ")]},
    "chapter_no_topics": lambda: {"title": "درس", "chapters": [chapter(topics=[])]},
    "topic_not_dict": lambda: {"title": "درس", "chapters": [chapter(topics=["x"])]},
    "topic_missing_key": lambda: {"title": "درس", "chapters": [chapter(topics=[
        {k: v for k, v in topic().items() if k != "key_terms"}])]},
    "topic_extra_key": lambda: {"title": "درس", "chapters": [chapter(topics=[{**topic(), "x": 1}])]},
    "topic_blank_id": lambda: {"title": "درس", "chapters": [chapter(topics=[topic(id=" ")])]},
    "topic_dup_id": lambda: {"title": "درس", "chapters": [chapter(topics=[
        topic(id="t1", source_unit_ids=["u0-10"], title="ا", description="x"),
        topic(id="t1", source_unit_ids=["u10-20"], title="ب", description="y")])]},
    "topic_blank_title": lambda: {"title": "درس", "chapters": [chapter(topics=[topic(title=" ")])]},
    "topic_blank_desc": lambda: {"title": "درس", "chapters": [chapter(topics=[topic(description="")])]},
    "topic_no_source": lambda: {"title": "درس", "chapters": [chapter(topics=[topic(source_unit_ids=[])])]},
    "topic_bad_dims": lambda: {"title": "درس", "chapters": [chapter(topics=[topic(required_dimensions=["x", 5])])]},
    "topic_bad_terms": lambda: {"title": "درس", "chapters": [chapter(topics=[topic(key_terms="x")])]},
    "topic_bad_numbers": lambda: {"title": "درس", "chapters": [chapter(topics=[topic(important_numbers=[None])])]},
    "topic_bad_deps": lambda: {"title": "درس", "chapters": [chapter(topics=[topic(dependencies=[True])])]},
    "dep_not_earlier": lambda: {"title": "درس", "chapters": [chapter(topics=[
        topic(id="t1", source_unit_ids=["u0-10", "u10-20"], dependencies=["t2"])])]},
    "coverage_missing": lambda: {"title": "درس", "chapters": [chapter(topics=[topic(source_unit_ids=["u0-10"])])]},
    "coverage_reordered": lambda: {"title": "درس", "chapters": [chapter(topics=[topic(source_unit_ids=["u10-20", "u0-10"])])]},
    "coverage_duplicate": lambda: {"title": "درس", "chapters": [chapter(topics=[topic(source_unit_ids=["u0-10", "u0-10"])])]},
}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_outline_validation_is_unchanged(name):
    try:
        validate_outline(CASES[name](), EXPECTED_IDS)
    except Exception as exc:  # noqa: BLE001 - the message is the contract
        observed = f"{type(exc).__name__}: {exc}"
    else:
        observed = "ok"
    assert observed == EXPECTED[name]
