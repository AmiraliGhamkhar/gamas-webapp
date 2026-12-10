# Redesign screenshots

## Public site and identity

The `before/` set records the Phase 3 baseline at commit `374df931e0582d5f211e3f7d3b7c9b512fa5e357`; the public-site and identity captures in `after/` show the Phase 4 redesign. Filenames identify the screen and viewport. Images are full-page captures taken with a 1440×1000 desktop viewport or a 390×844 mobile viewport; page content can make the saved image taller than the viewport.

The public pricing and journal captures use sample API responses supplied in the browser for repeatability. No frontend service or API contract was changed for those captures.

## Authenticated workspace

`before/app-*.png` contains 24 baseline captures: 12 workspace states at desktop and mobile sizes, rendered from the Phase 3 baseline. `after/app-*.png` contains 26 captures: those 12 corresponding states, plus the global command palette at both sizes. The 12 states are dashboard, library, library detail, review, review question, explore, TinyASR, TinyASR models, wallet, rewards, referrals, and profile.

The authenticated captures were taken against the local Vite preview with Playwright and Chromium, using browser-only API mocks based on the response fixtures in `src/test/app.test.tsx` (and an empty local-job list for TinyASR). They use the same 1440×1000 and 390×844 viewport sizes as the baseline, reduced-motion mode, and full-page screenshots. Library detail was captured by opening the sample study pack; the review-question state was opened through the pack review link. No live API or production account was used.

The before/after workspace sets therefore contain matching captures for the 12 baseline states; the after set additionally records the command palette. The source viewport dimensions are encoded in the filenames (`desktop` or `mobile`), while the full-page image height varies with the rendered content.
