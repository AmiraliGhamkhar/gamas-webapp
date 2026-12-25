"""Cover page, body title block and the static linked table of contents.

Part of :mod:`gamas.docx_export`; import public names from there.
"""

from __future__ import annotations

import io
import logging
import re
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from docx.text.run import Run

from ..bidi import is_rtl_dominant, split_direction_runs
from ..document.assets import topic_for
from ..document.assets import optional as optional_asset
from ..document.theme import THEME
from ._theme import (
    ACCENT,
    ACCENT_HEX,
    ACCENT_SOFT,
    BRAND_NAME,
    BRAND_SUBTITLE,
    COVER_GOD_LINE,
    COVER_QUOTE,
    CYAN,
    CYAN_HEX,
    DocumentFonts,
    DocumentMeta,
    DocxDesign,
    MUTED,
    ON_ACCENT,
    QUOTE_BORDER,
    QUOTE_SHADE,
    QUOTE_STYLE,
    RULE_FILL,
    TITLE_STYLE,
    TOC_MIN_BODY_CHARS,
    _apply_paragraph_style,
    xml_safe,
)
from ._rtl import (
    _add_directional_text,
    _add_page_break,
    _add_rtl_paragraph,
    _enable_bidi,
    _heading_fonts,
    _insert_ppr_child,
    _keep_with_next,
    _paragraph_border_edges,
    _paragraph_borders,
    _set_paragraph_alignment,
    _set_paragraph_mark_direction,
    _shade_paragraph,
    _style_run,
)
from ._layout import _configure_section, _inject_font_fallbacks, _rewrite_docx_part
from ._tables import (
    TABLE_CONTENT_WIDTH_CM,
    _apply_rtl_table_direction,
    _make_table_layout_fixed,
    _set_table_widths,
)

logger = logging.getLogger("gamas.docx_export")


# ---------------------------------------------------------------------------
# Cover page
# ---------------------------------------------------------------------------


def _add_rule(
    document,
    *,
    fonts: DocumentFonts,
    fill: str = RULE_FILL,
    space_after: float = 10,
    right_indent: float = 3.0,
) -> None:
    """A thin decorative rule (a shaded hairline, not a bordered paragraph)."""
    paragraph = _add_rtl_paragraph(
        document, "", fonts=fonts, size=4,
        space_after=space_after, space_before=2, line_spacing=1.0,
    )
    paragraph.paragraph_format.right_indent = Cm(right_indent)
    paragraph.paragraph_format.left_indent = Cm(right_indent)
    _shade_paragraph(paragraph, fill)


def _add_body_section(document):
    """Start the unframed body section (A4) after the cover page."""
    section = document.add_section(WD_SECTION.NEW_PAGE)
    _configure_section(section)
    # ``add_section`` clones section properties, including the cover frame.
    # Remove the clone: the border belongs to the cover, not every body page.
    for border in section._sectPr.findall(qn("w:pgBorders")):
        section._sectPr.remove(border)
    # ``add_section`` leaves behind the paragraph that carries the break. It is
    # a real, empty paragraph with a visible height on the page, so its mark
    # needs the same direction as every other paragraph in the document.
    break_paragraph = document.paragraphs[-1]._p
    p_pr = break_paragraph.find(qn("w:pPr"))
    if p_pr is not None and p_pr.find(qn("w:sectPr")) is not None:
        _enable_bidi(document.paragraphs[-1], rtl=True)
        _set_paragraph_mark_direction(document.paragraphs[-1], rtl=True)
        # The sectPr-bearing break paragraph is RTL-start by omission; never
        # persist ``jc=right`` in a bidi paragraph.
        _set_paragraph_alignment(document.paragraphs[-1], None)
    return section


def _add_image_paragraph(
    document,
    asset,
    *,
    fonts: DocumentFonts,
    width_cm: float,
    space_after: float = 6,
    align=WD_ALIGN_PARAGRAPH.CENTER,
) -> bool:
    """Place one registered booklet asset, degrading to no image on failure.

    Artwork is decoration: a missing or unreadable file must never cost the
    student the booklet, so the failure is logged and the layout continues.
    """
    if asset is None:
        return False
    try:
        paragraph = _add_rtl_paragraph(
            document, "", fonts=fonts, align=align,
            space_after=space_after, space_before=0, line_spacing=1.0,
        )
        paragraph.add_run().add_picture(str(asset.path), width=Cm(width_cm))
        return True
    except Exception:
        logger.warning("booklet asset %s could not be embedded", getattr(asset, "key", "?"), exc_info=True)
        return False


def _add_brand_mark(document, *, fonts: DocumentFonts, design: DocxDesign) -> None:
    """The Gamas mark: the bundled monogram, a configured logo, or a wordmark.

    Order matters. The monogram is the document identity and ships with the
    repository, so it is preferred; a configured logo still wins when an owner
    supplies one, and a typographic wordmark is the last resort.
    """
    monogram = optional_asset("brand/monogram")
    if monogram is not None and _add_image_paragraph(
        document, monogram, fonts=fonts, width_cm=2.7, space_after=2
    ):
        return
    logo = design.logo_file
    if logo is not None:
        try:
            paragraph = _add_rtl_paragraph(
                document, "", fonts=fonts, align=WD_ALIGN_PARAGRAPH.CENTER,
                space_after=6, line_spacing=1.0,
            )
            paragraph.add_run().add_picture(str(logo), width=Cm(3.4))
            return
        except Exception:
            logger.warning("Gamas logo could not be embedded; using the typographic mark", exc_info=True)
    heading_fonts = _heading_fonts(fonts)
    _add_rtl_paragraph(
        document, BRAND_NAME, fonts=heading_fonts, size=32, bold=True, color=ACCENT,
        align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0, line_spacing=1.0,
    )
    _add_rtl_paragraph(
        document, BRAND_SUBTITLE, fonts=fonts, size=12, color=MUTED,
        align=WD_ALIGN_PARAGRAPH.CENTER, space_after=2, line_spacing=1.0,
    )


def _add_cover_page(
    document,
    title: str,
    meta: DocumentMeta,
    *,
    fonts: DocumentFonts,
    design: DocxDesign,
    mode_label: str = "",
    subject: str = "",
) -> None:
    """The Gamas cover: cream paper, navy title panel, topic artwork, quote.

    Every word here is real, editable Word text rendered in the document's own
    fonts — the artwork carries no text at all, so Persian can never be
    distorted by an image. The composition follows the booklet's internal
    pages: same navy, same cyan accent, same cream panels.
    """
    heading_fonts = _heading_fonts(fonts)
    topic = topic_for(subject or title)
    hero = optional_asset(topic.cover)

    # The traditional opening line, quiet and small.
    _add_rtl_paragraph(
        document, COVER_GOD_LINE, fonts=fonts, size=10, color=MUTED,
        align=WD_ALIGN_PARAGRAPH.CENTER, space_after=6, line_spacing=1.0,
    )
    _add_brand_mark(document, fonts=fonts, design=design)
    _add_rtl_paragraph(
        document, BRAND_NAME, fonts=heading_fonts, size=26, bold=True, color=ACCENT,
        align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0, space_before=2, line_spacing=1.0,
    )
    _add_rtl_paragraph(
        document, "SMART STUDY ASSISTANT", fonts=fonts, size=7.8, color=ACCENT_SOFT,
        align=WD_ALIGN_PARAGRAPH.CENTER, space_after=10, line_spacing=1.0,
    )

    # Booklet callers leave ``mode_label`` empty; the generic plain-document
    # exporter may provide its user-facing document-type label. Source/job
    # metadata is never supplied here.
    panel_lines: list[tuple[str, float, RGBColor, bool]] = []
    if mode_label:
        panel_lines.append((mode_label, 9.2, CYAN, True))
    panel_lines.append((title, 22.0, ON_ACCENT, True))
    for index, (line, size, color, bold) in enumerate(panel_lines):
        paragraph = _add_rtl_paragraph(
            document, line, fonts=heading_fonts if bold else fonts, size=size,
            bold=bold, color=color, align=WD_ALIGN_PARAGRAPH.CENTER,
            space_after=3 if index < len(panel_lines) - 1 else 4,
            space_before=8 if index == 0 else 0, line_spacing=1.2,
        )
        _shade_paragraph(paragraph, ACCENT_HEX)
        edges = ["left", "right"]
        if index == 0:
            edges.insert(0, "top")
        if index == len(panel_lines) - 1:
            edges.append("bottom")
        _paragraph_border_edges(paragraph, CYAN_HEX, size="6", edges=tuple(edges))
        if index == 0:
            _keep_with_next(paragraph, keep_lines=False)

    # Topic artwork: one committed asset, selected deterministically.
    _add_rtl_paragraph(document, "", fonts=fonts, size=4, space_after=4, line_spacing=1.0)
    _add_image_paragraph(
        document, hero, fonts=fonts, width_cm=THEME.geometry.cover_art_width_cm, space_after=6
    )

    # Editorial line + the quotation panel.
    _add_rtl_paragraph(
        document, "جزوهٔ درسی · نسخهٔ PDF و Word", fonts=fonts, size=8.2, color=MUTED,
        align=WD_ALIGN_PARAGRAPH.CENTER, space_after=6, space_before=4, line_spacing=1.0,
    )
    quote_paragraph = _add_rtl_paragraph(
        document, "", fonts=fonts, size=THEME.type.cover_quote, align=WD_ALIGN_PARAGRAPH.CENTER,
        space_after=0, space_before=2, line_spacing=1.4, style=QUOTE_STYLE,
    )
    _add_directional_text(
        quote_paragraph, f"«{COVER_QUOTE}»", fonts=fonts,
        size=THEME.type.cover_quote, bold=False, color=ACCENT,
    )
    _shade_paragraph(quote_paragraph, QUOTE_SHADE)
    _paragraph_borders(quote_paragraph, QUOTE_BORDER, size="4")
    _add_rtl_paragraph(
        document, "Gamas · دستیار مطالعهٔ هوشمند", fonts=fonts, size=8.2, color=MUTED,
        align=WD_ALIGN_PARAGRAPH.CENTER, space_before=6, space_after=0, line_spacing=1.0,
    )


def _add_body_title_block(
    document,
    title: str,
    meta: DocumentMeta,
    *,
    fonts: DocumentFonts,
    design: DocxDesign | None = None,
    mode_label: str = "",
) -> None:
    """The title block of a cover-less document.

    Without the cover page nothing else in the file states what the booklet is
    called, so the first page opens with the title alone. The design is passed
    through so a configured local logo is still used when the cover is switched
    off; processing modes and source/job metadata stay out of the booklet.
    """
    heading_fonts = _heading_fonts(fonts)
    _add_brand_mark(document, fonts=fonts, design=design or DocxDesign())
    paragraph = _add_rtl_paragraph(
        document, "", fonts=heading_fonts, align=WD_ALIGN_PARAGRAPH.CENTER,
        space_after=6, line_spacing=1.15, style=TITLE_STYLE,
    )
    _add_directional_text(paragraph, title, fonts=heading_fonts, size=22, bold=True, color=ACCENT)
    _ = meta
    if mode_label:
        _add_rtl_paragraph(
            document, mode_label, fonts=fonts, size=10.5, color=ACCENT,
            align=WD_ALIGN_PARAGRAPH.CENTER, space_after=2, line_spacing=1.0,
        )
    _add_rule(document, fonts=fonts, space_after=14)


def _sections_chars(sections) -> int:
    """Approximate visible length of a set of note sections.

    Used only to decide whether a document is long enough to need a table of
    contents, so an approximate count of every visible string is enough.
    """
    total = 0
    for section in sections or ():
        total += len(section.heading or "")
        total += sum(len(value) for value in section.paragraphs)
        total += sum(len(value) for value in section.bullets)
        total += sum(len(entry.term) + len(entry.definition) for entry in section.definitions)
        total += sum(len(value) for value in section.examples)
        total += sum(len(value) for value in section.steps)
        total += sum(len(value) for value in section.formulas)
        total += sum(len(value) for value in section.key_points)
        for callout in section.callouts:
            total += len(callout.text)
        for table in section.all_tables:
            total += len(table.caption)
            total += sum(len(header) for header in table.headers)
            total += sum(len(cell) for row in table.rows for cell in row)
    return total


def _document_chars(notes) -> int:
    """Visible length of the whole booklet.

    ``_sections_chars`` covers the body; the parts around it (summary, key
    points, practical tips, review questions, glossary) are just as long and
    just as much of a reason to offer a table of contents.
    """
    total = _sections_chars(notes.sections)
    total += len(notes.title or "") + len(notes.summary or "")
    total += sum(len(value) for value in notes.learning_objectives)
    total += sum(len(value) for value in notes.key_points)
    total += sum(len(tip.kind) + len(tip.text) for tip in notes.practical_tips)
    total += sum(len(value) for value in notes.review_questions)
    total += sum(len(qa.question) + len(qa.answer) for qa in notes.practice_questions)
    total += sum(len(entry.term) + len(entry.definition) for entry in notes.glossary)
    return total


def toc_is_worth_it(body_chars: int, sections: int, design: DocxDesign) -> bool:
    """Should this document carry a table of contents?

    Two independent signals, because either can be right alone: a booklet with
    many peer sections needs a map even if the sections are short, and a long
    booklet needs one even if it has few headings. A short note is read in one
    sitting, and a TOC placed in front of it costs a page of the reader's
    attention for nothing.
    """
    if not design.toc_enabled:
        return False
    return sections >= design.toc_min_sections or body_chars >= TOC_MIN_BODY_CHARS


def _add_static_toc_skeleton(document, *, fonts: DocumentFonts):
    """Insert a one-column, mobile-friendly topic list before body content.

    Entries are populated after the body has been assembled, when their unique
    bookmarks are known. The container owns its page break, so the whole page —
    heading, table and break — can be lifted back out if no heading qualifies.
    """
    paragraph = _add_rtl_paragraph(
        document,
        "",
        fonts=fonts,
        align=WD_ALIGN_PARAGRAPH.RIGHT,
        space_after=8,
        line_spacing=1.0,
        style="TOC Heading",
    )
    _add_directional_text(
        paragraph,
        "فهرست مطالب",
        fonts=_heading_fonts(fonts),
        size=16,
        bold=True,
        color=ACCENT,
    )
    table = document.add_table(rows=0, cols=1)
    table.style = "Table Grid"
    _apply_rtl_table_direction(table)
    _set_table_widths(table, [TABLE_CONTENT_WIDTH_CM])
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        edge = OxmlElement(f"w:{side}")
        edge.set(qn("w:val"), "nil")
        borders.append(edge)
    _insert_ppr_child(
        table._tbl.tblPr,
        borders,
        ("w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription"),
    )
    _make_table_layout_fixed(table, TABLE_CONTENT_WIDTH_CM)
    break_paragraph = _add_page_break(document)
    # Every element of the TOC page, so :func:`_remove_static_toc` can drop it
    # as a unit. Stored as ``w:p``/``w:tbl`` elements on the table object,
    # which no part of the OOXML schema or python-docx reads back.
    table._gamas_toc_heading = paragraph._p
    table._gamas_toc_break = break_paragraph._p
    return table


def _remove_static_toc(document, table) -> None:
    """Lift an unwanted TOC page back out of the body.

    Used when the topic list ended up empty: the page would otherwise be a
    heading over an empty table and insert an unnecessary blank navigation page.
    """
    for element in (
        getattr(table, "_gamas_toc_break", None),
        table._tbl,
        getattr(table, "_gamas_toc_heading", None),
    ):
        parent = element.getparent() if element is not None else None
        if parent is not None:
            parent.remove(element)


def _add_directional_hyperlink(
    paragraph,
    text: str,
    anchor: str,
    *,
    fonts: DocumentFonts,
    size: float,
) -> None:
    """Append an internal, accessible hyperlink without losing bidi runs."""
    clean = xml_safe(text)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("w:anchor"), anchor)
    hyperlink.set(qn("w:history"), "1")
    # The tooltip survives in readers that support it and also makes the target
    # diagnosable in an exported PDF without exposing any private metadata.
    hyperlink.set(qn("w:tooltip"), anchor)
    if is_rtl_dominant(clean):
        _enable_bidi(paragraph, rtl=True)
        _set_paragraph_mark_direction(paragraph, rtl=True)
    for segment in split_direction_runs(clean):
        run = Run(OxmlElement("w:r"), paragraph)
        run.text = segment.text
        _style_run(
            run,
            font=fonts.body if segment.rtl else fonts.latin,
            size=size,
            color=ACCENT,
            rtl=segment.rtl,
        )
        run.font.underline = True
        hyperlink.append(run._r)
    paragraph._p.append(hyperlink)


#: Style *name* -> heading level for the TOC scan (``"Heading 2"`` -> 2).
_HEADING_STYLE_PATTERN = re.compile(r"Heading ([1-3])")


def _heading_level_resolver(document):
    """Return ``resolver(paragraph) -> heading level | None`` for the TOC scan.

    Reading ``paragraph.style`` resolves the id through python-docx's style
    table *per paragraph* — an O(#styles) walk repeated for every body
    paragraph of the document (profiled at ~0.5 s on a full booklet).  The
    style set is fixed before the TOC is filled, so one pass over the styles
    plus the paragraph's raw ``w:pStyle`` id answers the same question in
    constant time.

    The resolution mirrors ``paragraph.style`` exactly: a known paragraph
    style uses its own name; no style, an unknown id, or an id of another
    style type all resolve to the document's default paragraph style.
    ``tests/test_docx_run_styling.py`` asserts the resolver agrees with the
    public ``paragraph.style.name`` scan for every paragraph shape the build
    produces.
    """
    levels: dict[str, int] = {}
    paragraph_ids: set[str] = set()
    for style in document.styles:
        if style.type != WD_STYLE_TYPE.PARAGRAPH:
            continue
        paragraph_ids.add(style.style_id)
        match = _HEADING_STYLE_PATTERN.fullmatch(style.name or "")
        if match:
            levels[style.style_id] = int(match.group(1))
    default_match = _HEADING_STYLE_PATTERN.fullmatch(
        document.styles.default(WD_STYLE_TYPE.PARAGRAPH).name or ""
    )
    default_level = int(default_match.group(1)) if default_match else None

    def resolver(paragraph) -> int | None:
        raw_style_id = paragraph._p.style
        if raw_style_id in levels:
            return levels[raw_style_id]
        if raw_style_id is None or raw_style_id not in paragraph_ids:
            return default_level
        return None

    return resolver


def _toc_maximum_level(levels: str) -> int:
    """Deepest Word heading level the static TOC collects (``"1-2"`` -> 2).

    Shared by the TOC *decision* and the TOC *fill* so the two can never
    disagree about which headings a document's topic list will contain.
    """
    try:
        return int(str(levels).split("-")[-1])
    except (ValueError, AttributeError, IndexError):
        return 1


#: The heading offset of the *lecture* pipeline: its top level is ``##`` (the
#: raw material the fallback path renders starts at ``## متن پیاده‌سازی‌شده``),
#: so ``#`` and ``##`` both become Heading 1. The Free Office section uses the
#: plain-Markdown convention instead (``#`` is the top level), because there
#: the text was written by a user, not by the transcript engine.
PIPELINE_HEADING_OFFSET = -1
OFFICE_HEADING_OFFSET = 0


def _fill_static_toc(
    document,
    table,
    *,
    fonts: DocumentFonts,
    levels: str,
) -> list[dict[str, str | int]]:
    """Fill the TOC from actual bookmarked Heading paragraphs.

    Returns an empty list when no heading qualifies. That is a *layout*
    outcome, not a pagination failure: an empty topic list is dropped by
    :func:`_finish_static_toc`, and the document is still delivered. Raising
    here used to discard the whole booklet — and with it the transcript — for
    a document that simply had nothing to put on a TOC page.
    """
    maximum_level = _toc_maximum_level(levels)
    heading_level = _heading_level_resolver(document)
    entries: list[dict[str, str | int]] = []
    for paragraph in document.paragraphs:
        level = heading_level(paragraph)
        if level is None or level > maximum_level:
            continue
        bookmark = paragraph._p.find(qn("w:bookmarkStart"))
        if bookmark is None or not bookmark.get(qn("w:name")):
            # Unlinkable and therefore useless as a TOC row. Skipping it keeps
            # the document; a missing bookmark is never worth a lost booklet.
            logger.warning("Skipping a TOC heading without a usable internal bookmark")
            continue
        title = paragraph.text.strip()
        if not title:
            continue
        entries.append({"anchor": bookmark.get(qn("w:name")), "title": title, "level": level})
    if not entries:
        logger.info("No heading qualified for the static TOC; dropping the topic-list page")
        return entries

    for entry in entries:
        row = table.add_row()
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        title_cell = row.cells[0]
        title_paragraph = title_cell.paragraphs[0]
        _apply_paragraph_style(title_paragraph, document, f"TOC {entry['level']}")
        _set_paragraph_alignment(title_paragraph, None)
        title_paragraph.paragraph_format.space_before = Pt(0)
        title_paragraph.paragraph_format.space_after = Pt(0)
        title_paragraph.paragraph_format.line_spacing = 1.0
        title_paragraph.paragraph_format.left_indent = Cm(0.45 * (int(entry["level"]) - 1))
        _add_directional_hyperlink(
            title_paragraph,
            str(entry["title"]),
            str(entry["anchor"]),
            fonts=fonts,
            size=10.5,
        )
    return entries


def _save_document_payload(document) -> bytes:
    """Serialise the document exactly as python-docx wrote it.

    The whole-package font fallback rewrite is deliberately kept for the final
    payload only; it is layout-neutral and costs a full decompress/recompress.
    """
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _set_persian_theme_language(docx_bytes: bytes) -> bytes:
    """Set the existing themeFontLang bidi locale to Persian in settings.xml."""
    def transform(root) -> None:
        theme_language = root.find(qn("w:themeFontLang"))
        if theme_language is None:
            logger.warning("settings.xml has no themeFontLang element; locale not injected")
            return
        theme_language.set(qn("w:val"), "fa-IR")
        theme_language.set(qn("w:bidi"), "fa-IR")

    return _rewrite_docx_part(docx_bytes, "word/settings.xml", transform)


def _save_document_bytes(document, fonts: DocumentFonts) -> bytes:
    """Serialise with Persian locale metadata and font fallbacks applied."""
    payload = _save_document_payload(document)
    payload = _set_persian_theme_language(payload)
    return _inject_font_fallbacks(payload, fonts)



def _finish_static_toc(
    document,
    toc_table,
    entries: list[dict[str, str | int]],
    *,
    fonts: DocumentFonts,
) -> bytes:
    """Finish the document with a link-only static table of contents.

    TOC entries are internal hyperlinks to real Word bookmarks. The list is
    link-only because no office layout engine is required by this service; the
    footer page number remains a native ``PAGE`` field.
    """
    if toc_table is None:
        return _save_document_bytes(document, fonts)
    if not entries:
        _remove_static_toc(document, toc_table)
        return _save_document_bytes(document, fonts)
    return _save_document_bytes(document, fonts)



