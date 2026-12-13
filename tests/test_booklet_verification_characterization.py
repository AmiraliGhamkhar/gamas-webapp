"""Characterization matrix for the verifier core (``_inspect``).

``verify_booklet`` is the deterministic gate every booklet must pass before
delivery. Each scenario below pins its verdict, its three diagnostic scores and
the exact ordered list of findings (code, severity, topic, section, reason and
source references). The matrix was captured from the implementation before it
was decomposed in Phase 6.
"""
from __future__ import annotations

import pytest

from dataclasses import replace

from gamas import notes as n
from gamas.booklet.verification import verify_booklet
from gamas.document_model import NormalizedDocument, plan_from_document

FIRST = "طول نمونه در آزمایش برابر 75 mm است."
SECOND = "جهت تابش از سطح بیرونی نمونه تغییر می‌کند."
DATE = "تاریخ ثبت نتیجه 2024-05-17 است."


def artifact(*facts: str):
    document = NormalizedDocument.from_source_text(
        "\n\n".join(f"# عنوان درس {chr(97 + i)}\n{fact}" for i, fact in enumerate(facts))
    )
    plan = plan_from_document(document)
    sections = tuple(
        n.NoteSection(topic.title, paragraphs=(fact,), topic_id=topic.id,
                      parent_topic_id=topic.parent_id, section_id=f"node-{i + 1}",
                      source_block_ids=topic.unit_ids)
        for i, (fact, topic) in enumerate(zip(facts, plan.topics, strict=True))
    )
    notes = n.StructuredNotes(title="آزمایش ویژگی نمونه", sections=sections, final_review=(facts[-1],))
    return document, plan, notes


def snapshot(report) -> dict:
    return {
        "passed": report.passed,
        "coverage": round(report.coverage_score, 10),
        "structural": round(report.structural_score, 10),
        "evidence": round(report.evidence_score, 10),
        "issues": [
            [item.code, item.severity, item.topic_id, item.section_id, item.description,
             list(item.source_references)]
            for item in report.issues
        ],
    }


EXPECTED = {'bad_table': {'coverage': 1.0,
               'evidence': 0.75,
               'issues': [['invalid_table_shape',
                           'medium',
                           't001',
                           'node-1',
                           'Table rows do not match their columns.',
                           ['u3565619389ccf89c:0-52']],
                          ['unsupported_table',
                           'medium',
                           't001',
                           'node-1',
                           'A table contains values or cells without sufficient source evidence.',
                           ['u3565619389ccf89c:0-52']]],
               'passed': False,
               'structural': 0.962962963},
 'blank_item': {'coverage': 1.0,
                'evidence': 1.0,
                'issues': [['empty_field',
                            'low',
                            't001',
                            'node-1',
                            'A supplied content item is blank.',
                            ['u3565619389ccf89c:0-52']]],
                'passed': False,
                'structural': 0.962962963},
 'broken_locator': {'coverage': 1.0,
                    'evidence': 1.0,
                    'issues': [['broken_reference',
                                'high',
                                't001',
                                'node-1',
                                'A source or hierarchy reference cannot be resolved.',
                                ['u3565619389ccf89c:0-52']]],
                    'passed': False,
                    'structural': 0.962962963},
 'date_mismatch': {'coverage': 0.9285714286,
                   'evidence': 0.6666666667,
                   'issues': [['date_mismatch',
                               'critical',
                               't003',
                               'node-3',
                               'A stated measurement or date does not match the local source evidence.',
                               ['u3565619389ccf89c:110-155']],
                              ['missing_date',
                               'high',
                               't003',
                               'node-3',
                               'An explicitly planned value is absent from its topic.',
                               ['u3565619389ccf89c:110-155']]],
                   'passed': False,
                   'structural': 1.0},
 'dimension_missing': {'coverage': 1.0,
                       'evidence': 0.75,
                       'issues': [['number_mismatch',
                                   'critical',
                                   't001',
                                   'node-1',
                                   'A stated measurement or date does not match the local source evidence.',
                                   ['u3565619389ccf89c:0-52']]],
                       'passed': False,
                       'structural': 1.0},
 'duplicate_content': {'coverage': 1.0,
                       'evidence': 1.0,
                       'issues': [['duplicate_content',
                                   'low',
                                   't001',
                                   'node-1',
                                   'An educational item is repeated verbatim within a section.',
                                   ['u3565619389ccf89c:0-52']]],
                       'passed': False,
                       'structural': 0.962962963},
 'duplicate_id': {'coverage': 0.8461538462,
                  'evidence': 1.0,
                  'issues': [['duplicate_identifier',
                              'high',
                              't001',
                              'node-1',
                              'Section identifier is already in use.',
                              ['u3565619389ccf89c:0-52']],
                             ['missing_topic',
                              'high',
                              't002',
                              None,
                              'A planned topic has no educational section.',
                              ['u3565619389ccf89c:52-110']],
                             ['missing_source_block',
                              'high',
                              't002',
                              None,
                              'A source block has no educational section reference.',
                              ['u3565619389ccf89c:52-110']],
                             ['duplicate_section',
                              'medium',
                              't001',
                              'node-1',
                              'An identical section with the same evidence already exists.',
                              ['u3565619389ccf89c:0-52']]],
                  'passed': False,
                  'structural': 0.9259259259},
 'empty_booklet': {'coverage': 0.0,
                   'evidence': 1.0,
                   'issues': [['empty_booklet', 'critical', None, None, 'Booklet has no sections.', []],
                              ['missing_topic',
                               'high',
                               't001',
                               None,
                               'A planned topic has no educational section.',
                               ['u3565619389ccf89c:0-52']],
                              ['missing_topic',
                               'high',
                               't002',
                               None,
                               'A planned topic has no educational section.',
                               ['u3565619389ccf89c:52-110']],
                              ['missing_topic',
                               'high',
                               't003',
                               None,
                               'A planned topic has no educational section.',
                               ['u3565619389ccf89c:110-155']],
                              ['missing_source_block',
                               'high',
                               't001',
                               None,
                               'A source block has no educational section reference.',
                               ['u3565619389ccf89c:0-52']],
                              ['missing_source_block',
                               'high',
                               't002',
                               None,
                               'A source block has no educational section reference.',
                               ['u3565619389ccf89c:52-110']],
                              ['missing_source_block',
                               'high',
                               't003',
                               None,
                               'A source block has no educational section reference.',
                               ['u3565619389ccf89c:110-155']]],
                   'passed': False,
                   'structural': 0.6666666667},
 'empty_section': {'coverage': 0.8181818182,
                   'evidence': 1.0,
                   'issues': [['empty_section',
                               'high',
                               't003',
                               'node-3',
                               'Section has no educational content.',
                               ['u3565619389ccf89c:110-155']],
                              ['broken_reference',
                               'high',
                               't003',
                               'node-3',
                               'A source or hierarchy reference cannot be resolved.',
                               ['u3565619389ccf89c:110-155']],
                              ['missing_topic',
                               'high',
                               't003',
                               None,
                               'A planned topic has no educational section.',
                               ['u3565619389ccf89c:110-155']],
                              ['missing_source_block',
                               'high',
                               't003',
                               None,
                               'A source block has no educational section reference.',
                               ['u3565619389ccf89c:110-155']],
                              ['empty_heading',
                               'medium',
                               't003',
                               'node-3',
                               'Section heading is empty.',
                               ['u3565619389ccf89c:110-155']],
                              ['empty_field',
                               'low',
                               't003',
                               'node-3',
                               'A supplied content item is blank.',
                               ['u3565619389ccf89c:110-155']]],
                   'passed': False,
                   'structural': 0.8461538462},
 'fabricated_term': {'coverage': 1.0, 'evidence': 1.0, 'issues': [], 'passed': True, 'structural': 1.0},
 'generic_title': {'coverage': 1.0,
                   'evidence': 1.0,
                   'issues': [['missing_title', 'high', None, None, 'Booklet title is empty or a placeholder.', []]],
                   'passed': False,
                   'structural': 0.962962963},
 'identifier_conflict': {'coverage': 1.0,
                         'evidence': 1.0,
                         'issues': [['identifier_conflict',
                                     'high',
                                     None,
                                     None,
                                     'The merge detected conflicting structure identifiers.',
                                     []],
                                    ['identifier_conflict',
                                     'high',
                                     None,
                                     None,
                                     'The merge detected conflicting structure identifiers.',
                                     []]],
                         'passed': False,
                         'structural': 0.9310344828},
 'missing_source_block': {'coverage': 0.6,
                          'evidence': 1.0,
                          'issues': [['missing_topic',
                                      'high',
                                      't002',
                                      None,
                                      'A planned topic has no educational section.',
                                      ['u3565619389ccf89c:52-110']],
                                     ['missing_topic',
                                      'high',
                                      't003',
                                      None,
                                      'A planned topic has no educational section.',
                                      ['u3565619389ccf89c:110-155']],
                                     ['missing_source_block',
                                      'high',
                                      't002',
                                      None,
                                      'A source block has no educational section reference.',
                                      ['u3565619389ccf89c:52-110']],
                                     ['missing_source_block',
                                      'high',
                                      't003',
                                      None,
                                      'A source block has no educational section reference.',
                                      ['u3565619389ccf89c:110-155']]],
                          'passed': False,
                          'structural': 1.0},
 'missing_topic': {'coverage': 0.6,
                   'evidence': 1.0,
                   'issues': [['missing_topic',
                               'high',
                               't002',
                               None,
                               'A planned topic has no educational section.',
                               ['u3565619389ccf89c:52-110']],
                              ['missing_topic',
                               'high',
                               't003',
                               None,
                               'A planned topic has no educational section.',
                               ['u3565619389ccf89c:110-155']],
                              ['missing_source_block',
                               'high',
                               't002',
                               None,
                               'A source block has no educational section reference.',
                               ['u3565619389ccf89c:52-110']],
                              ['missing_source_block',
                               'high',
                               't003',
                               None,
                               'A source block has no educational section reference.',
                               ['u3565619389ccf89c:110-155']]],
                   'passed': False,
                   'structural': 1.0},
 'no_final_review': {'coverage': 1.0,
                     'evidence': 1.0,
                     'issues': [['missing_final_review', 'medium', None, None, 'Final review is empty.', []]],
                     'passed': False,
                     'structural': 0.962962963},
 'no_plan': {'coverage': 0.0,
             'evidence': 1.0,
             'issues': [['missing_topic',
                         'high',
                         't001',
                         None,
                         'A planned topic has no educational section.',
                         ['u39e124aa6cda4bd6:0-25']],
                        ['missing_source_block',
                         'high',
                         't001',
                         None,
                         'A source block has no educational section reference.',
                         ['u39e124aa6cda4bd6:0-25']]],
             'passed': False,
             'structural': 1.0},
 'number_mismatch': {'coverage': 0.9285714286,
                     'evidence': 0.6666666667,
                     'issues': [['number_mismatch',
                                 'critical',
                                 't001',
                                 'node-1',
                                 'A stated measurement or date does not match the local source evidence.',
                                 ['u3565619389ccf89c:0-52']],
                                ['missing_number',
                                 'high',
                                 't001',
                                 'node-1',
                                 'An explicitly planned value is absent from its topic.',
                                 ['u3565619389ccf89c:0-52']]],
                     'passed': False,
                     'structural': 1.0},
 'terminology_inconsistency': {'coverage': 1.0,
                               'evidence': 1.0,
                               'issues': [['broken_reference',
                                           'high',
                                           't001',
                                           'node-2b',
                                           'A source or hierarchy reference cannot be resolved.',
                                           ['u3565619389ccf89c:52-110']]],
                               'passed': False,
                               'structural': 0.962962963},
 'topic_parent_mismatch': {'coverage': 1.0,
                           'evidence': 1.0,
                           'issues': [['broken_reference',
                                       'high',
                                       't001',
                                       'node-1',
                                       'A source or hierarchy reference cannot be resolved.',
                                       ['u3565619389ccf89c:0-52']]],
                           'passed': False,
                           'structural': 0.962962963},
 'topic_without_blocks': {'coverage': 0.9285714286,
                          'evidence': 1.0,
                          'issues': [['broken_reference',
                                      'high',
                                      't001',
                                      'node-1',
                                      'A source or hierarchy reference cannot be resolved.',
                                      ['u3565619389ccf89c:0-52']],
                                     ['missing_source_block',
                                      'high',
                                      't001',
                                      None,
                                      'A source block has no educational section reference.',
                                      ['u3565619389ccf89c:0-52']]],
                          'passed': False,
                          'structural': 0.962962963},
 'unit_mismatch': {'coverage': 0.9285714286,
                   'evidence': 0.6666666667,
                   'issues': [['unit_mismatch',
                               'critical',
                               't001',
                               'node-1',
                               'A stated measurement or date does not match the local source evidence.',
                               ['u3565619389ccf89c:0-52']],
                              ['missing_number',
                               'high',
                               't001',
                               'node-1',
                               'An explicitly planned value is absent from its topic.',
                               ['u3565619389ccf89c:0-52']]],
                   'passed': False,
                   'structural': 1.0},
 'unsupported_claim': {'coverage': 1.0,
                       'evidence': 0.75,
                       'issues': [['unsupported_claim',
                                   'critical',
                                   't001',
                                   'node-1',
                                   'An asserted statement has no sufficient source anchor.',
                                   ['u3565619389ccf89c:0-52']]],
                       'passed': False,
                       'structural': 1.0},
 'unsupported_claim_direct': {'coverage': 1.0,
                              'evidence': 0.75,
                              'issues': [['unsupported_claim',
                                          'medium',
                                          't001',
                                          'node-1',
                                          'An asserted statement has no sufficient source anchor.',
                                          ['u3565619389ccf89c:0-52']]],
                              'passed': False,
                              'structural': 1.0},
 'valid_direct': {'coverage': 1.0, 'evidence': 1.0, 'issues': [], 'passed': True, 'structural': 1.0},
 'valid_two': {'coverage': 1.0, 'evidence': 1.0, 'issues': [], 'passed': True, 'structural': 1.0}}


def _section_with(section: n.NoteSection, **changes) -> n.NoteSection:
    return replace(section, **changes)


SCENARIOS = {}


def scenario(name):
    def register(function):
        SCENARIOS[name] = function
        return function

    return register


@scenario("valid_two")
def _valid_two():
    return artifact(FIRST, SECOND, DATE), {}


@scenario("valid_direct")
def _valid_direct():
    return artifact(FIRST, SECOND, DATE), {"strict": False}


@scenario("empty_booklet")
def _empty_booklet():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    return (document, plan, replace(notes, sections=())), {}


@scenario("generic_title")
def _generic_title():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    return (document, plan, replace(notes, title="جزوه")), {}


@scenario("no_final_review")
def _no_final_review():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    return (document, plan, replace(notes, final_review=())), {}


@scenario("duplicate_id")
def _duplicate_id():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    return (document, plan, replace(notes, sections=(first, first, third))), {}


@scenario("empty_section")
def _empty_section():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    broken = _section_with(third, heading="", paragraphs=("",), source_block_ids=("missing-block",))
    return (document, plan, replace(notes, sections=(first, second, broken))), {}


@scenario("duplicate_content")
def _duplicate_content():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    repeated = _section_with(first, paragraphs=(FIRST, FIRST))
    return (document, plan, replace(notes, sections=(repeated, second, third))), {}


@scenario("blank_item")
def _blank_item():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    return (document, plan, replace(notes, sections=
        (_section_with(first, bullets=("", "x")), second, third))), {}


@scenario("bad_table")
def _bad_table():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    table = n.NoteTable(["a", "b"], [["only"]])
    return (document, plan, replace(notes, sections=(_section_with(first, table=table), second, third))), {}


@scenario("broken_locator")
def _broken_locator():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    return (document, plan, replace(notes, sections=
        (_section_with(first, source_locators=("صفحهٔ ناموجود",)), second, third))), {}


@scenario("topic_parent_mismatch")
def _topic_parent_mismatch():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    return (document, plan, replace(notes, sections=
        (_section_with(first, parent_topic_id="bogus"), second, third))), {}


@scenario("topic_without_blocks")
def _topic_without_blocks():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    return (document, plan, replace(notes, sections=
        (_section_with(first, source_block_ids=()), second, third))), {}


@scenario("missing_topic")
def _missing_topic():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    return (document, plan, replace(notes, sections=(notes.sections[0],))), {}


@scenario("missing_source_block")
def _missing_source_block():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first = _section_with(notes.sections[0], source_block_ids=plan.topics[0].unit_ids[:1])
    return (document, plan, replace(notes, sections=(first,))), {}


@scenario("identifier_conflict")
def _identifier_conflict():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    conflicts = (n.MergeConflict("section_id", ("a", "b")), n.MergeConflict("topic_parent", ("x",)))
    return (document, plan, replace(notes, merge_conflicts=conflicts)), {}


@scenario("terminology_inconsistency")
def _terminology_inconsistency():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    left = _section_with(first, definitions=(n.NoteDefinition("t", "d", "en"),))
    right = _section_with(second, topic_id=first.topic_id, section_id="node-2b",
                                    definitions=(n.NoteDefinition("t", "d", "EN"),))
    return (document, plan, replace(notes, sections=(left, right, third))), {}


@scenario("number_mismatch")
def _number_mismatch():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    return (document, plan, replace(notes, sections=
        (_section_with(first, paragraphs=(FIRST.replace("75", "99"),)), second, third))), {}


@scenario("unit_mismatch")
def _unit_mismatch():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    return (document, plan, replace(notes, sections=
        (_section_with(first, paragraphs=(FIRST.replace("mm", "cm"),)), second, third))), {}


@scenario("date_mismatch")
def _date_mismatch():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    return (document, plan, replace(notes, sections=
        (first, second, _section_with(third, paragraphs=(DATE.replace("17", "19"),))))), {}


@scenario("fabricated_term")
def _fabricated_term():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    return (document, plan, replace(notes, summary="ادعای بی‌منبع دربارهٔ عنصر ناموجود.")), {}


@scenario("unsupported_claim")
def _unsupported_claim():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    claim = "پرندگان مهاجر مسیر طولانی زمستان را طی کردند."
    return (document, plan, replace(notes, sections=
        (_section_with(first, paragraphs=(FIRST, claim)), second, third))), {}


@scenario("unsupported_claim_direct")
def _unsupported_claim_direct():
    arguments, options = _unsupported_claim()
    return arguments, {**options, "strict": False}


@scenario("dimension_missing")
def _dimension_missing():
    document, plan, notes = artifact(FIRST, SECOND, DATE)
    first, second, third = notes.sections
    return (document, plan, replace(notes, sections=
        (_section_with(first, formulas=("E = mc^2",)), second, third))), {}


@scenario("no_plan")
def _no_plan():
    document = NormalizedDocument.from_source_text("یک جملهٔ تنها برای آزمون.")
    plan = plan_from_document(document)
    section = n.NoteSection("یک", paragraphs=("یک جملهٔ تنها برای آزمون.",))
    notes = n.StructuredNotes(title="آزمایش ویژگی نمونه", sections=(section,),
                              final_review=("یک جملهٔ تنها برای آزمون.",))
    return (document, plan, notes), {}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_verifier_verdict_is_unchanged(name):
    assert name in SCENARIOS, f"scenario {name!r} is missing from the matrix"
    (document, plan, notes), options = SCENARIOS[name]()
    assert snapshot(verify_booklet(notes, document, plan, **options)) == EXPECTED[name]


def test_matrix_covers_every_scenario():
    assert set(EXPECTED) == set(SCENARIOS)
