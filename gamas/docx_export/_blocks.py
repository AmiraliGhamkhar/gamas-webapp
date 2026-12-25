"""Body blocks: headings, bookmarks, boxes, callouts, definitions, practice questions, glossary and sections.

Part of :mod:`gamas.docx_export`; import public names from there.
"""

from __future__ import annotations

import itertools
import re
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm
from docx.text.paragraph import Paragraph

from ..document import components as design
from ..document.theme import THEME
from ..textnorm import to_persian_digits
from ..notes import NoteSection, PracticeQuestion
from ._theme import (
    ACCENT,
    ACCENT_HEX,
    ACCENT_SOFT,
    CALLOUT_STYLE_BY_KIND,
    CYAN_HEX,
    DEFINITION_SHADE,
    DEFINITION_STYLE,
    DocumentFonts,
    EXAMPLE_STYLE,
    FORMULA_SHADE,
    HEADING_COLORS,
    HEADING_SIZES,
    HEADING_SPACING,
    HEADING_STYLES,
    KEYPOINT_BORDER,
    KEYPOINT_SHADE,
    MUTED,
    NOTE_STYLE,
    ON_ACCENT,
    _BOOKMARK_COUNTER_ATTRIBUTE,
    _PALETTE,
    _apply_paragraph_style,
    _rgb,
)
from ._rtl import (
    _add_directional_text,
    _add_rtl_paragraph,
    _fill_paragraph,
    _heading_fonts,
    _insert_ppr_child,
    _keep_lines,
    _keep_with_next,
    _paragraph_border_edges,
    _paragraph_borders,
    _shade_paragraph,
)
from ._tables import _add_table


# ---------------------------------------------------------------------------
# Body blocks
# ---------------------------------------------------------------------------


def _add_bookmark(paragraph, document) -> str:
    """Attach a unique internal bookmark to a body heading.

    The counter lives on the document, so identical content always yields the
    same bookmark names and no identifier carries over from another user's job.
    """
    counter = getattr(document, _BOOKMARK_COUNTER_ATTRIBUTE, None)
    if counter is None:
        counter = itertools.count(1)
        try:
            object.__setattr__(document, _BOOKMARK_COUNTER_ATTRIBUTE, counter)
        except (AttributeError, TypeError):  # pragma: no cover - defensive
            counter = itertools.count(1)
    number = next(counter)
    name = f"GamasHeading{number}"
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(number))
    start.set(qn("w:name"), name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(number))
    p_pr = paragraph._p.find(qn("w:pPr"))
    if p_pr is not None:
        p_pr.addnext(start)
    else:
        paragraph._p.insert(0, start)
    paragraph._p.append(end)
    return name


def _add_heading(
    container,
    text: str,
    *,
    fonts: DocumentFonts,
    level: int = 1,
    size: float | None = None,
    space_before: float | None = None,
    space_after: float | None = None,
    banner: bool | None = None,
) -> Paragraph:
    """A *real* Word heading, dressed as the Gamas hierarchy.

    Level 1 is a chapter banner: a deep-navy bar with cream text and a cyan
    hairline frame, so every major section opens at the same visual register in
    Word and PDF. Levels 2/3 are teal/navy text without a bar, which keeps the
    banner meaningful. The paragraph stays a genuine ``Heading N`` paragraph, so
    the Navigation Pane, the static TOC bookmarks and restructuring still work.
    """
    level = level if level in HEADING_STYLES else 1
    resolved_size = size if size is not None else HEADING_SIZES[level]
    heading_fonts = _heading_fonts(fonts)
    resolved_before = HEADING_SPACING[level][0] if space_before is None else space_before
    resolved_after = HEADING_SPACING[level][1] if space_after is None else space_after
    paragraph = container.add_paragraph()
    _apply_paragraph_style(paragraph, container, HEADING_STYLES[level])
    if level == 1 and banner is not False:
        _fill_paragraph(
            paragraph,
            "",
            fonts=heading_fonts,
            size=resolved_size,
            bold=True,
            color=ON_ACCENT,
            align=WD_ALIGN_PARAGRAPH.RIGHT,
            space_after=resolved_after,
            space_before=resolved_before,
            line_spacing=1.2,
        )
        _add_directional_text(
            paragraph, text, fonts=heading_fonts, size=resolved_size,
            bold=True, color=ON_ACCENT,
        )
        _shade_paragraph(paragraph, ACCENT_HEX)
        _paragraph_borders(paragraph, CYAN_HEX, size="6")
    else:
        # Front-matter and closing headings: teal type over a cyan hairline.
        # Lighter than a chapter banner, so a navy bar always means a major
        # destination (a chapter, the key-points recap, the glossary).
        color = ACCENT_SOFT if level == 1 else HEADING_COLORS.get(level, ACCENT)
        _fill_paragraph(
            paragraph,
            text,
            fonts=heading_fonts,
            size=resolved_size if level > 1 else THEME.type.banner,
            bold=True,
            color=color,
            align=WD_ALIGN_PARAGRAPH.RIGHT,
            space_after=resolved_after,
            space_before=resolved_before,
        )
        _paragraph_border_edges(
            paragraph, CYAN_HEX, size="8",
            edges=("bottom",),
        )
    # A heading alone at the foot of a page reads as a broken booklet.
    _keep_with_next(paragraph)
    _add_bookmark(paragraph, container)
    return paragraph


def _add_boxed_lines(
    document,
    label: str,
    lines: list[str],
    *,
    fonts: DocumentFonts,
    fill: str,
    border: str | None = None,
    marker: str = "•",
    level: int = 2,
    style: str = NOTE_STYLE,
) -> None:
    """A shaded, bordered box of marked lines with a bold label.

    The box is *continuous*: the first line draws the top edge, the last one
    the bottom edge, and every line draws the sides, so the block reads as one
    panel instead of a stack of separately framed rows. Only the first line is
    kept with the next one, so a box never leaves its label behind at the foot
    of a page. ``border`` is the frame tone — a visibly deeper step of the
    fill; a box framed with its own fill has no visible frame at all.
    """
    if label:
        _add_heading(document, label, fonts=fonts, level=level, space_before=8, space_after=3)
    frame = border or fill
    for index, line in enumerate(lines):
        paragraph = _add_rtl_paragraph(
            document,
            f"{marker} {line}",
            fonts=fonts,
            size=11,
            align=WD_ALIGN_PARAGRAPH.RIGHT,
            space_after=2 if index < len(lines) - 1 else 8,
            style=style,
        )
        paragraph.paragraph_format.left_indent = Cm(0.35)
        _shade_paragraph(paragraph, fill)
        edges = ["left", "right"]
        if index == 0:
            edges.insert(0, "top")
        if index == len(lines) - 1:
            edges.append("bottom")
        _paragraph_border_edges(paragraph, frame, edges=tuple(edges))
        _keep_lines(paragraph)


def _add_callout(document, callout, *, fonts: DocumentFonts) -> None:
    """A branded callout: coloured label, tinted panel, visible frame.

    The label is a bold run in the component's accent colour — no emoji. Emoji
    are the visual language of chat, not of a printed academic booklet, and they
    do not survive every PDF font. The kind itself («نکته»/«هشدار»/«یادآوری»)
    is the icon.

    A warning split across a page boundary is exactly the note a reader can
    lose, so Word keeps the paragraph together (and ignores the rule when the
    paragraph is longer than a page, so this can never break the layout).
    """
    style = design.callout_style(callout.kind)
    paragraph = _add_rtl_paragraph(
        document,
        "",
        fonts=fonts,
        size=THEME.type.body,
        align=WD_ALIGN_PARAGRAPH.RIGHT,
        space_after=6,
        space_before=2,
        line_spacing=1.4,
        style=CALLOUT_STYLE_BY_KIND.get(callout.kind, NOTE_STYLE),
    )
    _add_directional_text(
        paragraph, f"{style.label}: ", fonts=fonts, size=10.6, bold=True,
        color=_rgb(style.accent),
    )
    _add_directional_text(
        paragraph, callout.text, fonts=fonts, size=THEME.type.body,
        color=_rgb(_PALETTE.ink),
    )
    _shade_paragraph(paragraph, THEME.ooxml(style.fill))
    _paragraph_borders(paragraph, THEME.ooxml(style.border), size="4")
    _keep_lines(paragraph)


def _add_definitions(document, section: NoteSection, *, fonts: DocumentFonts) -> None:
    """Term/definition pairs; each term is a real ``Heading 3``."""
    if not section.definitions:
        return
    _add_heading(document, "تعریف‌ها", fonts=fonts, level=2, space_before=8, space_after=3)
    for entry in section.definitions:
        term_paragraph = _add_heading(
            document,
            "",
            fonts=fonts,
            level=3,
            space_before=6,
            space_after=2,
        )
        _add_directional_text(
            term_paragraph, f"◆ {entry.term}", fonts=_heading_fonts(fonts), size=11.5,
            bold=True, color=HEADING_COLORS[3],
        )
        if entry.term_en:
            _add_directional_text(term_paragraph, f" ({entry.term_en}) ", fonts=fonts, size=10.5, color=MUTED)
        _shade_paragraph(term_paragraph, DEFINITION_SHADE)
        definition_paragraph = _add_rtl_paragraph(
            document,
            entry.definition,
            fonts=fonts,
            size=11,
            space_after=4,
            style=DEFINITION_STYLE,
        )
        definition_paragraph.paragraph_format.left_indent = Cm(0.25)
        _shade_paragraph(definition_paragraph, DEFINITION_SHADE)


def _add_numbered_steps(document, steps: tuple[str, ...], *, fonts: DocumentFonts) -> None:
    """A procedure as numbered RTL lines with a hanging indent."""
    for index, step in enumerate(steps, start=1):
        paragraph = _add_rtl_paragraph(
            document,
            f"{to_persian_digits(index)}. {step}",
            fonts=fonts,
            size=11,
            align=WD_ALIGN_PARAGRAPH.RIGHT,
            space_after=3,
        )
        paragraph.paragraph_format.left_indent = Cm(0.5)
        # Hanging indent so wrapped lines align under the text, not the number.
        p_pr = paragraph._p.get_or_add_pPr()
        ind = p_pr.find(qn("w:ind"))
        if ind is None:
            ind = OxmlElement("w:ind")
            _insert_ppr_child(p_pr, ind, ("w:jc", "w:rPr", "w:sectPr"))
        ind.set(qn("w:hanging"), "283")  # 0.5 cm in twentieths of a point


def _add_formulas(document, formulas: tuple[str, ...], *, fonts: DocumentFonts) -> None:
    """Formula lines kept verbatim in a centered, bordered equation panel."""
    for formula in formulas:
        paragraph = _add_rtl_paragraph(
            document,
            formula,
            fonts=fonts,
            size=11.5,
            bold=True,
            align=WD_ALIGN_PARAGRAPH.CENTER,
            space_before=3,
            space_after=5,
        )
        _shade_paragraph(paragraph, FORMULA_SHADE)
        _paragraph_borders(paragraph, THEME.ooxml(design.FORMULA.border), size="6")
        _keep_lines(paragraph)


def _add_practice_questions(
    document,
    questions: tuple[PracticeQuestion, ...],
    *,
    fonts: DocumentFonts,
) -> None:
    """Render course practice/exam questions paired with concise answers."""
    qa_fill = THEME.ooxml(design.PRACTICE_QA.fill)
    qa_border = THEME.ooxml(design.PRACTICE_QA.border)
    qa_accent = _rgb(design.PRACTICE_QA.accent)
    for index, qa in enumerate(questions, start=1):
        label = f"پرسش {to_persian_digits(index)}"
        if qa.kind:
            label = f"{label} ({qa.kind})"
        q_para = _add_rtl_paragraph(
            document,
            "",
            fonts=fonts,
            size=THEME.type.body,
            align=WD_ALIGN_PARAGRAPH.RIGHT,
            space_before=4,
            space_after=2 if qa.answer else 6,
            line_spacing=1.35,
        )
        _add_directional_text(
            q_para, f"{label}: ", fonts=fonts, size=10.5, bold=True, color=qa_accent
        )
        _add_directional_text(
            q_para, qa.question, fonts=fonts, size=THEME.type.body, bold=True,
            color=_rgb(_PALETTE.navy_900),
        )
        _shade_paragraph(q_para, qa_fill)
        _paragraph_borders(q_para, qa_border, size="4")
        _keep_lines(q_para)
        if qa.answer:
            _keep_with_next(q_para)
            a_para = _add_rtl_paragraph(
                document,
                "",
                fonts=fonts,
                size=10.5,
                align=WD_ALIGN_PARAGRAPH.RIGHT,
                space_before=0,
                space_after=6,
                line_spacing=1.35,
            )
            a_para.paragraph_format.left_indent = Cm(0.35)
            _add_directional_text(
                a_para, "پاسخ: ", fonts=fonts, size=10.2, bold=True, color=qa_accent
            )
            _add_directional_text(
                a_para, qa.answer, fonts=fonts, size=10.5, color=_rgb(_PALETTE.body)
            )
            _keep_lines(a_para)


def _add_examples(document, examples: tuple[str, ...], *, fonts: DocumentFonts) -> None:
    for example in examples:
        paragraph = _add_rtl_paragraph(
            document,
            f"✎ {example}",
            fonts=fonts,
            size=11,
            space_after=4,
            style=EXAMPLE_STYLE,
        )
        paragraph.paragraph_format.left_indent = Cm(0.25)


def _add_bullets(document, bullets: tuple[str, ...], *, fonts: DocumentFonts) -> None:
    for bullet in bullets:
        paragraph = _add_rtl_paragraph(
            document, f"• {bullet}", fonts=fonts, align=WD_ALIGN_PARAGRAPH.RIGHT
        )
        paragraph.paragraph_format.left_indent = Cm(0.35)


#: A heading that already enumerates itself: «۱» / «۱.» / «(۱)» / «بخش ۲» / «فصل 3 -».
_HEADING_SELF_NUMBER = re.compile(
    r"^\s*(?:[\(\[]?\s*(?:\d{1,2}|[۰-۹]{1,2})\s*[\)\].\-–—:،]\s*"
    r"|(?:بخش|فصل|قسمت|بند|بخشِ)\s*(?:\d{1,2}|[۰-۹]{1,2})\b)",
)


def _numbered_heading(index: int, heading: str) -> str:
    """Prefix the booklet's section number — unless the heading has one.

    A model that already writes «۱. مقدمه» or «بخش ۲: نرمال‌سازی» must not be
    rendered as «۱. ۱. مقدمه»; the heading is used verbatim in that case.
    """
    text = heading.strip()
    if _HEADING_SELF_NUMBER.match(text):
        return text
    return f"{to_persian_digits(index)}. {text}"


def _add_section(document, index: int, section: NoteSection, *, fonts: DocumentFonts) -> None:
    # The chapter eyebrow: a small teal label above the banner, kept with it so
    # a chapter never starts with its label stranded at a page foot.
    eyebrow = _add_rtl_paragraph(
        document,
        f"فصل {design.chapter_number(index)}",
        fonts=fonts,
        size=THEME.type.eyebrow,
        bold=True,
        color=ACCENT_SOFT,
        align=WD_ALIGN_PARAGRAPH.RIGHT,
        space_before=12,
        space_after=0,
        line_spacing=1.0,
    )
    _keep_with_next(eyebrow)
    _add_heading(document, _numbered_heading(index, section.heading), fonts=fonts, level=1)
    if section.source_locators:
        _add_rtl_paragraph(
            document,
            "منبع: " + "، ".join(section.source_locators),
            fonts=fonts,
            size=8.5,
            color=MUTED,
            space_after=6,
            line_spacing=1.0,
        )
    for paragraph_text in section.paragraphs:
        _add_rtl_paragraph(document, paragraph_text, fonts=fonts)
    _add_definitions(document, section, fonts=fonts)
    _add_bullets(document, section.bullets, fonts=fonts)
    if section.examples:
        _add_heading(document, "مثال‌ها", fonts=fonts, level=2)
        _add_examples(document, section.examples, fonts=fonts)
    if section.steps:
        _add_heading(document, "مراحل انجام", fonts=fonts, level=2)
        _add_numbered_steps(document, section.steps, fonts=fonts)
    if section.formulas:
        _add_heading(document, "فرمول‌ها", fonts=fonts, level=2)
        _add_formulas(document, section.formulas, fonts=fonts)
    if section.key_points:
        _add_boxed_lines(
            document,
            "نکته‌های کلیدی این بخش",
            list(section.key_points),
            fonts=fonts,
            fill=KEYPOINT_SHADE,
            border=KEYPOINT_BORDER,
            level=2,
        )
    for callout in section.callouts:
        _add_callout(document, callout, fonts=fonts)
    for position, table in enumerate(section.all_tables, start=1):
        if table.caption:
            label = table.caption
        else:
            label = (
                "مقایسه و دسته‌بندی"
                if len(section.all_tables) == 1
                else f"جدول {to_persian_digits(position)}"
            )
        _add_heading(document, label, fonts=fonts, level=2)
        _add_table(document, table, fonts=fonts)


def _glossary_rows(notes) -> list[tuple[str, str]]:
    """Glossary entries, falling back to section definitions.

    CR-4: a complete booklet always carries an English-term glossary. When the
    model supplied one it is used verbatim; otherwise it is derived strictly
    from the definitions already present in the source-grounded sections (no
    invented terms). Duplicate terms keep the first, source-order definition.
    """
    if notes.glossary:
        return [(entry.term, entry.definition) for entry in notes.glossary]
    rows: list[tuple[str, str]] = []
    seen: set[str] = set()
    for section in notes.sections:
        for definition in section.definitions:
            term = (definition.term_en or definition.term or "").strip()
            key = term.lower()
            if not term or key in seen:
                continue
            seen.add(key)
            rows.append((term, definition.definition))
    return rows


#: How to study this booklet. Editorial furniture, not course content: the same
#: three instructions apply to every Gamas booklet and are never model-written.
_GUIDE_LINES = (
    "پیش از مطالعه: «در یک نگاه» را بخوانید تا نقشهٔ کار روشن شود.",
    "هنگام مطالعه: هر فصل را با جدول‌ها، مثال‌ها و کادرهای کلیدی جلو ببرید.",
    "پس از مطالعه: پرسش‌های مرور را پاسخ دهید و اصطلاح‌های تازه را مرور کنید.",
)


def _add_study_guide(document, *, fonts: DocumentFonts) -> None:
    """The quick guide: how to use this booklet, in the branded panel dress."""
    _add_heading(document, design.LABELS["guide"], fonts=fonts, level=1, space_before=4, banner=False)
    _add_boxed_lines(
        document,
        "",
        list(_GUIDE_LINES),
        fonts=fonts,
        fill=THEME.ooxml(design.GUIDE.fill),
        border=THEME.ooxml(design.GUIDE.border),
    )


def _add_at_a_glance(
    document,
    *,
    fonts: DocumentFonts,
    title: str,
    sections,
) -> None:
    """A source-derived overview: the topic, its size and its real structure.

    Only facts the booklet already contains are shown — the title and the
    section headings the model authored from the source. Nothing is invented to
    fill the panel, and no learning objective is claimed when none exists.
    """
    lines = [f"موضوع: {title}"]
    headings = [section.heading for section in sections or () if section.heading]
    if headings:
        lines.append(f"تعداد فصل‌ها: {to_persian_digits(len(headings))}")
        route = headings[:5]
        suffix = " · …" if len(headings) > len(route) else ""
        lines.append("مسیر مطالعه: " + " · ".join(route) + suffix)
    _add_heading(document, design.LABELS["glance"], fonts=fonts, level=1, banner=False)
    _add_boxed_lines(
        document,
        "",
        lines,
        fonts=fonts,
        fill=THEME.ooxml(design.GLANCE.fill),
        border=THEME.ooxml(design.GLANCE.border),
    )


