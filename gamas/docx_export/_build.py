"""Public document builders (``build_notes_docx``, ``build_plain_docx``) and export file names.

Part of :mod:`gamas.docx_export`; import public names from there.
"""

from __future__ import annotations

from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm

from ..document.components import LABELS as COMPONENT_LABELS
from ..document.assets import booklet_text
from ..mdblocks import heading_level, parse_blocks
from ..notes import NoteTable, StructuredNotes
from .. import docx_export as _facade
from ._theme import (
    ACCENT_HEX,
    DocumentFonts,
    DocumentMeta,
    DocxDesign,
    KEYPOINT_BORDER,
    KEYPOINT_SHADE,
    ON_ACCENT,
    SUMMARY_BORDER,
    SUMMARY_SHADE,
    TABLE_TEXT_STYLE,
    ZEBRA_SHADE,
    _apply_paragraph_style,
    resolve_fonts,
    sanitize_filename_part,
)
from ._rtl import (
    _add_page_break,
    _add_rtl_paragraph,
    _fill_paragraph,
    _paragraph_borders,
    _repeat_table_header,
    _shade_paragraph,
)
from ._layout import (
    _add_document_header,
    _add_page_number_footer,
    _configure_header_footer_styles,
    _configure_section,
    _configure_styles,
    _new_document,
    _set_section_page_numbering,
    apply_page_border,
)
from ._tables import (
    TABLE_CONTENT_WIDTH_CM,
    _add_table,
    _prepare_content_table,
    _set_table_widths,
    _shade_cell,
    _table_cell_text,
)
from ._cover import (
    PIPELINE_HEADING_OFFSET,
    _add_body_section,
    _add_body_title_block,
    _add_cover_page,
    _add_static_toc_skeleton,
    _document_chars,
    _fill_static_toc,
    _toc_maximum_level,
    toc_is_worth_it,
)
from ._blocks import (
    _add_at_a_glance,
    _add_boxed_lines,
    _add_bullets,
    _add_heading,
    _add_numbered_steps,
    _add_practice_questions,
    _add_section,
    _add_study_guide,
    _glossary_rows,
)


def build_notes_docx(
    notes: StructuredNotes,
    *,
    fonts: DocumentFonts | None = None,
    meta: DocumentMeta,
    font: str | None = None,
    design: DocxDesign | None = None,
) -> bytes:
    """Render validated structured notes as a polished RTL Word document.

    Layout: cover page (optional) -> table of contents (optional, long
    documents only) -> summary -> sections -> key points -> glossary.
    """
    resolved = fonts or resolve_fonts(font=font)
    style = design or DocxDesign()
    document = _new_document(meta, notes.display_title)
    _configure_styles(document, resolved)
    toc_needed = toc_is_worth_it(_document_chars(notes), len(notes.sections), style)
    toc_table = None

    first_section = document.sections[0]
    _configure_section(first_section)
    apply_page_border(first_section, style)
    if style.cover_enabled:
        _add_cover_page(
            document,
            notes.display_title,
            meta,
            fonts=resolved,
            design=style,
            subject=booklet_text(notes),
        )
        # The cover is a section of its own: no running header, no page number,
        # and the body restarts at page one behind a page break.
        body_section = _add_body_section(document)
    else:
        # Without a cover the first page *is* body content. Adding a section
        # break here would silently create a blank leading page.
        body_section = first_section
        _add_body_title_block(
            document,
            notes.display_title,
            meta,
            fonts=resolved,
            design=style,
        )
        if toc_needed:
            # Without a cover, title content is page one, TOC is page two, and
            # the body follows it in the same continuously numbered section.
            _add_page_break(document)
    _set_section_page_numbering(
        body_section, start=1
    )
    _add_document_header(body_section, fonts=resolved, title=notes.display_title)
    _add_page_number_footer(body_section, fonts=resolved, design=style)
    _configure_header_footer_styles(document)

    if toc_needed:
        # The skeleton owns its own page break so the page can be dropped whole.
        toc_table = _add_static_toc_skeleton(document, fonts=resolved)

    _add_study_guide(document, fonts=resolved)
    _add_at_a_glance(
        document, fonts=resolved, title=notes.display_title, sections=notes.sections
    )

    if notes.learning_objectives:
        _add_heading(document, "اهداف یادگیری", fonts=resolved, level=1, space_before=0, banner=False)
        _add_bullets(document, notes.learning_objectives, fonts=resolved)

    if notes.summary:
        _add_heading(document, "خلاصه", fonts=resolved, level=1, space_before=4, banner=False)
        paragraph = _add_rtl_paragraph(document, notes.summary, fonts=resolved, size=11.5, space_after=10)
        _shade_paragraph(paragraph, SUMMARY_SHADE)
        _paragraph_borders(paragraph, SUMMARY_BORDER)

    for index, section_model in enumerate(notes.sections, start=1):
        _add_section(document, index, section_model, fonts=resolved)

    if notes.key_points:
        _add_heading(document, "نکته‌های کلیدی", fonts=resolved, level=1)
        _add_boxed_lines(
            document, "مهم‌ترین نکته‌های این جزوه", list(notes.key_points),
            fonts=resolved, fill=KEYPOINT_SHADE, border=KEYPOINT_BORDER, level=2,
        )

    if notes.practical_tips:
        _add_heading(document, "نکته‌های کاربردی", fonts=resolved, level=1, banner=False)
        _add_boxed_lines(
            document,
            "نکته‌های کاربردی و آزمونیِ پشتیبانی‌شده توسط منبع",
            [f"{tip.kind}: {tip.text}" for tip in notes.practical_tips],
            fonts=resolved,
            fill=KEYPOINT_SHADE,
            border=KEYPOINT_BORDER,
        )

    if notes.practice_questions:
        _add_heading(
            document,
            COMPONENT_LABELS["practice_questions"],
            fonts=resolved,
            level=1,
            banner=False,
        )
        _add_practice_questions(document, notes.practice_questions, fonts=resolved)

    if notes.review_questions:
        _add_heading(document, "پرسش‌های مرور", fonts=resolved, level=1, banner=False)
        _add_numbered_steps(document, notes.review_questions, fonts=resolved)

    if notes.common_mistakes:
        _add_heading(document, "خطاها و دام‌های رایج", fonts=resolved, level=1, banner=False)
        _add_boxed_lines(
            document,
            "هشدارها و استثناهای پشتیبانی‌شده توسط منبع",
            list(notes.common_mistakes),
            fonts=resolved,
            fill=KEYPOINT_SHADE,
            border=KEYPOINT_BORDER,
        )

    # The glossary is derived from section definitions when the model did not
    # supply one, so technical terminology remains easy to review.
    glossary_rows = _glossary_rows(notes)
    if glossary_rows:
        _add_heading(document, "واژه‌نامهٔ اصطلاح‌ها", fonts=resolved, level=1)
        glossary_table = document.add_table(rows=len(glossary_rows) + 1, cols=2)
        _prepare_content_table(glossary_table)
        header = glossary_table.rows[0]
        _repeat_table_header(header)
        for column, label in enumerate(("اصطلاح", "توضیح")):
            cell = glossary_table.cell(0, column)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            paragraph = _fill_paragraph(
                cell.paragraphs[0], label, fonts=resolved, size=10.5,
                bold=True, color=ON_ACCENT,
                align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0,
            )
            _apply_paragraph_style(paragraph, document, TABLE_TEXT_STYLE)
            _shade_paragraph(paragraph, ACCENT_HEX)
            _shade_cell(cell, ACCENT_HEX)
        for row_index, (g_term, g_def) in enumerate(glossary_rows, start=1):
            stripe = ZEBRA_SHADE if row_index % 2 == 0 else ""
            term_cell = glossary_table.cell(row_index, 0)
            if stripe:
                _shade_cell(term_cell, stripe)
            _fill_paragraph(
                term_cell.paragraphs[0], _table_cell_text(g_term), fonts=resolved, size=10.5,
                bold=True, align=WD_ALIGN_PARAGRAPH.RIGHT, space_after=0,
            )
            definition_cell = glossary_table.cell(row_index, 1)
            if stripe:
                _shade_cell(definition_cell, stripe)
            _fill_paragraph(
                definition_cell.paragraphs[0], _table_cell_text(g_def), fonts=resolved,
                size=10.5, align=WD_ALIGN_PARAGRAPH.RIGHT, space_after=0,
            )
        # A term is short and its explanation is long: the glossary keeps its
        # own narrower first column, matched to the same content width.
        _set_table_widths(glossary_table, [4.6, TABLE_CONTENT_WIDTH_CM - 4.6])
        _add_rtl_paragraph(document, "", fonts=resolved, size=4, space_after=6, line_spacing=1.0)

    if notes.final_review:
        _add_heading(document, "مرور نهایی", fonts=resolved, level=1)
        _add_boxed_lines(
            document,
            "نکته‌های ضروری برای مرور پایانی",
            list(notes.final_review),
            fonts=resolved,
            fill=KEYPOINT_SHADE,
            border=KEYPOINT_BORDER,
            level=2,
        )

    toc_entries = (
        _fill_static_toc(document, toc_table, fonts=resolved, levels=style.toc_levels)
        if toc_table is not None
        else []
    )
    return _facade._finish_static_toc(
        document,
        toc_table,
        toc_entries,
        fonts=resolved,
    )


def build_plain_docx(
    title: str, text: str, *, fonts: DocumentFonts | None = None, meta: DocumentMeta,
    font: str | None = None, design: DocxDesign | None = None,
    mode_label: str = "", heading_offset: int = PIPELINE_HEADING_OFFSET,
) -> bytes:
    """Polished RTL Word document built from raw/fallback material.

    Understands the light Markdown the pipeline itself emits (``#``/``##``
    headings, ``-`` bullets) and the grid rows a user may paste (a tab, a
    pipe table or a comma-separated row); everything else is a paragraph.

    The text is read by :func:`gamas.mdblocks.parse_blocks`, so the
    Free Office section and the lecture pipeline agree on what a line is.
    ``heading_offset`` chooses the convention: the lecture pipeline's top
    level is ``##`` (``PIPELINE_HEADING_OFFSET``), while a document a *user*
    wrote starts at ``#`` (``OFFICE_HEADING_OFFSET``).
    """
    resolved = fonts or resolve_fonts(font=font)
    style = design or DocxDesign()
    document = _new_document(meta, title)
    _configure_styles(document, resolved)
    blocks = parse_blocks(text)
    headings = [block for block in blocks if block.kind == "heading"]
    # Only headings the topic list will actually contain may earn one. Counting
    # every Markdown heading used to be enough to build the TOC page for a
    # document whose headings were all ``###`` or deeper: those become Heading
    # 2/3, which ``DOCX_TOC_LEVELS=1-1`` excludes, so the page came out empty
    # and the whole document was discarded instead.
    toc_headings = sum(
        1
        for block in headings
        if heading_level(block.level, offset=heading_offset)
        <= _toc_maximum_level(style.toc_levels)
    )
    toc_needed = toc_headings >= 2 and toc_is_worth_it(
        len(text), len(headings), style
    )
    toc_table = None

    first_section = document.sections[0]
    _configure_section(first_section)
    apply_page_border(first_section, style)
    if style.cover_enabled:
        _add_cover_page(
            document, title, meta, fonts=resolved, design=style,
            mode_label=mode_label, subject=title,
        )
        body_section = _add_body_section(document)
    else:
        body_section = first_section
        _add_body_title_block(
            document, title, meta, fonts=resolved, design=style, mode_label=mode_label
        )
        if toc_needed:
            _add_page_break(document)
    _set_section_page_numbering(
        body_section, start=1
    )
    _add_document_header(body_section, fonts=resolved, title=title)
    _add_page_number_footer(body_section, fonts=resolved, design=style)

    # Raw material's heading-derived TOC uses the same static bookmark list
    # as the structured-notes path.
    if toc_needed:
        # The skeleton owns its own page break so the page can be dropped whole.
        toc_table = _add_static_toc_skeleton(document, fonts=resolved)

    _add_study_guide(document, fonts=resolved)
    _add_at_a_glance(document, fonts=resolved, title=title, sections=[])

    for block in blocks:
        if block.kind == "heading":
            # The same mapping the TOC decision uses, so a heading is never
            # counted as TOC-worthy here and then filtered out of the topic
            # list there.
            level = heading_level(block.level, offset=heading_offset)
            _add_heading(document, block.text, fonts=resolved, level=level)
            continue
        if block.kind == "bullet":
            paragraph = _add_rtl_paragraph(
                document, f"• {block.text}", fonts=resolved, align=WD_ALIGN_PARAGRAPH.RIGHT
            )
            paragraph.paragraph_format.left_indent = Cm(0.35)
            continue
        if block.kind == "table":
            # A pasted grid becomes a real table: the same dress as every other
            # content table in a booklet (RTL column order, soft grid lines,
            # a navy header row that repeats on every page).
            rows = [list(row) for row in block.rows]
            if rows:
                _add_table(
                    document,
                    NoteTable(headers=rows[0], rows=rows[1:]),
                    fonts=resolved,
                )
            continue
        _add_rtl_paragraph(document, block.text, fonts=resolved)
    toc_entries = (
        _fill_static_toc(document, toc_table, fonts=resolved, levels=style.toc_levels)
        if toc_table is not None
        else []
    )
    return _facade._finish_static_toc(
        document,
        toc_table,
        toc_entries,
        fonts=resolved,
    )


def notes_docx_filename(notes: StructuredNotes, reference: str) -> str:
    title_part = sanitize_filename_part(notes.display_title)
    name = f"جزوه - {title_part}" if title_part else "جزوه"
    return f"{name} - {reference}.docx"


def plain_docx_filename(title: str, reference: str) -> str:
    title_part = sanitize_filename_part(title)
    name = f"جزوه - {title_part}" if title_part else "جزوه"
    return f"{name} - {reference}.docx"


def raw_text_filename(reference: str) -> str:
    return f"متن خام - {reference}.txt"
