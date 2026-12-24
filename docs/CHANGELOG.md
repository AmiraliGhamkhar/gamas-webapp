# Changelog

A short record of documentation and release-level changes. Detailed technical
behavior belongs in its canonical guide; historical implementation notes are
preserved in [the archived changelog](archive/CHANGELOG_HISTORY.md).

## Unreleased

- Card-to-card (کارت به کارت) checkout in the web wallet: server-priced manual
  orders with the destination card/holder/bank/SHEBA and exact Toman/Rial
  amount, multipart receipt upload (signature check, canonical JPEG re-encode,
  private storage, optional tracking number / card last 4 / paid-at), status
  timeline, cancel before receipt, rejection reason and resubmission as a new
  linked order, and an admin-only receipt viewer. `PAYMENT_METHODS` selects
  gateway, card or both; new optional `PAYMENT_CARD_BANK` and `PAYMENT_SHEBA`
  (migration `057`).
- Server-side audio/video → booklet in the web app (`/app/media`): resumable
  upload, local TinyASR in the worker, external recognition only with consent
  (migrations `055`–`056`). New dependency: `wasmtime`. Browser-local TinyASR
  remains.
- Turned the web frontend into an installable, production-ready PWA. The build
  (`web/scripts/build-sw.mjs`, run by `npm run build`) validates the dist —
  `index.html`, `offline.html`, an installable `manifest.webmanifest` (Persian
  RTL, `standalone`, 192/512 regular + maskable icons parsed from the PNG
  bytes) and every referenced icon — then stamps a content hash into `sw.js`,
  so every frontend deploy busts the versioned `gamas-*` runtime caches. The
  worker precaches the shell at install, serves navigations network-first with
  an offline fallback, caches hashed `/assets/` immutably, caches only public
  `GET /api/v1/blog*` network-first (40 entries, never `no-store`/`Set-Cookie`),
  and is strictly network-only for auth, account, wallet, payments, rewards,
  admin, jobs and TinyASR model traffic. New workers wait for the in-app
  update toast before taking control (`SKIP_WAITING`); the SW scope is `/` and
  registration is production-only. Install UX covers Chromium
  `beforeinstallprompt` plus iOS manual instructions; unsupported browsers see
  no prompt. Route-level lazy loading shrinks first paint (entry chunk
  ~235 KB → ~54 KB raw, React split into a cacheable vendor chunk). See
  [PWA](PWA.md); tests: `web/src/test/pwa_*.test.ts*`,
  `tests/test_pwa_static.py`. The WSGI static allowlist now publishes the
  TinyASR `.wasm`/`.tzf`/`.gz` files when they are deployed into `dist/`.
- Added the RBAC layer, the administrative dashboard and the blog CMS.
  `internal_users.role` (user / admin / super admin, backfilled so existing
  operators keep every permission) is resolved server-side for every
  `/api/v1/admin/*` request — before routing, so refusals are uniform — and
  super-admin-only capabilities (role changes, credit grants, payment review,
  article delete) are enforced in the handler regardless of what the UI shows.
  The dashboard (`/admin`) ships overview, users, jobs, payments, credit
  transactions, blog, explore moderation, reports, operational status and audit
  screens backed by real reporting endpoints; the blog CMS covers the full
  draft → publish → unpublish → archive → restore → delete lifecycle with a
  RTL-friendly Markdown editor, live preview, unique slugs and scheduled
  publication. The public journal gained category/tag filters, taxonomy,
  Markdown bodies rendered through a safe allowlist renderer (raw HTML is
  never executed) and SEO metadata. Every administrative mutation writes an
  append-only audit event. See [API_CONTRACT](../API_CONTRACT.md) and
  [PERMISSIONS](PERMISSIONS.md); tests: `tests/test_web_admin.py`,
  `tests/test_blog_cms.py`, `web/src/test/{admin,markdown,blog_public}.test.tsx`.
- Added local browser-based TinyASR Persian/English speech recognition. The
  model and WASM runtime are fetched once into OPFS/IndexedDB with SHA-256
  verification and resumable, cancellable downloads; audio/video is decoded and
  resampled in the browser and recognized in a Web Worker, so media never
  leaves the device. Includes a local model manager, transcript editor, local
  drafts and an honest booklet-generation state (no web job API exists). The
  GPL-3.0-or-later TinyASR artifacts are fetched at deploy time and never
  committed. See [TinyASR](TINYASR.md).
- Integrated the React frontend with the independent web backend. Browser
  sessions (register, login, logout, email OTP verification, password
  recovery, CSRF-protected mutations) replace Telegram `initData` as the
  web identity; historical Telegram account identities are unchanged. Every
  feature surface (dashboard, credits/plans, payments, referrals, study packs
  and downloads, review, explore, rewards redemption, jobs, blog, admin) is
  wired to the typed web API with loading/empty/error/unauthorized/expired
  states and server-authoritative values throughout.
- Added a blog article table and public published-only listing/detail API;
  authenticated authoring and administration remain unimplemented.
- Extracted transcript booklet generation/finalization into a transport-neutral
  service used by the bot. A durable web worker and jobs API are not yet available.
- Added internal identity mapping groundwork and backfilled legacy Telegram
  identities without changing existing ownership. Linking an existing Telegram
  account to a web account remains unimplemented.
- Gamas Web support/purchase links now route through the configured bot username;
  referral URLs use the bot's stable referral code so `/start ref_…` attribution
  works. Non-audio booklet builds reserve 600 seconds and refund the hold on
  failed delivery; their edited progress updates use the same milestones as
  audio booklets.
- Consolidated documentation ownership and navigation. Deployment now covers
  installation and first setup; operations owns updates, backups, monitoring,
  retention and host sizing. Provider routing and settings are explained in
  their respective canonical guides, with `.env.example` as the environment
  variable inventory.

### Web booklet output integration

- Web text-booklet jobs now render, validate and persist required PDF/DOCX files
  through the existing renderers before settlement/completion, and attach stable
  owner-scoped Library references. No database migration is required.
- Added a validated Telegram-free worker input model and early rejection of
  unimplemented text-job formats/modes/languages; see the Web transcript boundary
  in `BOOKLET_PIPELINE.md` for the changed service contract.
- Added bounded asynchronous stored-input reads/checksums and stronger document
  opening/content checks. Retry tests cover provider failure and interruption
  after artifact persistence, without duplicate assets or charges.

### Web Job API and transcript panel

- Connected the TinyASR booklet panel to cookie/CSRF-authenticated durable jobs;
  only edited transcript text and allowlisted settings leave the browser.
- Added job start timestamps, whitelisted Library result references and explicit
  manual-retry eligibility. Manual retries create idempotent, freshly reserved
  successor jobs without changing terminal history. Added resource cancel routes
  while preserving the established legacy cancel endpoint.
- Added owner-scoped refresh recovery, stable request idempotency, sequential
  polling/backoff/cleanup, bounded job request deadlines, meaningful credit/queue
  errors and Library output downloads. Removed unsupported HTML/automatic-quiz
  controls and the misleading audio-duration-based booklet price estimate.
- Large Web transcripts now use private source storage rather than exceeding
  the compact queue JSON limit. Deployment instructions now describe the
  existing standalone worker. No schema migration or provider/tariff change.

### TinyASR browser execution hardening

- Added per-tab runtime leases, warm model reuse, idle cleanup, single-flight
  installation, concurrency guards, Worker crash/message-error/timeout recovery
  and cancellation that cannot advertise partial file inference as complete.
- Fixed the real IndexedDB inline metadata-key write, surfaced failed storage
  transactions, probed actual OPFS writable support, validated resume ranges,
  recovered verified cached bytes and bounded download chunks to manifest size.
- Fixed WASM error-buffer lifetime/model-upload cleanup, paragraph setup failure
  reporting and NULL-next file completion in the existing Worker.
- Added 64 MiB source and 256 MiB decoded guards, native duration preflight,
  consistent one-hour file/PCM/live limits and microphone/worklet URL cleanup.
  Removed unlimited-size and permanent-storage claims from the UI.
- Added test-only fake-indexeddb and browser-API/ABI regression tests. Real-device
  codec support, WASM execution and benchmarks remain explicitly unverified;
  see `TINYASR.md` for the qualification matrix and measurement procedure.
