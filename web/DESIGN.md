# Gamas Web — design law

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
text contrast at or above 4.5:1 on canvas and panels, and display text at or
above 3:1. Do not use the bright `#FF5B14` for any copy, and check `brand` copy on `surface3` unless the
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

## Anti-slop checklist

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
