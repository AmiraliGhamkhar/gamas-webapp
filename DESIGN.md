# Gamas Web — design law

Two design laws live in this repository, and they are not interchangeable.

- **The new world — «جزوهٔ چاپی» (the typeset handout).** The redesign that
  this build delivered, living in `web/src/mockup/`. It is the law for the
  new landing page and the new signed-in workspace. It is the direction the
  user chose.
- **The incumbent world.** The shipped application in `web/src/` — warm
  cream paper, burnt orange, Lalezar. It still runs beside the redesign and
  `web/src/test/design_lint.test.ts` still enforces parts of it. Its law is
  kept verbatim in [The incumbent law](#the-incumbent-law) below so that the
  guardrails keep matching the code they guard. **It is also the redesign's
  explicit anti-reference**: the new world exists because that world read as
  a generic SaaS dashboard.

The authoritative direction contract for the redesign is
`.impeccable/surfaces/app-workspace.md`. This document records the visual
law that contract implies; where the two disagree, the contract wins.

---

# The new law — «جزوهٔ چاپی»

One workspace, many inputs — rendered as **one printed sheet of study
material**, not as a dashboard of cards. The product's own output is a
printed جزوه; the interface is the same object, so a source, a booklet and a
review session all read as lines on a page you can revise from, each carrying
the page it came from.

Implementation: `web/src/mockup/` — `mockup.css` (the whole system),
`MockupShell.tsx`, `MockupLanding.tsx`, `MockupWorkspace.tsx`,
`MockupBooklet.tsx`, `data.ts`. Everything is namespaced under `mp-` and
touches no incumbent token in `src/index.css` and no service contract.

## Ground and plates

A two-colour offset print shop. Blue-black key plate, one ruling plate in
print red, cold white bond paper, a neutral desk under it. There is no
third accent, no tint of the ground, and no glow.

| Token | Value | Object / use |
| --- | --- | --- |
| `--mp-paper` | `#FFFFFF` | The sheet. Every reading surface |
| `--mp-desk` | `#EDEDEA` | The desk the sheet lies on |
| `--mp-desk-2` | `#E4E4E0` | The desk's far edge, under the sheet |
| `--mp-ink` | `#16202E` | Key plate: headlines, body, solid fills (14.6:1 on paper) |
| `--mp-ink-2` | `#515C6B` | Secondary text: references, captions (7.1:1) |
| `--mp-ink-3` | `#6F7784` | Tertiary text: metadata, kickers (4.8:1) |
| `--mp-rule` | `#C8342A` | Ruling plate: margin rule, numbers, stamps (4.6:1) |
| `--mp-rule-soft` | `rgba(200,52,42,.32)` | The margin rule itself, not text |
| `--mp-hair` | `#D7D9DD` | Hairline between printed lines |
| `--mp-hair-2` | `#E8EAEC` | The lighter hairline inside panels |
| `--mp-ok` | `#12603D` | Correct / ready only (6.4:1) |
| `--mp-ok-soft` | `#E6F0EA` | The ready state as a tint of itself |
| `--mp-bad` | `#B32D22` | Errors and wrong answers only |

Colour is **two-colour offset**: ink for everything structural, ruling red
for the things a print shop rules onto a page — the margin rule, the line
numbers, the section marks, the state stamp, and the citation at the end of a
claim. Green and dark red appear only as answer states and never as
decoration. A screen gets one accent, and it is the ruling plate.

## Typography

**One voice: Vazirmatn**, self-hosted as `Vazirmatn Variable`, set hard from
300 to 900. There is no display face, no second family, no system sans
substitute. Headlines are 900 with tight tracking; the wordmark is 800; body
is 400–500; the reference at the end of a line is 400 at 12px.

- Headline: 38px/900, `-0.01em` tracking.
- Group heading: 15px/800.
- Line title: 15px/700.
- Body: 14px/400, 1.75 line-height, measure ≤ 70ch.
- Reference, metadata, kicker: 11–12.5px, `--mp-ink-3` at 12px+ only.
- Numerals are tabular (`font-variant-numeric: tabular-nums`), and Persian
  digits are used throughout — ۰۱, ۱٬۲۴۰, ۱۲ آبان ۱۴۰۵.

Latin identifiers inside Persian copy (`چرخهٔ قلب.pdf`, `PDF`, `DOCX`) keep
their own direction.

## The sheet

The page is a physical sheet on a desk.

- **Letterhead** — 66px white strip: monogram + «گاماس» at the start edge,
  the section list as a *printed contents row* (the active section underlined
  2px in ruling red), the credit and the account at the far end.
- **Double rule** — 3px ruling red over a 1px hairline under the letterhead.
  The print-shop rule.
- **Margin rule** — a 1px ruling-red line down the sheet's start edge. Line
  numbers live in the outer margin, the rule bounds it, and the text block
  begins after it. The rule is the spine of the world: it is what makes the
  surface read as a page rather than a panel.
- **Column** — the sheet is a two-column spread: the text block at the start
  and a 296px **colophon** panel at the end, separated by a hairline. The
  colophon carries the credit figure, the running job, today's prompt, and
  the privacy note.
- **Group** — a 9px ruling-red square, the group name, a count, and a rule
  under the head. Under it, numbered **printed lines**.
- **Printed line** — a number in the margin, the name, an explicit metadata
  column (kind · size), a dotted leader, and the reference at the far end.
  Never crams metadata into emphasis inside the name.
- **Stamp** — a rotated, ruling-red-outlined box for state
  («نسخهٔ چاپی ۱ · ۳۱ برگ»), set at the far end of the title block.

Corners are square. Rules are hairlines. There are no soft shadows, no
glass, no gradients, no rounded-rectangle padding, no pills, and no
icon-and-heading card grids. Progress is a printed bar with a red fill and a
percentage in ink — not a ring.

## Shape, depth and motion

Depth comes from the desk, not from a shadow. The sheet is separated from the
desk by a 1px edge and a slight tonal step; nothing floats.

Motion is nearly absent, because print does not move. One authored moment
exists: the sheet's content settles in on first paint. Everything respects
`prefers-reduced-motion: reduce` (the mockup's only transition is a colour
change on hover and the fade of the routed content).

## Interaction grammar

- **One primary action per sheet.** The solid ink block is the action the
  surface exists for («افزودن منبع» in the workspace, «دانلود PDF» in the
  booklet). It moves between the title block (narrow sheets) and the colophon
  (wide sheets) — it is never rendered twice, so it keeps one accessible
  name and one tab stop.
- **Secondary actions** are hairline-outlined ink buttons on paper. Tertiary
  actions are text.
- **Every control answers.** The booklet's download runs through
  «در حال آماده‌سازی…» to «PDF آماده است»; nothing on the surface is a
  dead button.
- **Focus** is a ruling-red ring with a 2px offset. Targets are ≥ 44px.
- **Hover** darkens the button to ink-on-ink-inverted or lifts the text
  colour; it never adds a shadow or a scale.

## The landing page

The same sheet, read as a cover. The promise at the start edge, the two
actions under it, the privacy note beneath, and — at the other end of the
spread — a **real specimen**: an actual page of a booklet with numbered claims
and their citations, labelled «نمونهٔ نمایشی». Not a picture of a product.
Below the spread, «روش کار» sets the three steps as numbered printed lines
with dot leaders, so the landing teaches the same grammar the workspace uses.

## Truth

The specimen and every figure in the mockup are synthetic and labelled as
such («نمونهٔ نمایشی»). No invented user counts, testimonials, university
logos, citations or results. The credit figure, the reference counts and the
progress percentages are demonstration content for a mockup and are marked
as such in `data.ts`.

## Anti-slop checklist — the new world

Never:

- [ ] Add a third accent, a tint of the ground, a gradient, glass, a soft
      shadow, a pill, a rounded rectangle or a card grid to the new world.
- [ ] Cram metadata into emphasis inside a line's name; give it its own
      column.
- [ ] Render the primary action twice, or let two controls share one
      accessible name.
- [ ] Put a raw hex literal in a `.tsx` file (linted).
- [ ] Ship a colour under 4.5:1 on paper (linted in
      `src/test/mockup_redesign.test.tsx`).
- [ ] Use a second type face, a system display face, a monospace costume, or
      a Unicode glyph in place of an icon.
- [ ] Fake progress, streaks, badges, testimonials or commercial claims.

Always:

- [ ] Keep Persian digits and Jalali dates.
- [ ] Keep the margin rule, the numbered lines and the far-end reference.
- [ ] Keep the red plate for ruling, numbering and state only.
- [ ] Keep 44px targets, a visible focus ring, reduced-motion support and
      complete RTL behaviour.
- [ ] Keep the mockup independent of the backend: it renders with no session
      and no service calls.

---

# The incumbent law

The retired world, retained because the shipped application in `web/src/`
still uses it and `web/src/test/design_lint.test.ts` enforces part of it.
This section is the anti-reference the redesign was drawn against: warm
cream paper, burnt orange and Lalezar read as a category default, which is
exactly what the new world refuses.

One study workspace, one visual system. Public pages, the authenticated app and
admin all use the same canvas, tokens, typography and interaction grammar. The
system is warm paper: a cream ground with fine grain, white sheets, brown-black
ink and one burnt-orange accent, in the spirit of tasteskill.dev. The details come
from Gamas's own objects: a printed booklet, an ink pen, an orange ECG trace and
a single peach highlighter stroke. Photography is daylight still life on cream
paper; 3D marks are matte ceramic with an orange enamel line.

The design tests in `src/test/design_lint.test.ts` enforce part of this law. They
are guardrails, not a replacement for the contrast, keyboard, RTL and responsive
reviews described below.

## Registers

Screens compose five registers; they do not invent a second palette or a new
surface material.

1. **Canvas** — warm cream paper for the global ground, navigation and dense
   workspace surfaces. `bg`, `surface`, `surface2` and `surface3` build a quiet
   elevation scale. Panels stay flat, with hairlines instead of decorative
   shadows.
2. **Glass** — `.glass` only for the command palette, a nav after scroll,
   sheets and modals. It uses the shared panel token, 28px blur, a strong
   ink-tinted hairline and an inset white highlight. Never apply a backdrop blur
   utility directly to JSX.
3. **Paper** — `PaperCard` for content worth reading: generated questions,
   explanations and booklet previews. Near-white sheet, ink text, a hairline, one soft lift shadow and
   the ECG rule. Use paper only for study content.
4. **Key** — `.key` for tactile feature tiles and keycaps. It has a 14px radius,
   solid lower edge and a soft drop. Pressing it moves it down two pixels.
   Reserve the accent hot variant for the key action.
5. **Hero** — `.beams` and `.hero-glow` for marketing heroes and considered
   empty/hero moments only. They are decorative, `aria-hidden`, static under
   reduced motion and never added to dense admin screens.

## Tokens

Values are defined as CSS custom properties in `src/index.css` and consumed by
Tailwind in `tailwind.config.js`. Component files use token utilities, not color
literals.

| Token | Value | Object / use |
| --- | --- | --- |
| `bg` | `#F8F4EE` | Cream paper, the canvas |
| `surface` | `#FFFFFF` | White sheet, panel |
| `surface2` | `#F3EEE7` | Sunk surface / inset |
| `surface3` | `#EADFD3` | Deep paper / key base |
| `line` | `rgba(26,14,8,.08)` | Ink hairline |
| `line2` | `rgba(26,14,8,.14)` | Strong hairline |
| `text` | `#1A0E08` | Brown-black ink, primary text (17.3:1) |
| `muted` | `#5C4A40` | Secondary text (7.6:1) |
| `faint` | `#6B5A50` | Tertiary labels (6.0:1, 5.0:1 on `surface3`) |
| `brand` | `#B8400C` | Burnt-orange accent, links, focus (5.1:1) |
| `brandInk` | `#FFFFFF` | Text on accent fills |
| `brandSoft` | `#FFECE0` | Quiet accent state |
| `primary` / `onPrimary` | `#1A0E08` / `#F8F4EE` | Primary button |
| `paper` | `#FFFCF7` | Printed booklet stock |
| `paper2` | `#F3EEE7` | Paper option inset |
| `ink` | `#1A0E08` | Study-content text |
| `marker` | `#FFC9A3` | Peach highlighter, at most once per screen |
| `ok` / `okInk` | `#1F7A3D` / `#1F6B37` | Correct / success only |
| `bad` / `badInk` | `#B42318` / `#961E14` | Errors and wrong answers only |

`#FF5B14` is the bright accent for large decorative marks only (logo trace,
emblems); it is 2.8:1 on cream, so never use it for text.

A screen gets **one accent**: burnt orange is the focus/link/brand accent and ink is the active/selected state, not a
rainbow of unrelated icon tiles. The peach marker is not an accent: the marker token may
appear no more than once on a page and is reserved for one key word or one
highlight in a paper preview. No purple. No gradient text. Red stays reserved
for errors and incorrect answers.

Paper and chrome both use `text`, `muted` and `faint`. Keep body
text contrast at or above 4.5:1 on canvas and panels, and display text at
or above 3:1. Do not use the bright `#FF5B14` for any copy, and check `brand` copy on `surface3` unless the
contrast is checked for that exact pairing.

## Typography and number formatting

- **Display — Lalezar**: all `h1`–`h3`, logo wordmark, large statistics,
  balances, prices and keycap titles. It is never used for body text, labels,
  buttons or forms. Tailwind sizes: `display-xl` 96/1.15, `display-l` 58/1.25,
  `display-m` 40/1.3 and `title` 28/1.3.
- **Text/UI — Vazirmatn Variable**: body 16px with 1.85 line-height;
  labels 13px. Font files are self-hosted, Persian/Arabic and Latin subsets,
  with `font-display: swap`.
- **Numbers**: use `src/lib/format.ts` for Persian digits, tabular figures,
  credit phrases and Jalali dates. File names, emails and other LTR identifiers
  use `bdi` or `dir="ltr"` so RTL does not reorder them.

## Shape, depth and motion

- Radius: card 20px, field 12px, key 14px, pill 999px.
- Chrome: 1px hairline, no general-purpose card shadow.
- Lift: paper, sheets and the command palette only.
- Key depth: a solid 8–14px lower edge with a soft drop, never a glow shadow.
- Glass: only the four surfaces listed above. The named `.glass` class owns
  the backdrop blur; JSX must not use `backdrop-blur-*`.
- The ECG pulse remains Gamas's loading signature. Keep the ECG rule on paper.
  Beams drift over 40–60 seconds. Command palette entry is 160ms scale
  0.98→1 plus fade. Keycaps press by 2px. Everything respects
  `prefers-reduced-motion`: no beam drift or scale animation.

## Components and screen composition

- `Button`: primary ink/cream, secondary white/hairline, ghost and reserved
  danger. All targets are at least 44px high with a visible burnt-orange focus ring with a peach halo.
- `Kbd` and `KeyTile`: actual keyboard hints and the 3D keycap feature surface.
- `CommandPalette`: global Ctrl/⌘K; grouped suggestions, destinations and recent
  packs; keyboard arrows, Enter and Escape; dialog semantics and RTL.
- `BentoGrid`/`BentoCard`: asymmetric product and dashboard layouts. Do not
  turn every row into a card.
- `Card`, `Group` and `Row`: flat panel and hairline-separated record patterns.
- `PaperCard` and `PaperOption`: the readable study-content register; one ECG
  rule communicates unanswered/correct/wrong state.
- `Banner`: one balance/hero summary per screen at most; its number uses Lalezar.
- `EmptyState`: a Gamas emblem, not a generic circle badge or people
  illustration. Errors use `bad`; success uses `ok`.

The app is Persian RTL first. Directional icons must mirror where meaning
requires it, while dates, emails, amounts and filenames preserve their intended
reading direction. All interactive controls are keyboard reachable and have a
burnt-orange focus indicator.

## Voice

Copy sounds like a teaching assistant, not a growth campaign. Name study
objects (بسته، سؤال، جزوه، مرور), preserve existing Persian copy where it is
accurate, and explain privacy plainly. Never invent user counts, citations,
results or testimonials.

## Anti-slop checklist — the incumbent world

Never:

- [ ] Put a raw hex literal in a `.tsx` file (linted).
- [ ] Colour text with the bright `#FF5B14` / `--accent-bright`, or ship a text token under
      4.5:1 on any surface (`src/test/palette_contrast.test.ts`).
- [ ] Use `backdrop-blur-*`, `bg-gradient-*` or glow-shadow utilities directly
      in components. Use the named `.glass`, `.beams`, `.key` and `.hero-glow`
      CSS registers where appropriate (linted).
- [ ] Use marker more than once in a page file (linted), or introduce a second
      screen accent, purple, rainbow icon tiles or gradient text.
- [ ] Put a glass blur or beams on dense data/admin screens.
- [ ] Nest cards, make a card with one child, or use a card as a button.
- [ ] Fake determinate progress, add streaks, confetti, badges, leaderboards,
      hype copy, fake testimonials or fake university logos.
- [ ] Use a generic icon badge where a topic emblem or actual product UI belongs.

Always:

- [ ] Use Persian digits and Jalali dates through `src/lib/format.ts`.
- [ ] Keep study content on paper and navigation/data chrome on canvas.
- [ ] Keep one marker and one accent maximum per screen.
- [ ] Keep 44px targets, visible focus, reduced-motion support, readable
      contrast and complete RTL behavior.
- [ ] Use lazy-loaded below-the-fold imagery; preload the hero image and avoid
      shipping redundant large raster files.
- [ ] Preserve service/API contracts; visual work does not alter `src/services`.
