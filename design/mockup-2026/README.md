# گاماس — «کاغذی» Paper Theatre · redesign mockup (2026)

A standalone redesign proposal for the Gamas study workspace, built with the
**3dviz-pro-max** skill (installed at `.claude/skills/3dviz-pro-max/`).

**This is a prototype.** Nothing in `web/` (the production React app) was
changed. Run it side by side with the real app:

```bash
cd design/mockup-2026
npm install
npm run dev        # http://localhost:5199
```

Routes: `/` landing · `/app` dashboard · `/app/library` library · `/app/review` review.
Drag the hero scene to orbit; hover the booklet to flip a page.

## The idea — «کاغذی» (papercraft)

The whole product is staged as a **paper-craft diorama on a warm craft table**:

- **Sheets, not cards.** Every surface is a paper sheet with visible *cut
  thickness* (a bottom edge one step darker) instead of blurred shadows.
  Elevation = layering, like paper on paper.
- **The booklet is a real object.** The hero is a live Three.js scene: an RTL
  booklet whose cover opens and whose pages turn right-to-left on the spine,
  surrounded by floating index cards, a paper plane and desk props, lit by a
  warm three-panel studio rig with a single contact shadow.
- **Paper UI metaphors.** Sidebar = filing folder with a tab. Filters = folder
  tabs. Highlighter = one saffron stroke per screen. Tape and folded corners
  mark special sheets. Progress = a page folding over.
- **Same brand soul.** Cream board, brown-black ink, burnt-orange accent — the
  existing Persian-first identity, re-staged. Teal stays the on-device/audio info
  colour; red/green stay reserved for wrong/right.

## Where the numbers come from

3dviz-pro-max records, adapted (departures recorded in `docs/design-system.md`):

| Record | Use |
| --- | --- |
| `knowledge.style-papercraft` | sheet/layer construction cues + palette starting points |
| `knowledge.style-origami` | paper-plane fold rhythm |
| `knowledge.lighting-mood-dark-studio-product` | studio rig structure, re-tuned to warm daylight |
| `templates/rigs/lighting-studio.js` | the rig skeleton (three panels + contact shadow) |
| `templates/scaffold-vite-threejs` | the `__sceneReady` / `__viewer` capture contract |

## Docs

- `docs/design-system.md` — the look statement + decisions an edit must not undo
- `docs/scene-spec.json` — what the 3D scene claims and which records it used
- `docs/VALIDATION.md` — what ran, what was observed, what is still uncertain
- `captures/` — inspected frames (desktop + mobile, all 4 screens + scene views)

## If adopted, how it maps to production

- Tokens → replace the palette block in `web/src/index.css` (CSS vars already
  feed Tailwind the same way).
- `.sheet` / cut-edge elevation → extend `web/src/ui` primitives; `design_lint`
  tests need the new edge tokens whitelisted.
- Hero scene → port `src/scene/` + `src/rigs/` into `web/src` as a lazy chunk
  (three is already a dependency of nothing in `web/` today — budget ~150 kB
  gzip, or keep the hero `webp`-fallback).
- Copy: mockup strings were checked against the app's real terms
  («اعتبار مطالعاتی», «امتیاز پاداش», …) but final wording is a product call.
