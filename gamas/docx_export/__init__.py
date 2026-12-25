"""RTL Persian Word (.docx) and raw-text exporters for finished jobs.

The Word document is the polished deliverable of the bot: a bordered cover, a
static, clickable one-column topic list linked to real Word heading bookmarks,
a subtle running header, a native ``PAGE`` footer field, and right-to-left body
text where embedded English keeps its own direction and font.

Layout rules that matter and are implemented here:

* **Heading styles are real styles.** Section headings use ``Heading 1``,
  sub-blocks use ``Heading 2`` and definition terms use ``Heading 3``, so the
  Navigation Pane, the application's static linked TOC and document
  restructuring all work. A styled ``Normal`` paragraph is never used as a
  heading.
* **The cover frame is a page frame.** ``w:pgBorders`` is written into the
  cover section's ``w:sectPr``. The next section explicitly removes the cloned
  border so the cover frame does not leak onto body pages.
* **Mixed-script text is split into direction runs** (see :mod:`gamas.bidi`)
  so Persian runs get ``w:cs`` complex-script faces and Latin tokens keep
  ``w:ascii``/``w:hAnsi`` with ``w:rtl`` set to zero. Logical order is never
  reversed in the file.
* **Direction lives in settings, defaults, styles, sections and paragraphs.**
  Word derives unstyled/style-generated content from the package defaults, so
  `themeFontLang`, document defaults, RTL paragraph styles, every section, and
  written Persian paragraphs/runs carry the appropriate `fa-IR`/bidi properties.
  Paragraph marks carry their own `w:rtl`, so empty lines and the caret behave
  RTL too. RTL start alignment omits `w:jc=right`; body prose uses `w:jc=both`.
* **Fonts are referenced, never embedded.** ``word/fontTable.xml`` advertises
  the configured fallback through ``w:altName`` so a reader without the
  Persian face substitutes gracefully.
* **The palette is one family, and every box owns a visible frame.** Deep
  navy carries the identity (title, ``Heading 1``, table headers), steel blue
  the secondary accents (``Heading 2``/``3``, the running-header rule), and
  each block type (summary, key points, definitions, callouts, formulas,
  zebra table rows) is a light tint *plus a deeper border tone of the same
  hue* — a box framed with its own fill colour has no visible frame.

A plain ``build_plain_docx`` path keeps the same polished look when the note
API was unavailable and only raw material could be delivered.

Layout (behaviour-preserving split of the former single module; this package
re-exports every historical name, so ``from gamas.docx_export import X`` and
``patch.object(docx_export, "X")`` keep working):

* ``_theme`` — palette, style names, XML-safe text, fonts/design config, metadata, Jalali dates;
* ``_rtl`` — low-level paragraph/run direction, shading and border helpers;
* ``_layout`` — section layout, header/footer, document styles, part rewriting;
* ``_tables`` — table geometry/styling and content tables;
* ``_cover`` — cover page, body title block, static linked TOC;
* ``_blocks`` — body blocks and sections;
* ``_build`` — ``build_notes_docx``, ``build_plain_docx`` and file names.

``_finish_static_toc`` is looked up through this module at call time, so
patching it here stays effective.
"""

# ruff: noqa: F401  (this module is a re-exporting facade)
from __future__ import annotations

import io
import itertools
import logging
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime
from docx import Document
from docx.document import Document as DocumentType
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_DIRECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from lxml import etree

from ..bidi import TextRun, is_rtl_dominant, split_direction_runs
from ..config import PROJECT_DIR
from ..document import components as design
from ..document.components import LABELS as COMPONENT_LABELS
from ..document.assets import booklet_text, topic_for
from ..document.assets import optional as optional_asset
from ..document.rtl import parse_emphasis_spans, strip_emphasis_markers
from ..document.theme import THEME
from ..mdblocks import heading_level, parse_blocks
from ..textnorm import to_persian_digits
from ..notes import NoteSection, NoteTable, PracticeQuestion, StructuredNotes
from ..textnorm import normalize_display
from ._theme import (
    _BOOKMARK_COUNTER_ATTRIBUTE,
    _PALETTE,
    _rgb,
    ACCENT,
    ACCENT_HEX,
    ACCENT_SOFT,
    ACCENT_SOFT_HEX,
    CYAN,
    CYAN_HEX,
    MUTED,
    ON_ACCENT,
    RULE_FILL,
    SUMMARY_SHADE,
    SUMMARY_BORDER,
    KEYPOINT_SHADE,
    KEYPOINT_BORDER,
    DEFINITION_SHADE,
    QUOTE_SHADE,
    QUOTE_BORDER,
    FORMULA_SHADE,
    ZEBRA_SHADE,
    TABLE_BORDER_COLOR,
    CALLOUT_SHADES,
    CALLOUT_BORDERS,
    HEADING_COLORS,
    COVER_QUOTE,
    COVER_GOD_LINE,
    BRAND_NAME,
    BRAND_SUBTITLE,
    DEFAULT_BORDER_COLOR,
    DEFAULT_BORDER_SIZE,
    DEFAULT_BORDER_SPACE,
    ALLOWED_BORDER_STYLES,
    HEADING_STYLES,
    TITLE_STYLE,
    SUBTITLE_STYLE,
    QUOTE_STYLE,
    TABLE_TEXT_STYLE,
    DEFINITION_STYLE,
    EXAMPLE_STYLE,
    NOTE_STYLE,
    WARNING_STYLE,
    CALLOUT_STYLE_BY_KIND,
    HEADING_SIZES,
    HEADING_SPACING,
    TOC_MIN_SECTIONS,
    TOC_MIN_BODY_CHARS,
    TOC_LEVELS,
    ALLOWED_TOC_LEVELS,
    LOGO_CANDIDATES,
    DEFAULT_FONT_CONFIG,
    FONT_ROLES,
    JALALI_MONTHS,
    UNSAFE_FILENAME_CHARS,
    XML_INVALID_CHARS,
    SOFT_BREAK_CHARS,
    MAX_FILENAME_TITLE_CHARS,
    DOCX_ZIP_TIMESTAMP,
    PAGE_HEADER_TEXT,
    FOOTER_BRAND_TEXT,
    SECTPR_SUCCESSORS,
    SECTPR_AFTER_MARGINS,
    portable_text,
    xml_safe,
    _STYLE_ID_ATTRIBUTE,
    _STYLE_MISSING,
    _apply_paragraph_style,
    DocumentFonts,
    _font_role_value,
    resolve_fonts,
    DocxDesign,
    _as_flag,
    resolve_design,
    DocumentMeta,
    sanitize_filename_part,
    gregorian_to_jalali,
    jalali_date,
)
from ._rtl import (
    _enable_bidi,
    _set_paragraph_mark_direction,
    _shade_paragraph,
    _paragraph_borders,
    _paragraph_border_edges,
    _keep_lines,
    PPR_AFTER_BIDI,
    PPR_AFTER_JC,
    _insert_ppr_child,
    PPR_SUCCESSORS,
    _keep_with_next,
    _repeat_table_header,
    _remove_ppr_child,
    _remove_rpr_child,
    RPR_ORDER,
    _insert_rpr_child,
    _set_rpr_rtl,
    _style_fresh_run,
    _style_run,
    _shade_run,
    _add_directional_text,
    _heading_fonts,
    _add_page_break,
    _set_paragraph_alignment,
    _add_rtl_paragraph,
    _fill_paragraph,
)
from ._layout import (
    _insert_sectpr_child,
    apply_page_border,
    _set_section_page_numbering,
    _set_section_rtl,
    _configure_section,
    _set_section_rtl_gutter,
    _add_page_number_footer,
    _add_field,
    _add_document_header,
    _configure_header_footer_styles,
    _style_complex_face,
    _style_direction,
    _set_style_alignment,
    _configure_document_defaults,
    _ensure_paragraph_style,
    _configure_styles,
    TOC_ENTRY_STYLES,
    _configure_toc_entry_styles,
    _rewrite_docx_part,
    _inject_font_fallbacks,
    _new_document,
)
from ._tables import (
    _apply_rtl_table_direction,
    _set_table_widths,
    _cm_to_twips,
    _make_table_layout_fixed,
    TCPR_AFTER_SHD,
    _shade_cell,
    _set_table_borders,
    _set_table_cell_margins,
    _prepare_content_table,
    _table_cell_text,
    _add_table,
    TABLE_CONTENT_WIDTH_CM,
    _table_column_widths,
)
from ._cover import (
    _add_rule,
    _add_body_section,
    _add_image_paragraph,
    _add_brand_mark,
    _add_cover_page,
    _add_body_title_block,
    _sections_chars,
    _document_chars,
    toc_is_worth_it,
    _add_static_toc_skeleton,
    _remove_static_toc,
    _add_directional_hyperlink,
    _HEADING_STYLE_PATTERN,
    _heading_level_resolver,
    _toc_maximum_level,
    PIPELINE_HEADING_OFFSET,
    OFFICE_HEADING_OFFSET,
    _fill_static_toc,
    _save_document_payload,
    _set_persian_theme_language,
    _save_document_bytes,
    _finish_static_toc,
)
from ._blocks import (
    _add_bookmark,
    _add_heading,
    _add_boxed_lines,
    _add_callout,
    _add_definitions,
    _add_numbered_steps,
    _add_formulas,
    _add_practice_questions,
    _add_examples,
    _add_bullets,
    _HEADING_SELF_NUMBER,
    _numbered_heading,
    _add_section,
    _glossary_rows,
    _GUIDE_LINES,
    _add_study_guide,
    _add_at_a_glance,
)
from ._build import (
    build_notes_docx,
    build_plain_docx,
    notes_docx_filename,
    plain_docx_filename,
    raw_text_filename,
)

logger = logging.getLogger("gamas.docx_export")

# Classes keep reporting the historical module path (exception hierarchy
# checks, pickling and ``typing.get_type_hints`` resolve through it).
for _cls in (
    DocumentFonts,
    DocxDesign,
    DocumentMeta,
):
    _cls.__module__ = __name__
del _cls
