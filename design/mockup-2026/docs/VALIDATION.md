# Validation report — what ran, what was observed, what is still uncertain

## Environment deviations (recorded honestly)

- The skill's `scripts/capture.py` needs Playwright browsers + Python; this
  sandbox ships neither. Equivalent capture was built with `playwright-core` +
  `@sparticuz/chromium` (Chromium 158, SwiftShader software WebGL2). Deviation
  accepted; the viewer contract (`__sceneReady` / `__viewer` / `__booklet`) is
  the skill's own.
- Software GL is ~8× slower than real time. The scene detects SwiftShader and
  drops to cheaper quality (no MSAA, `BasicShadowMap`, pixelRatio 1). The
  production look on a real GPU is *better* than these captures, not worse:
  soft shadows instead of hard ones, anti-aliased edges.
- Capture waits poll `window.__booklet.state` (opened / pile sizes) instead of
  fixed sleeps, so frames are deterministic despite the slow renderer.

## What was built

- Full mockup app: landing, dashboard, library, review (desktop + mobile layouts),
  React 18 + Vite 7, standalone under `design/mockup-2026/`. Production `web/`
  untouched.
- Interactive Three.js papercraft booklet diorama in the landing hero with
  RTL page flipping, orbit control, intro animation, reduced-motion and
  visibility-parked loop.

## What was observed (per-frame inspection, per the skill's checklists)

Ran 3 capture/inspect cycles; fixed after each:

1. **Cycle 1** — overview framing too tight (props cropped, board edges cut);
   opened cover read as an orange slab; UI defects: tofu emoji, brand
   name/subtitle overlap, gibberish placeholder copy (`کدامس`, «امتیاز
   ناخالصه», «امتیاز باخش», «کتابش», `۱۲۰ ص ۱۲`), library count chips noisy.
2. **Cycle 2** — framing fixed (constant horizontal FOV, radius 9.9); endpaper
   added; print contrast raised; copy fixed to the app's authentic terms
   («اعتبار مطالعاتی», «امتیاز پاداش» — verified against `web/src`). New finding:
   print on landed (flipped) pages rendered upside-down.
3. **Cycle 3** — underside faces pre-rotated (`flippedPrint`); verified across
   overview, closeup (mid-flip), top view, desktop and mobile.

Checks that pass in the final frames: booklet reads as layered paper with
visible thickness; panel edges and layer order readable (papercraft
`observable_checks`); one accent colour; highlighter once per screen; no glyph
textures; hover cursor + hint chip present; RTL flip direction correct;
scene state reachable and reported.

## Numerically checked

- `npm run build` clean (2.2–2.3 s, 947 kB JS / 295 kB gzip incl. three).
- 16 capture frames rendered without WebGL errors; scene contract flags
  reachable in every run.

## Still uncertain / not done

- No real-GPU browser run in this sandbox (no system browser available); soft
  shadows and AA are asserted from the three.js pipeline, not observed here.
- Hover-to-flip was exercised only via the scripted `window.__booklet.flip()`
  path; pointer-picking was not separately validated headlessly.
- The mockup is a design proposal: no production `web/` code, API or tests were
  changed, and no contrast/keyboard audit has run against it yet (the tokens
  were chosen to pass, but that is unverified).
