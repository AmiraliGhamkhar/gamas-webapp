---
version: 1
slug: "app-workspace"
primary_target: "app-workspace"
related_targets: []
---

# Gamas redesign — surface brief

- Scope: the public landing page and the signed-in workspace, rebuilt as one
  visual system. Mockup deliverable, running in `web/`.
- Mode: Operate for the workspace (the product's core), Persuade for the
  landing page. The world serves both; the landing stays restrained.
- Audience: university students across many fields, working under deadline,
  mostly at a laptop, mostly at night.
- Job: bring a PDF, deck, recording, image or text into one place, get a
  source-grounded booklet and review questions back, and see where every claim
  came from.
- Proof: provenance on every line. The interface must show the source page,
  not bury it.
- Constraints: Persian-first RTL, dense and real, no fabricated claims, service
  contracts untouched, body text ≥ 4.5:1, 44px targets, reduced motion honoured.
- Anti-reference: the incumbent cream-paper + burnt-orange + Lalezar world in
  `web/DESIGN.md`. It is evidence, not a target.
- Build path: code (`.impeccable/config.json` → `buildPath: code`).

## Decision

The roll (key `9c9de7a51ae184348c713b0bac5469e7`, seed `f3b31ce00c6a52d0`)
ran degraded: the roll service was unreachable from this sandbox, so it dealt
no challengers and no quality-bar boards. The assignment was index 6 of the
grounded list; the pick card was index 1. **The user chose index 1 — the
typeset lecture handout.** A user choice beats the roll.

## Grounded candidate list

Seven concrete visual systems the audience knows by heart, ordered by
resonance.

1. **The typeset lecture handout (چاپخانهٔ جزوه)** — print family. The printed
   جزوه is the artifact they study from and the product's own output. Bright
   bond sheet, two-colour offset (blue-black + ruling red), rigid numbered-line
   grid. Signature: the numbered printed line. **← CHOSEN**
2. **The exam answer sheet (پاسخ‌نامه)** — exam stationery. One bubble per
   answer, graphite, red correction pen. Signature: the bubble matrix.
3. **The marked-up lecture notes (جزوهٔ هایلایت‌خورده)** — marking stationery.
   The most intense physical act of studying. Signature: the chisel-edge
   marker stroke.
4. **The library catalogue card (کارت کتابخانه)** — card catalogue. One card
   per source, filed, stamped. Signature: the typed header line.
5. **The copy shop (کپی‌SHOP / زیراکس)** — reprography. The product's promise
   literally: everything you bring becomes the same sheet. Signature: the
   halftone raster.
6. **The ring binder with colour index tabs (دفتر فنری با برچسب‌های رنگی)** —
   office/binder family. Many inputs in one file, indexed by colour. Signature:
   the pull-out tab. *(the roll's assignment)*
7. **The Persian schoolbook (کتاب درسی)** — Persian typography. The coloured
   exercise box, the two-column page, the number-to-question mapping. Signature:
   the coloured exercise frame.

## Direction contract

- **THESIS:** One idea this surface owns and the category default it refuses.
  Gamas prints your study material: every source you bring in becomes a
  numbered line on a page you can revise from, with the page it came from set
  in the margin. It refuses the category default of the study dashboard, where
  a PDF, a lecture recording and a paragraph of text are three identical
  rounded cards in a grey grid, and where nothing on screen tells you where an
  answer came from.

- **OWN-WORLD:** The palette and component language, recognizable with content
  removed. Two-colour offset on cold white bond: a blue-black key plate
  (`#16202E`) and one ruling plate in print red (`#C8342A`) on white paper
  (`#FFFFFF`) lying on a neutral desk (`#EDEDEA`). One type face — Vazirmatn,
  set hard from 300 to 900, headlines at 900 with tight tracking, never a second
  voice. Components: a sheet of paper with a visible edge on a desk; a red
  margin rule down the sheet's start edge; a double rule, heavy over thin,
  under the letterhead; numbered printed lines with a hairline between them;
  source references set at the far end of the line; a rotated, red-outlined
  stamp for state. Square corners, hairline rules, no soft shadows, no glass,
  no pills, no gradients, no rounded-rectangle padding — it is a printed page,
  not app chrome.

- **STORY:** What the visitor understands, believes, and does.
  The visitor lands on something that looks printed for them: the name at the
  top right, the sections as a printed contents row, the work below numbered
  down the page. They understand that Gamas treats their material as a
  document, not a file. They believe the content is real because every visible
  row carries the source it came from, and because progress is printed in red
  rather than animated. They do: add a source, watch it take a number, then
  open the booklet and read numbered claims with «ص ۱۸» set in the margin.

- **FIRST VIEWPORT:** Exact composition, scale, and primary action placement.
  Desktop 1440×900. A white letterhead strip 66px tall across the top:
  «گاماس / جزوهٔ منبع‌دار» at the right in Vazirmatn 800 at 24px; the section
  list as a printed contents row to its left, with the active section
  underlined 2px in print red; the credit pill and the account name at the far
  left. Below it a 3px print-red rule and a 1px hairline — the print-shop
  double rule. The page below is a white sheet on a neutral desk, max 1160px,
  with a 1px vertical print-red margin rule 46px inside the sheet's start edge.
  The start column is the sheet; the end column is a 296px printed colophon
  panel (credit, running job, today's prompt) separated by a hairline. On the
  sheet: the title block «داشبورد» at 38px/900 with a rotated red-outlined
  stamp «نسخهٔ چاپی ۱ · ۳۱ برگ» at the far end of the block; then three groups
  of numbered lines — منابع، جزوه‌ها، مرور — each group headed by a 9px red
  square and a rule, each line 62px tall with its number in the red margin,
  its name at 15px/700, and its source reference set at the far end in 12px
  grey. The primary action «افزودن منبع» is a solid ink block in the colophon
  panel, 40px tall, directly under the credit figure.

- **FORM:** The chosen form, its ordered-list position, and the SEED REFERENCE
  concept-seed printed. Form: the typeset lecture handout
  (جزوهٔ چاپی شماره‌گذاری‌شده) — grounded list position 1 of 7, chosen by the
  user over the roll's assignment of position 6.
  seed: f3b31ce00c6a52d0.

- **FINISH:** "unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance"
