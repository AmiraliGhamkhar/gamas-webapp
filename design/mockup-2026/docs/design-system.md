# Design system — «کاغذی» Paper Theatre (Gamas redesign mockup)

The look statement and the decisions a later edit must not undo.

## The look statement

Gamas staged as a **papercraft diorama on a warm craft table**: every screen is a
sheet of paper laid on cream board, every section a layered panel with visible
cut thickness, and the product's hero — the booklet — is a real object you can
turn, not a picture of one. The palette, value structure and light come from the
3dviz-pro-max catalog (`knowledge.style-papercraft`, warmed to Gamas brand), not
from taste alone.

## Decisions a later edit must not undo

1. **Paper white is never `#ffffff`.** Sheets are `#fbf6ec`/`#f3ead9`; pure
   white appears only inside printed texture maps where it must read as ink-free
   paper under warm light.
2. **Cut edges are the elevation system.** Depth = a bottom border one step
   darker than the sheet (`--edge-sheet*`, `--edge-kraft`) plus a soft contact
   shadow. No blurred grey shadows, no glass panels.
3. **One printed accent.** Burnt orange `#c2490f` is the only accent. Teal is an
   *information* colour (audio/on-device), saffron is the highlighter (once per
   screen), red/green only mark wrong/right.
4. **The booklet flips right-to-left.** It is an RTL book: the spine is on the
   right, pages turn right→left, print on landed pages is pre-rotated 180°
   (`flippedPrint`). Never "fix" this to LTR page order.
5. **The cover's inner face is printed endpaper**, not orange — a landed cover
   must read as paper, not a slab.
6. **Scene textures carry no glyphs.** All "text" in the 3D scene is abstract
   bars/rules/traces so the scene never depends on canvas having a Persian font;
   Persian copy lives in the DOM where Vazirmatn is guaranteed.
7. **Motion belongs to the model.** Pages pivot on the spine with one eased
   rotation; floats/orbits are decorative and disabled under
   `prefers-reduced-motion`; the render loop parks when off-screen.
8. **Studio light, warmed.** The rig is the skill's studio record re-tuned to a
   daylight craft table (key 9 @ 42° warm, fill 3 cool, rim 5, env 0.45,
   contact 0.85). Keep the ratios; do not re-darken to the original product
   studio.

## Token map (old → new)

| Token | Was (warm paper) | Now (کاغذی) | Note |
| --- | --- | --- | --- |
| canvas | `#F8F4EE` | `#ece3d2` | craft table, slightly deeper |
| sheet | `#FFFFFF` | `#fbf6ec` | paper white never pure white |
| accent | `#B8400C` | `#c2490f` | same burnt-orange family |
| marker | `#FFC9A3` | `#e9b44c` | saffron highlighter (once/screen) |
| elevation | soft blurs | cut edges + contact shadow | the defining change |
