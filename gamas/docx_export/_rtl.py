"""Low-level RTL helpers: paragraph/run properties, direction runs, shading and borders.

Part of :mod:`gamas.docx_export`; import public names from there.
"""

from __future__ import annotations

from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from ..bidi import TextRun, is_rtl_dominant, split_direction_runs
from ..document.rtl import parse_emphasis_spans, strip_emphasis_markers
from ..document.theme import THEME
from ._theme import DEFAULT_FONT_CONFIG, DocumentFonts, _PALETTE, _apply_paragraph_style, _rgb, xml_safe


# ---------------------------------------------------------------------------
# Low-level RTL helpers
# ---------------------------------------------------------------------------


def _enable_bidi(paragraph, *, rtl: bool = True) -> None:
    """Set the paragraph's base direction (``w:bidi``).

    ``rtl=False`` removes an existing ``w:bidi`` instead of writing one: a
    paragraph with no strong RTL character is left to Word's default
    left-to-right base direction. Forcing Persian onto a Latin-only line (a
    formula, a URL list) misresolves its neutral characters and its paragraph
    mark while adding nothing, because every run already carries its own
    direction (``w:rtl``).
    """
    p_pr = paragraph._p.get_or_add_pPr()
    existing = p_pr.find(qn("w:bidi"))
    if not rtl:
        if existing is not None:
            p_pr.remove(existing)
        return
    if existing is None:
        _insert_ppr_child(p_pr, OxmlElement("w:bidi"), PPR_AFTER_BIDI)
        existing = p_pr.find(qn("w:bidi"))
    existing.set(qn("w:val"), "1")


def _set_paragraph_mark_direction(paragraph, *, rtl: bool) -> None:
    """Set the *paragraph mark's* own direction (``w:pPr/w:rPr/w:rtl``).

    The mark is a real run as far as Word is concerned: it decides the base
    direction of an empty paragraph, where the caret sits in an empty line, and
    which side a trailing space hangs on. A document whose marks stay LTR looks
    RTL while you read it but behaves LTR while you type into it, and a shaded
    empty spacer paragraph inherits the wrong gutter side.
    """
    p_pr = paragraph._p.get_or_add_pPr()
    r_pr = p_pr.find(qn("w:rPr"))
    if r_pr is None:
        # ``w:rPr`` is the last child of ``w:pPr`` except for ``w:sectPr``.
        r_pr = OxmlElement("w:rPr")
        _insert_ppr_child(p_pr, r_pr, ("w:sectPr", "w:pPrChange"))
        r_pr = p_pr.find(qn("w:rPr"))
    _set_rpr_rtl(r_pr, rtl=rtl)


def _shade_paragraph(paragraph, fill: str) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    _remove_ppr_child(p_pr, "w:shd")
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), fill)
    _insert_ppr_child(
        p_pr, shd, ("w:tabs",) + PPR_SUCCESSORS
    )


def _paragraph_borders(paragraph, color: str, *, size: str = "6") -> None:
    """Draw a full box border around a paragraph (callout/summary boxes)."""
    _paragraph_border_edges(paragraph, color, size=size, edges=("top", "left", "bottom", "right"))


def _paragraph_border_edges(
    paragraph, color: str, *, size: str = "6", edges: tuple[str, ...]
) -> None:
    """Draw the requested edges of a paragraph box.

    Used for the *continuous* boxes (key points, summary lists): only the first
    line carries the top edge and only the last one the bottom edge, so a run
    of shaded lines reads as one box instead of a stack of framed rows.
    """
    p_pr = paragraph._p.get_or_add_pPr()
    _remove_ppr_child(p_pr, "w:pBdr")
    borders = OxmlElement("w:pBdr")
    for edge in edges:
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), size)
        element.set(qn("w:space"), "4")
        element.set(qn("w:color"), color)
        borders.append(element)
    _insert_ppr_child(p_pr, borders, ("w:shd",) + PPR_SUCCESSORS)


def _keep_lines(paragraph) -> None:
    """Keep an important block (callout, definition, box) on one page."""
    p_pr = paragraph._p.get_or_add_pPr()
    _remove_ppr_child(p_pr, "w:keepLines")
    _insert_ppr_child(p_pr, OxmlElement("w:keepLines"), PPR_SUCCESSORS)


#: Children that must follow ``w:bidi`` inside ``w:pPr``. Distinct from
#: :data:`PPR_SUCCESSORS`, which lists what follows the *early* properties
#: (``w:keepNext``/``w:shd``/``w:pBdr``): ``w:bidi`` sits after all of those, so
#: inserting it before ``w:pBdr`` produces an out-of-sequence ``w:pPr`` that Word
#: reports as needing repair.
PPR_AFTER_BIDI = (
    "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing",
    "w:mirrorIndents", "w:suppressOverlap", "w:jc", "w:textDirection",
    "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle",
    "w:rPr", "w:sectPr", "w:pPrChange",
)

#: Children that must follow ``w:jc`` inside ``w:pPr`` (CT_PPrBase order).
#: ``w:jc`` sits after ``w:spacing``/``w:ind`` and before ``w:textDirection``, so
#: a right alignment written with :data:`PPR_AFTER_BIDI` as its successor list
#: would be placed *before* the spacing it must follow.
PPR_AFTER_JC = (
    "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl",
    "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange",
)


def _insert_ppr_child(p_pr, element, successors: tuple[str, ...]) -> None:
    """Insert a pPr child before its first successor (OOXML is order-sensitive)."""
    for tag in successors:
        found = p_pr.find(qn(tag))
        if found is not None:
            found.addprevious(element)
            return
    p_pr.append(element)


#: Elements that must follow ``w:keepNext``/``w:keepLines`` inside ``w:pPr``
#: (CT_PPrBase order). OOXML is order-sensitive and Word rejects a document
#: whose paragraph properties are out of sequence.
PPR_SUCCESSORS = (
    "w:pageBreakBefore", "w:framePr", "w:widowControl", "w:numPr",
    "w:suppressLineNumbers", "w:pBdr", "w:shd", "w:tabs", "w:suppressAutoHyphens",
    "w:kinsoku", "w:wordWrap", "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE",
    "w:autoSpaceDN", "w:bidi", "w:adjustRightInd", "w:snapToGrid", "w:spacing",
    "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap",
    "w:jc", "w:textDirection", "w:textAlignment", "w:textboxTightWrap",
    "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr",
)


def _keep_with_next(paragraph, *, keep_lines: bool = True) -> None:
    """Stop Word from leaving a heading (or its first line) alone at a page foot."""
    p_pr = paragraph._p.get_or_add_pPr()
    _remove_ppr_child(p_pr, "w:keepNext")
    _insert_ppr_child(
        p_pr, OxmlElement("w:keepNext"), ("w:keepLines",) + PPR_SUCCESSORS
    )
    if keep_lines:
        _remove_ppr_child(p_pr, "w:keepLines")
        _insert_ppr_child(p_pr, OxmlElement("w:keepLines"), PPR_SUCCESSORS)


def _repeat_table_header(row) -> None:
    """Mark a table row as a header that repeats on every page.

    Without ``w:tblHeader`` a table split across pages loses its column
    headings on the second and later pages, which makes wide Persian tables
    unreadable.
    """
    tr_pr = row._tr.get_or_add_trPr()
    for found in tr_pr.findall(qn("w:tblHeader")):
        tr_pr.remove(found)
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    tr_pr.append(header)
    cant_split = OxmlElement("w:cantSplit")
    tr_pr.insert(0, cant_split)


def _remove_ppr_child(p_pr, tag: str) -> None:
    for found in p_pr.findall(qn(tag)):
        p_pr.remove(found)


def _remove_rpr_child(r_pr, tag: str) -> None:
    for found in r_pr.findall(qn(tag)):
        r_pr.remove(found)


#: ``w:rPr`` child order (CT_RPr). ``w:rtl`` and ``w:szCs`` are order-sensitive:
#: appending them past ``w:lang``/``w:cs`` produces a file Word reports as
#: needing repair, and it silently drops the complex-script size.
RPR_ORDER = (
    "w:rStyle", "w:rFonts", "w:b", "w:bCs", "w:i", "w:iCs", "w:caps", "w:smallCaps",
    "w:strike", "w:dstrike", "w:outline", "w:shadow", "w:emboss", "w:imprint",
    "w:noProof", "w:snapToGrid", "w:vanish", "w:webHidden", "w:color", "w:spacing",
    "w:w", "w:kern", "w:position", "w:sz", "w:szCs", "w:highlight", "w:u", "w:effect",
    "w:bdr", "w:shd", "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang",
    "w:eastAsianLayout", "w:specVanish", "w:oMath",
)


def _insert_rpr_child(r_pr, element, tag: str) -> None:
    """Insert an ``w:rPr`` child at its schema position (OOXML is order-sensitive)."""
    try:
        position = RPR_ORDER.index(tag)
    except ValueError:  # pragma: no cover - defensive
        r_pr.append(element)
        return
    for successor in RPR_ORDER[position + 1:]:
        found = r_pr.find(qn(successor))
        if found is not None:
            found.addprevious(element)
            return
    r_pr.append(element)


def _set_rpr_rtl(r_pr, *, rtl: bool) -> None:
    """Set or clear ``w:rtl`` on a run-properties element (schema-ordered)."""
    for found in r_pr.findall(qn("w:rtl")):
        r_pr.remove(found)
    element = OxmlElement("w:rtl")
    if not rtl:
        element.set(qn("w:val"), "0")
    _insert_rpr_child(r_pr, element, "w:rtl")


def _style_fresh_run(
    element,
    *,
    font: str,
    size: float,
    bold: bool,
    color: RGBColor | None,
    italic: bool,
    rtl: bool,
) -> None:
    """Write ``w:rPr`` for a brand-new run with a single pass over the tree.

    This is the hot path of the document build: a booklet styles thousands of
    runs, and going through the generic python-docx property setters costs
    several schema-order child scans *per property* (profiled at roughly half
    of the whole build).  A fresh ``w:r`` carries no ``w:rPr``, so the final
    element order is fixed and can be written directly:

    ``rFonts, b, [bCs], i, [color], sz, [szCs], [u], rtl``

    The output is byte-identical to the setter-based path (see
    ``_style_run``); ``tests/test_docx_run_styling.py`` asserts the two paths
    produce the same XML for every combination of direction, weight, style,
    colour and font role.  Runs that already carry ``w:rPr`` never reach here.
    """
    r_pr = element.get_or_add_rPr()
    r_fonts = OxmlElement("w:rFonts")
    r_fonts.set(qn("w:ascii"), font)
    r_fonts.set(qn("w:hAnsi"), font)
    # Complex-script face: always for RTL runs (this is what renders Persian);
    # for LTR runs only when the face differs from the configured Latin default,
    # so Latin readers fall back to a sane face without any text reversing.
    if rtl or font != DEFAULT_FONT_CONFIG["latin"]:
        r_fonts.set(qn("w:cs"), font)
    r_pr.append(r_fonts)

    b = OxmlElement("w:b")
    if not bold:
        b.set(qn("w:val"), "0")
    r_pr.append(b)
    if rtl and bold:
        b_cs = OxmlElement("w:bCs")
        b_cs.set(qn("w:val"), "1")
        r_pr.append(b_cs)

    i = OxmlElement("w:i")
    if not italic:
        i.set(qn("w:val"), "0")
    r_pr.append(i)

    if color is not None:
        color_element = OxmlElement("w:color")
        color_element.set(qn("w:val"), str(color))
        r_pr.append(color_element)

    half_points = str(int(size * 2))
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), half_points)
    r_pr.append(sz)
    if rtl:
        sz_cs = OxmlElement("w:szCs")
        sz_cs.set(qn("w:val"), half_points)
        r_pr.append(sz_cs)

    direction = OxmlElement("w:rtl")
    if not rtl:
        direction.set(qn("w:val"), "0")
    r_pr.append(direction)
    language = OxmlElement("w:lang")
    language.set(qn("w:val"), "fa-IR" if rtl else "en-US")
    if rtl:
        language.set(qn("w:bidi"), "fa-IR")
    r_pr.append(language)


def _style_run(
    run,
    *,
    font: str,
    size: float,
    bold: bool = False,
    color: RGBColor | None = None,
    italic: bool = False,
    rtl: bool = True,
) -> None:
    """Style one run with the correct direction and font slots.

    ``rtl=True`` sets ``w:rtl`` (complex-script formatting, ECMA-376 §17.3.2.30)
    and fills the ``w:cs`` font slot; ``rtl=False`` explicitly marks the run
    LTR (``w:rtl w:val="0"``) so embedded English keeps Latin rendering, and
    fills the ``w:ascii``/``w:hAnsi`` slots instead.

    A run the caller just created has no ``w:rPr`` yet, so the fixed-order
    fast path in :func:`_style_fresh_run` writes it directly (same bytes, far
    fewer tree scans).  If a run already carries run properties — nothing in
    the build does this today, but a future caller might — the generic
    setter-based path below keeps its semantics unchanged.
    """
    if run._r.find(qn("w:rPr")) is None:
        _style_fresh_run(
            run._r, font=font, size=size, bold=bold, color=color,
            italic=italic, rtl=rtl,
        )
        return
    run.font.name = font  # w:ascii + w:hAnsi
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.rtl = rtl
    if color is not None:
        run.font.color.rgb = color
    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.get_or_add_rFonts()
    if rtl:
        # Complex-script face/weight/size: this is what actually renders Persian.
        r_fonts.set(qn("w:cs"), font)
        sz = r_pr.find(qn("w:sz"))
        _remove_rpr_child(r_pr, "w:szCs")
        sz_cs = OxmlElement("w:szCs")
        sz_cs.set(qn("w:val"), str(int(size * 2)))
        if sz is not None:
            sz.addnext(sz_cs)
        else:
            r_pr.append(sz_cs)
        if bold:
            _remove_rpr_child(r_pr, "w:bCs")
            b_cs = OxmlElement("w:bCs")
            b_cs.set(qn("w:val"), "1")
            b = r_pr.find(qn("w:b"))
            if b is not None:
                b.addnext(b_cs)
            else:
                r_pr.append(b_cs)
    else:
        # A declared Persian fallback keeps Latin readers on a sane face when
        # the configured Latin font is missing, without ever reversing text.
        if font != DEFAULT_FONT_CONFIG["latin"]:
            r_fonts.set(qn("w:cs"), font)
    r_pr = run._r.get_or_add_rPr()
    lang = r_pr.find(qn("w:lang"))
    if lang is None:
        lang = OxmlElement("w:lang")
        _insert_rpr_child(r_pr, lang, "w:lang")
    lang.set(qn("w:val"), "fa-IR" if rtl else "en-US")
    if rtl:
        lang.set(qn("w:bidi"), "fa-IR")
    else:
        lang.attrib.pop(qn("w:bidi"), None)


def _shade_run(run: Run, fill_hex: str) -> None:
    """Apply subtle background highlight shading (``w:shd``) to one Word run."""
    r_pr = run._r.get_or_add_rPr()
    shd = r_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        _insert_rpr_child(r_pr, shd, "w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)


def _add_directional_text(paragraph, text: str, *, fonts: DocumentFonts, size: float,
                          bold: bool = False, color: RGBColor | None = None,
                          italic: bool = False, rtl_bold: bool | None = None) -> None:
    """Append ``text`` to ``paragraph`` as one run per direction segment.

    This is the single funnel for every run in a document body, so the text is
    passed through :func:`xml_safe` here (XML-illegal characters removed,
    Persian letter variants folded) and inline ``**...**`` emphasis spans are
    parsed into bold + highlight runs. Doing it here rather than in each caller
    means a block added by a new code path cannot reintroduce mixed alphabets,
    raw ``**`` markers, or characters Word would reject.
    """
    text = xml_safe(text)
    if not text:
        return
    plain_for_dir = strip_emphasis_markers(text)
    if not plain_for_dir:
        return
    # The paragraph's base direction follows the runs it is given, because a
    # paragraph can be created empty and filled later (the cover title block):
    # any strong RTL character makes the whole paragraph RTL, while a
    # Latin-only line keeps Word's left-to-right default.
    if is_rtl_dominant(plain_for_dir):
        _enable_bidi(paragraph, rtl=True)
        _set_paragraph_mark_direction(paragraph, rtl=True)

    highlight_hex = THEME.ooxml(_PALETTE.highlight)
    emphasis_navy = _rgb(_PALETTE.navy_900)

    for chunk, is_emphasized in parse_emphasis_spans(text):
        runs: list[TextRun] = split_direction_runs(chunk)
        for run in runs:
            styled = paragraph.add_run(run.text)
            run_bold = True if is_emphasized else bold
            run_rtl_bold = True if is_emphasized else (bold if rtl_bold is None else rtl_bold)
            # Keep custom high-contrast text colors (e.g. white on navy banner);
            # otherwise deepen emphasized runs to primary navy + highlight fill.
            run_color = color
            if is_emphasized and not bold and color is None:
                run_color = emphasis_navy
            if run.rtl:
                _style_run(
                    styled,
                    font=fonts.body,
                    size=size,
                    bold=run_rtl_bold,
                    color=run_color,
                    italic=italic,
                    rtl=True,
                )
            else:
                _style_run(
                    styled,
                    font=fonts.latin,
                    size=size,
                    bold=run_bold,
                    color=run_color,
                    italic=italic,
                    rtl=False,
                )
            if is_emphasized and not bold:
                _shade_run(styled, highlight_hex)


def _heading_fonts(fonts: DocumentFonts) -> DocumentFonts:
    """Body/heading roles swapped for the heading face."""
    return DocumentFonts(
        body=fonts.heading, heading=fonts.heading, latin=fonts.latin, fallback=fonts.fallback
    )


def _add_page_break(container):
    """Start a new page (a break, not a section break).

    Returns the break paragraph so a caller that may have to undo the break
    (an unwanted table-of-contents page) can remove exactly that element.
    """
    paragraph = container.add_paragraph()
    # A structural paragraph is still a paragraph of a Persian document. Its
    # RTL start alignment comes from bidi context, not a right-valued jc.
    _set_paragraph_alignment(paragraph, None)
    paragraph.add_run().add_break(WD_BREAK.PAGE)
    return paragraph


def _set_paragraph_alignment(paragraph, align) -> None:
    """Apply Word alignment without the RTL ``right``/physical-left trap.

    In a bidi paragraph, ``w:jc=right`` is a logical value and Word desktop can
    resolve it to the physical left margin. RTL start alignment is represented
    by omitting ``w:jc``; center and justification remain explicit.
    """
    p_pr = paragraph._p.get_or_add_pPr()
    for found in p_pr.findall(qn("w:jc")):
        p_pr.remove(found)
    if align in (None, WD_ALIGN_PARAGRAPH.RIGHT):
        return
    if align == WD_ALIGN_PARAGRAPH.JUSTIFY:
        value = "both"
    elif align == WD_ALIGN_PARAGRAPH.LEFT:
        value = "left"
    else:
        value = "center"
    element = OxmlElement("w:jc")
    element.set(qn("w:val"), value)
    _insert_ppr_child(p_pr, element, PPR_AFTER_JC)


def _add_rtl_paragraph(
    container,
    text: str = "",
    *,
    fonts: DocumentFonts,
    size: float = 11,
    bold: bool = False,
    color: RGBColor | None = None,
    italic: bool = False,
    align=WD_ALIGN_PARAGRAPH.JUSTIFY,
    space_after: float = 10,
    space_before: float = 0,
    line_spacing: float = 1.5,
    style: str | None = None,
) -> Paragraph:
    paragraph = container.add_paragraph()
    if style:
        _apply_paragraph_style(paragraph, container, style)
    return _fill_paragraph(
        paragraph,
        text,
        fonts=fonts,
        size=size,
        bold=bold,
        color=color,
        italic=italic,
        align=align,
        space_after=space_after,
        space_before=space_before,
        line_spacing=line_spacing,
    )


def _fill_paragraph(
    paragraph,
    text: str,
    *,
    fonts: DocumentFonts,
    size: float = 11,
    bold: bool = False,
    color: RGBColor | None = None,
    italic: bool = False,
    align=WD_ALIGN_PARAGRAPH.JUSTIFY,
    space_after: float = 10,
    space_before: float = 0,
    line_spacing: float = 1.5,
) -> Paragraph:
    """Apply RTL styling to an existing (possibly pre-created) paragraph."""
    _set_paragraph_alignment(paragraph, align)
    # The base direction is decided in ``_add_directional_text``, the single
    # funnel every run passes through: any strong RTL character makes the
    # paragraph RTL, a Latin-only line keeps Word's LTR default.
    text = xml_safe(text)
    paragraph.paragraph_format.space_after = Pt(space_after)
    paragraph.paragraph_format.space_before = Pt(space_before)
    paragraph.paragraph_format.line_spacing = line_spacing
    if text:
        _add_directional_text(
            paragraph, text, fonts=fonts, size=size, bold=bold, color=color, italic=italic
        )
    else:
        # An empty paragraph still has a mark, and this document is Persian: a
        # spacer, a rule or a page break left LTR is invisible in the XML but
        # puts the caret and the shaded block on the wrong side.
        _enable_bidi(paragraph, rtl=True)
        _set_paragraph_mark_direction(paragraph, rtl=True)
    return paragraph


