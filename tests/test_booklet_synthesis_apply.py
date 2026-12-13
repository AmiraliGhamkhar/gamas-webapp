"""Characterization tests for the edit-only synthesis applier.

``_apply`` is the single gatekeeper for every editorial edit the model may
propose. Each rejected payload must raise ``ValueError`` with a stable,
user-facing message: ``_Editor.request`` catches ``ValueError`` and falls back
to the untouched deterministic baseline. This matrix pins those messages and
the accepted-edit semantics before the function is decomposed.
"""
from __future__ import annotations

import unittest

from gamas import notes as n
from gamas.booklet.synthesis import _Entry, _apply, _pair_conflicts
from gamas.document_model import NormalizedDocument, plan_from_document


def _fixture() -> tuple[n.StructuredNotes, list[_Entry], object, set[tuple[str, str]]]:
    document = NormalizedDocument.from_text(
        "طول نمونه 5 cm است. طول نمونه 7 cm است. شرح ویژگی نمونه."
    )
    plan = plan_from_document(document)
    topic = plan.topics[0]
    ref = topic.unit_ids[0]
    sections = (
        n.NoteSection(
            heading="ادامهٔ الف",
            paragraphs=("طول نمونه 5 cm است.",),
            topic_id=topic.id,
            section_id="section-1",
            source_block_ids=(ref,),
            source_locators=("صفحهٔ نخست",),
        ),
        n.NoteSection(
            heading="ب",
            paragraphs=("طول نمونه 7 cm است.",),
            topic_id=topic.id,
            section_id="section-2",
            source_block_ids=(ref,),
            source_locators=("صفحهٔ دوم",),
            bullets=("نکته", "نکته"),
        ),
    )
    basis = n.StructuredNotes(title="مرور", sections=sections)
    entries = [
        _Entry("s0001", sections[0], "", "ref-1"),
        _Entry("s0002", sections[1], "", "ref-2"),
    ]
    return basis, entries, plan, _pair_conflicts(basis, entries)


class ApplyRejectionTests(unittest.TestCase):
    """Every invalid proposal is refused with its exact message."""

    def cases(self):
        basis, entries, plan, conflicts = _fixture()
        return basis, entries, plan, conflicts

    def test_rejected_edits_keep_their_exact_errors(self):
        basis, entries, plan, conflicts = self.cases()
        cases = (
            ("replacement", {"sections": []}, "whole", False,
             "synthesis must return edits, not a replacement booklet"),
            ("order-incomplete", {"order": ["s0001"]}, "whole", False,
             "order must be a complete permutation"),
            ("order-duplicate", {"order": ["s0001", "s0001"]}, "whole", False,
             "invalid order or plan dependency"),
            ("order-unknown", {"order": ["s0001", "nope"]}, "whole", False,
             "unknown synthesis section ID"),
            ("heading-extra-key", {"headings": [{"id": "s0001", "heading": "الف", "x": 1}]},
             "whole", False, "invalid heading edit"),
            ("heading-unknown", {"headings": [{"id": "nope", "heading": "الف"}]},
             "whole", False, "unknown synthesis section ID"),
            ("heading-duplicate", {"headings": [{"id": "s0001", "heading": "الف"}] * 2},
             "whole", False, "duplicate heading edit"),
            ("heading-changed", {"headings": [{"id": "s0001", "heading": "ج"}]},
             "whole", False, "heading must preserve the original label"),
            ("dedup-field", {"deduplicate": [{"id": "s0001", "field": "steps"}]},
             "whole", False, "exact repetition edit only supports paragraphs and bullets"),
            ("summary-shape", {"summaries": [{"id": "s0001", "quotes": []}]},
             "whole", False, "invalid summary excerpt count"),
            ("summary-not-quote", {"summaries": [{"id": "s0001", "quotes": ["متن ساختگی"]}]},
             "whole", False, "summary or comparison must quote a complete input item"),
            ("summary-count", {"summaries": [{"id": "s0001", "quotes": ["طول نمونه 5 cm است."] * 4}]},
             "whole", False, "invalid summary excerpt count"),
            ("link-shape", {"links": [{"from_id": "s0001", "to_id": "s0002"}]},
             "whole", False, "invalid structural link"),
            ("link-kind", {"links": [{"from_id": "s0001", "to_id": "s0002", "kind": "x"}]},
             "whole", False, "invalid link relation"),
            ("link-self", {"links": [{"from_id": "s0001", "to_id": "s0001", "kind": "related"}]},
             "whole", False, "invalid link relation"),
            ("link-conflict", {"links": [{"from_id": "s0001", "to_id": "s0002",
                                          "kind": "potential_conflict"}]},
             "whole", False, "no input conflict for link"),
            ("comparison-shape", {"comparisons": [{"id": "s0001", "rows": []}]},
             "whole", False, "invalid comparison row count"),
            ("comparison-cell", {"comparisons": [{"id": "s0001", "rows": [
                {"id": "s0001", "quote": "x", "extra": 1},
                {"id": "s0002", "quote": "y"},
            ]}]}, "whole", False, "invalid comparison row"),
            ("comparison-repeat", {"comparisons": [{"id": "s0001", "rows": [
                {"id": "s0002", "quote": "طول نمونه 7 cm است."},
                {"id": "s0002", "quote": "طول نمونه 7 cm است."},
            ]}]}, "whole", False, "comparison repeats a section"),
            ("list-not-array", {"headings": {"x": 1}}, "whole", False, "invalid edit array"),
            ("list-too-long", {"headings": [{"id": "s0001", "heading": "الف"}] * 25},
             "whole", False, "invalid edit array"),
            ("title-changed", {"title": "عنوان تازه"}, "final", False,
             "heading must preserve the original label"),
            ("title-at-group-level", {"title": "مرور"}, "topic_group", False,
             "edit is not supported at this stage"),
        )
        for name, payload, level, highlights, message in cases:
            with self.subTest(case=name):
                with self.assertRaises(ValueError) as caught:
                    _apply(payload, basis, entries, plan, level=level,
                           chapter_highlights=highlights, conflicts=conflicts)
                self.assertEqual(str(caught.exception), message)


class ApplyAcceptanceTests(unittest.TestCase):
    """Accepted edits mutate only what the level allows."""

    def test_two_identical_sections_allow_no_reorder(self):
        # Two sections that belong to the same topic keep their relative
        # sequence; a swap is a plan-dependency violation even at whole level.
        basis, entries, plan, conflicts = _fixture()
        with self.assertRaises(ValueError):
            _apply({"order": ["s0002", "s0001"]}, basis, entries, plan, level="whole",
                   chapter_highlights=False, conflicts=conflicts)

    def test_heading_and_deduplicate_are_applied(self):
        basis, entries, plan, conflicts = _fixture()
        edited, title = _apply(
            {
                "headings": [{"id": "s0001", "heading": "الف"}],
                "deduplicate": [{"id": "s0002", "field": "bullets"}],
                "order": ["s0001", "s0002"],
            },
            basis, entries, plan, level="whole", chapter_highlights=False, conflicts=conflicts,
        )
        self.assertEqual([entry.id for entry in edited], ["s0001", "s0002"])
        self.assertEqual([entry.section.heading for entry in edited], ["الف", "ب"])
        self.assertEqual(edited[1].section.bullets, ("نکته",))
        self.assertEqual(title, "مرور")

    def test_final_level_link_and_supported_title(self):
        basis, entries, plan, conflicts = _fixture()
        edited, title = _apply(
            {"title": "مرور", "links": [{"from_id": "s0001", "to_id": "s0002", "kind": "related"}]},
            basis, entries, plan, level="final", chapter_highlights=False, conflicts=conflicts,
        )
        self.assertEqual(title, "مرور")
        self.assertEqual(edited[0].links, (("s0002", "related"),))

    def test_comparison_carries_peer_provenance(self):
        basis, entries, plan, conflicts = _fixture()
        edited, _ = _apply(
            {"comparisons": [{"id": "s0001", "rows": [
                {"id": "s0001", "quote": "طول نمونه 5 cm است."},
                {"id": "s0002", "quote": "طول نمونه 7 cm است."},
            ]}]},
            basis, entries, plan, level="whole", chapter_highlights=False, conflicts=conflicts,
        )
        section = edited[0].section
        self.assertEqual(
            section.all_tables[0].rows,
            [["ادامهٔ الف", "طول نمونه 5 cm است."], ["ب", "طول نمونه 7 cm است."]],
        )
        self.assertEqual(section.source_locators, ("صفحهٔ نخست", "صفحهٔ دوم"))

    def test_chapter_highlight_accepts_the_labelled_extract(self):
        basis, entries, plan, conflicts = _fixture()
        edited, _ = _apply(
            {"summaries": [{"id": "s0001", "quotes": ["طول نمونه 5 cm است."]}]},
            basis, entries, plan, level="chapter", chapter_highlights=True, conflicts=conflicts,
        )
        self.assertEqual(edited[0].section.key_points, ("طول نمونه 5 cm است.",))

    def test_none_valued_wire_properties_are_ignored(self):
        basis, entries, plan, conflicts = _fixture()
        edited, _ = _apply(
            {"title": None, "order": None, "headings": None, "links": None,
             "summaries": None, "comparisons": None, "deduplicate": None},
            basis, entries, plan, level="whole", chapter_highlights=False, conflicts=conflicts,
        )
        self.assertEqual([entry.section for entry in edited], [entry.section for entry in entries])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
