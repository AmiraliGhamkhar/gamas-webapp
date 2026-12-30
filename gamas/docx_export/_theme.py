"""Booklet palette and style names, XML-safe text, font/design configuration, document metadata and Jalali dates.

Part of :mod:`gamas.docx_export`; import public names from there.
"""

from __future__ import annotations

from pathlib import Path

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from docx.enum.style import WD_STYLE_TYPE
from docx.shared import RGBColor

from ..config import PROJECT_DIR
from ..document import components as design
from ..document.theme import THEME
from ..textnorm import to_persian_digits
from ..textnorm import normalize_display

logger = logging.getLogger("gamas.docx_export")


#: Attribute holding this document's own bookmark counter. It used to be a
#: module-global ``itertools.count``, which made bookmark names depend on how
#: many documents the process had already produced: output was not reproducible
#: and the name of the first heading in one user's booklet revealed that user's
#: position in the server's job sequence. Each document now numbers its own
#: bookmarks from 1.
_BOOKMARK_COUNTER_ATTRIBUTE = "_gamas_bookmark_ids"

#: ---------------------------------------------------------------------------
#: Booklet palette. One navy identity (deep navy for the primary accent, steel
#: blue for secondary accents) plus a tint family per block type. Every shaded
#: block also owns a *border tone* — a visibly deeper step of the same tint —
#: because a box framed with its own fill colour has no frame at all: the
#: border disappears and the block reads as a flat stain on the page.
#: ---------------------------------------------------------------------------
#: Every value below is *derived* from the Gamas design system
#: (:mod:`gamas.document.theme`); this module never invents a colour, size
#: or spacing step. The names stay because callers, the Office PDF exporter and
#: the regression tests read them.
_PALETTE = THEME.palette


def _rgb(value: str) -> RGBColor:
    """``#RRGGBB`` → ``RGBColor`` for python-docx run/edge colours."""
    return RGBColor.from_string(value.lstrip("#").upper())


#: Deep navy: document title, chapter banners, brand mark, table header fill.
ACCENT = _rgb(_PALETTE.navy_900)
ACCENT_HEX = THEME.ooxml(_PALETTE.navy_900)
#: Teal: Heading 2/3, the running-header rule, structural accents.
ACCENT_SOFT = _rgb(_PALETTE.teal_700)
ACCENT_SOFT_HEX = THEME.ooxml(_PALETTE.teal_700)
#: Cyan: the Gamas accent that appears in the cover and chapter bars.
CYAN = _rgb(_PALETTE.cyan_500)
CYAN_HEX = THEME.ooxml(_PALETTE.cyan_500)
#: Cool slate grey: metadata, footers, subtitles, secondary terms.
MUTED = _rgb(_PALETTE.muted)
#: Text on the accent-filled (dark) table header cells and chapter banners.
ON_ACCENT = _rgb(_PALETTE.on_accent)
#: Decorative hairline rules (cover, section separators).
RULE_FILL = THEME.ooxml(_PALETTE.line)
SUMMARY_SHADE = THEME.ooxml(design.SUMMARY.fill)
SUMMARY_BORDER = THEME.ooxml(design.SUMMARY.border)
KEYPOINT_SHADE = THEME.ooxml(design.KEY_POINTS.fill)
KEYPOINT_BORDER = THEME.ooxml(design.KEY_POINTS.border)
#: Definitions and formulas are flat tinted panels, not framed boxes — only
#: the blocks that read as a box (summary, key points, callouts, the cover
#: quote) own a border tone.
DEFINITION_SHADE = THEME.ooxml(design.DEFINITION.fill)
QUOTE_SHADE = THEME.ooxml(design.QUOTE.fill)
QUOTE_BORDER = THEME.ooxml(design.QUOTE.border)
FORMULA_SHADE = THEME.ooxml(design.FORMULA.fill)
#: Alternating body-row fill in content tables (kept cooler than every callout
#: tint so stripes never compete with the boxes around them).
ZEBRA_SHADE = THEME.ooxml(design.TABLES.zebra)
#: Content-table grid lines: a soft blue-grey instead of Table Grid's black.
TABLE_BORDER_COLOR = THEME.ooxml(design.TABLES.grid)
#: Callout families: fill + the deeper border tone of the same hue. «نکته»
#: gets its own informational blue tint instead of sharing «یادآوری»'s amber.
CALLOUT_SHADES = {kind: THEME.ooxml(style.fill) for kind, style in design.CALLOUTS.items()}
CALLOUT_BORDERS = {kind: THEME.ooxml(style.border) for kind, style in design.CALLOUTS.items()}
#: Heading colour by level: navy chapter banners, teal below.
HEADING_COLORS = {level: _rgb(style.color) for level, style in design.HEADINGS.items()}

#: The exact cover quotation. It is quoted verbatim and must never be
#: reworded, translated or normalized away.
COVER_QUOTE = "دانش اگر در ثریا باشد مردمی از سرزمین پارس به آن دست خواهند یافت"

#: Cover lines for the brand presentation.
COVER_GOD_LINE = "به نام خدا"
BRAND_NAME = "GAMAS"
BRAND_SUBTITLE = "Gamas"

#: Default page-border look: a thin, elegant line 24 pt inside the page edge,
#: which clears the 2.2 cm text margin and the footer.
DEFAULT_BORDER_COLOR = THEME.ooxml(_PALETTE.border)
DEFAULT_BORDER_SIZE = 8  # eighths of a point -> 1 pt
DEFAULT_BORDER_SPACE = THEME.geometry.border_space_pt
#: The complete ECMA-376 ``ST_Border`` line-style enumeration (the "border
#: art" values -- ``apples``, ``archedScallops``, ... -- are deliberately
#: excluded: they are decorations, not the frame this document draws). Anything
#: outside this set is rejected by Word, so an unknown configured value falls
#: back to ``single`` rather than producing a file that needs repair.
ALLOWED_BORDER_STYLES = frozenset(
    {
        "single", "thick", "double", "dotted", "dashed", "dotDash", "dotDotDash",
        "triple", "thinThickSmallGap", "thickThinSmallGap",
        "thickThickThinSmallGap", "thinThickMediumGap", "thickThinMediumGap",
        "thickThickThinMediumGap", "thinThickLargeGap", "thickThinLargeGap",
        "thickThickThinLargeGap", "wave", "doubleWave", "dashSmallGap",
        "dashDotStroked", "threeDEmboss", "threeDEngrave", "outset", "inset",
    }
)

#: Word style names used by the document. The rendering code applies these by
#: name, and tests assert they are present in ``word/styles.xml``/``document.xml``.
HEADING_STYLES = {1: "Heading 1", 2: "Heading 2", 3: "Heading 3"}
TITLE_STYLE = "Title"
SUBTITLE_STYLE = "Subtitle"
QUOTE_STYLE = "Quote"
TABLE_TEXT_STYLE = "Table text"
DEFINITION_STYLE = "Definition"
EXAMPLE_STYLE = "Example"
NOTE_STYLE = "Note"
WARNING_STYLE = "Warning"
CALLOUT_STYLE_BY_KIND = {
    "هشدار": WARNING_STYLE,
    "یادآوری": NOTE_STYLE,
    "نکته": NOTE_STYLE,
    "تأکید استاد": NOTE_STYLE,
}

#: Heading typography: level -> (size, space before, space after).
HEADING_SIZES = {1: THEME.type.h1, 2: THEME.type.h2, 3: THEME.type.h3}
HEADING_SPACING = {1: (16, 8), 2: (11, 5), 3: (8, 3)}

#: A table of contents needs a document with enough structure to browse. A short
#: note is read in one sitting, and a TOC in front of it costs a page and adds a
#: page of whitespace; a long one is unusable without it. Two independent
#: signals are used, because either can be right on its own: enough peer
#: headings to navigate, or enough body text to need navigation.
TOC_MIN_SECTIONS = 4
TOC_MIN_BODY_CHARS = 2400

#: Heading levels included in the table of contents. Level 1 only by default:
#: the document's own block labels («تعریفها»، «مثالها»، «مقایسه و دستهبندی»)
#: are real Heading 2s and repeat in every section, so a 1-2 TOC would be
#: dominated by a handful of repeated labels instead of the lecture's topics.
#: ``DOCX_TOC_LEVELS`` restores subtopics on request.
TOC_LEVELS = "1-1"
ALLOWED_TOC_LEVELS = frozenset({"1", "1-1", "1-2", "1-3"})

#: Static-TOC policy: link-only. Exact page values require an office layout
#: engine; this Python-only exporter never guesses page numbers.

#: Auto-detected optional logo, used when DOCX_LOGO_PATH is not configured.
#: Fonts and images are never downloaded at generation time.
LOGO_CANDIDATES = ("assets/gamas_logo.png", "assets/gamas_logo.jpg")

#: Document defaults per font role. ``body`` is the workhorse face; ``heading``
#: may differ (e.g. a display Persian font); ``latin`` renders embedded English
#: terms; ``fallback`` is written into word/fontTable.xml as w:altName so a
#: reader without the primary Persian font substitutes gracefully.
DEFAULT_FONT_CONFIG = {
    "body": "Vazirmatn",
    "heading": "Vazirmatn",
    "latin": "Tahoma",
    "fallback": "Tahoma",
}
FONT_ROLES = tuple(DEFAULT_FONT_CONFIG)

JALALI_MONTHS = (
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
)

UNSAFE_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]+')
# Characters XML 1.0 (and therefore Word) cannot store. python-docx raises
# ValueError on them, which used to cost the user the whole Word document.
XML_INVALID_CHARS = re.compile("[\x00-\x08\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
SOFT_BREAK_CHARS = re.compile("[\x0b\x0c]")
MAX_FILENAME_TITLE_CHARS = 50

#: Fixed modification time for every member of a produced ``.docx`` package.
#: python-docx stamps the package with the wall clock on save, so two runs over
#: identical content produced byte-different files. The final post-processing
#: rewrite (see :func:`_rewrite_docx_part`) normalises the timestamps, which
#: makes document generation a pure function of its inputs: artifacts are
#: reproducible and comparable by hash. Readers ignore member timestamps.
DOCX_ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)

#: Footer/header caption added next to the page number.
PAGE_HEADER_TEXT = "جزوهٔ درسی — Gamas"
FOOTER_BRAND_TEXT = "Gamas"

#: ``w:sectPr`` child order (CT_SectPr). ``w:pgBorders`` and ``w:pgNumType``
#: are order-sensitive: appending them at the end produces a file Word offers
#: to "repair".
SECTPR_SUCCESSORS = (
    "w:lnNumType", "w:pgNumType", "w:cols", "w:formProt", "w:vAlign",
    "w:noEndnote", "w:titlePg", "w:textDirection", "w:bidi", "w:rtlGutter",
    "w:docGrid", "w:printerSettings", "w:sectPrChange",
)
SECTPR_AFTER_MARGINS = ("w:paperSrc", "w:pgBorders") + SECTPR_SUCCESSORS


def portable_text(text: str) -> str:
    """Make text storable by any document container, without reflowing it.

    Two deterministic steps, in this order:

    1. Word-processing soft line breaks (VT/FF) become ordinary spaces — they
       are legal in an uploaded ``.txt``/``.csv`` and they separate words, so
       dropping them would join ``c\\x0cd`` into ``cd``;
    2. characters XML 1.0 cannot store are dropped, because python-docx raises
       ``ValueError`` and openpyxl raises ``IllegalCharacterError`` on them,
       which used to cost the user the whole document.

    This is the container-safety half of :func:`xml_safe`; it is exported
    separately for producers whose rendered value must stay byte-for-byte the
    user's own text (a Free Office CSV cell, a sheet name, a workbook title),
    where the Persian letter normalization of :func:`xml_safe` would be a
    rewrite of the user's words rather than a rendering detail.
    """
    if not text:
        return text
    return XML_INVALID_CHARS.sub("", SOFT_BREAK_CHARS.sub(" ", text))


def xml_safe(text: str) -> str:
    """Prepare text for storage in a .docx part.

    Three deterministic steps, in this order:

    1. :func:`portable_text` makes the text storable at all (soft line breaks
       become spaces, XML-invalid characters are dropped);
    2. Persian letter/whitespace normalization folds the Arabic KAF/YEH that a
       second keyboard or an STT engine emits to their Persian equivalents
       (IANA fa-IR table), so one document is not a mix of two alphabets.

    Normalization is idempotent and never touches ZWNJ, Latin text, formulas,
    URLs or digit values — see :mod:`gamas.textnorm`.
    """
    # NBSP is intentional typography in compact Latin table terms; normalize
    # each run between NBSPs independently, then put the original nonbreaking
    # separators back. This avoids sentinels that could collide with user text.
    safe = portable_text(text)
    return "\u00a0".join(normalize_display(part) for part in safe.split("\u00a0"))


#: python-docx resolves a paragraph style to its *id* by scanning **every**
#: style in the document (``Styles.default`` -> ``CT_Styles.default_for``) and it
#: repeats that scan on **every** ``paragraph.style = ...`` assignment -- a
#: booklet assigns hundreds of styles, so the same O(#styles) walk runs hundreds
#: of times (profiled at ~25% of the document build). The style set is complete
#: before the first body paragraph is written (``_configure_styles`` and
#: ``_configure_toc_entry_styles`` run first and nothing adds a style later), so
#: the resolved id is memoized per document object.
_STYLE_ID_ATTRIBUTE = "_gamas_style_ids"
#: A style name the document does not define. Cached so repeated misses stay
#: cheap; distinct from ``None``, which is python-docx's "this is the default
#: style" answer and must clear ``w:pStyle``.
_STYLE_MISSING = object()


def _apply_paragraph_style(paragraph, document, style_name: str) -> None:
    """Assign a real Word style, memoizing python-docx's O(#styles) lookup.

    Reproduces the public setter's *final* step -- writing (or clearing)
    ``w:pStyle`` with the resolved id. Anything unexpected falls back to the
    public API, so the produced document is identical either way; only the
    repeated style scan is avoided.
    """
    cache = getattr(document, _STYLE_ID_ATTRIBUTE, None)
    if cache is None:
        cache = {}
        try:
            object.__setattr__(document, _STYLE_ID_ATTRIBUTE, cache)
        except (AttributeError, TypeError):  # pragma: no cover - defensive
            paragraph.style = style_name
            return
    if style_name not in cache:
        try:
            style = document.styles[style_name]
        except KeyError:
            # A style the document does not define is skipped, exactly as the
            # previous try/except did (the caller keeps its default look).
            cache[style_name] = _STYLE_MISSING
            logger.debug("Unknown Word style %s; falling back to the default", style_name)
        else:
            try:
                cache[style_name] = document.part.get_style_id(style, WD_STYLE_TYPE.PARAGRAPH)
            except (AttributeError, ValueError):  # pragma: no cover - defensive
                # Something unexpected about this python-docx version: take the
                # public path for this assignment instead of dropping the style.
                paragraph.style = style_name
                return
    style_id = cache[style_name]
    if style_id is _STYLE_MISSING:
        return
    paragraph._p.style = style_id


@dataclass(frozen=True, slots=True)
class DocumentFonts:
    """Resolved font faces for one document (see ``resolve_fonts``)."""

    body: str
    heading: str
    latin: str
    fallback: str


def _font_role_value(config: dict, role: str) -> str:
    """The configured face for one role, accepting the prefixed spelling too.

    ``{"body": ...}`` is the canonical spelling; ``{"body_font": ...}`` is the
    alias :mod:`gamas.config` uses for environment-derived values. Both
    must resolve to the same role or a documented spelling silently falls back
    to the default face.
    """
    for key in (role, f"{role}_font"):
        value = config.get(key)
        if value is not None:
            text = str(value).strip()
            if text:
                return text
    return ""


def resolve_fonts(font_config: dict | None = None, *, font: str | None = None) -> DocumentFonts:
    """Normalise a font configuration into a complete role set.

    ``font=`` keeps the historical single-font API working: it fills every
    role with one face. Each role may be given either plain (``body``) or
    prefixed (``body_font``); both spellings are accepted so a caller that
    passes environment-derived values under either name behaves identically.
    """
    config = dict(font_config or {})
    if font is not None:
        config.setdefault("body", font)
        config.setdefault("heading", font)
        config.setdefault("latin", font)
        config.setdefault("fallback", font)
    resolved = {
        role: _font_role_value(config, role) or DEFAULT_FONT_CONFIG[role] for role in FONT_ROLES
    }
    return DocumentFonts(**resolved)


@dataclass(frozen=True, slots=True)
class DocxDesign:
    """Configurable document design (cover, TOC, page frame, footer brand)."""

    cover_enabled: bool = True
    toc_enabled: bool = True
    toc_levels: str = TOC_LEVELS
    toc_min_sections: int = TOC_MIN_SECTIONS
    page_border_enabled: bool = True
    border_style: str = "single"
    border_color: str = DEFAULT_BORDER_COLOR
    border_size: int = DEFAULT_BORDER_SIZE
    border_space: int = DEFAULT_BORDER_SPACE
    footer_brand: bool = True
    logo_path: str = ""

    @property
    def logo_file(self):
        """Absolute path of a usable local logo, or ``None``.

        A configured path wins; otherwise the repository's conventional
        ``assets/gamas_logo.*`` is used when it exists. Missing images never
        fail generation — the caller falls back to a typographic mark.
        """
        candidates = [self.logo_path] if self.logo_path else list(LOGO_CANDIDATES)
        for candidate in candidates:
            if not candidate:
                continue
            if Path(candidate).is_absolute():
                continue
            root = PROJECT_DIR.resolve()
            path = (root / candidate).resolve()
            try:
                path.relative_to(root)
                if path.is_file():
                    return path
            except (OSError, ValueError):  # pragma: no cover - defensive
                return None
        return None


def _as_flag(value: object, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def resolve_design(design_config: dict | None = None) -> DocxDesign:
    """Normalise a document-design configuration with safe defaults.

    Unknown or malformed values fall back to the built-in look instead of
    failing generation: a wrong border colour must never cost a user the file.
    """
    config = dict(design_config or {})
    color = str(config.get("border_color") or DEFAULT_BORDER_COLOR).strip().lstrip("#").upper()
    if not re.fullmatch(r"[0-9A-F]{6}", color):
        color = DEFAULT_BORDER_COLOR
    style = str(config.get("border_style") or "single").strip()
    if style not in ALLOWED_BORDER_STYLES:
        style = "single"
    try:
        size = int(config.get("border_size") or DEFAULT_BORDER_SIZE)
    except (TypeError, ValueError):
        size = DEFAULT_BORDER_SIZE
    try:
        space = int(config.get("border_space") or DEFAULT_BORDER_SPACE)
    except (TypeError, ValueError):
        space = DEFAULT_BORDER_SPACE
    toc_levels = str(config.get("toc_levels") or TOC_LEVELS).strip() or TOC_LEVELS
    if toc_levels not in ALLOWED_TOC_LEVELS:
        toc_levels = TOC_LEVELS
    try:
        toc_min_sections = int(config.get("toc_min_sections") or TOC_MIN_SECTIONS)
    except (TypeError, ValueError):
        toc_min_sections = TOC_MIN_SECTIONS
    return DocxDesign(
        cover_enabled=_as_flag(config.get("cover_enabled"), True),
        toc_enabled=_as_flag(config.get("toc_enabled"), True),
        toc_levels=toc_levels,
        toc_min_sections=min(max(toc_min_sections, 1), 200),
        page_border_enabled=_as_flag(config.get("page_border_enabled"), True),
        border_style=style,
        border_color=color,
        border_size=min(max(size, 2), 96),
        border_space=min(max(space, 0), 31),
        footer_brand=_as_flag(config.get("footer_brand"), True),
        logo_path=str(config.get("logo_path") or "").strip(),
    )


@dataclass(frozen=True, slots=True)
class DocumentMeta:
    """Job metadata for internal use: logging, database, debugging, file management.

    This metadata is NOT automatically rendered as visible text in student-facing
    documents. Only educational content (title, sections, notes, summaries, etc.)
    appears in the generated DOCX. Internal fields like engine, source_name, and
    reference remain available to the application but do not leak into the document.
    """

    reference: str
    source_name: str | None = None
    engine: str | None = None
    created_at: datetime | None = None


def sanitize_filename_part(value: str, *, max_chars: int = MAX_FILENAME_TITLE_CHARS) -> str:
    """Turn arbitrary text (note titles, filenames) into a safe filename part."""
    cleaned = UNSAFE_FILENAME_CHARS.sub(" ", value).strip(" .")
    cleaned = re.sub(r"\s+", " ", cleaned)
    # Truncating can expose a trailing space or dot ("title …" -> "title "), which
    # Some download clients and desktop file managers strip or obscure the extension.
    return cleaned[:max_chars].strip(" .")


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Convert a Gregorian date to the Jalali (Solar Hijri) calendar."""
    g_day_m = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)
    gy2, gm2, gd2 = gy - 1600, gm - 1, gd - 1
    g_day_no = 365 * gy2 + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400
    g_day_no += g_day_m[gm2]
    if gm2 > 1 and ((gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0):
        g_day_no += 1
    g_day_no += gd2

    j_day_no = g_day_no - 79
    j_np = j_day_no // 12053
    j_day_no %= 12053
    jy = 979 + 33 * j_np + 4 * (j_day_no // 1461)
    j_day_no %= 1461
    if j_day_no >= 366:
        jy += (j_day_no - 1) // 365
        j_day_no = (j_day_no - 1) % 365
    if j_day_no < 186:
        jm, jd = 1 + j_day_no // 31, 1 + j_day_no % 31
    else:
        jm, jd = 7 + (j_day_no - 186) // 30, 1 + (j_day_no - 186) % 30
    return jy, jm, jd


def jalali_date(now: datetime) -> str:
    """Persian display date such as «۷ مهر ۱۴۰۴»."""
    jy, jm, jd = gregorian_to_jalali(now.year, now.month, now.day)
    return f"{to_persian_digits(jd)} {JALALI_MONTHS[jm - 1]} {to_persian_digits(jy)}"


