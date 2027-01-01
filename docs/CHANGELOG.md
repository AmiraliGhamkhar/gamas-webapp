# Changelog

A short record of documentation and release-level changes. Detailed technical
behavior belongs in its canonical guide.

## Unreleased

- Obsidian & Tangerine UI redesign (#56). Switched the default web theme to the dark Obsidian & Tangerine palette (`#151515` canvas, `#FF6B35` accent) with CSP-safe pre-paint theme initialization (`web/public/theme-init.js`) and a runtime dark/light toggle (`animated-theme-toggler.tsx`). Added dedicated `CheckoutPage` (`/checkout`), `MaintenancePage` (`/maintenance`), and `NotFoundPage` (`*`) screens, global `ToastProvider`, `SiteFooter`, `GamasFeatureCarousel`, `ink-orbit-pricing`, and 2K WebP marketing and refreshed PWA icon assets.
- Booklet studio redesign and provider alignment (#55). Redesigned `BookletStudio` and `BookletEditor` workflows, refreshed booklet cover and UI assets, aligned ASR/LLM provider routing, and applied token and request optimizations.
- UI hierarchy and 3D hero upgrade (#54). Introduced a 12-column responsive grid, WebGL/3D hero scene (`gamasHeroScene.ts`), glass material tokens, and reduced-motion-aware transitions.
- Provider hygiene. Speechmatics remote jobs are deleted (`DELETE
  /v2/jobs/{id}`) after the transcript is fetched and best-effort with
  `force=true` when polling/fetching fails or times out (a background task on
  cancellation); the delete never blocks the event loop beyond its own 15 s
  async timeout, and a failed delete is logged, never fatal. Deepgram
  diagnostics: `--check`/admin status now warn in policy and explicit mode
  when `DEEPGRAM_MODEL` has no Persian (Nova-2, `nova-3-medical`, …), when
  Persian would not be sent as `language=fa`, and when `DEEPGRAM_BASE_URL`
  bakes `model`/`language` into its query. Dependency audit re-run
  2026-12-26: orjson 3.13.0 and Pillow 13.0.0 are still the latest releases
  with no fixed version for their advisories, so the documented exceptions
  stay (review by 2027-01-31); `npm audit --omit=dev` reports no
  vulnerabilities.

- Document ingestion warnings. Pages/slides with no text layer are no longer
  skipped silently: the extractor counts them and a completed upload job's
  `result_reference` carries `skipped_image_pages` (`unit`, exact `count`, at
  most 50 page numbers, Persian `message`) and `source_warnings`; the upload
  page shows «… صفحه فقط تصویر بود و متنی از آن خوانده نشد». The report is kept
  beside the private upload so an attempt that reuses the stored source still
  reports it. Text-layer only, no OCR: a PDF that is mostly image pages is still
  refused (`document_scanned`) and a deck whose every slide is image-only with
  no narration fails with a clearer `document_no_text` message. A legacy
  `.ppt` that embeds sound is refused at commit and at `/media/transcribe`
  (`legacy_presentation_audio`, "save as pptx"), because the ppt converter
  drops embedded sound and the narration could never be transcribed; the
  worker's provider check stays as a backstop, and a sound/video record the
  admission scan misses is reported as `legacy_media_omitted`. Documents and
  decks are admitted as a new durable job type `document_ingestion`
  (migration `063_document_ingestion_job_type.sql` widens the job-type
  triggers; no rows are rewritten). Queued `media_transcription` jobs for
  documents keep running unchanged; the transcript route, retry and the upload
  page accept both types, and the admin jobs list shows Persian type labels.

- Booklet editor completeness. Autosave no longer loses edits: pending
  changes are flushed on route change/unmount, when the tab is hidden and on
  `pagehide`/`beforeunload` with `fetch` keepalive (cookie session + CSRF
  header; `sendBeacon` is not used because it cannot send the CSRF header or a
  `PUT`), every pending edit is mirrored to a `sessionStorage` draft that is
  restored on return, and a `409` keeps the local edit with a Persian notice
  offering «بارگذاری نسخهٔ تازه» or «جایگزینی با نسخهٔ من». Sections can be
  added, deleted (questions are kept and detached, never deleted; the last
  section cannot be removed) and moved up/down
  (`POST/DELETE /api/v1/booklets/{pack_id}/sections…`, `POST …/sections/reorder`).
  Section tables are editable (cells, caption, column titles, add/remove rows,
  columns and tables) as part of the versioned section save, bounded and
  rendered by the PDF/DOCX export. Exports are versioned (migration
  `062_booklet_export_history.sql`, table `booklet_exports`): each export is a
  new numbered version in private storage, the pack's original booklet files
  are never replaced, the newest `BOOKLET_EXPORT_KEEP` (default 5) are kept,
  and `GET …/exports` + `…/exports/{export_id}/download` back the editor's
  «latest + history» downloads. Editor writes have a per-user budget
  `EDITOR_WRITES_PER_MINUTE` (default 120) answered `429` with `Retry-After`.
- Question generator hardening (booklet editor). `QUESTION_GENERATION` joins
  the task routing table (Gemini → AvalAI → OpenAI-compatible → OpenRouter in
  the `NOTE_PROVIDERS` policy; an explicit `LLM_PROVIDER`/`LLM_FALLBACK`
  applies as for every task) with its own `QUESTION_MAX_OUTPUT_TOKENS`
  (default 8192) and `QUESTION_REQUEST_TIMEOUT_SECONDS` (default 0 =
  `NOTE_REQUEST_TIMEOUT_SECONDS`). The grounding shares are configurable:
  `QUESTION_EVIDENCE_MATCH` (0.85) and `QUESTION_ANSWER_OVERLAP` (0.6), each
  validated in `(0, 1]` at startup (an out-of-range value refuses startup;
  never clamped). Options and short answers may now contain technical Latin
  tokens (`O(n log n)`, `DNA`, `pH 7.4`, `x^2`, numbers, one foreign term)
  while phrases wholly in another natural language are still rejected for a
  Persian booklet; evidence/answer matching folds `ي`/`ی`, `ك`/`ک`, ZWNJ,
  diacritics, tatweel and Persian/Arabic/Latin digits so correct items are no
  longer rejected on spelling. Each job logs and stores per-reason
  accepted/rejected counters as `result_reference.quality` (also on a failed
  `question_quality` job; no schema change), and the editor shows the Persian
  summary («۸ سؤال پذیرفته شد، ۲ سؤال به دلیل نبود شاهد در متن رد شد»).
  New offline harness `python -m scripts.eval_question_grounding` replays
  recorded outputs in `tests/fixtures/question_grounding` for given thresholds
  (see [Configuration](CONFIGURATION.md#booklet-question-generator)).
- Purchased credit packs have no time limit: purchased credits never expire
  (owner decision). `pack_1000`/`pack_10000` have `validity_days = NULL`;
  gateway and card-to-card approvals write non-expiring lots (a stale 30-day
  order snapshot is ignored for a canonical pack). `PLAN_1000_VALIDITY_DAYS` /
  `PLAN_10000_VALIDITY_DAYS` are removed (ignored with a startup warning if
  set). Migration `061_purchased_credits_never_expire.sql` sets standard plans
  to no validity, lifts the expiry of still-live purchase lots (each audited
  as `credit_expiry_removed` with its previous instant) and clears the validity
  snapshot of open orders and of the lifted purchases; expired/consumed
  history, custom plans and admin grants are unchanged. The free grant was
  already non-expiring. API `validity_days`/`expires_at` are `null` for
  non-expiring credit; the wallet, dashboard and pricing pages show
  «بدون محدودیت زمانی» instead of an expiry date.
- Credits («اعتبار») are the only unit users see. `gamas/credits.py` defines
  1 credit = 6 internal ledger seconds (no storage rename, no data migration;
  existing balances convert at this fixed rate, 1 hour = 600 credits) and the
  round tariffs: booklet generation 100 credits, each generated question 5
  credits (was 15 s = 2.5 credits), export free. Balances floor, prices ceil.
  Plans are now credit packs `pack_1000` (1,000 credits) and `pack_10000`
  (10,000 credits); their Toman prices are owner-configured
  (`PLAN_1000_PRICE_TOMAN`, `PLAN_10000_PRICE_TOMAN`) and a pack without a
  price is not sold. The hour-based `FREE_PLAN_HOURS`/`PLAN_<h>_*` settings
  are replaced by `FREE_PLAN_CREDITS`/`PLAN_1000_*`/`PLAN_10000_*`; run
  `python -m gamas.job_worker --sync-plans` to switch the catalogue. Migration
  `060_plan_credits.sql` adds `plans.credits`, backfilled from `hours`. Every
  API response with a balance or price adds `credits`/`price_credits`/
  `*_credits` fields; the `*_seconds` fields and plan `hours` are deprecated
  (see [API contract](../API_CONTRACT.md)).
  `/api/v1/plans` publishes `tariffs`. Admin manual grants take `credits`. The
  web app shows «۱۰۰ اعتبار»-style amounts everywhere (wallet, dashboard, pack
  cards, upload, booklet and question-generator hints, rewards, admin pages);
  no hours/minutes or Toman for balances or costs; Toman only as the checkout
  amount in the wallet. The public pricing page (`/pricing`) shows packs in
  credits only, with no Toman line.
- Booklet editor and question generator. A ready Study Pack opens an editor
  (`/app/booklets/{id}/edit`) with RTL section editing (safe paragraph/bullet
  Markdown with preview) and a question editor (edit, reorder, delete, add,
  mark the correct option, explanation, regenerate one question). Edits
  autosave with optimistic concurrency (`version`, `409` on conflict). The
  generator takes types (multiple choice, true/false, short answer, essay,
  fill-in-blank), counts, difficulty, explanations and source sections, and
  runs as the durable `question_generation` job through the configured LLM
  router with strict source-grounded validation and bounded re-requests;
  5 credits (originally 15 ledger seconds) per accepted question, priced on the server. The durable
  `booklet_export` job re-renders PDF/DOCX with the edits and questions.
  Migration `059_booklet_editor_questions.sql`.
- Any input to booklet: the `/api/v1/media/*` upload accepts video (audio
  extracted with PyAV, silent videos refused), PowerPoint decks (slide text,
  notes and per-slide narration transcribed in slide order; legacy `.ppt`
  converted with the existing ppt2pptx converter) and text-layer documents
  (PDF, DOCX, TXT, MD, HTML, RTF, ODT, EPUB) extracted in a bounded child
  process. Kind is decided by magic bytes; ZIP formats get archive-bomb checks.
  PDFs with more than half their pages textless are refused (no OCR). Every kind
  costs the flat booklet tariff; page and character limits bound document cost.
  `/media/info` `available` is now always true; clients use `media_available`
  for audio/video. Migration `058_any_input_uploads.sql`; new
  `DOCUMENT_MAX_FILE_SIZE_BYTES`, `DOCUMENT_MAX_PAGES`, `DOCUMENT_MAX_CHARS`,
  `DOCUMENT_EXTRACT_TIMEOUT_SECONDS`.
- Security: pypdf raised to `>=7.2,<8.0` (fixes CVE-2026-150312, memory
  exhaustion from a crafted PDF); its pip-audit ignore entry is removed.
- Provider selection for booklet generation and speech-to-text. New
  first-class `openai_compatible` LLM provider (any OpenAI-compatible
  `chat/completions` API: OpenAI, OpenRouter, local vLLM/Ollama) with
  `OPENAI_COMPAT_BASE_URL`/`_API_KEY`/`_MODEL`, bounded `OPENAI_COMPAT_HEADERS`,
  per-route timeout, structured-output mode, declared model limits and
  quotas. `LLM_PROVIDER` + `LLM_FALLBACK` pin an explicit order for every task;
  unset keeps the `NOTE_PROVIDERS` task policy (the generic gateway sits before
  OpenRouter there). `ASR_PROVIDER` + `ASR_FALLBACK` do the same for server
  transcription; per-provider `DEEPGRAM_TIMEOUT_SECONDS` /
  `SPEECHMATICS_TIMEOUT_SECONDS`. The admin status API/page gains a
  credential-free `providers` view (order, models, configuration problems,
  ASR health). Fixes found while checking the official references: the
  Speechmatics adapter now sends the documented multipart `config` +
  `data_file` with `transcription_config.language` (it sent
  `transcription_config` + `audio` with `language_code`), reads `job.status`
  and the JSON-v2 `alternatives[0].content` items, and requests
  `format=json-v2`; the default Speechmatics host is the documented
  `eu1.asr.api.speechmatics.com`; the default Deepgram model is `nova-3`
  because Nova-2 has no Persian (a `nova-2` + `fa` request is now refused with
  a clear reason); Deepgram uses `punctuated_word`. Timeouts and disconnects
  after an upload started are now ambiguous (never auto-resubmitted) instead of
  being classified as retryable connection errors; Deepgram 504 (10-minute
  processing cap) is not retried; provider JSON bodies are bounded (64 MiB) and
  prepared files are checked against each provider's upload cap. Deepgram and
  Speechmatics keys are now included in log redaction. No migrations.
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
  bytes) and every referenced icon; then stamps a content hash into `sw.js`,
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
  `/api/v1/admin/*` request (before routing, so refusals are uniform) and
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
