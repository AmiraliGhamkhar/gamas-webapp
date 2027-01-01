# Gamas Web: design law

One study workspace, one visual system. Public pages, the authenticated app, and
admin screens all share the same canvas, tokens, typography, and interaction
grammar. The default theme is **Obsidian & Tangerine**: a deep obsidian canvas
(`#151515`), layered charcoal panels (`#202020` to `#383838`), crisp warm-white
text (`#F7F5F2`), and one dominant tangerine accent (`#FF6B35`) with a soft
peach highlight (`#FFB38A`). A light theme is available via
`animated-theme-toggler.tsx`, and `web/public/theme-init.js` applies the saved
`gamas-theme` preference before first paint without requiring `'unsafe-inline'`
in the CSP.

The design tests in `src/test/design_lint.test.ts` and
`src/test/palette_contrast.test.ts` enforce part of this law. They are
guardrails, not a replacement for the contrast, keyboard, RTL, and responsive
reviews described below.

## Registers

Screens compose five registers; they do not invent a second palette or a new
surface material.

1. **Canvas**: deep obsidian (`#151515`) for the global ground, navigation, and
   dense workspace surfaces. `--canvas`, `--panel`, `--panel-2`, and `--panel-3`
   build a quiet elevation scale. Panels stay flat, separated by 1px hairlines
   instead of decorative shadows.
2. **Glass**: `.glass` only for the command palette, scrolled navigation chrome,
   sheets, and modals. It uses the shared glass tokens (`--glass-bg`,
   `--glass-blur: 14px`, `--glass-border`, and specular top/bottom inset lines).
   Never apply a `backdrop-blur-*` utility directly in JSX.
3. **Paper**: `PaperCard` for content worth reading: generated questions,
   explanations, and booklet studio previews. Uses `--paper`, `--paper-2`,
   `--paper-ink`, a hairline, and the ECG rule. Reserve paper surfaces for study
   content.
4. **Key**: `.key` for tactile feature tiles and keycaps. It has a 14px radius,
   a solid lower edge, and a soft drop. Pressing it shifts it down two pixels.
   Reserve the accent variant for the key action.
5. **Hero**: `hero-obsidian.css`, `.beams`, and `.hero-glow` for marketing
   heroes and deliberate empty/hero moments only. They are decorative,
   `aria-hidden`, static under `prefers-reduced-motion`, and never added to
   dense admin screens.

## Tokens

Values are defined as RGB channel CSS custom properties in `src/index.css` so
Tailwind opacity modifiers stay token-driven. Component files use token
utilities, not raw color literals.

| Token | Value (Dark default) | Object / use |
| --- | --- | --- |
| `--canvas` / `--color-bg` | `#151515` | Obsidian canvas, global ground |
| `--panel` / `--color-surface` | `#202020` | Primary surface / card panel |
| `--panel-2` / `--color-surface-subtle` | `#292929` | Sunk surface / inset |
| `--panel-3` / `--color-surface-elevated` | `#383838` | Elevated surface / hairline base |
| `--hairline` / `--hairline-strong` | `rgb(56 56 56 / 0.9)` / `#383838` | Subtle and strong 1px borders |
| `--fg` / `--color-text-primary` | `#F7F5F2` | Warm off-white primary text |
| `--muted` / `--faint` | `#A6A6A6` | Secondary and tertiary labels |
| `--accent` / `--primary` | `#FF6B35` | Dominant tangerine accent, primary CTAs, focus |
| `--on-accent` / `--on-primary` | `#151515` | High-contrast ink on tangerine fills |
| `--primary-hover` / `--marker` | `#FFB38A` | Hover tint and peach highlight (at most once per screen) |
| `--accent-bright` | `#FF5B14` | Decorative marks only (logo trace, emblems); never text |
| `--paper` / `--paper-2` | `#202020` / `#292929` | Study-content card stock |
| `--ok` / `--ok-soft` / `--ok-ink` | `#34D399` / `#162E26` / `#6EE7B7` | Correct / success states only |
| `--bad` / `--bad-soft` / `--bad-ink` | `#F87171` / `#361818` / `#FCA5A5` | Errors and wrong answers only |

A screen gets **one accent**: tangerine (`#FF6B35`) drives primary actions,
focus rings, and active highlights rather than a rainbow of unrelated icon
tiles. The peach marker (`#FFB38A`) may appear no more than once on a page for a
single emphasized word or preview highlight. No purple. No gradient text. Red
stays reserved for errors and incorrect answers.

Keep body text contrast at or above 4.5:1 on canvas and panels, and display text
at or above 3:1. Do not use `#FF5B14` (`--accent-bright`) for any copy.

## Typography and number formatting

- **Display (Lalezar)**: all `h1` to `h3` headings, logo wordmark, large
  statistics, balances, prices, and keycap titles. Never use it for body text,
  labels, buttons, or forms. Tailwind sizes: `display-xl` 96/1.15, `display-l`
  58/1.25, `display-m` 40/1.3, and `title` 28/1.3.
- **Text/UI (Vazirmatn Variable)**: body 16px with 1.85 line-height; labels
  13px. Font files are self-hosted with Persian/Arabic and Latin subsets and
  `font-display: swap`.
- **Numbers**: use `src/lib/format.ts` for Persian digits, tabular figures,
  credit phrases, and Jalali dates. Filenames, emails, and other LTR identifiers
  use `bdi` or `dir="ltr"` so RTL does not reorder them.

## Shape, depth and motion

- Radius: card 20px, field 12px, key 14px, pill 999px.
- Chrome: 1px hairline; no general-purpose card shadow.
- Lift: paper cards, sheets, toasts, and the command palette only.
- Key depth: a solid 8 to 14px lower edge with a soft drop, never a glow shadow.
- Glass: only the surfaces listed above. The named `.glass` class owns backdrop
  blur; JSX must not use `backdrop-blur-*`.
- The ECG pulse remains Gamas's loading signature alongside `components/ui/loader.tsx`.
  Transitions use `--ease-smooth` (`cubic-bezier(0.22, 1, 0.36, 1)`). Command
  palette entry is 160ms scale `0.98->1` plus fade. Everything respects
  `prefers-reduced-motion`: no beam drift, parallax, or scale animation.

## Components and screen composition

- `Button`: primary tangerine/obsidian, secondary surface/hairline, ghost, and
  reserved danger. All targets are at least 44px high with a visible tangerine
  focus ring.
- `ToastProvider` and `alert-toast.tsx`: global non-blocking status and error
  notifications.
- `animated-theme-toggler.tsx`: switches between the default Obsidian dark theme
  and light theme, persisted in `localStorage("gamas-theme")`.
- `GamasFeatureCarousel`, `ink-orbit-pricing`, `features-section-demo-3`, and
  `SiteFooter`: shared public/marketing showcase and layout blocks.
- `CommandPalette`: global Ctrl/Cmd+K with grouped suggestions, destinations,
  and recent packs; full keyboard and RTL dialog semantics.
- `Card`, `Group`, and `Row`: flat panel and hairline-separated record patterns.
- `PaperCard` and `PaperOption`: the readable study-content register with one
  ECG rule communicating unanswered, correct, or wrong state.
- `EmptyState`: a Gamas emblem rather than a generic circle badge or stock
  people illustration. Errors use `bad`; success uses `ok`.

The app is Persian RTL first. Directional icons mirror where meaning requires
it, while dates, emails, amounts, and filenames preserve their intended reading
direction. All interactive controls are keyboard reachable and have a visible
focus indicator.

## Voice

Copy sounds like a knowledgeable teaching assistant, not a growth campaign. Name
study objects (`بسته`, `سؤال`, `جزوه`, `مرور`), keep Persian copy direct and
clear, and explain privacy plainly. Never invent user counts, citations,
results, or testimonials.

## Anti-slop checklist

Never:

- [ ] Put a raw hex literal in a `.tsx` file (linted).
- [ ] Colour text with `#FF5B14` / `--accent-bright`, or ship a text token under
      4.5:1 on any surface (`src/test/palette_contrast.test.ts`).
- [ ] Use `backdrop-blur-*`, `bg-gradient-*`, or glow-shadow utilities directly
      in components. Use the named CSS registers where appropriate (linted).
- [ ] Use `--marker` more than once in a page file (linted), or introduce a
      second screen accent, purple, rainbow icon tiles, or gradient text.
- [ ] Put glass blur or hero beams on dense data/admin screens.
- [ ] Nest cards, make a card with one child, or use a card as a button.
- [ ] Fake determinate progress, add streaks, confetti, badges, leaderboards,
      hype copy, fake testimonials, or fake university logos.
- [ ] Use a generic icon badge where a topic emblem or real product UI belongs.

Always:

- [ ] Use Persian digits and Jalali dates through `src/lib/format.ts`.
- [ ] Keep study content on paper registers and navigation/data chrome on canvas.
- [ ] Keep one marker and one accent maximum per screen.
- [ ] Keep 44px targets, visible focus, reduced-motion support, readable
      contrast, and complete RTL behavior.
- [ ] Lazy-load below-the-fold 2K WebP imagery; preload only above-the-fold hero
      assets and avoid shipping redundant multi-MB PNGs.
- [ ] Preserve service/API contracts; visual work does not alter `src/services`.
