"""Modern Typst-powered scientific booklet PDF renderer.

Compiles a validated :class:`~gamas.notes.StructuredNotes` instance into an
A4 Persian RTL academic booklet using the self-contained :mod:`typst` engine
(HarfBuzz native shaping, real clickable Table of Contents with page numbers,
multi-page repeating-header comparative tables, custom vector iconography,
formula cards, professor emphasis highlights, and practice Q&A blocks).

Every colour, spacing step, font size, and page measurement is pulled from
:mod:`gamas.document` so the Typst PDF, ReportLab fallback, and Word
document share one design system.

Compilation is deterministic (``timestamp=0`` and bundled ``Vazirmatn`` only)
and uses zero system binaries or external network resources.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any, Sequence

from .config import PROJECT_DIR
from .document import THEME, components as design
from .document.assets import booklet_text, optional as optional_asset, topic_for
from .document.layout import pdf_frame
from .document.rtl import parse_emphasis_spans, strip_emphasis_markers
from .notes import NoteSection, NoteTable, PracticeQuestion, StructuredNotes
from .textnorm import normalize_display, to_persian_digits

if TYPE_CHECKING:
    from .docx_export import DocumentMeta

logger = logging.getLogger(__name__)

#: Quoted verbatim from the Gamas editorial cover; never reworded.
QUOTE_TEXT = "دانش اگر در ثریا باشد مردمی از سرزمین پارس به آن دست خواهند یافت"

_ASSETS_DIR = PROJECT_DIR / "assets"
_FONT_DIR = _ASSETS_DIR / "fonts"
_UI_ICON_DIR = _ASSETS_DIR / "booklet" / "icons" / "ui"
_ORNAMENT_DIVIDER = _ASSETS_DIR / "booklet" / "decorative" / "ornament-divider.svg"

#: Typst markup characters that must be escaped in user/LLM plain-text spans.
_TYPST_ESCAPE_RE = re.compile(r'([\\#$*_<>@~`\[\]])')

#: Standalone parenthetical English/Latin scientific terms inside Persian prose
#: (e.g. "(Insulin Resistance)", "(Metformin)"), never function-call parens
#: like "O(n log n)" or "T(n/2)".
_LATIN_PAREN_RE = re.compile(
    r"(?<![A-Za-z0-9_])\(([A-Za-z][A-Za-z0-9\s\-/,.:+%=<>&;′'°α-ωΑ-Ω]{1,80})\)"
)

#: Heuristic for mostly-LTR formulas / equations (e.g. "BMI = weight / height^2").
_PERSIAN_CHAR_RE = re.compile(r"[\u0600-\u06FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN_OR_MATH_RE = re.compile(r"[A-Za-z0-9=+\-×÷*/^√∑∫<>≤≥≈≠%]")


def typst_available() -> bool:
    """Return True when the ``typst`` wheel is importable and fonts exist."""
    try:
        import typst  # noqa: F401
    except ImportError:
        return False
    return (_FONT_DIR / "Vazirmatn-Regular.ttf").is_file()


def _clean_text(value: str) -> str:
    """Normalize Persian text and collapse stray control characters."""
    text = normalize_display(value or "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.strip()


def _truncate_title(text: str, max_len: int = 54) -> str:
    """Truncate a title cleanly at a word boundary with an ellipsis."""
    cleaned = strip_emphasis_markers(_clean_text(text))
    if len(cleaned) <= max_len:
        return cleaned
    cut = cleaned[: max_len - 1].rsplit(" ", 1)[0].rstrip("،؛:–-ـ ")
    if not cut or len(cut) < max_len // 2:
        cut = cleaned[: max_len - 1].rstrip()
    return f"{cut}…"


def _escape_typst(text: str) -> str:
    """Escape Typst markup tokens while preserving newlines as soft breaks."""
    escaped = _TYPST_ESCAPE_RE.sub(r"\\\1", text)
    # Double slashes in URLs/paths can start comments if unescaped; escape //.
    escaped = escaped.replace("//", r"\/\/")
    return escaped


def _escape_typst_string(text: str) -> str:
    """Escape a value for placement inside a Typst double-quoted string literal."""
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", " ")
        .replace("\n", " ")
    )


def _format_plain_segment(
    text: str,
    *,
    style_latin: bool = True,
    latin_color: str = "c-teal-700",
) -> str:
    """Render a non-emphasized segment, styling parenthetical English terms."""
    if not text:
        return ""
    if not style_latin or not _LATIN_PAREN_RE.search(text):
        return _escape_typst(text)

    parts: list[str] = []
    cursor = 0
    for match in _LATIN_PAREN_RE.finditer(text):
        if match.start() > cursor:
            parts.append(_escape_typst(text[cursor : match.start()]))
        inner = _escape_typst(match.group(1).strip())
        # Explicit LTR isolate prevents RTL parenthesis-flipping bugs around
        # English scientific terms while highlighting them cleanly.
        parts.append(
            f'#text(dir: ltr, fill: {latin_color}, weight: "medium")[({inner})]'
        )
        cursor = match.end()
    if cursor < len(text):
        parts.append(_escape_typst(text[cursor:]))
    return "".join(parts)


def _typst_inline(
    text: str,
    *,
    highlight_emphasis: bool = True,
    style_latin: bool = True,
    emphasis_color: str = "c-navy-900",
    latin_color: str = "c-teal-700",
) -> str:
    """Convert raw text with optional ``**...**`` spans into safe Typst markup."""
    cleaned = _clean_text(text)
    if not cleaned:
        return ""
    spans = parse_emphasis_spans(cleaned)
    out: list[str] = []
    for chunk, is_bold in spans:
        if not chunk:
            continue
        # Preserve intentional line breaks inside a paragraph/formula.
        lines = chunk.split("\n")
        formatted_lines = [
            _format_plain_segment(
                line,
                style_latin=style_latin,
                latin_color=emphasis_color if is_bold else latin_color,
            )
            for line in lines
        ]
        body = " \\\n".join(formatted_lines)
        if not is_bold:
            out.append(body)
        elif highlight_emphasis:
            out.append(f"#gamas-em[{body}]")
        else:
            out.append(f'#text(weight: "bold", fill: {emphasis_color})[{body}]')
    return "".join(out)


def _asset_typst_path(key: str) -> str | None:
    """Resolve a semantic booklet asset to a Typst root-relative POSIX path."""
    asset = optional_asset(key)
    if asset is None:
        return None
    try:
        rel = asset.path.resolve().relative_to(_ASSETS_DIR.resolve())
    except ValueError:
        logger.warning("booklet asset %s is outside assets dir; skipping in Typst", key)
        return None
    return "/" + rel.as_posix()


def _ui_icon_path(name: str) -> str:
    """Return the Typst root-relative path for a bundled custom UI SVG icon."""
    candidate = _UI_ICON_DIR / f"{name}.svg"
    if candidate.is_file():
        return f"/booklet/icons/ui/{name}.svg"
    return ""


def _ornament_divider_path() -> str:
    """Return the Typst root-relative path for the custom vector divider."""
    if _ORNAMENT_DIVIDER.is_file():
        return "/booklet/decorative/ornament-divider.svg"
    return ""


def _is_ltr_formula(formula: str) -> bool:
    """Return True when a formula is predominantly mathematical/Latin."""
    cleaned = strip_emphasis_markers(formula)
    persian_count = len(_PERSIAN_CHAR_RE.findall(cleaned))
    latin_math_count = len(_LATIN_OR_MATH_RE.findall(cleaned))
    return latin_math_count > 0 and persian_count <= max(2, latin_math_count // 4)


def _column_fractions(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> list[float]:
    """Compute balanced fractional column weights from column content lengths."""
    width = max(1, len(headers))
    if width == 1:
        return [1.0]
    scores: list[float] = []
    for col in range(width):
        header_len = len(strip_emphasis_markers(headers[col]))
        cell_lens = [
            len(strip_emphasis_markers(row[col]))
            for row in rows
            if col < len(row)
        ]
        typical = sorted(cell_lens)[len(cell_lens) // 2] if cell_lens else 0
        longest = max(cell_lens, default=0)
        # Weight typical length heavily while allowing a modest boost for header/max.
        score = max(6.0, header_len * 0.85, typical * 0.75 + longest * 0.25)
        scores.append(min(score, 68.0))
    total = sum(scores) or float(width)
    # Clamp each column between 12% and 55% so narrow columns stay legible.
    min_share = min(0.14, 0.75 / width)
    max_share = max(0.52, 1.35 / width)
    clamped = [max(min_share, min(max_share, s / total)) for s in scores]
    norm = sum(clamped) or 1.0
    return [round((c / norm) * width, 3) for c in clamped]


def _preamble_titles(title: str) -> tuple[str, str]:
    """Return ``(safe_title, doc_title)`` for the running header and metadata."""
    safe_title = _escape_typst(_truncate_title(title, max_len=54))
    doc_title = _escape_typst_string(strip_emphasis_markers(_clean_text(title)) or "جزوهٔ کلاس")
    return safe_title, doc_title


def _callout_specs_dict() -> str:
    """Render the ``callout-specs`` Typst dictionary body (one line per kind)."""
    badge_map = {
        "تأکید استاد": ("تأکید ویژهٔ استاد", "prof"),
        "هشدار": ("هشدار مهم", "warning"),
        "نکته": ("نکتهٔ علمی", "note"),
        "یادآوری": ("یادآوری", "reminder"),
    }
    callout_lines: list[str] = []
    for kind, spec in design.CALLOUTS.items():
        badge, icon_key = badge_map.get(kind, (kind, "note"))
        icon_path = _ui_icon_path(icon_key)
        callout_lines.append(
            f'  "{_escape_typst_string(kind)}": ('
            f'fill: rgb("{spec.fill}"), '
            f'border: rgb("{spec.border}"), '
            f'title-color: rgb("{spec.accent}"), '
            f'body-color: rgb("{spec.text}"), '
            f'label: "{_escape_typst_string(badge)}", '
            f'icon: "{_escape_typst_string(icon_path)}"),'
        )
    return "\n".join(callout_lines)


def _tip_specs_dict() -> str:
    """Render the ``tip-specs`` Typst dictionary body (one line per kind)."""
    icon_map = {
        "آزمونی": "tip-exam",
        "کاربردی": "tip-practical",
    }
    tip_lines: list[str] = []
    for kind, spec in design.TIPS.items():
        icon_path = _ui_icon_path(icon_map.get(kind, "tip-practical"))
        tip_lines.append(
            f'  "{_escape_typst_string(kind)}": ('
            f'fill: rgb("{spec.fill}"), '
            f'border: rgb("{spec.border}"), '
            f'title-color: rgb("{spec.accent}"), '
            f'body-color: rgb("{spec.text}"), '
            f'icon: "{_escape_typst_string(icon_path)}"),'
        )
    return "\n".join(tip_lines)


def _preamble_palette(doc_title: str) -> str:
    """Document metadata line plus the synced design-token palette."""
    pal = THEME.palette
    return f'''#set document(title: "{doc_title}", author: "Gamas")

// --- Design Tokens (synced with gamas.document.theme.THEME) ---
#let c-navy-950 = rgb("{pal.navy_950}")
#let c-navy-900 = rgb("{pal.navy_900}")
#let c-navy-800 = rgb("{pal.navy_800}")
#let c-navy-700 = rgb("{pal.navy_700}")
#let c-teal-700 = rgb("{pal.teal_700}")
#let c-teal-600 = rgb("{pal.teal_600}")
#let c-teal-500 = rgb("{pal.teal_500}")
#let c-teal-400 = rgb("{pal.teal_400}")
#let c-cyan-500 = rgb("{pal.cyan_500}")
#let c-cyan-300 = rgb("{pal.cyan_300}")
#let c-cream-50 = rgb("{pal.cream_50}")
#let c-cream-100 = rgb("{pal.cream_100}")
#let c-paper = rgb("{pal.paper}")
#let c-ink = rgb("{pal.ink}")
#let c-body = rgb("{pal.body}")
#let c-muted = rgb("{pal.muted}")
#let c-on-dark = rgb("{pal.on_dark}")
#let c-line = rgb("{pal.line}")
#let c-border = rgb("{pal.border}")
#let c-zebra = rgb("{pal.zebra}")
#let c-danger = rgb("{pal.danger}")
#let c-warning = rgb("{pal.warning}")
#let c-success = rgb("{pal.success}")
#let c-highlight = rgb("{pal.highlight}")
#let c-gold = rgb("{pal.tip_border}")
#let c-def-fill = rgb("{design.DEFINITION.fill}")
#let c-def-border = rgb("{design.DEFINITION.border}")
#let c-ex-fill = rgb("{design.EXAMPLE.fill}")
#let c-ex-border = rgb("{design.EXAMPLE.border}")
#let c-key-fill = rgb("{design.KEY_POINTS.fill}")
#let c-key-border = rgb("{design.KEY_POINTS.border}")
#let c-sum-fill = rgb("{design.SUMMARY.fill}")
#let c-sum-border = rgb("{design.SUMMARY.border}")
#let c-form-fill = rgb("{design.FORMULA.fill}")
#let c-form-border = rgb("{design.FORMULA.border}")
#let c-quote-fill = rgb("{design.QUOTE.fill}")
#let c-quote-border = rgb("{design.QUOTE.border}")
#let c-qa-fill = rgb("{design.PRACTICE_QA.fill}")
#let c-qa-border = rgb("{design.PRACTICE_QA.border}")
#let c-pit-fill = rgb("{pal.warn_fill}")
#let c-pit-border = rgb("{pal.warn_border}")
#let c-obj-fill = rgb("{pal.note_fill}")
#let c-obj-border = rgb("{pal.note_border}")
#let c-glance-fill = rgb("{design.GLANCE.fill}")
#let c-glance-border = rgb("{design.GLANCE.border}")

'''


def _preamble_specs(callouts_dict: str, tips_dict: str) -> str:
    """The ``callout-specs`` / ``tip-specs`` dictionaries."""
    return f'''#let callout-specs = (
{callouts_dict}
)

#let tip-specs = (
{tips_dict}
)

'''


def _preamble_helpers() -> str:
    """Persian-digit, custom icon, and vector ornament helpers."""
    ornament_path = _ornament_divider_path()
    ornament_body = (
        f'image("{ornament_path}", width: w)'
        if ornament_path
        else 'line(length: w, stroke: 0.8pt + c-gold)'
    )
    return f'''#let fa-digits(val) = {{
  let s = str(val)
  s.replace("0", "۰").replace("1", "۱").replace("2", "۲").replace("3", "۳").replace("4", "۴").replace("5", "۵").replace("6", "۶").replace("7", "۷").replace("8", "۸").replace("9", "۹")
}}

#let gamas-icon(path, size: 13pt) = {{
  if path != "" {{
    box(baseline: -2.2pt, image(path, width: size, height: size))
  }} else {{
    box(baseline: -1pt, rect(width: 5pt, height: 5pt, radius: 1pt, fill: c-teal-500))
  }}
}}

#let gamas-diamond(col, size: 5pt) = box(
  baseline: -0.6pt,
  rotate(45deg, reflow: true, rect(width: size, height: size, radius: 0.6pt, fill: col)),
)

#let gamas-ornament(w: 120pt) = {{
  {ornament_body}
}}

'''


def _preamble_text() -> str:
    """Base text/paragraph settings plus inline-highlight helpers."""
    typ = THEME.type
    return f'''#set text(
  font: "Vazirmatn",
  size: {typ.body - 0.4:.2f}pt,
  lang: "fa",
  region: "ir",
  dir: rtl,
  fill: c-body,
)

#set par(
  justify: true,
  leading: 0.78em,
  spacing: 0.72em,
)

// Professor-emphasized inline highlight: wraps cleanly across line breaks.
#let gamas-em(body) = highlight(
  fill: c-highlight,
  top-edge: "ascender",
  bottom-edge: "descender",
  extent: 1pt,
  radius: 2.5pt,
)[#text(weight: "bold", fill: c-navy-900)[#body]]

'''


def _preamble_backgrounds() -> str:
    """Redesigned editorial cover and double-accent body page backgrounds."""
    frame = pdf_frame()
    return f'''// --- Cover background (Page 1 only) ---
#let cover-bg = {{
  let pw = {frame.page_width:.2f}pt
  let ph = {frame.page_height:.2f}pt
  let fi = {frame.frame_inset:.2f}pt
  // Warm editorial ivory canvas
  place(top + left, rect(width: pw, height: ph, fill: c-cream-50, stroke: none))
  // Subtle top editorial navy bar (above frame inset, decorative accent)
  place(top + left, rect(width: pw, height: 10pt, fill: c-navy-950, stroke: none))
  place(top + left, dy: 10pt, rect(width: pw, height: 2pt, fill: c-gold, stroke: none))
  // Bottom matching editorial bar
  place(bottom + left, dy: -10pt, rect(width: pw, height: 1.5pt, fill: c-cyan-500, stroke: none))
  place(bottom + left, rect(width: pw, height: 10pt, fill: c-navy-950, stroke: none))
  // Outer deep navy architectural frame + inner warm-gold hairline
  place(top + left, dx: fi, dy: fi, rect(
    width: pw - 2 * fi,
    height: ph - 2 * fi,
    stroke: 1.1pt + c-navy-900,
    radius: 3pt,
    fill: none,
  ))
  place(top + left, dx: fi + 4.5pt, dy: fi + 4.5pt, rect(
    width: pw - 2 * (fi + 4.5pt),
    height: ph - 2 * (fi + 4.5pt),
    stroke: 0.5pt + c-gold,
    radius: 2pt,
    fill: none,
  ))
  // Subtle geometric corner accents on the cover frame
  for (cx, cy) in ((fi + 4.5pt, fi + 4.5pt), (pw - fi - 10.5pt, fi + 4.5pt), (fi + 4.5pt, ph - fi - 10.5pt), (pw - fi - 10.5pt, ph - fi - 10.5pt)) {{
    place(top + left, dx: cx, dy: cy, rect(width: 6pt, height: 6pt, fill: c-navy-900, stroke: none))
  }}
}}

// --- Body page background (crisp double-accent textbook frame) ---
#let body-bg = {{
  let pw = {frame.page_width:.2f}pt
  let ph = {frame.page_height:.2f}pt
  let fi = {frame.frame_inset:.2f}pt
  place(top + left, dx: fi, dy: fi, rect(
    width: pw - 2 * fi,
    height: ph - 2 * fi,
    stroke: 0.6pt + c-border,
    radius: 2pt,
    fill: none,
  ))
  place(top + left, dx: fi + 3pt, dy: fi + 3pt, rect(
    width: pw - 2 * (fi + 3pt),
    height: ph - 2 * (fi + 3pt),
    stroke: 0.25pt + c-line,
    radius: 1.5pt,
    fill: none,
  ))
  // Subtle top-right & top-left accent corner ticks
  place(top + left, dx: fi, dy: fi, line(length: 14pt, stroke: 1.3pt + c-teal-600))
  place(top + left, dx: pw - fi - 14pt, dy: fi, line(length: 14pt, stroke: 1.3pt + c-gold))
}}

'''


def _preamble_header_footer(safe_title: str) -> str:
    """Redesigned editorial running header and ornamental footer."""
    return f'''// --- Body running header & footer (kept strictly inside QA header/footer bands) ---
#let body-header = {{
  set text(size: 8.1pt)
  grid(
    columns: (1fr, auto),
    align: (right + bottom, left + bottom),
    text(fill: c-muted, weight: "medium")[{safe_title}],
    [#gamas-diamond(c-gold, size: 4pt) #h(4pt) #text(dir: ltr, weight: "bold", fill: c-navy-900, tracking: 1.1pt)[GAMAS]],
  )
  v(-1.5pt)
  grid(
    columns: (1fr, 34pt),
    line(length: 100%, stroke: 0.5pt + c-line),
    line(length: 100%, stroke: 1.2pt + c-teal-500),
  )
}}

#let body-footer = context {{
  let pg = counter(page).get().first()
  set text(size: 8.1pt, fill: c-muted)
  line(length: 100%, stroke: 0.45pt + c-line)
  v(-4pt)
  grid(
    columns: (1fr, auto, 1fr),
    align: (right + horizon, center + horizon, left + horizon),
    text(size: 7.6pt, fill: c-muted)[دستیار هوشمند مطالعهٔ گاماس],
    box(
      fill: c-cream-100,
      stroke: 0.5pt + c-gold,
      radius: 9pt,
      inset: (x: 9pt, y: 1.5pt),
    )[#text(weight: "bold", fill: c-navy-900, size: 8.2pt)[صفحهٔ #fa-digits(pg)]],
    text(dir: ltr, size: 7.6pt, weight: "bold", fill: c-teal-700, tracking: 0.8pt)[GAMAS],
  )
}}

'''


def _preamble_page() -> str:
    """Page geometry wiring the backgrounds and header/footer."""
    frame = pdf_frame()
    return f'''#set page(
  width: {frame.page_width:.2f}pt,
  height: {frame.page_height:.2f}pt,
  margin: (
    left: {frame.margin_lr:.2f}pt,
    right: {frame.margin_lr:.2f}pt,
    top: {frame.margin_top:.2f}pt,
    bottom: {frame.margin_bottom:.2f}pt,
  ),
  header-ascent: 16pt,
  footer-descent: 15pt,
  background: body-bg,
  header: body-header,
  footer: body-footer,
)

'''


def _preamble_outline() -> str:
    """Styled outline entries and the invisible heading override."""
    return '''// --- Styled Outline (Table of Contents) ---
#show outline.entry: it => {
  let loc = it.element.location()
  let pg = counter(page).at(loc).first()
  link(loc, block(
    width: 100%,
    below: 3.5pt,
    inset: (x: 6pt, y: 4.2pt),
    fill: c-cream-50,
    stroke: (right: 2.4pt + c-teal-500, bottom: 0.4pt + c-line, top: 0.35pt + c-line, left: 0.35pt + c-line),
    radius: (left: 3.5pt),
  )[
    #grid(
      columns: (1fr, auto),
      gutter: 10pt,
      align: (right + horizon, left + horizon),
      text(weight: "bold", fill: c-navy-900, size: 9.4pt)[#it.element.body],
      box(
        fill: c-navy-900,
        inset: (x: 7pt, y: 2pt),
        radius: 3pt,
      )[#text(weight: "bold", fill: c-on-dark, size: 8.2pt)[صفحهٔ #fa-digits(pg)]],
    )
  ])
}

// --- Headings (invisible visual override: components supply styled banners) ---
#show heading.where(level: 1): it => {
  it
}

'''


def _preamble_headings() -> str:
    """Redesigned display headings, subheadings, and editorial chapter banners."""
    typ = THEME.type
    spc = THEME.space
    chapter_icon = _ui_icon_path("chapter")
    return f'''// --- Editorial Components ---
#let gamas-display-heading(label, icon: "") = block(sticky: true, above: {spc.md:.1f}pt, below: 6pt)[
  #grid(
    columns: (auto, 1fr),
    gutter: 6.5pt,
    align: (right + horizon, right + horizon),
    if icon != "" {{ gamas-icon(icon, size: 15pt) }} else {{ rect(width: 4pt, height: 14pt, radius: 1.5pt, fill: c-teal-600) }},
    text(size: {typ.h2:.1f}pt, weight: "bold", fill: c-navy-900)[#label],
  )
  #v(-2pt)
  #grid(
    columns: (56pt, 1fr),
    line(length: 100%, stroke: 1.8pt + c-teal-500),
    line(length: 100%, stroke: 0.45pt + c-line),
  )
]

#let gamas-subheading(label, icon: "") = block(sticky: true, above: 9pt, below: 5pt)[
  #grid(
    columns: (auto, 1fr),
    gutter: 6pt,
    align: (right + horizon, right + horizon),
    if icon != "" {{ gamas-icon(icon, size: 13pt) }} else {{ rect(width: 3.5pt, height: 11.5pt, radius: 1.5pt, fill: c-teal-500) }},
    text(size: {typ.h3:.1f}pt, weight: "bold", fill: c-navy-800)[#label],
  )
  #v(-3pt)
  #line(length: 100%, stroke: 0.4pt + c-line)
]

#let gamas-chapter(chapter-num, title-body, outline-text, locators: none) = {{
  block(sticky: true, above: 13pt, below: 8pt, breakable: false)[
    #block(
      width: 100%,
      fill: c-navy-900,
      stroke: (bottom: 2.2pt + c-gold, right: 4pt + c-cyan-500),
      radius: (top-left: 5pt, bottom-left: 5pt, top-right: 4pt, bottom-right: 4pt),
      inset: (x: 11pt, y: 8.5pt),
    )[
      #grid(
        columns: if chapter-num != none {{ (auto, 1fr, auto) }} else {{ (auto, 1fr) }},
        gutter: 9pt,
        align: (center + horizon, right + horizon, left + horizon),
        ..if chapter-num != none {{
          (
            box(
              fill: c-teal-600,
              stroke: 0.7pt + c-gold,
              radius: 4.5pt,
              inset: (x: 8pt, y: 4pt),
            )[#align(center)[
              #text(size: 7pt, fill: c-cream-50)[فصل] \\
              #text(size: 11pt, weight: "bold", fill: white)[#chapter-num]
            ]],
          )
        }} else {{
          (gamas-icon("{chapter_icon}", size: 16pt),)
        }},
        [
          #show heading.where(level: 1): it => text(
            size: {typ.banner - 0.6:.1f}pt,
            weight: "bold",
            fill: c-on-dark,
          )[#title-body]
          #heading(level: 1, outlined: true)[#outline-text]
        ],
        ..if chapter-num != none {{
          (gamas-icon("{chapter_icon}", size: 15pt),)
        }} else {{ () }}
      )
    ]
    #v(4pt)
    #align(center)[#gamas-ornament(w: 118pt)]
    #if locators != none [
      #v(2pt)
      #text(size: 8pt, fill: c-muted)[#locators]
    ]
  ]
}}

'''


def _preamble_cards() -> str:
    """Redesigned card, definition, formula and example components with SVG icons."""
    def_icon = _ui_icon_path("definition")
    form_icon = _ui_icon_path("formula")
    ex_icon = _ui_icon_path("example")
    return f'''#let gamas-card(fill-col, border-col, body, pad-x: 11pt, pad-y: 8.5pt, breakable: true) = block(
  width: 100%,
  breakable: breakable,
  above: 4pt,
  below: 7pt,
  fill: fill-col,
  stroke: (
    right: 3.4pt + border-col,
    left: 0.45pt + c-line,
    top: 0.45pt + c-line,
    bottom: 0.45pt + c-line,
  ),
  radius: (left: 5pt),
  inset: (x: pad-x, y: pad-y),
)[#body]

#let gamas-definition(term, term-en: none, body) = block(
  width: 100%,
  breakable: false,
  above: 5pt,
  below: 7pt,
  fill: c-def-fill,
  stroke: (
    right: 3.6pt + c-navy-900,
    left: 0.5pt + c-def-border,
    top: 0.5pt + c-def-border,
    bottom: 0.5pt + c-def-border,
  ),
  radius: (left: 5pt),
  inset: (x: 11pt, y: 8pt),
)[
  #grid(
    columns: if term-en != none {{ (auto, 1fr, auto) }} else {{ (auto, 1fr) }},
    gutter: 7pt,
    align: (right + horizon, right + horizon, left + horizon),
    gamas-icon("{def_icon}", size: 13.5pt),
    text(weight: "bold", fill: c-navy-900, size: 10.3pt)[#term],
    ..if term-en != none {{
      (box(
        fill: white,
        stroke: 0.65pt + c-teal-500,
        inset: (x: 7pt, y: 2pt),
        radius: 3.5pt,
      )[#text(dir: ltr, size: 8.5pt, weight: "bold", fill: c-teal-700)[#term-en]],)
    }} else {{ () }}
  )
  #v(4pt)
  #text(fill: c-body, size: 9.9pt)[#body]
]

#let gamas-formula(body, is-ltr: false) = block(
  width: 100%,
  breakable: false,
  above: 5pt,
  below: 7pt,
  fill: c-form-fill,
  stroke: 0.9pt + c-form-border,
  radius: 5.5pt,
  inset: (x: 12pt, y: 8.5pt),
)[
  #grid(
    columns: (auto, 1fr),
    gutter: 6pt,
    align: (right + horizon, right + horizon),
    gamas-icon("{form_icon}", size: 13pt),
    box(
      fill: white,
      stroke: 0.5pt + c-form-border,
      inset: (x: 6.5pt, y: 1.5pt),
      radius: 3pt,
    )[#text(size: 7.9pt, weight: "bold", fill: c-teal-700)[فرمول / رابطهٔ علمی]],
  )
  #v(5pt)
  #if is-ltr [
    #block(width: 100%, fill: white, stroke: 0.45pt + c-line, radius: 4pt, inset: (x: 10pt, y: 6pt))[
      #set text(dir: ltr)
      #set par(justify: false)
      #align(center)[#text(weight: "bold", size: 10.6pt, fill: c-navy-900)[#body]]
    ]
  ] else [
    #block(width: 100%, fill: white, stroke: 0.45pt + c-line, radius: 4pt, inset: (x: 10pt, y: 6pt))[
      #align(center)[#text(weight: "bold", size: 10.3pt, fill: c-navy-900)[#body]]
    ]
  ]
]

#let gamas-example(num, body, breakable: false) = block(
  width: 100%,
  breakable: breakable,
  above: 4.5pt,
  below: 7pt,
  fill: c-ex-fill,
  stroke: (
    right: 3.6pt + c-success,
    left: 0.5pt + c-ex-border,
    top: 0.5pt + c-ex-border,
    bottom: 0.5pt + c-ex-border,
  ),
  radius: (left: 5pt),
  inset: (x: 11pt, y: 8pt),
)[
  #block(sticky: true, below: 4pt)[
    #grid(
      columns: (auto, auto, 1fr),
      gutter: 5.5pt,
      align: (right + horizon, right + horizon, right + horizon),
      gamas-icon("{ex_icon}", size: 13pt),
      box(
        fill: c-success,
        inset: (x: 6.5pt, y: 1.8pt),
        radius: 3pt,
      )[#text(size: 8pt, weight: "bold", fill: white)[مثال #fa-digits(num)]],
      [],
    )
  ]
  #text(fill: c-ink, size: 9.9pt)[#body]
]

'''


def _preamble_callouts() -> str:
    """Redesigned callout, tip, high-yield, steps and Q&A components."""
    qa_icon = _ui_icon_path("qa")
    key_icon = _ui_icon_path("key")
    return f'''#let gamas-callout(kind, body, breakable: false) = {{
  let spec = callout-specs.at(kind, default: callout-specs.at("نکته"))
  block(
    width: 100%,
    breakable: breakable,
    above: 5pt,
    below: 7pt,
    fill: spec.fill,
    stroke: (
      right: 3.8pt + spec.title-color,
      left: 0.55pt + spec.border,
      top: 0.55pt + spec.border,
      bottom: 0.55pt + spec.border,
    ),
    radius: (left: 5pt),
    inset: (x: 11pt, y: 8.5pt),
  )[
    #block(sticky: true, below: 3.5pt)[
      #grid(
        columns: (auto, 1fr),
        gutter: 6pt,
        align: (right + horizon, right + horizon),
        gamas-icon(spec.icon, size: 13.5pt),
        text(weight: "bold", size: 9.5pt, fill: spec.title-color)[#spec.label],
      )
    ]
    #text(fill: spec.body-color, size: 9.9pt)[#body]
  ]
}}

#let gamas-tip(kind, body, breakable: false) = {{
  let spec = tip-specs.at(kind, default: tip-specs.at("کاربردی"))
  block(
    width: 100%,
    breakable: breakable,
    above: 4.5pt,
    below: 6.5pt,
    fill: spec.fill,
    stroke: (
      right: 3.6pt + spec.border,
      left: 0.5pt + spec.border,
      top: 0.5pt + spec.border,
      bottom: 0.5pt + spec.border,
    ),
    radius: (left: 5pt),
    inset: (x: 11pt, y: 8pt),
  )[
    #block(sticky: true, below: 3.5pt)[
      #grid(
        columns: (auto, auto, 1fr),
        gutter: 5.5pt,
        align: (right + horizon, right + horizon, right + horizon),
        gamas-icon(spec.icon, size: 13pt),
        box(
          fill: if kind == "آزمونی" {{ c-teal-600 }} else {{ spec.title-color }},
          inset: (x: 6.5pt, y: 1.8pt),
          radius: 3pt,
        )[#text(size: 8pt, weight: "bold", fill: white)[نکتهٔ #kind]],
        [],
      )
    ]
    #text(fill: spec.body-color, size: 9.9pt)[#body]
  ]
}}

#let gamas-high-yield(title, items, fill-col: c-key-fill, border-col: c-key-border, title-col: c-teal-700, icon: "{key_icon}") = block(
  width: 100%,
  breakable: true,
  above: 5pt,
  below: 8pt,
  fill: fill-col,
  stroke: (
    right: 3.6pt + title-col,
    left: 0.5pt + border-col,
    top: 0.5pt + border-col,
    bottom: 0.5pt + border-col,
  ),
  radius: (left: 5pt),
  inset: (x: 11pt, y: 8.5pt),
)[
  #block(sticky: true, below: 4.5pt)[
    #grid(
      columns: (auto, 1fr),
      gutter: 6pt,
      align: (right + horizon, right + horizon),
      gamas-icon(icon, size: 13.5pt),
      text(weight: "bold", size: 9.8pt, fill: title-col)[#title],
    )
  ]
  #for item in items [
    #grid(
      columns: (auto, 1fr),
      gutter: 6.5pt,
      align: (right + top, right + top),
      gamas-diamond(title-col, size: 4.2pt),
      text(size: 9.8pt, fill: c-ink)[#item],
    )
    #v(2.5pt)
  ]
]

#let gamas-steps(items) = block(width: 100%, above: 4pt, below: 8pt)[
  #for (idx, item) in items.enumerate() [
    #block(
      width: 100%,
      breakable: false,
      below: 4.5pt,
      fill: if calc.rem(idx, 2) == 0 {{ c-cream-50 }} else {{ white }},
      stroke: (right: 2.6pt + if calc.rem(idx, 2) == 0 {{ c-teal-600 }} else {{ c-navy-800 }}, left: 0.45pt + c-line, top: 0.45pt + c-line, bottom: 0.45pt + c-line),
      radius: (left: 4.5pt),
      inset: (x: 9pt, y: 6.5pt),
    )[
      #grid(
        columns: (auto, 1fr),
        gutter: 8.5pt,
        align: (center + horizon, right + horizon),
        box(
          width: 21pt,
          height: 21pt,
          radius: 10.5pt,
          fill: c-navy-900,
          stroke: 0.8pt + c-gold,
        )[#align(center + horizon)[#text(size: 8.8pt, weight: "bold", fill: white)[#fa-digits(idx + 1)]]],
        text(size: 9.9pt, fill: c-body)[#item],
      )
    ]
  ]
]

#let gamas-qa(num, kind, question, answer: none) = block(
  width: 100%,
  breakable: false,
  above: 5pt,
  below: 7pt,
  fill: white,
  stroke: 0.7pt + c-qa-border,
  radius: 5.5pt,
  clip: true,
)[
  #block(
    width: 100%,
    fill: c-qa-fill,
    stroke: (bottom: 0.55pt + c-qa-border),
    inset: (x: 11pt, y: 7.5pt),
  )[
    #grid(
      columns: (auto, auto, 1fr, auto),
      gutter: 6.5pt,
      align: (right + top, right + top, right + top, left + top),
      gamas-icon("{qa_icon}", size: 13.5pt),
      box(
        fill: c-navy-900,
        inset: (x: 6pt, y: 1.8pt),
        radius: 3pt,
      )[#text(size: 8.1pt, weight: "bold", fill: white)[پرسش #fa-digits(num)]],
      text(weight: "bold", size: 9.9pt, fill: c-navy-900)[#question],
      ..if kind != "" {{
        (box(
          fill: white,
          stroke: 0.5pt + c-qa-border,
          inset: (x: 5.5pt, y: 1.5pt),
          radius: 3pt,
        )[#text(size: 7.7pt, weight: "bold", fill: c-teal-700)[#kind]],)
      }} else {{ () }}
    )
  ]
  #if answer != none [
    #block(
      width: 100%,
      fill: white,
      inset: (x: 11pt, y: 7.5pt),
    )[
      #text(weight: "bold", size: 9.2pt, fill: c-teal-700)[پاسخ: ]
      #text(size: 9.8pt, fill: c-body)[#answer]
    ]
  ]
]
'''


def _preamble(title: str) -> str:
    """Emit Typst palette tokens, page setup, headers/footers, and components."""
    safe_title, doc_title = _preamble_titles(title)
    return "".join([
        _preamble_palette(doc_title),
        _preamble_specs(_callout_specs_dict(), _tip_specs_dict()),
        _preamble_helpers(),
        _preamble_text(),
        _preamble_backgrounds(),
        _preamble_header_footer(safe_title),
        _preamble_page(),
        _preamble_outline(),
        _preamble_headings(),
        _preamble_cards(),
        _preamble_callouts(),
    ])


def _cover_markup(notes: StructuredNotes) -> str:
    """Render Page 1 redesigned editorial cover matching the Gamas identity."""
    topic = topic_for(booklet_text(notes))
    monogram = _asset_typst_path("brand/monogram")
    hero = _asset_typst_path(topic.cover)

    title_markup = _typst_inline(
        notes.display_title,
        highlight_emphasis=False,
        style_latin=False,
        emphasis_color="c-on-dark",
    )
    subtitle_markup = (
        _typst_inline(
            notes.subtitle,
            highlight_emphasis=False,
            style_latin=False,
            emphasis_color="c-cyan-300",
        )
        if notes.subtitle
        else ""
    )

    stats: list[tuple[str, str]] = []
    if notes.sections:
        stats.append((to_persian_digits(len(notes.sections)), "فصل آموزشی"))
    term_count = len(notes.glossary) + sum(len(s.definitions) for s in notes.sections)
    if term_count:
        stats.append((to_persian_digits(term_count), "اصطلاح علمی"))
    table_count = sum(len(s.all_tables) for s in notes.sections)
    if table_count:
        stats.append((to_persian_digits(table_count), "جدول مقایسه‌ای"))
    qa_count = len(notes.practice_questions) + len(notes.review_questions)
    if qa_count:
        stats.append((to_persian_digits(qa_count), "پرسش تمرینی"))

    parts: list[str] = [
        "#page(background: cover-bg, header: none, footer: none)[",
        "  #set par(justify: false)",
        '  #align(center)[#text(size: 10.2pt, fill: c-navy-800, weight: "bold")[به نام خدا]]',
        "  #v(5pt)",
    ]

    # Top editorial masthead: Brand crest + GAMAS lockup + Topic pill
    logo_cell = (
        f'image("{monogram}", width: 1.55cm, height: 1.55cm)'
        if monogram
        else 'box(width: 1.4cm, height: 1.4cm, radius: 0.7cm, fill: c-navy-900)[#align(center + horizon)[#text(fill: c-gold, weight: "bold", size: 14pt)[G]]]'
    )
    parts.extend([
        "  #block(width: 100%, inset: (x: 4pt, y: 4pt), stroke: (bottom: 0.6pt + c-line))[",
        "    #grid(",
        "      columns: (auto, 1fr, auto),",
        "      gutter: 10pt,",
        "      align: (right + horizon, right + horizon, left + horizon),",
        f"      {logo_cell},",
        "      stack(dir: ttb, spacing: 2.5pt,",
        '        text(dir: ltr, size: 15.5pt, weight: "bold", fill: c-navy-900, tracking: 1.8pt)[GAMAS],',
        '        text(size: 8.3pt, weight: "bold", fill: c-teal-700)[دستیار هوشمند مطالعه و تدوین علمی],',
        "      ),",
        f'      box(fill: c-navy-900, stroke: 0.7pt + c-gold, radius: 12pt, inset: (x: 10pt, y: 4pt))['
        f'#text(size: 8.2pt, weight: "bold", fill: c-on-dark)[جزوهٔ علمی · {_escape_typst(topic.label)}]],',
        "    )",
        "  ]",
        "  #v(10pt)",
    ])

    # Full-width framed editorial hero visual showcase
    if hero:
        parts.extend([
            "  #block(",
            "    width: 100%,",
            "    radius: 7pt,",
            "    clip: true,",
            "    stroke: 1.1pt + c-navy-900,",
            f'  )[#image("{hero}", width: 100%)]',
            "  #v(10pt)",
        ])

    # Monumental dark-navy editorial title card with gold accent bar
    parts.extend([
        "  #block(",
        "    width: 100%,",
        "    fill: c-navy-900,",
        "    stroke: (top: 2.6pt + c-gold, bottom: 1.4pt + c-cyan-500),",
        "    radius: 7pt,",
        "    inset: (x: 18pt, y: 14pt),",
        "  )[",
        f'    #align(center)[#text(size: 18.5pt, weight: "bold", fill: c-on-dark)[{title_markup}]]',
    ])
    if subtitle_markup:
        parts.append("    #v(6pt)")
        parts.append(
            f'    #align(center)[#text(size: 10.2pt, fill: c-cyan-300)[{subtitle_markup}]]'
        )
    parts.append("  ]")

    # KPI Stat Strip (up to 4 clean academic metrics)
    if stats:
        shown_stats = stats[:4]
        stat_cells = ", ".join(
            "block(width: 100%, fill: white, stroke: (top: 2pt + c-teal-500, left: 0.45pt + c-line, right: 0.45pt + c-line, bottom: 0.45pt + c-line), radius: 5pt, inset: (x: 6pt, y: 6pt))["
            f'#align(center)[#text(weight: "bold", size: 12pt, fill: c-navy-900)[{_escape_typst(val)}] \\ '
            f'#text(size: 7.9pt, fill: c-muted)[{_escape_typst(lbl)}]]]'
            for val, lbl in shown_stats
        )
        col_spec = ", ".join(["1fr"] * len(shown_stats))
        parts.append("  #v(9pt)")
        parts.append(f"  #grid(columns: ({col_spec}), gutter: 7pt, {stat_cells})")

    # Dynamic 2-column Session Roadmap Preview on Cover (when 2+ chapters exist)
    if len(notes.sections) >= 2:
        preview_sections = notes.sections[:6]
        roadmap_items: list[str] = []
        for idx, sec in enumerate(preview_sections, start=1):
            num_fa = to_persian_digits(f"{idx:02d}")
            sec_title = _escape_typst(_truncate_title(sec.heading, max_len=38))
            roadmap_items.append(
                "block(width: 100%, fill: white, stroke: 0.45pt + c-line, radius: 4pt, inset: (x: 7pt, y: 4.5pt))["
                "#grid(columns: (auto, 1fr), gutter: 6pt, align: (right + horizon, right + horizon), "
                f'box(fill: c-teal-600, radius: 3pt, inset: (x: 5pt, y: 1.5pt))[#text(size: 7.6pt, weight: "bold", fill: white)[{num_fa}]], '
                f'text(size: 8.3pt, weight: "bold", fill: c-navy-900)[{sec_title}])]'
            )
        extra_note = ""
        if len(notes.sections) > 6:
            more = to_persian_digits(len(notes.sections) - 6)
            extra_note = (
                f'  #v(3pt)\n  #align(left)[#text(size: 7.8pt, fill: c-muted)[و {more} فصل دیگر در فهرست مطالب]]'
            )
        parts.extend([
            "  #v(9pt)",
            "  #block(width: 100%, fill: c-cream-100, stroke: 0.55pt + c-gold, radius: 6pt, inset: (x: 10pt, y: 8pt))[",
            '    #text(size: 8.5pt, weight: "bold", fill: c-navy-800)[نقشهٔ سریع فصل‌های این درس]',
            "    #v(5pt)",
            f"    #grid(columns: (1fr, 1fr), gutter: 5.5pt, {', '.join(roadmap_items)})",
        ])
        if extra_note:
            parts.append(extra_note)
        parts.append("  ]")

    parts.extend([
        "  #v(1fr)",
        "  #align(center)[#gamas-ornament(w: 110pt)]",
        "  #v(5pt)",
        "  #block(",
        "    width: 100%,",
        "    fill: c-quote-fill,",
        "    stroke: (right: 3pt + c-gold, left: 0.45pt + c-quote-border, top: 0.45pt + c-quote-border, bottom: 0.45pt + c-quote-border),",
        "    radius: (left: 4.5pt),",
        "    inset: (x: 12pt, y: 6.5pt),",
        f'  )[#align(center)[#text(size: 9.2pt, fill: c-navy-800)[«{_escape_typst(QUOTE_TEXT)}»]]]',
        "  #v(5pt)",
        '  #align(center)[#text(size: 8pt, fill: c-muted)[Gamas · دستیار مطالعهٔ هوشمند · ویرایش علمی خودکار]]',
        "]",
        "#counter(page).update(1)",
    ])
    return "\n".join(parts)


def _table_markup(table: NoteTable) -> str:
    """Render a comparative table with repeating navy header and zebra rows."""
    headers = list(table.headers) or [""]
    width = len(headers)
    rows = [list(row) + [""] * (width - len(row)) for row in table.rows]
    weights = _column_fractions(headers, rows)
    col_spec = ", ".join(f"{w}fr" for w in weights)

    out: list[str] = ["\n#block(width: 100%, above: 6pt, below: 9pt)["]
    if table.caption:
        cap = _typst_inline(table.caption, highlight_emphasis=False)
        out.append(
            "  #block(width: 100%, sticky: true, fill: c-cream-100, "
            "stroke: (bottom: 1.2pt + c-gold, top: 0.45pt + c-line, left: 0.45pt + c-line, right: 0.45pt + c-line), "
            f'radius: (top: 4.5pt), inset: (x: 9pt, y: 5pt))[#text(weight: "bold", size: 9.2pt, fill: c-navy-900)[{cap}]]'
        )
        out.append("  #v(-1pt)")

    out.extend([
        "  #set par(justify: false, leading: 0.62em)",
        "  #table(",
        f"    columns: ({col_spec}),",
        "    align: right + horizon,",
        "    inset: (x: 7pt, y: 5.5pt),",
        "    stroke: 0.45pt + c-line,",
        "    fill: (_, y) => if y == 0 { c-navy-900 } else if calc.rem(y, 2) == 0 { c-zebra } else { white },",
        "    table.header(",
    ])
    for header in headers:
        h_text = _typst_inline(
            header or " ",
            highlight_emphasis=False,
            style_latin=False,
            emphasis_color="c-on-dark",
        )
        out.append(f'      text(weight: "bold", size: 9.2pt, fill: c-on-dark)[{h_text}],')
    out.append("    ),")

    for row in rows:
        for col_idx, cell in enumerate(row[:width]):
            c_text = _typst_inline(cell or " ", highlight_emphasis=True)
            if col_idx == 0:
                out.append(f'    text(weight: "bold", size: 9.1pt, fill: c-navy-900)[{c_text}],')
            else:
                out.append(f"    text(size: 9.1pt, fill: c-body)[{c_text}],")
    out.append("  )")
    out.append("]")
    return "\n".join(out)


def _definitions_markup(section: NoteSection) -> list[str]:
    """Render the chapter's terminology definitions."""
    parts: list[str] = []
    for definition in section.definitions:
        term = _typst_inline(definition.term, highlight_emphasis=False, style_latin=False)
        body = _typst_inline(definition.definition)
        if definition.term_en:
            en_esc = _escape_typst(_clean_text(definition.term_en))
            parts.append(f"#gamas-definition([{term}], term-en: [{en_esc}], [{body}])")
        else:
            parts.append(f"#gamas-definition([{term}], [{body}])")
    return parts


def _bullets_markup(section: NoteSection) -> list[str]:
    """Render the chapter's bullet list block."""
    if not section.bullets:
        return []
    parts: list[str] = ["#block(width: 100%, above: 9pt, below: 7pt)["]
    for bullet in section.bullets:
        b_text = _typst_inline(bullet)
        parts.append(
            "  #grid(columns: (auto, 1fr), gutter: 6.5pt, align: (right + top, right + top), "
            f'gamas-diamond(c-teal-600, size: 4pt), [{b_text}])'
        )
        parts.append("  #v(4pt)")
    parts.append("]")
    return parts


_LEADING_STEP_NUM_RE = re.compile(
    r"^\s*(?:مرحلهٔ?\s*)?[0-9۰-۹٠-٩]+\s*[.):\-–—]\s*"
)


def _strip_leading_step_number(step: str) -> str:
    """Strip a redundant leading step number since ``#gamas-steps`` renders its own badge."""
    cleaned = _LEADING_STEP_NUM_RE.sub("", step, count=1).strip()
    return cleaned if cleaned else step


def _steps_markup(section: NoteSection) -> list[str]:
    """Render the chapter's procedure steps."""
    if not section.steps:
        return []
    step_items = ", ".join(
        f"[{_typst_inline(_strip_leading_step_number(step))}]" for step in section.steps
    )
    steps_icon = _ui_icon_path("steps")
    return [
        f'#gamas-subheading("مراحل و روند انجام", icon: "{steps_icon}")',
        f"#gamas-steps(({step_items},))",
    ]


def _formulas_markup(section: NoteSection) -> list[str]:
    """Render the chapter's formulas, preserving LTR/RTL detection."""
    if not section.formulas:
        return []
    formula_icon = _ui_icon_path("formula")
    parts: list[str] = [f'#gamas-subheading("فرمول‌ها و روابط علمی", icon: "{formula_icon}")']
    for formula in section.formulas:
        is_ltr = _is_ltr_formula(formula)
        f_text = _typst_inline(formula, highlight_emphasis=False, style_latin=not is_ltr)
        ltr_flag = "true" if is_ltr else "false"
        parts.append(f"#gamas-formula([{f_text}], is-ltr: {ltr_flag})")
    return parts


def _examples_markup(section: NoteSection) -> list[str]:
    """Render the chapter's worked examples."""
    if not section.examples:
        return []
    ex_icon = _ui_icon_path("example")
    parts: list[str] = [f'#gamas-subheading("مثال‌های کاربردی", icon: "{ex_icon}")']
    for ex_idx, example in enumerate(section.examples, start=1):
        breakable = "true" if len(example) > 750 else "false"
        parts.append(f"#gamas-example({ex_idx}, [{_typst_inline(example)}], breakable: {breakable})")
    return parts


def _callouts_markup(section: NoteSection) -> list[str]:
    """Render the chapter's callout notes."""
    parts: list[str] = []
    for callout in section.callouts:
        kind_esc = _escape_typst_string(callout.kind)
        breakable = "true" if len(callout.text) > 750 else "false"
        parts.append(
            f'#gamas-callout("{kind_esc}", [{_typst_inline(callout.text)}], breakable: {breakable})'
        )
    return parts


def _section_key_points_markup(section: NoteSection) -> list[str]:
    """Render the chapter's own high-yield key points."""
    if not section.key_points:
        return []
    kp_items = ", ".join(f"[{_typst_inline(kp)}]" for kp in section.key_points)
    return [f'#gamas-high-yield("نکته‌های کلیدی این فصل", ({kp_items},))']


def _section_markup(section: NoteSection, index: int) -> str:
    """Render one structured chapter with all educational blocks."""
    ch_num = to_persian_digits(index)
    heading_plain = strip_emphasis_markers(_clean_text(section.heading))
    heading_body = _typst_inline(
        section.heading,
        highlight_emphasis=False,
        style_latin=False,
        emphasis_color="c-on-dark",
    )
    outline_entry = _escape_typst(f"فصل {ch_num}: {heading_plain}")
    locators = (
        f'"منبع: {_escape_typst_string("، ".join(section.source_locators))}"'
        if section.source_locators
        else "none"
    )
    parts: list[str] = [
        f'#gamas-chapter("{ch_num}", [{heading_body}], [{outline_entry}], locators: {locators})'
    ]

    for paragraph in section.paragraphs:
        body = _typst_inline(paragraph)
        if body:
            parts.append(f"{body}\n")

    parts.extend(_definitions_markup(section))
    parts.extend(_bullets_markup(section))
    parts.extend(_steps_markup(section))
    parts.extend(_formulas_markup(section))
    parts.extend(_examples_markup(section))
    parts.extend(_callouts_markup(section))
    for table in section.all_tables:
        parts.append(_table_markup(table))
    parts.extend(_section_key_points_markup(section))

    return "\n".join(parts)


def _glossary_markup(notes: StructuredNotes) -> str:
    """Render the bilingual Persian/English scientific glossary table."""
    out: list[str] = [
        f'#gamas-chapter(none, [{_escape_typst(design.LABELS["glossary"])}], [{_escape_typst(design.LABELS["glossary"])}])',
        "#set par(justify: false, leading: 0.65em)",
        "#table(",
        "  columns: (1.15fr, 1.85fr),",
        "  align: right + horizon,",
        "  inset: (x: 8pt, y: 6pt),",
        "  stroke: 0.45pt + c-line,",
        "  fill: (_, y) => if y == 0 { c-navy-900 } else if calc.rem(y, 2) == 0 { c-zebra } else { white },",
        "  table.header(",
        '    text(weight: "bold", size: 9.4pt, fill: c-on-dark)[اصطلاح علمی (فارسی / English)],',
        '    text(weight: "bold", size: 9.4pt, fill: c-on-dark)[تعریف و توضیح],',
        "  ),",
    ]
    for entry in notes.glossary:
        term = _typst_inline(entry.term, highlight_emphasis=False, style_latin=False)
        defn = _typst_inline(entry.definition)
        if entry.term_en:
            en_esc = _escape_typst(_clean_text(entry.term_en))
            term_cell = (
                f'stack(dir: ttb, spacing: 3pt, '
                f'text(weight: "bold", size: 9.4pt, fill: c-navy-900)[{term}], '
                f'text(dir: ltr, size: 8.4pt, weight: "medium", fill: c-teal-700)[{en_esc}])'
            )
        else:
            term_cell = f'text(weight: "bold", size: 9.4pt, fill: c-navy-900)[{term}]'
        out.append(f"  {term_cell},")
        out.append(f"  text(size: 9.2pt, fill: c-body)[{defn}],")
    out.append(")")
    return "\n".join(out)


def _practice_questions_markup(questions: Sequence[PracticeQuestion]) -> str:
    """Render course practice/exam questions with their answers."""
    label = _escape_typst(design.LABELS["practice_questions"])
    parts = [f"#gamas-chapter(none, [{label}], [{label}])"]
    for idx, qa in enumerate(questions, start=1):
        q_text = _typst_inline(qa.question, highlight_emphasis=False)
        kind = _escape_typst_string(qa.kind)
        if qa.answer:
            a_text = _typst_inline(qa.answer)
            parts.append(f'#gamas-qa({idx}, "{kind}", [{q_text}], answer: [{a_text}])')
        else:
            parts.append(f'#gamas-qa({idx}, "{kind}", [{q_text}])')
    return "\n".join(parts)


def _bulleted_items(items: Sequence[str]) -> str:
    """Join rendered inline items into a Typst tuple of content blocks."""
    return ", ".join(f"[{_typst_inline(item)}]" for item in items)


def _visual_guide_markup() -> str:
    """Render a compact 3-step study roadmap + 4-icon legend block."""
    prof_icon = _ui_icon_path("prof")
    warn_icon = _ui_icon_path("warning")
    note_icon = _ui_icon_path("note")
    ex_icon = _ui_icon_path("example")
    return f'''#block(width: 100%, breakable: false, above: 2pt, below: 9pt)[
  #grid(
    columns: (1fr, 1fr, 1fr),
    gutter: 6pt,
    block(width: 100%, fill: c-cream-100, stroke: (top: 2pt + c-teal-600, left: 0.4pt + c-line, right: 0.4pt + c-line, bottom: 0.4pt + c-line), radius: 4.5pt, inset: (x: 8pt, y: 6pt))[
      #text(size: 8.6pt, weight: "bold", fill: c-navy-900)[۱ · نیم‌نگاه و اهداف] \\
      #text(size: 7.8pt, fill: c-muted)[نقشهٔ سریع و خلاصهٔ اجرایی درس]
    ],
    block(width: 100%, fill: c-cream-100, stroke: (top: 2pt + c-navy-900, left: 0.4pt + c-line, right: 0.4pt + c-line, bottom: 0.4pt + c-line), radius: 4.5pt, inset: (x: 8pt, y: 6pt))[
      #text(size: 8.6pt, weight: "bold", fill: c-navy-900)[۲ · فصل‌های اصلی] \\
      #text(size: 7.8pt, fill: c-muted)[درس‌نامه، تعاریف، مثال‌ها و جداول]
    ],
    block(width: 100%, fill: c-cream-100, stroke: (top: 2pt + c-gold, left: 0.4pt + c-line, right: 0.4pt + c-line, bottom: 0.4pt + c-line), radius: 4.5pt, inset: (x: 8pt, y: 6pt))[
      #text(size: 8.6pt, weight: "bold", fill: c-navy-900)[۳ · مرور و آزمون] \\
      #text(size: 7.8pt, fill: c-muted)[نکات کلیدی، پرسش‌ها و واژه‌نامه]
    ],
  )
  #v(5pt)
  #grid(
    columns: (1fr, 1fr, 1fr, 1fr),
    gutter: 5pt,
    block(width: 100%, fill: rgb("{THEME.palette.tip_fill}"), stroke: 0.45pt + rgb("{THEME.palette.tip_border}"), radius: 4pt, inset: (x: 6pt, y: 4.5pt))[
      #grid(columns: (auto, 1fr), gutter: 4pt, align: (right + horizon, right + horizon), gamas-icon("{prof_icon}", size: 11pt), text(size: 7.8pt, weight: "bold", fill: c-warning)[تأکید استاد])
    ],
    block(width: 100%, fill: rgb("{THEME.palette.warn_fill}"), stroke: 0.45pt + rgb("{THEME.palette.warn_border}"), radius: 4pt, inset: (x: 6pt, y: 4.5pt))[
      #grid(columns: (auto, 1fr), gutter: 4pt, align: (right + horizon, right + horizon), gamas-icon("{warn_icon}", size: 11pt), text(size: 7.8pt, weight: "bold", fill: c-danger)[هشدار مهم])
    ],
    block(width: 100%, fill: rgb("{THEME.palette.note_fill}"), stroke: 0.45pt + rgb("{THEME.palette.note_border}"), radius: 4pt, inset: (x: 6pt, y: 4.5pt))[
      #grid(columns: (auto, 1fr), gutter: 4pt, align: (right + horizon, right + horizon), gamas-icon("{note_icon}", size: 11pt), text(size: 7.8pt, weight: "bold", fill: c-teal-700)[نکتهٔ علمی])
    ],
    block(width: 100%, fill: rgb("{THEME.palette.example_fill}"), stroke: 0.45pt + rgb("{THEME.palette.example_border}"), radius: 4pt, inset: (x: 6pt, y: 4.5pt))[
      #grid(columns: (auto, 1fr), gutter: 4pt, align: (right + horizon, right + horizon), gamas-icon("{ex_icon}", size: 11pt), text(size: 7.8pt, weight: "bold", fill: c-success)[مثال کاربردی])
    ],
  )
]'''


def _opening_markup(notes: StructuredNotes) -> list[str]:
    """Render the study guide legend, TOC, objectives, and summary spread."""
    parts: list[str] = []
    toc_icon = _ui_icon_path("toc")
    obj_icon = _ui_icon_path("objectives")
    sum_icon = _ui_icon_path("summary")

    if len(notes.sections) >= 2 or notes.glossary or notes.practice_questions:
        parts.append(_visual_guide_markup())
        parts.append(
            f'#gamas-display-heading("{_escape_typst_string(design.LABELS["toc"])}", icon: "{toc_icon}")'
        )
        parts.append("#outline(title: none, depth: 1)")
        parts.append("#v(8pt)")
    if notes.learning_objectives:
        parts.append(
            f'#gamas-display-heading("{_escape_typst_string(design.LABELS["objectives"])}", icon: "{obj_icon}")'
        )
        parts.append(
            '#gamas-high-yield("آنچه در این جزوه می‌آموزید", '
            f"({_bulleted_items(notes.learning_objectives)},), "
            f'fill-col: c-obj-fill, border-col: c-obj-border, title-col: c-teal-700, icon: "{obj_icon}")'
        )
    if notes.summary:
        parts.append(
            f'#gamas-display-heading("{_escape_typst_string(design.LABELS["summary"])}", icon: "{sum_icon}")'
        )
        parts.append(f"#gamas-card(c-sum-fill, c-sum-border, [{_typst_inline(notes.summary)}])")
    return parts


def _key_points_section_markup(notes: StructuredNotes) -> list[str]:
    """Render the closing key-points synthesis chapter."""
    if not notes.key_points:
        return []
    kp_label = _escape_typst(design.LABELS["key_points"])
    return [
        f"#gamas-chapter(none, [{kp_label}], [{kp_label}])",
        '#gamas-high-yield("مهم‌ترین نکته‌های کلیدی جزوه", '
        f"({_bulleted_items(notes.key_points)},))",
    ]


def _tip_markup(tip: Any) -> str:
    """Render one practical tip, choosing the emphasis palette by kind."""
    kind_esc = _escape_typst_string(tip.kind)
    is_dark = tip.kind == "آزمونی"
    tip_body = _typst_inline(
        tip.text,
        highlight_emphasis=not is_dark,
        emphasis_color="c-cyan-300" if is_dark else "c-navy-900",
        latin_color="c-cyan-300" if is_dark else "c-teal-700",
    )
    breakable = "true" if len(tip.text) > 750 else "false"
    return f'#gamas-tip("{kind_esc}", [{tip_body}], breakable: {breakable})'


def _tips_section_markup(notes: StructuredNotes) -> list[str]:
    """Render the closing practical-tips chapter."""
    if not notes.practical_tips:
        return []
    tips_label = _escape_typst(design.LABELS["tips"])
    return [
        f"#gamas-chapter(none, [{tips_label}], [{tips_label}])",
        *[_tip_markup(tip) for tip in notes.practical_tips],
    ]


def _simple_chapter_markup(
    label: str, items: Sequence[str], *, high_yield: bool, title: str = "", extra: str = ""
) -> list[str]:
    """Render a closing chapter that is a plain list of inline items."""
    parts = [f"#gamas-chapter(none, [{_escape_typst(label)}], [{_escape_typst(label)}])"]
    rendered = _bulleted_items(items)
    if high_yield:
        suffix = f", {extra}" if extra else ""
        parts.append(f'#gamas-high-yield("{title}", ({rendered},){suffix})')
    else:
        parts.append(f"#gamas-steps(({rendered},))")
    return parts


def _review_section_markup(notes: StructuredNotes) -> list[str]:
    """Render the closing review-questions chapter."""
    if not notes.review_questions:
        return []
    return _simple_chapter_markup(
        design.LABELS["review"], notes.review_questions, high_yield=False
    )


def _common_mistakes_section_markup(notes: StructuredNotes) -> list[str]:
    """Render the closing common-mistakes chapter."""
    if not notes.common_mistakes:
        return []
    pit_icon = _ui_icon_path("pitfall")
    return _simple_chapter_markup(
        design.LABELS["common_mistakes"],
        notes.common_mistakes,
        high_yield=True,
        title="خطاها، هشدارها و دام‌های رایج",
        extra=f'fill-col: c-pit-fill, border-col: c-pit-border, title-col: c-danger, icon: "{pit_icon}"',
    )


def _final_review_section_markup(notes: StructuredNotes) -> list[str]:
    """Render the closing final-review chapter."""
    if not notes.final_review:
        return []
    fr_label = _escape_typst(design.LABELS["final_review"])
    fr_items = _bulleted_items(notes.final_review)
    return [
        f"#gamas-chapter(none, [{fr_label}], [{fr_label}])",
        f'#gamas-high-yield("نکته‌های ضروری برای مرور پایانی", ({fr_items},))',
    ]


def render_typst_source(notes: StructuredNotes) -> str:
    """Build the complete Typst source document for ``notes``."""
    parts: list[str] = [_preamble(notes.display_title), _cover_markup(notes)]

    # --- Opening Overview Spread: Guide + TOC + Objectives + Summary ---
    parts.extend(_opening_markup(notes))

    # --- Main Chapters ---
    for index, section in enumerate(notes.sections, start=1):
        parts.append(_section_markup(section, index))

    # --- Closing Synthesis & Exam-Prep Sections ---
    parts.extend(_key_points_section_markup(notes))
    parts.extend(_tips_section_markup(notes))
    if notes.practice_questions:
        parts.append(_practice_questions_markup(notes.practice_questions))
    parts.extend(_review_section_markup(notes))
    parts.extend(_common_mistakes_section_markup(notes))
    if notes.glossary:
        parts.append(_glossary_markup(notes))
    parts.extend(_final_review_section_markup(notes))

    return "\n\n".join(parts) + "\n"


def build_notes_pdf_typst(
    notes: StructuredNotes,
    *,
    meta: DocumentMeta | None = None,
    duration_seconds: int | None = None,
    session_number: int | None = None,
) -> bytes:
    """Compile ``notes`` to a deterministic A4 Persian PDF via ``typst``.

    Operational arguments (``meta``, ``duration_seconds``, ``session_number``)
    are accepted for signature parity with :func:`gamas.notes_pdf.build_notes_pdf`
    and deliberately never rendered into the educational booklet.
    """
    _ = (meta, duration_seconds, session_number)
    import typst

    source = render_typst_source(notes)
    compile_fn: Any = typst.compile
    pdf_bytes = compile_fn(
        source.encode("utf-8"),
        root=str(_ASSETS_DIR),
        font_paths=[str(_FONT_DIR)],
        ignore_system_fonts=True,
        timestamp=0,
    )
    if isinstance(pdf_bytes, list):  # pragma: no cover - PDF format always returns bytes
        return b"".join(pdf_bytes)
    return bytes(pdf_bytes)


__all__ = [
    "QUOTE_TEXT",
    "build_notes_pdf_typst",
    "render_typst_source",
    "typst_available",
]
