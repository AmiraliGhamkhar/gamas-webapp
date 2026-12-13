"""Characterization matrix for repair-candidate gatekeeping.

``_preserves_node`` and ``_improves_node`` decide whether a repaired node may
replace the original: unflagged content must survive verbatim, flagged content
may change only when the finding justifies it, and a candidate must reduce the
finding set (or restore a target signal). 31 cases pin both predicates before
their Phase 6 decomposition.
"""
from __future__ import annotations

import json

import pytest


from gamas import notes as n
from gamas.booklet import verification as v


def finding(code="missing_number", severity="critical", field="sections[0].paragraphs[0]", assertion="", evidence=""):
    return v._Finding(v.VerificationIssue(code, severity, "t001", "node-1", "d", []), 0, field, assertion, evidence)

def node(**kw):
    base = {"heading": "عنوان", "paragraphs": ("متن اول 75 mm است.",), "section_id": "node-1", "topic_id": "t001"}
    base.update(kw)
    return n.NoteSection(**base)



CASES = {
 "identical": (node(), node(), []),
 "heading_changed_no_finding": (node(), node(heading="دیگر"), []),
 "heading_changed_critical": (node(), node(heading="دیگر"), [finding(field="sections[0].heading")]),
 "heading_changed_medium": (node(), node(heading="دیگر"), [finding(severity="medium", field="sections[0].heading")]),
 "paragraph_removed": (node(), node(paragraphs=()), []),
 "paragraph_sentence_removed_flagged": (
     node(paragraphs=("متن اول 75 mm است. جمله دوم.",)),
     node(paragraphs=("جمله دوم.",)),
     [finding(assertion="متن اول 75 mm است.", field="sections[0].paragraphs[0]")]),
 "paragraph_whole_removed_flagged": (
     node(paragraphs=("متن اول 75 mm است.",)), node(paragraphs=("جمله دیگر.",)),
     [finding(assertion="متن اول 75 mm است.", field="sections[0].paragraphs[0]")]),
 "paragraph_high_severity_flagged": (
     node(paragraphs=("متن اول 75 mm است.",)), node(paragraphs=("جمله دیگر.",)),
     [finding(severity="high", assertion="متن اول 75 mm است.", field="sections[0].paragraphs[0]")]),
 "semantic_contradiction_flagged": (
     node(paragraphs=("ادعای نادرست.",)), node(paragraphs=("متن سالم.",)),
     [finding(code="semantic_contradiction", field="sections[0].paragraphs[0]", assertion="ادعای نادرست.")]),
 "steps_reordered": (node(steps=("الف", "ب")), node(steps=("ب", "الف")), []),
 "steps_removed": (node(steps=("الف", "ب")), node(steps=("الف",)), []),
 "bullets_appended": (node(bullets=("الف",)), node(bullets=("الف", "ب")), []),
 "definitions_removed": (node(definitions=("اصطلاح: معنا",)), node(definitions=()), []),
 "table_row_flagged": (
     node(table=n.NoteTable(headers=("a", "b"), rows=(("1", "2"), ("3", "4")))),
     node(table=n.NoteTable(headers=("a", "b"), rows=(("1", "2"),))),
     [finding(field="sections[0].tables[0].rows[1]", assertion="3")]),
 "table_removed_flagged_whole": (
     node(table=n.NoteTable(headers=("a", "b"), rows=(("1", "2"),))), node(),
     [finding(field="sections[0].tables[0]", assertion="1")]),
 "table_extra_rows_unflagged": (
     node(table=n.NoteTable(headers=("a", "b"), rows=(("1", "2"),))),
     node(table=n.NoteTable(headers=("a", "b"), rows=(("1", "2"), ("3", "4")))),
     []),
 "table_headers_changed": (
     node(table=n.NoteTable(headers=("a", "b"), rows=(("1", "2"),))),
     node(table=n.NoteTable(headers=("a", "c"), rows=(("1", "2"),))), []),
}

def improvements():
        measure = node(paragraphs=("متن اول 75 mm است.",))
        with_number = node(paragraphs=("متن اول 75 mm است.", "طول 80 mm است."))
        term = node(paragraphs=("اصطلاح ویژه ذکر شد.",))
        formula = node(formulas=("F = m a",))
        plain = node()
        return {
         "fewer_critical": (node(), node(paragraphs=("x",)), [], [finding()], []),
         "more_critical": (node(), node(paragraphs=("x",)), [], [finding()], [finding(), finding()]),
         "equal_critical_no_improvement": (node(), node(paragraphs=("x",)), [], [finding()], [finding()]),
         "invalid_table_gone": (node(), node(paragraphs=("x",)), [finding(code="invalid_table_shape")], [], []),
         "invalid_table_kept": (node(), node(paragraphs=("x",)), [finding(code="invalid_table_shape")], [], [finding(code="invalid_table_shape", severity="medium")]),
         "missing_number_added": (measure, with_number, [finding(code="missing_number", evidence="80 mm")], [finding()], [finding()]),
         "missing_number_already_there": (with_number, with_number, [finding(code="missing_number", evidence="80 mm")], [finding()], [finding()]),
         "missing_date_added": (measure, node(paragraphs=("متن اول 75 mm است.", "تاریخ 2024-05-17 است.")), [finding(code="missing_date", evidence="2024-05-17")], [], []),
         "missing_term_added": (term, node(paragraphs=("اصطلاح ویژه ذکر شد.",)), [finding(code="missing_term", evidence="ویژه")], [], []),
         "missing_term_absent": (node(), node(), [finding(code="missing_term", evidence="ویژه")], [], []),
         "missing_dimension_added": (plain, formula, [finding(code="missing_dimension", field="formulas")], [], []),
         "missing_dimension_present_before": (formula, formula, [finding(code="missing_dimension", field="formulas")], [], []),
         "contradiction_removed": (node(paragraphs=("ادعای نادرست.",)), node(), [finding(code="semantic_contradiction", assertion="ادعای نادرست.")], [], []),
         "contradiction_kept": (node(paragraphs=("ادعای نادرست.",)), node(), [finding(code="semantic_contradiction", assertion="چیز دیگر")], [], []),
        }


IMPROVEMENTS = improvements()

EXPECTED = json.loads(r"""{
 "improves": {
  "contradiction_kept": true,
  "contradiction_removed": true,
  "equal_critical_no_improvement": false,
  "fewer_critical": true,
  "invalid_table_gone": true,
  "invalid_table_kept": false,
  "missing_date_added": true,
  "missing_dimension_added": true,
  "missing_dimension_present_before": false,
  "missing_number_added": true,
  "missing_number_already_there": false,
  "missing_term_absent": false,
  "missing_term_added": true,
  "more_critical": false
 },
 "preserves": {
  "bullets_appended": true,
  "definitions_removed": false,
  "heading_changed_critical": true,
  "heading_changed_medium": false,
  "heading_changed_no_finding": false,
  "identical": true,
  "paragraph_high_severity_flagged": false,
  "paragraph_removed": false,
  "paragraph_sentence_removed_flagged": true,
  "paragraph_whole_removed_flagged": true,
  "semantic_contradiction_flagged": true,
  "steps_removed": false,
  "steps_reordered": false,
  "table_extra_rows_unflagged": false,
  "table_headers_changed": false,
  "table_removed_flagged_whole": true,
  "table_row_flagged": true
 }
}""")


@pytest.mark.parametrize("name", sorted(EXPECTED["preserves"]))
def test_preservation_is_unchanged(name):
    before, after, findings = CASES[name]
    assert v._preserves_node(before, after, findings) == EXPECTED["preserves"][name]


@pytest.mark.parametrize("name", sorted(EXPECTED["improves"]))
def test_improvement_is_unchanged(name):
    assert v._improves_node(*IMPROVEMENTS[name]) == EXPECTED["improves"][name]
