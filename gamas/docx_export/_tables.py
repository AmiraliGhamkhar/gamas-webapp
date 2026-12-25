"""Table geometry and styling (RTL direction, fixed widths, borders, cell margins) and content tables.

Part of :mod:`gamas.docx_export`; import public names from there.
"""

from __future__ import annotations

import re
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_DIRECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm

from ._theme import (
    ACCENT_HEX,
    DocumentFonts,
    ON_ACCENT,
    TABLE_BORDER_COLOR,
    TABLE_TEXT_STYLE,
    ZEBRA_SHADE,
    _apply_paragraph_style,
)
from ._rtl import (
    _add_rtl_paragraph,
    _fill_paragraph,
    _insert_ppr_child,
    _remove_ppr_child,
    _repeat_table_header,
    _shade_paragraph,
)


def _apply_rtl_table_direction(table) -> None:
    """Use python-docx's public RTL table-direction API (``w:bidiVisual``)."""
    table.table_direction = WD_TABLE_DIRECTION.RTL


def _set_table_widths(table, widths_cm: list[float]) -> None:
    """Give every column a fixed, sensible width (header and body cells alike).

    ``w:tblLayout type="fixed"`` is what makes those widths authoritative:
    with Word's default autofit, a long Persian cell silently re-flows the
    columns and the declared layout is lost. The total is written to ``w:tblW``
    as well, so the table is exactly as wide as its margin-to-margin content.
    """
    for column_index, width in enumerate(widths_cm):
        if width <= 0:
            continue
        for row in table.rows:
            try:
                cell = row.cells[column_index]
            except IndexError:  # pragma: no cover - defensive
                continue
            cell.width = Cm(width)
    # ``cell.width`` writes ``w:tcW`` only; ``w:tblGrid`` stays at python-docx's
    # equal default and a reader that trusts the grid (LibreOffice, most
    # converters, the repository's own page renderer) would show equal columns.
    # Both must agree for a *fixed* layout to mean anything.
    grid = table._tbl.find(qn("w:tblGrid"))
    if grid is not None:
        columns = grid.findall(qn("w:gridCol"))
        for column_index, column in enumerate(columns):
            if column_index >= len(widths_cm) or widths_cm[column_index] <= 0:
                continue
            column.set(qn("w:w"), str(_cm_to_twips(widths_cm[column_index])))
    _make_table_layout_fixed(table, sum(width for width in widths_cm if width > 0))


def _cm_to_twips(value_cm: float) -> int:
    """Centimetres to twentieths of a point, the unit ``w:tblGrid`` uses."""
    return int(round(value_cm * 567))


def _make_table_layout_fixed(table, total_cm: float) -> None:
    """Fix the table layout and its total width.

    ``table.autofit = False`` writes ``w:tblLayout w:type="fixed"`` through
    python-docx (which owns the schema-correct insertion point); the declared
    total is then written to ``w:tblW``.
    """
    table.autofit = False
    tbl_pr = table._tbl.tblPr
    if total_cm > 0:
        _remove_ppr_child(tbl_pr, "w:tblW")
        width = OxmlElement("w:tblW")
        width.set(qn("w:w"), str(_cm_to_twips(total_cm)))
        width.set(qn("w:type"), "dxa")
        _insert_ppr_child(
            tbl_pr,
            width,
            (
                "w:jc", "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd",
                "w:tblLayout", "w:tblCellMar", "w:tblLook", "w:tblCaption",
                "w:tblDescription",
            ),
        )


#: Children that must follow ``w:shd`` inside ``w:tcPr`` (CT_TcPr order).
#: python-docx inserts ``w:vAlign``/``w:tcW`` through its own ordered setters,
#: but a raw append of ``w:shd`` after a vertically-centred cell would put the
#: shading past ``w:vAlign`` — an out-of-sequence ``w:tcPr`` Word reports as
#: needing repair.
TCPR_AFTER_SHD = (
    "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign",
    "w:hideMark", "w:headers", "w:cellIns", "w:cellDel", "w:cellMerge",
    "w:tcPrChange",
)


def _shade_cell(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for found in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(found)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), fill)
    _insert_ppr_child(tc_pr, shd, TCPR_AFTER_SHD)


def _set_table_borders(table, color: str, *, size: str = "4") -> None:
    """Replace the table style's borders with the palette's soft grid lines.

    ``Table Grid`` draws black rules, which read heavy against the booklet's
    tinted panels. A table-level ``w:tblBorders`` overrides the style's edges
    (outside and inside alike) without giving up the rest of the style look.
    In an RTL (``w:bidiVisual``) table the left/right edges mirror visually;
    a uniform grid makes that moot.
    """
    tbl_pr = table._tbl.tblPr
    for found in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(found)
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        edge = OxmlElement(f"w:{side}")
        edge.set(qn("w:val"), "single")
        edge.set(qn("w:sz"), size)
        edge.set(qn("w:space"), "0")
        edge.set(qn("w:color"), color)
        borders.append(edge)
    # ``w:tblBorders`` precedes ``w:shd``/``w:tblLayout``/``w:tblCellMar``/``w:tblLook``.
    _insert_ppr_child(
        tbl_pr,
        borders,
        (
            "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook",
            "w:tblCaption", "w:tblDescription", "w:tblPrChange",
        ),
    )


def _set_table_cell_margins(
    table, *, top: int = 40, bottom: int = 40, left: int = 110, right: int = 110
) -> None:
    """Padding between cell text and the grid lines (twentieths of a point).

    The template ships with zero top/bottom padding, so shaded header cells
    clamp their text against the rules; a small symmetric margin gives every
    cell breathing room (symmetric because ``w:bidiVisual`` mirrors the
    left/right pair visually in an RTL table).
    """
    tbl_pr = table._tbl.tblPr
    for found in tbl_pr.findall(qn("w:tblCellMar")):
        tbl_pr.remove(found)
    margins = OxmlElement("w:tblCellMar")
    for side, value in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        edge = OxmlElement(f"w:{side}")
        edge.set(qn("w:w"), str(value))
        edge.set(qn("w:type"), "dxa")
        margins.append(edge)
    _insert_ppr_child(
        tbl_pr, margins, ("w:tblLook", "w:tblCaption", "w:tblDescription", "w:tblPrChange")
    )


def _prepare_content_table(table) -> None:
    """Shared dress for every content table (section tables and glossary).

    RTL column order (first logical column on the right), the palette's soft
    grid lines instead of the table style's black, and cell padding.
    """
    table.style = "Table Grid"
    _apply_rtl_table_direction(table)
    _set_table_borders(table, TABLE_BORDER_COLOR)
    _set_table_cell_margins(table)


def _table_cell_text(value: str) -> str:
    """Keep adjacent ASCII words/numbers in a cell together across line wraps.

    NBSP has the same visible width as an ordinary space but prevents Word from
    splitting compact Latin terms such as ``500 mg`` or ``HbA1c target`` across
    lines, particularly in narrow RTL table columns.
    """
    return re.sub(r"(?<=[A-Za-z0-9]) (?=[A-Za-z0-9])", "\u00a0", value)


def _add_table(document, table_data, *, fonts: DocumentFonts) -> None:
    headers = table_data.headers
    rows = table_data.rows
    table = document.add_table(rows=len(rows) + 1, cols=len(headers))
    _prepare_content_table(table)

    for column, header in enumerate(headers):
        cell = table.cell(0, column)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        paragraph = _fill_paragraph(
            cell.paragraphs[0],
            header,
            fonts=fonts,
            size=10.5,
            bold=True,
            color=ON_ACCENT,
            align=WD_ALIGN_PARAGRAPH.CENTER,
            space_after=0,
        )
        _apply_paragraph_style(paragraph, document, TABLE_TEXT_STYLE)
        _shade_paragraph(paragraph, ACCENT_HEX)
        _shade_cell(cell, ACCENT_HEX)
    # Keep the column headings visible on every page of a long table.
    _repeat_table_header(table.rows[0])
    for row_index, row in enumerate(rows, start=1):
        # Zebra striping: every second body row gets the cool tint, so the
        # eye tracks a wide Persian row across the full content width and the
        # white rows in between keep the table calm.
        stripe = ZEBRA_SHADE if row_index % 2 == 0 else ""
        # A row with more cells than the header has no column to land in. The
        # payload normaliser pads/truncates model output, but this renderer is
        # also called with hand-built tables (and must never raise IndexError).
        for column, value in enumerate(row[: len(headers)]):
            cell = table.cell(row_index, column)
            if stripe:
                _shade_cell(cell, stripe)
            paragraph = _fill_paragraph(
                cell.paragraphs[0],
                _table_cell_text(value),
                fonts=fonts,
                size=10.5,
                # The first column is the row's label: emphasised so a wide
                # comparison table can be read down its left edge at a glance.
                bold=(column == 0 and len(headers) > 1),
                align=WD_ALIGN_PARAGRAPH.RIGHT,
                space_after=0,
            )
            _apply_paragraph_style(paragraph, document, TABLE_TEXT_STYLE)
    if headers:
        _set_table_widths(table, _table_column_widths(len(headers)))
    _add_rtl_paragraph(document, "", fonts=fonts, size=4, space_after=6, line_spacing=1.0)


#: Content width inside the A4 margins (21 cm - 2 x 2.2 cm).
TABLE_CONTENT_WIDTH_CM = 16.6


def _table_column_widths(columns: int, *, total_cm: float = TABLE_CONTENT_WIDTH_CM) -> list[float]:
    """Column widths for a Persian note table.

    A two-column table in these notes is almost always «برچسب | توضیح», so the
    label column gets a third less room than the explanation; three or more
    comparable columns share the width equally. Every table is then locked to
    these widths (see :func:`_set_table_widths`), so a long cell cannot re-flow
    the whole table.
    """
    if columns <= 0:
        return []
    if columns == 2:
        return [round(total_cm * 0.42, 2), round(total_cm * 0.58, 2)]
    return [round(total_cm / columns, 2)] * columns


