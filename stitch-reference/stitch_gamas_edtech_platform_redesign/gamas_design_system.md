---
name: "GAMAS Editorial Knowledge System"
description: "A precision editorial design system for GAMAS, an AI-powered local-first audio transcription and academic booklet platform in Persian (RTL) and English (LTR)."
---

## Overview

GAMAS is an independent, international-grade educational technology platform where university students, researchers, and lifelong learners transform lectures and videos into structured academic booklets, quizzes, and a personal study library.

The visual language pairs **academic editorial clarity** with **refined technical precision**. Think of a high-end scholarly publication meeting a distraction-free research workspace. Surfaces are cool, crisp, and layered with subtle tonal shifts rather than heavy shadows or translucent blurs. Deep ink navy anchors authority; cool white and graphite create generous breathing room; and a single disciplined teal-cyan accent signals active processing, local WebAssembly privacy, and key actions.

**Directionality & Localization:**
- **Primary Language (Persian):** Set `lang="fa" dir="rtl"` on `<html>`. Use authentic, natural Persian copy, Persian numerals (`۰–۹`) for prose and dates (Solar Hijri), and `tabular-nums` for durations, file sizes, and metrics.
- **Secondary Language (English):** Fully supports `lang="en" dir="ltr"` with identical token structure and layout mirroring.
- **RTL Iconography Rule:** Directional navigation arrows (`arrow_back`, `arrow_forward`, `chevron_left`, `chevron_right`) mirror in RTL, while media playback controls (`play_arrow`, `pause`, `fast_forward`), waveforms, clocks, and technical symbols remain LTR (`direction: ltr`).

## Colors

The palette pairs **Warm Paper** (`#FBF8F1` / `#F3EEE3`) with **Deep Ink Navy** (`#0F1E36`) for editorial authority, **Graphite** (`#44474D`) for secondary typography and technical metadata, **Academic Teal-Cyan** (`#006780` / `#0891B2`) for interactive focus and TinyASR local processing, and a single restrained **Saffron** (`#E8B04B`) reserved strictly for marker highlights and one step in the signature pixel-block band.

- **Primary:** Deep Ink Navy (`#0F1E36`) anchors primary buttons, active navigation states, and editorial display headings.
- **Secondary (Accent):** Academic Teal-Cyan (`#006780` / `#0891B2`) signals active processing, local WebAssembly privacy, and links.
- **Saffron Highlight:** `#E8B04B` is used exclusively for marker highlights and one block in the stepped pixel-block band.
- **Surfaces (Warm Paper):** `surface` (`#FBF8F1`), `surface-container-low` (`#F3EEE3`), and `surface-container-lowest` (`#FFFFFF`) create quiet tonal layering without drop shadows or blur.
- **Dark Theme (شب‌مطالعه):** Unchanged (`#051425` ground, `#0D1C2E` / `#122032` containers, `#B8C7E6` primary, `#6CD3F7` secondary).
- **Semantic Status:** Success (`#0F766E`), Warning (`#B45309`), and Error (`#BA1A1A`) are strictly reserved for system feedback.

```yaml
colors:
  accent: "#0891B2"
  saffron: "#E8B04B"
  success: "#0F766E"
  warning: "#B45309"
  light:
    primary: "#0F1E36"
    on-primary: "#FFFFFF"
    primary-container: "#223149"
    on-primary-container: "#D7E3FF"
    secondary: "#006780"
    on-secondary: "#FFFFFF"
    secondary-container: "#E0F2F7"
    on-secondary-container: "#003543"
    tertiary: "#394761"
    on-tertiary: "#FFFFFF"
    tertiary-container: "#F3EEE3"
    on-tertiary-container: "#0F1E36"
    error: "#BA1A1A"
    on-error: "#FFFFFF"
    error-container: "#FFDAD6"
    on-error-container: "#93000A"
    background: "#FBF8F1"
    on-background: "#0F1E36"
    surface: "#FBF8F1"
    surface-dim: "#E4DBC7"
    surface-bright: "#FFFDF9"
    surface-container-lowest: "#FFFFFF"
    surface-container-low: "#F3EEE3"
    surface-container: "#ECE5D5"
    surface-container-high: "#E4DBC7"
    surface-container-highest: "#DDD2BA"
    on-surface: "#0F1E36"
    surface-variant: "#E6DFD1"
    on-surface-variant: "#44474D"
    outline: "#75777E"
    outline-variant: "#DDD6C7"
    inverse-surface: "#233144"
    inverse-on-surface: "#FBF8F1"
    inverse-primary: "#B8C7E6"
  dark:
    primary: "#B8C7E6"
    on-primary: "#0C1B33"
    primary-container: "#223149"
    on-primary-container: "#D7E3FF"
    secondary: "#6CD3F7"
    on-secondary: "#003543"
    secondary-container: "#004E61"
    on-secondary-container: "#B7EAFF"
    tertiary: "#9DABCA"
    on-tertiary: "#0C1B33"
    tertiary-container: "#1D2B3D"
    on-tertiary-container: "#D5E3FC"
    error: "#FFB4AB"
    on-error: "#690005"
    error-container: "#93000A"
    on-error-container: "#FFDAD6"
    background: "#051425"
    on-background: "#D5E3FC"
    surface: "#051425"
    surface-dim: "#010F20"
    surface-bright: "#2C3A4D"
    surface-container-lowest: "#010F20"
    surface-container-low: "#0D1C2E"
    surface-container: "#122032"
    surface-container-high: "#1D2B3D"
    surface-container-highest: "#283648"
    on-surface: "#D5E3FC"
    surface-variant: "#44474D"
    on-surface-variant: "#C5C6CE"
    outline: "#8F9098"
    outline-variant: "#44474D"
    inverse-surface: "#D5E3FC"
    inverse-on-surface: "#233144"
    inverse-primary: "#0F1E36"
```

## Typography

GAMAS uses self-hosted **Vazirmatn** across all Persian and bilingual editorial roles, paired with **Geist Mono** for technical telemetry (timestamps, TinyASR WebAssembly model names, file sizes, and metrics).

- **Editorial Display:** Hero headlines use `display-xl` (`72px`–`84px`, light weight `300`, `line-height: 1.3`, `letter-spacing: 0`) for quiet luxury authority.
- **Zero Letter-Spacing in Persian:** `letter-spacing: 0px` across all Persian text levels so Arabic-script cursive connections remain unbroken.

```yaml
typography:
  display-xl:
    fontFamily: "Vazirmatn"
    fontSize: 72px
    fontWeight: 300
    lineHeight: 94px
    letterSpacing: 0px
  display-xl-mobile:
    fontFamily: "Vazirmatn"
    fontSize: 40px
    fontWeight: 300
    lineHeight: 52px
    letterSpacing: 0px
  display-lg:
    fontFamily: "Vazirmatn"
    fontSize: 48px
    fontWeight: 300
    lineHeight: 62px
    letterSpacing: 0px
  display-lg-mobile:
    fontFamily: "Vazirmatn"
    fontSize: 30px
    fontWeight: 300
    lineHeight: 40px
    letterSpacing: 0px
  display-md:
    fontFamily: "Vazirmatn"
    fontSize: 36px
    fontWeight: 400
    lineHeight: 48px
    letterSpacing: 0px
  display-md-mobile:
    fontFamily: "Vazirmatn"
    fontSize: 26px
    fontWeight: 400
    lineHeight: 36px
    letterSpacing: 0px
  headline-lg:
    fontFamily: "Vazirmatn"
    fontSize: 28px
    fontWeight: 600
    lineHeight: 38px
    letterSpacing: 0px
  headline-md:
    fontFamily: "Vazirmatn"
    fontSize: 22px
    fontWeight: 600
    lineHeight: 32px
    letterSpacing: 0px
  title-lg:
    fontFamily: "Vazirmatn"
    fontSize: 18px
    fontWeight: 600
    lineHeight: 28px
    letterSpacing: 0px
  title-md:
    fontFamily: "Vazirmatn"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: 0px
  body-lg:
    fontFamily: "Vazirmatn"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 28px
    letterSpacing: 0px
  body-md:
    fontFamily: "Vazirmatn"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 24px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Vazirmatn"
    fontSize: 14px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: 0px
  label-md:
    fontFamily: "Vazirmatn"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 18px
    letterSpacing: 0px
  label-sm:
    fontFamily: "Vazirmatn"
    fontSize: 11px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0px
  mono-md:
    fontFamily: "Geist Mono"
    fontSize: 13px
    fontWeight: 500
    lineHeight: 20px
    letterSpacing: 0px
  mono-sm:
    fontFamily: "Geist Mono"
    fontSize: 11px
    fontWeight: 400
    lineHeight: 16px
    letterSpacing: 0px
```

## Layout & Spacing

GAMAS uses a **12-column Fluid-to-Max-Width Grid** (`max-w-[1320px]` for marketing/editorial pages, full-width split-pane workspace with a `260px` persistent RTL sidebar for the authenticated application). Spacing follows a strict **8px base rhythm** (with `4px` micro-steps for compact badge and icon-label alignment).

- **Desktop (`>= 1024px`):** 12-column grid with `24px` gutters (`gutter-lg`) and `32px` page margins. Workspaces (Transcript Editor, Booklet Viewer) use asymmetric 7/5 or 8/4 splits.
- **Tablet (`768px – 1023px`):** 8-column grid with `16px` gutters; persistent sidebar collapses to a compact drawer.
- **Mobile (`< 768px`):** 4-column fluid grid with `16px` page margins (`gutter-md`), single-column stacked cards, and `-mobile` typography tokens.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 16px
  gutter-lg: 24px
  gutter-xl: 32px
  section: 64px
  page-margin: 24px
```

## Elevation & Depth

Hierarchy relies on **warm-paper tonal layering** and **hairline `1px` ghost borders** (`outline-variant`) rather than drop shadows or frosted glass.

- **Canvas / Page Ground:** `surface` (`#FBF8F1`)
- **Primary Cards & Workspaces:** `surface-container-lowest` (`#FFFFFF`) with a crisp `1px` border (`border-light-outline-variant`).
- **Secondary Panels & Callouts:** `surface-container-low` (`#F3EEE3`) without heavy borders.
- **Signature Block Band:** Full-width strip of stepped square pixel blocks (`#D7E3FF`, `#6CD3F7`, `#0891B2`, `#006780`, `#223149`, `#0F1E36`) plus one saffron block (`#E8B04B`).
- **No Glassmorphism:** `backdrop-blur` is prohibited across headers, modals, and cards.

## Shapes

Hard-edged editorial geometry: `0–4px` (`rounded-none` / `rounded-sm`) for large blocks, cards, and the pixel-block band; `8px` (`rounded`) strictly for inputs and buttons.

```yaml
rounded:
  none: 0px
  sm: 4px
  DEFAULT: 8px
  md: 4px
  lg: 4px
  xl: 4px
  full: 9999px
```

## Motion & Micro-interaction

Four cumulative motion levels (`L1` Polish, `L2` Rhythm, `L3` Narrative, `L4` Iranian Editorial Identity), animating only `transform`, `opacity`, and SVG `stroke-dashoffset`. Animated nodes carry `data-motion="reveal|stagger|count|draw|loop"`. `@media (prefers-reduced-motion: reduce)` replaces all movement with a `120ms` opacity fade and stops every loop.

```yaml
motion:
  press:
    duration: 90ms
    delay: 0ms
    timingFunction: cubic-bezier(0.34, 1.4, 0.64, 1)
  state-change:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 220ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  reveal:
    duration: 480ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
```

## Voice & Content Strategy

- **Tone of Voice:** Scholarly, clear, confident, and respectful of the learner's time. Avoid hype, exclamation marks, or generic AI buzzwords.
- **Terminology (Persian):**
  - Brand: **گاماس (GAMAS)**
  - Local ASR engine: **موتور محلی TinyASR** (always emphasize browser-local processing: *پردازش کاملاً محلی در مرورگر*)
  - Booklet: **جزوه ساختاریافته** (never "فایل متنی ساده")
  - Quiz: **آزمون مرور**
  - Credits: **اعتبار پردازش**
- **Button & Action Labels:** Always use clear verb-object phrases naming the outcome (e.g., *تولید جزوه ساختاریافته*, *دانلود مدل فارسی*, *ویرایش رونوشت*), never generic labels like *تایید* or *ارسال*.
- **Empty, Loading, & Error States:** Every workspace state explains what is happening in plain language and provides one clear recovery or next action.

## Button & Form Variants

All interactive controls share a single architectural grammar (`rounded`, `8px` radius; `120ms` `state-change` transition; mandatory `focus-visible:ring-2 focus-visible:ring-light-secondary` keyboard ring):

- **Primary Action:** `bg-light-primary text-light-on-primary hover:bg-light-primary-container` — reserved for the single most important outcome on a view (e.g. *تولید جزوه ساختاریافته*, *انتخاب فایل صوتی*).
- **Accent / Processing Action:** `bg-light-secondary text-light-on-secondary` — used for active study or local WebAssembly triggers (e.g. *شروع جلسه مرور*).
- **Secondary / Outline:** `border border-light-outline-variant bg-light-surface-container-lowest text-light-primary hover:bg-light-surface-container-low`.
- **Destructive Action:** `text-light-error hover:bg-light-error-container/40` (or filled `bg-light-error text-light-on-error` inside confirmation dialogs).
- **Form Inputs & Selects:** `rounded border border-light-outline-variant bg-light-surface-container-lowest px-3.5 py-2.5 font-body text-body-md text-light-on-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-light-secondary focus-visible:border-light-secondary`. Error inputs pair `border-light-error` with an inline `text-light-error` helper message.

## Navigation & Responsive Breakpoints

- **Breakpoints:** Mobile (`< 768px`, 4-column, `16px` page padding), Tablet (`768px – 1023px`, 8-column), Desktop (`>= 1024px` / `lg:`, 12-column, `32px` workspace padding).
- **Public Marketing Shell (`01`, `04`–`06`, `10`–`11`, `25`–`26`):** `max-w-[1320px]` sticky top bar (`h-16`) with Harmonic Folio brand mark, 5 primary links (`محصول`, `امکانات`, `تعرفه‌ها`, `مجله علمی`, `پشتیبانی`), `EN`/`فارسی` switcher, Auth CTA, and a `md:hidden` mobile menu trigger.
- **Authenticated App Shell (`02`, `03`, `12`–`24`):**
  - Desktop (`lg:`): Persistent `260px` RTL sidebar (`hidden lg:flex`) with brand mark, 7 core workspace destinations (`داشبورد`, `فضای کار TinyASR`, `مدیریت مدل‌ها`, `کتابخانه شخصی`, `آزمون‌های مرور`, `کاوشگر آموزشی`, `کیف پول و اشتراک`, `تنظیمات حساب`), local TinyASR engine readiness card, and researcher profile.
  - Mobile/Tablet (`< lg`): Sidebar collapses into an off-canvas drawer triggered by a `lg:hidden` menu button in the `h-16` top utility bar.
  - Top Utility Bar: Mobile menu button + page `<h1>` title on start; notifications link (`notifications`), credit pill (`۴۲۰ دقیقه اعتبار`), and `EN` switcher on end.
- **Admin Console Shell (`27`–`29`):** Distinct Deep Ink Navy (`bg-light-primary`) `260px` sidebar (`hidden lg:flex`) with `ADMIN` badge, 3 admin sections, and `overflow-x-auto` table wrappers on all data tables.

## Iconography & Illustration Style

- **Icons:** Material Symbols Outlined (`20px` in navigation/buttons, `18px` in inline badges/utilities), always `aria-hidden="true"` when paired with a visible label and `direction: ltr`.
- **Brand Mark:** Harmonic Folio (`36×36` rounded-`8px` Deep Ink Navy `#0F1E36` square with `#6CD3F7` acoustic bars and `#FFFFFF` folio lines). Works identically at `16px` favicon and `48px` header scale.
- **Imagery:** Authentic product UI previews (transcription-to-booklet split views) and calm editorial photography (`images/editorial_study_desk.jpg`). Zero generic AI brains, robots, microphones, or 3D blobs.

## System States (Loading, Empty, Error, Offline, Success)

Every workspace view accounts for non-happy-path states using semantic surface containers:
- **Loading / Processing:** Deterministic progress bar + elapsed time + cancel/pause controls (never fake percentages).
- **Empty:** Centered `surface-container-low` card explaining why the list is empty and one primary action button.
- **Error:** `bg-light-error-container/50 border border-light-error/30 text-light-on-error-container` banner with specific recovery action (*تلاش مجدد* or *تغییر فرمت*).
- **Offline:** Explicit distinction between **browser-local TinyASR** (works offline once cached) and **cloud booklet generation** (queues or prompts reconnect).
- **Success:** `text-success` status badge or inline confirmation with next-step link.

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Badge** → `@components/badge.html` — `badge-numeric`, `badge-dot`
- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Input Field** → `@components/input-field.html` — `input-field-text`, `input-field-icon`
- **Tabs** → `@components/tabs.html` — `tabs-horizontal`, `tabs-with-icon`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`

## Do's and Don'ts

- **Do** use `dir="rtl"` and authentic Persian copy with Solar Hijri dates and Persian numerals in prose.
- **Do** emphasize local-first privacy in ASR workflows (audio never leaves the browser).
- **Do** use asymmetric editorial layouts with generous negative space.
- **Don't** include any Telegram branding, Telegram login, Telegram buttons, or Telegram Mini App navigation.
- **Don't** use purple-to-blue gradients, neon glows, glassmorphism (`backdrop-blur`), microphone clichés, or robot illustrations.
- **Don't** repeat symmetric three-column icon-title-description SaaS grids.
