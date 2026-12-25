"""Section-level layout (page frame, numbering, header/footer), document styles, package part rewriting and new documents.

Part of :mod:`gamas.docx_export`; import public names from there.
"""

from __future__ import annotations

import io
import logging
import zipfile
from docx import Document
from docx.document import Document as DocumentType
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from lxml import etree

from ..document.theme import THEME
from ._theme import (
    ACCENT,
    ACCENT_SOFT,
    CYAN_HEX,
    DEFINITION_STYLE,
    DOCX_ZIP_TIMESTAMP,
    DocumentFonts,
    DocumentMeta,
    DocxDesign,
    EXAMPLE_STYLE,
    HEADING_COLORS,
    HEADING_SIZES,
    HEADING_STYLES,
    MUTED,
    NOTE_STYLE,
    QUOTE_STYLE,
    SECTPR_AFTER_MARGINS,
    SECTPR_SUCCESSORS,
    SUBTITLE_STYLE,
    TABLE_TEXT_STYLE,
    TITLE_STYLE,
    WARNING_STYLE,
    xml_safe,
)
from ._rtl import (
    PPR_AFTER_BIDI,
    PPR_SUCCESSORS,
    _add_directional_text,
    _heading_fonts,
    _insert_ppr_child,
    _insert_rpr_child,
    _remove_ppr_child,
    _remove_rpr_child,
    _set_rpr_rtl,
    _style_run,
)

logger = logging.getLogger("gamas.docx_export")


# ---------------------------------------------------------------------------
# Section-level layout: page frame, page numbering, header and footer
# ---------------------------------------------------------------------------


def _insert_sectpr_child(sect_pr, element, successors: tuple[str, ...]) -> None:
    for tag in successors:
        found = sect_pr.find(qn(tag))
        if found is not None:
            found.addprevious(element)
            return
    # ``w:sectPr`` always contains page size/margins; appending is a last resort.
    sect_pr.append(element)


def apply_page_border(section, design: DocxDesign) -> bool:
    """Draw a page-wide frame with ``w:pgBorders`` in the section properties.

    The border is measured from the *page* edge (``w:offsetFrom="page"``), so
    it frames the page area rather than a text block, stays clear of the
    footer, and is inherited by every page of the section. Returns ``True``
    when a frame was written.
    """
    sect_pr = section._sectPr
    for found in sect_pr.findall(qn("w:pgBorders")):
        sect_pr.remove(found)
    if not design.page_border_enabled:
        return False
    borders = OxmlElement("w:pgBorders")
    borders.set(qn("w:offsetFrom"), "page")
    for edge in ("top", "left", "bottom", "right"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), design.border_style)
        element.set(qn("w:sz"), str(design.border_size))
        element.set(qn("w:space"), str(design.border_space))
        element.set(qn("w:color"), design.border_color)
        borders.append(element)
    _insert_sectpr_child(sect_pr, borders, SECTPR_AFTER_MARGINS)
    return True


def _set_section_page_numbering(section, *, start: int | None = None, fmt: str | None = None) -> None:
    """Write ``w:pgNumType`` so a section's numbering is explicit."""
    sect_pr = section._sectPr
    for found in sect_pr.findall(qn("w:pgNumType")):
        sect_pr.remove(found)
    if start is None and fmt is None:
        return
    element = OxmlElement("w:pgNumType")
    if fmt:
        element.set(qn("w:fmt"), fmt)
    if start is not None:
        element.set(qn("w:start"), str(start))
    _insert_sectpr_child(sect_pr, element, ("w:cols",) + SECTPR_SUCCESSORS)


def _set_section_rtl(section) -> None:
    """Mark the section as right-to-left (``w:bidi`` in ``w:sectPr``)."""
    sect_pr = section._sectPr
    for found in sect_pr.findall(qn("w:bidi")):
        sect_pr.remove(found)
    element = OxmlElement("w:bidi")
    element.set(qn("w:val"), "1")
    _insert_sectpr_child(sect_pr, element, ("w:rtlGutter", "w:docGrid") + SECTPR_SUCCESSORS)


def _configure_section(section) -> None:
    """A4 with comfortable Persian-document margins."""
    geometry = THEME.geometry
    section.page_width = Cm(geometry.page_width_cm)
    section.page_height = Cm(geometry.page_height_cm)
    section.top_margin = Cm(geometry.docx_margin_top_cm)
    section.bottom_margin = Cm(geometry.docx_margin_bottom_cm)
    section.left_margin = Cm(geometry.docx_margin_side_cm)
    section.right_margin = Cm(geometry.docx_margin_side_cm)
    section.header_distance = Cm(1.2)
    section.footer_distance = Cm(1.2)
    _set_section_rtl(section)
    _set_section_rtl_gutter(section)


def _set_section_rtl_gutter(section) -> None:
    """Put the binding gutter on the right (``w:rtlGutter`` in ``w:sectPr``).

    Paired with ``w:bidi``: a right-to-left section still reserves its gutter on
    the left unless this is set, which puts the binding edge on the wrong side of
    a printed booklet.
    """
    sect_pr = section._sectPr
    for found in sect_pr.findall(qn("w:rtlGutter")):
        sect_pr.remove(found)
    element = OxmlElement("w:rtlGutter")
    element.set(qn("w:val"), "1")
    _insert_sectpr_child(
        sect_pr, element, ("w:docGrid", "w:printerSettings", "w:sectPrChange")
    )


def _add_page_number_footer(section, *, fonts: DocumentFonts, design: DocxDesign) -> None:
    """A premium minimal footer: Gamas, a dot, and a real ``PAGE`` field.

    The page number is a Word field (``w:fldChar``/``w:instrText``), never a
    hardcoded integer, so it stays correct when pagination changes. The field
    renders as the reader's locale digits (Persian in a Persian Word UI).
    """
    footer = section.footer
    footer.is_linked_to_previous = False
    paragraph = footer.paragraphs[0]
    for run in list(paragraph.runs):
        run._r.getparent().remove(run._r)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(3)
    paragraph.paragraph_format.space_after = Pt(0)
    if design.footer_brand:
        _add_directional_text(
            paragraph, "GAMAS", fonts=_heading_fonts(fonts), size=8.5,
            bold=True, color=ACCENT_SOFT,
        )
        _add_directional_text(paragraph, "  ·  ", fonts=fonts, size=8.5, color=MUTED)
    _add_directional_text(paragraph, "صفحهٔ ", fonts=fonts, size=8.5, color=MUTED)
    _add_field(paragraph, "PAGE", fonts=fonts, size=8.5, color=MUTED)
    p_pr = paragraph._p.get_or_add_pPr()
    _remove_ppr_child(p_pr, "w:pBdr")
    borders = OxmlElement("w:pBdr")
    top = OxmlElement("w:top")
    top.set(qn("w:val"), "single")
    top.set(qn("w:sz"), "4")
    top.set(qn("w:space"), "4")
    top.set(qn("w:color"), CYAN_HEX)
    borders.append(top)
    _insert_ppr_child(p_pr, borders, ("w:shd",) + PPR_SUCCESSORS)


def _add_field(paragraph, instruction: str, *, fonts: DocumentFonts, size: float,
               color: RGBColor | None = None, placeholder: str = "") -> None:
    """Append a Word field, used for the live footer page number."""
    run = paragraph.add_run()
    _style_run(run, font=fonts.body, size=size, color=color)
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instruction_element = OxmlElement("w:instrText")
    instruction_element.set(qn("xml:space"), "preserve")
    instruction_element.text = f" {instruction} "
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instruction_element)
    if placeholder:
        separate = OxmlElement("w:fldChar")
        separate.set(qn("w:fldCharType"), "separate")
        run._r.append(separate)
        text = OxmlElement("w:t")
        text.set(qn("xml:space"), "preserve")
        text.text = placeholder
        run._r.append(text)
    run._r.append(end)


def _add_document_header(section, *, fonts: DocumentFonts, title: str) -> None:
    """A minimal running header: the brand, then the booklet's own title.

    Deliberately one line. A running header should orient the reader, not
    compete with the chapter banner below it; the cyan hairline is the only
    decoration.
    """
    header = section.header
    header.is_linked_to_previous = False
    paragraph = header.paragraphs[0]
    for run in list(paragraph.runs):
        run._r.getparent().remove(run._r)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_after = Pt(2)
    _add_directional_text(
        paragraph, "GAMAS", fonts=_heading_fonts(fonts), size=8.4,
        bold=True, color=ACCENT_SOFT,
    )
    _add_directional_text(paragraph, "  ·  ", fonts=fonts, size=8.4, color=MUTED)
    _add_directional_text(paragraph, xml_safe(title), fonts=fonts, size=8.4, color=MUTED)
    p_pr = paragraph._p.get_or_add_pPr()
    _remove_ppr_child(p_pr, "w:pBdr")
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "4")
    bottom.set(qn("w:space"), "2")
    bottom.set(qn("w:color"), CYAN_HEX)
    borders.append(bottom)
    _insert_ppr_child(p_pr, borders, ("w:shd",) + PPR_SUCCESSORS)


def _configure_header_footer_styles(document) -> None:
    """Mark the ``Header``/``Footer`` styles RTL.

    Both parts are centred, so the paragraph mark-up is enough on its own, but
    the styles carry a left-to-right tab set: any future header content that
    uses a tab (a date on one side, the title on the other) would land mirrored
    unless the style itself is RTL.
    """
    for name in ("Header", "Footer"):
        try:
            style = document.styles[name]
        except KeyError:  # pragma: no cover - the default template has both
            continue
        _style_direction(style)


# ---------------------------------------------------------------------------
# Styles
# ---------------------------------------------------------------------------


def _style_complex_face(style, fonts: DocumentFonts, *, size: float | None = None,
                        color: RGBColor | None = None) -> None:
    """Fill the complex-script (Persian) slots of a *style* definition.

    Document body runs set their own ``w:cs`` font, but style definitions need
    it too: Word derives table-of-contents entries and any unstyled text from
    the style, and a style with only ``w:ascii`` renders Persian with Word's
    arbitrary substitution.
    """
    r_pr = style.element.get_or_add_rPr()
    r_fonts = r_pr.get_or_add_rFonts()
    r_fonts.set(qn("w:cs"), fonts.body)
    r_fonts.set(qn("w:ascii"), fonts.latin)
    r_fonts.set(qn("w:hAnsi"), fonts.latin)
    lang = r_pr.find(qn("w:lang"))
    if lang is None:
        lang = OxmlElement("w:lang")
        _insert_rpr_child(r_pr, lang, "w:lang")
    lang.set(qn("w:val"), "fa-IR")
    lang.set(qn("w:bidi"), "fa-IR")
    if size is not None:
        sz = r_pr.find(qn("w:sz"))
        _remove_rpr_child(r_pr, "w:szCs")
        sz_cs = OxmlElement("w:szCs")
        sz_cs.set(qn("w:val"), str(int(size * 2)))
        if sz is not None:
            sz.addnext(sz_cs)
        else:
            r_pr.append(sz_cs)
    if color is not None:
        col = r_pr.find(qn("w:color"))
        if col is not None:
            col.set(qn("w:val"), f"{color}")


def _style_direction(style, *, rtl: bool = True) -> None:
    """Mark a *style definition* itself as RTL (``w:bidi`` + ``w:rtl``).

    Direction on a paragraph/run is not enough: Word derives the direction of
    style-generated content from the style, not from the runs it copied. The
    application's static TOC rows also rely on the ``TOC 1``/``TOC 2`` styles,
    so those styles must be RTL even though their text is explicitly written
    by :func:`_add_directional_text`.
    """
    p_pr = style.element.get_or_add_pPr()
    for found in p_pr.findall(qn("w:bidi")):
        p_pr.remove(found)
    bidi = OxmlElement("w:bidi")
    if not rtl:
        bidi.set(qn("w:val"), "0")
    _insert_ppr_child(p_pr, bidi, PPR_AFTER_BIDI)
    _set_rpr_rtl(style.element.get_or_add_rPr(), rtl=rtl)


def _set_style_alignment(style, align=None) -> None:
    """Set style alignment; RTL start alignment is absence of ``w:jc``."""
    p_pr = style.element.get_or_add_pPr()
    for found in p_pr.findall(qn("w:jc")):
        p_pr.remove(found)
    if align in (None, WD_ALIGN_PARAGRAPH.RIGHT):
        return
    style.paragraph_format.alignment = align


def _configure_document_defaults(document, fonts: DocumentFonts) -> None:
    """Make the document's own defaults a Persian, right-to-left context.

    ``w:docDefaults`` is what a reader gets for a paragraph or run that no style
    and no direct formatting covers -- and what Word falls back to when it
    synthesises content. Without ``w:bidi``/``w:rtl`` here the document declares
    itself left-to-right, so the table of contents, a newly typed paragraph and
    any pasted text all arrive LTR no matter how the body is marked up.
    """
    doc_defaults = document.styles.element.find(qn("w:docDefaults"))
    if doc_defaults is None:  # pragma: no cover - the default template has one
        return
    p_pr_default = doc_defaults.find(qn("w:pPrDefault"))
    if p_pr_default is not None:
        p_pr = p_pr_default.find(qn("w:pPr"))
        if p_pr is None:
            p_pr = OxmlElement("w:pPr")
            p_pr_default.insert(0, p_pr)
        for found in p_pr.findall(qn("w:bidi")):
            p_pr.remove(found)
        _insert_ppr_child(p_pr, OxmlElement("w:bidi"), PPR_AFTER_BIDI)
        # RTL start is the schema default: do not write ``w:jc=right``.
        for found in p_pr.findall(qn("w:jc")):
            p_pr.remove(found)
    r_pr_default = doc_defaults.find(qn("w:rPrDefault"))
    if r_pr_default is not None:
        r_pr = r_pr_default.find(qn("w:rPr"))
        if r_pr is None:
            r_pr = OxmlElement("w:rPr")
            r_pr_default.insert(0, r_pr)
        r_fonts = r_pr.find(qn("w:rFonts"))
        if r_fonts is None:
            r_fonts = OxmlElement("w:rFonts")
            _insert_rpr_child(r_pr, r_fonts, "w:rFonts")
        r_fonts.set(qn("w:cs"), fonts.body)
        r_fonts.set(qn("w:ascii"), fonts.latin)
        r_fonts.set(qn("w:hAnsi"), fonts.latin)
        # The complex-script language decides which spelling rules and which
        # font Word picks for Persian; the template's inherited ``ar-SA`` is
        # Arabic and would shape Persian text with the wrong locale.
        lang = r_pr.find(qn("w:lang"))
        if lang is None:
            lang = OxmlElement("w:lang")
            _insert_rpr_child(r_pr, lang, "w:lang")
        lang.set(qn("w:val"), "fa-IR")
        lang.set(qn("w:bidi"), "fa-IR")
        _set_rpr_rtl(r_pr, rtl=True)


def _ensure_paragraph_style(document, name: str, base: str = "Normal"):
    """Return a paragraph style, creating it when the template lacks it."""
    try:
        return document.styles[name]
    except KeyError:
        style = document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        try:
            style.base_style = document.styles[base]
        except KeyError:  # pragma: no cover - defensive
            pass
        style.quick_style = True
        return style


def _configure_styles(document, fonts: DocumentFonts) -> None:
    """Define the document's real Word styles (headings included)."""
    _configure_document_defaults(document, fonts)
    normal = document.styles["Normal"]
    normal.font.name = fonts.latin
    normal.font.size = Pt(11)
    _style_complex_face(normal, fonts, size=11)
    _style_direction(normal)
    _set_style_alignment(normal)
    normal.paragraph_format.space_after = Pt(10)
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.widow_control = True

    # Real heading styles power Word's Navigation Pane and outline, and provide
    # the actual bookmarks used to build the application's static TOC.
    heading_specs = (
        (HEADING_STYLES[1], fonts.heading, HEADING_SIZES[1], 14, 6, HEADING_COLORS[1]),
        (HEADING_STYLES[2], fonts.heading, HEADING_SIZES[2], 10, 4, HEADING_COLORS[2]),
        (HEADING_STYLES[3], fonts.heading, HEADING_SIZES[3], 8, 3, HEADING_COLORS[3]),
    )
    for name, face, size, before, after, heading_color in heading_specs:
        style = document.styles[name]
        style.font.name = fonts.latin
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = heading_color
        _style_complex_face(style, DocumentFonts(face, face, fonts.latin, fonts.fallback), size=size)
        _style_direction(style)
        _set_style_alignment(style)
        paragraph_format = style.paragraph_format
        paragraph_format.space_before = Pt(before)
        paragraph_format.space_after = Pt(after)
        paragraph_format.keep_with_next = True
        paragraph_format.keep_together = True
        paragraph_format.line_spacing = 1.1

    for name, size, before, after, color in (
        (TITLE_STYLE, 26, 0, 10, ACCENT),
        (SUBTITLE_STYLE, 13, 0, 12, MUTED),
    ):
        style = document.styles[name]
        style.font.name = fonts.latin
        style.font.size = Pt(size)
        style.font.bold = name == TITLE_STYLE
        style.font.color.rgb = color
        _style_complex_face(style, fonts, size=size)
        _style_direction(style)
        _set_style_alignment(style)
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.line_spacing = 1.1

    body_like = (
        (DEFINITION_STYLE, 11, 4, 4),
        (EXAMPLE_STYLE, 11, 4, 4),
        (NOTE_STYLE, 11, 6, 6),
        (WARNING_STYLE, 11, 6, 6),
        (TABLE_TEXT_STYLE, 10.5, 0, 0),
    )
    for name, size, before, after in body_like:
        style = _ensure_paragraph_style(document, name)
        style.font.name = fonts.latin
        style.font.size = Pt(size)
        style.font.bold = False
        _style_complex_face(style, fonts, size=size)
        _style_direction(style)
        _set_style_alignment(style)
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.line_spacing = 1.5
        style.paragraph_format.widow_control = True

    quote = _ensure_paragraph_style(document, QUOTE_STYLE)
    quote.font.name = fonts.latin
    quote.font.size = Pt(11.5)
    quote.font.italic = False
    _style_complex_face(quote, fonts, size=11.5)
    _style_direction(quote)
    _set_style_alignment(quote)
    quote.paragraph_format.space_before = Pt(6)
    quote.paragraph_format.space_after = Pt(6)
    quote.paragraph_format.line_spacing = 1.2

    toc_heading = _ensure_paragraph_style(document, "TOC Heading", base="Normal")
    toc_heading.font.name = fonts.latin
    toc_heading.font.size = Pt(16)
    toc_heading.font.bold = True
    toc_heading.font.color.rgb = ACCENT
    _style_complex_face(toc_heading, fonts, size=16)
    _style_direction(toc_heading)
    _set_style_alignment(toc_heading)
    toc_heading.paragraph_format.space_before = Pt(0)
    toc_heading.paragraph_format.space_after = Pt(12)

    _configure_toc_entry_styles(document, fonts)


#: Custom paragraph styles used by the application's static TOC rows. They are
#: absent from python-docx's default template, so define their RTL properties
#: explicitly rather than relying on Word's generated/default styles.
TOC_ENTRY_STYLES = ("TOC 1", "TOC 2", "TOC 3")


def _configure_toc_entry_styles(document, fonts: DocumentFonts) -> None:
    """Define RTL ``TOC 1``/``TOC 2``/``TOC 3`` styles for static TOC rows."""
    for level, name in enumerate(TOC_ENTRY_STYLES, start=1):
        style = _ensure_paragraph_style(document, name)
        style.font.name = fonts.latin
        style.font.size = Pt(11)
        style.font.bold = False
        _style_complex_face(style, fonts, size=11)
        _style_direction(style)
        # Logical RTL start alignment is represented by the absent jc. Use
        # left_indent because OOXML counts that indent from an RTL paragraph's
        # visual right margin.
        paragraph_format = style.paragraph_format
        _set_style_alignment(style)
        paragraph_format.space_before = Pt(4 if level == 1 else 0)
        paragraph_format.space_after = Pt(0)
        paragraph_format.line_spacing = 1.15
        paragraph_format.left_indent = Cm(0.5 * (level - 1))


def _rewrite_docx_part(docx_bytes: bytes, part_name: str, transform) -> bytes:
    """Apply ``transform`` to one existing XML part of a saved package.

    The font-fallback post-save tweak uses the same
    "read the package, edit one part, write it back" step. A missing part and
    any error leave the document byte-identical: these are refinements, and no
    refinement is allowed to cost a user the file.
    """
    try:
        buffer = io.BytesIO(docx_bytes)
        with zipfile.ZipFile(buffer) as archive:
            # The original ``ZipInfo`` is carried through, so every member keeps
            # its own compression type and modification time. Re-creating the
            # entries from bare names would stamp the package with the wall
            # clock and make two runs over the same content differ byte-for-byte.
            members = {info.filename: (info, archive.read(info.filename)) for info in archive.infolist()}
        if part_name not in members:
            return docx_bytes
        root = etree.fromstring(members[part_name][1])
        transform(root)
        members[part_name] = (
            members[part_name][0],
            etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True),
        )
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for info, payload in members.values():
                info.date_time = DOCX_ZIP_TIMESTAMP
                archive.writestr(info, payload)
        return out.getvalue()
    except Exception:
        logger.debug("Rewriting %s failed", part_name, exc_info=True)
        return docx_bytes


def _inject_font_fallbacks(docx_bytes: bytes, fonts: DocumentFonts) -> bytes:
    """Declare w:altName fallbacks for every used font in word/fontTable.xml.

    Readers without e.g. Vazirmatn installed substitute the configured
    fallback (usually Tahoma, which ships everywhere) instead of picking an
    arbitrary system font. This is metadata only — it never changes layout
    when the primary font is present and no fonts are embedded in the file.
    """
    def transform(root) -> None:
        fonts_by_name = {el.get(qn("w:name")): el for el in root.findall(qn("w:font"))}
        wanted = [(fonts.body, fonts.fallback), (fonts.heading, fonts.fallback), (fonts.latin, fonts.fallback)]
        for name, fallback in wanted:
            if not name or not fallback or name == fallback:
                continue
            element = fonts_by_name.get(name)
            if element is None:
                element = etree.SubElement(root, qn("w:font"))
                element.set(qn("w:name"), name)
                fonts_by_name[name] = element
                etree.SubElement(element, qn("w:family")).set(qn("w:val"), "auto")
                etree.SubElement(element, qn("w:pitch")).set(qn("w:val"), "variable")
            for found in element.findall(qn("w:altName")):
                element.remove(found)
            alt = etree.SubElement(element, qn("w:altName"))
            alt.set(qn("w:val"), fallback)

    return _rewrite_docx_part(docx_bytes, "word/fontTable.xml", transform)


def _new_document(meta: DocumentMeta, title: str) -> DocumentType:
    document = Document()
    document.core_properties.title = xml_safe(title)
    document.core_properties.author = "Gamas"
    # Submission references are operational identifiers, not booklet metadata.
    document.core_properties.comments = ""
    return document


