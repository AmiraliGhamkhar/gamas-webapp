# GAMAS independent web migration audit

**Scope and evidence.** This is an implementation map, not a claim that the
migration is complete. The source examined includes the WSGI dispatcher and
Telegram authentication, the Mini App and its API client, the supplied Stitch
exports, job admission and processing, database repositories and migrations,
billing/payment code, deployment entry points, and the cited architecture and
API documents. Implementation takes precedence where documentation differs.
Static inspection does not prove production behavior or external provider
availability. No tests or live flows were run for this audit. Only this report
was written; no application source or data was changed.

## 1. Architecture and page inventory

The deployed UI is `miniapp/`, a React 18, TypeScript and Vite SPA using Tailwind,
Vazirmatn and component-local hooks/state, not a router-based multipage site.
`index.html` loads the Telegram SDK, `src/main.tsx` initializes it and mounts
`App.tsx`, and `vite.config.ts` builds under `/app/` and proxies `/api` in dev.
`App.tsx` chooses four tabs in state; there are no separate browser routes for
these views. `src/api.ts` is a typed, same-origin fetch wrapper, but sends the
Telegram auth header. `useAsync.ts` implements asynchronous view states.

| Existing Mini App view | Actual source and behavior |
| --- | --- |
| Shell, splash and authentication/SDK error | `App.tsx`: Telegram presence check, account load and four-tab navigation. No standalone login or session restoration. |
| Review | `features/review/ReviewTab.tsx`: owner-scoped source groups, questions, answer and share. |
| Library | `features/library/LibraryTab.tsx`: packs, detail, assets, download and deletion. |
| Explore | `features/explore/ExploreTab.tsx`, `ExploreCard.tsx`, `SourcePanel.tsx`, `useExploreFeed.ts`: cursor feed, answers, source panel and engagement. |
| Account/wallet/referrals | `features/account/AccountTab.tsx`: plan/balance, catalog redemption, payments and referrals; purchase, support and invitation use bot links. Telegram supplies displayed profile details. |

Shared UI lives in `src/ui/`, formatting in `src/lib/format.ts`, styles in
`src/index.css` and Tailwind config, and brand images in `src/assets/`. Tests
are under `src/test/`. There is no service-worker registration, PWA manifest,
web authentication, job workflow, media upload, model worker or transcript
editor in this application. No `VITE_API_BASE_URL` is used by `src/api.ts`;
production calls are relative.

The separate `stitch-reference/stitch_gamas_edtech_platform_redesign/` contains
static `code.html` exports and `gamas_design_system.md`, not a runnable
application or connected API client. Its complete design-screen inventory is:

| Category | Export directory names (`gamas_` prefix omitted) |
| --- | --- |
| Public | `marketing_home`, `homepage_english_ltr`, `features`, `pricing`, `product_workflow`, `tinyasr`, `faq` |
| Identity and access | `identity_01_harmonic_folio`, `identity_02_prism_lattice`, `identity_03_synthesis_monogram`, `login`, `register`, `recovery_otp` |
| Application | `dashboard`, `app_import`, `app_tinyasr_models`, `app_processing`, `app_configuration`, `app_job_progress`, `app_result_viewer`, `app_personal_library`, `app_quiz_review`, `app_explore`, `app_profile`, `app_wallet`, `app_referral`, `app_notifications` |
| Content and administration | `blog_blog_index`, `blog_article`, `admin_llm`, `admin_1`, `admin_2` |

These exports contain sample content and controls, external CDN resources and
visual representations of services, not proof of functioning features. The
design system specifies Persian RTL and English LTR, warm paper/ink navy with
teal accents and reduced-motion behavior. Preserve the exports as the visual
reference, but replace sample data, verify asset licensing and bundle required
assets rather than deploying the exports as live functionality.

## 2. Existing API inventory

The authoritative dispatcher is `gamas_bot/webapp_api.py`; this table lists
implemented routes, not proposed ones. Unless marked public, all `/api/*`
routes first verify `X-Telegram-Init-Data` using `telegram_auth.py` and the bot
token and derive the numeric user ID from it. Missing/invalid auth returns 401;
admin moderation also checks `cfg.admin_ids` (403). Responses are JSON unless
noted. Bodies are JSON objects read by `_read_json_body`, capped at 1 MiB; invalid
or absent bodies become `{}`. API errors generally have `{error: ...}`. Paging
for library/review uses `limit` (default 50, maximum 200) and `offset` (default
0); no total count should be inferred from one page. GET does not imply HEAD
support except on the health handlers.

| Method and route | Request | Successful response / purpose |
| --- | --- | --- |
| GET, HEAD `/api/health`, `/api/v1/health` | none; public | `{status: "ok"}`; shallow check. |
| GET, HEAD `/api/v1/healthz` | none; public | `{status: "ok", db: "ok", time}` after DB query; 503 on failure. |
| GET `/api/me`, `/api/v1/me` | none | `{user_id, credit_seconds, reward_points, free_uses, banned, bot_username}`; ensures user. |
| GET `/api/v1/me/subscription` | none | `{required_channel, channel_url, required}`: Telegram channel membership configuration, not a paid subscription object. |
| GET `/api/v1/me/plan` | none | `{unlimited, credit_seconds, expires_at, plan}`; plan is null or `{code, hours, price, original_price, validity_days, purchased_at}` from approved payment/plan data. |
| GET `/api/v1/plans` | none | `{plans: [{code, hours, price, original_price, validity_days}]}` from plan records, filtering nonpositive price. Still authenticated. |
| GET `/api/v1/me/credits` | none | `{credit_seconds, free_uses}`. |
| GET `/api/v1/me/referrals` | none | `{invited_count, referral_code}`; creates code if absent, no detailed history. |
| GET `/api/v1/me/payments` | none | `{payments: [{payment_id, plan_code, status, created_at, amount_toman, purchased_seconds}]}`; latest 50, no pagination. |
| GET `/api/packs`, `/api/v1/library` | `limit`, `offset` | `{packs, limit, offset, total}`. |
| POST `/api/packs` | `{title, source_type?}`; nonempty title | 201 `{pack}`; creates a pack record, **not** a generation job or upload. |
| GET `/api/packs/{pack_id}`, `/api/v1/library/{pack_id}` | numeric ID | `{pack, assets, question_count}`; owner scoped. |
| DELETE `/api/packs/{pack_id}`, `/api/v1/library/{pack_id}` | numeric ID | `{deleted: true, pack_id}` or 404. |
| GET `/api/v1/library/{pack_id}/assets` | numeric ID | `{assets}`; sanitized metadata. |
| GET `/api/v1/library/{pack_id}/download/{asset_id}`, `/api/assets/{asset_id}/download` | numeric IDs | Binary attachment, owner-checked; 404 when missing. Sources can be private file, persisted artifact, transcript, document text or library blob. |
| GET `/api/v1/review/groups` | `limit`, `offset` | `{groups, limit, offset, total}`; groups include pack and legacy source groups. |
| GET `/api/v1/review/questions` | `limit`, `offset`, optional `pack_id` or `group_key=pack:<id>` / `legacy:<id>` | `{questions, limit, offset, total}`; invalid group returns 400. |
| GET `/api/v1/review/questions/{question_id}` | numeric ID | `{question}` or 404, owner scoped. |
| POST `/api/v1/review/answers` | `{question_id: integer, chosen_index: integer 0..3}` | `{is_correct, correct_index, explanation, already_answered}` or 404. |
| POST `/api/v1/review/share` | `{question_id: integer}` | `{shared, explore_question_id, status, already_shared}`; 201 for new share, 200 for existing. |
| GET `/api/v1/admin/explore/pending` | admin only | `{items}`; up to 50 pending questions with options and moderation data. |
| POST `/api/v1/admin/explore/moderate` | admin; `{question_id: integer, action: "approve" or "reject"}` | `{question_id, status}` or 404; current handler updates status directly. |
| GET `/api/v1/explore/feed` | optional `limit`, opaque `cursor` | Recommender page with items and continuation cursor; only approved questions. See `explore_recommender.py` and client `ExploreFeedPage` for full shape. |
| POST `/api/v1/explore/impressions`, `/api/v1/explore/engagement` | `{question_id, dwell_ms?, source_opened?}` | `{recorded: true}`; approved question required. |
| POST `/api/v1/explore/answers` | `{question_id, chosen_index: 0..3, dwell_ms?}` | `{is_correct, correct_index, explanation, points_awarded, source, verified}`; point grant has a unique ledger guard. |
| GET `/api/v1/rewards/balance` | none | `{balance, history}`; latest 50 ledger entries. |
| GET `/api/v1/rewards/catalog` | none | `{catalog}` of enabled reward records. |
| POST `/api/v1/rewards/redeem` | `{reward_code, idempotency_key?}` or `Idempotency-Key` header | `{balance, credit_seconds_granted, credited, reward_code, redemption_id, ledger_id, available_seconds, idempotent}`. Transactional repository handles grant/debit; validation and insufficient-balance errors return 400. |

`/app` and `/app/*` serve `miniapp/dist`, with extensionless SPA fallback and
missing asset 404; they are static routes, not data APIs. `passenger_wsgi.py`
handles `/` and `/health` as bot watchdogs and calls `ensure_running()`, while
`web_wsgi.py` exposes the same API/static handler without invoking the launcher.
The latter does not implement web sessions or start processing workers. The
implementation has no CORS/session/CSRF layer for cookie-based web clients.
API bodies and error handling should be hardened consistently when adding web
routes; do not expose exception details or source content in logs.

## 3. Feature-to-API map and missing work

“Existing” here means code paths exist, not that they were verified in a live
installation. All listed private API capabilities presently require Telegram
initData; none connects the Stitch designs.

| Feature / design | Existing API or backend code | Migration state / missing implementation |
| --- | --- | --- |
| Registration, login, recovery, verification, logout | `telegram_auth.py` only verifies Telegram signatures | Independent account credentials, verified recovery, session creation/revocation/restoration, CSRF/rate limits and verified account linking are absent. |
| Dashboard/profile | `/api/v1/me`, `/me/plan`, `/me/credits`; profile name currently from Telegram SDK | Real web profile and session; recent activity/usage endpoints or adapters if required. No fabricated data. |
| Browser audio/video ASR | No TinyASR runtime or API in source; `media.py`/bot pipeline do server-side processing | Obtain real supported runtime/model and license; worker, model download/cache/progress and decoding. Do not send source audio/video to server. |
| Transcript editing/draft | `db_library.py` persists transcriptions, `bot_jobs.py` accepts raw text | No web editor or draft API. Add bounded owner-scoped draft and submit adapter where needed. |
| Booklet generation | `bot_jobs.py`, `notes.py`, `booklet/`, `booklet_outline.py`, synthesis/verification, `docx_export.py`, `notes_pdf.py` | No web creation/status/retry API or independent durable worker; adapt existing raw-text pipeline and existing billing rules. |
| Library | `/api/v1/library`, details/assets/download/DELETE; `db_study_packs.py`, `db_library.py` | Existing Mini App connected; adapt Stitch and browser session, retain ownership and legacy asset references. |
| Review | `/api/v1/review/groups`, `/questions`, `/answers`, `/share`; `db_review.py` | Existing Mini App connected; preserve grouping and legacy groups; add paging UI as required. |
| Explore and points | `/api/v1/explore/feed`, `/answers`, `/engagement`, `/rewards/*` | Existing Mini App connected; detail is feed-based, not a separate detail endpoint. Preserve server-side answers and points. |
| Plans/wallet/payment | `/api/v1/plans`, `/me/plan`, `/me/credits`, `/me/payments`; `db_payments.py`, `bot_wallet.py` | History/plan reads only over web API. Existing payment is manual receipt/review, not an online gateway. Web purchase, provider callback verification or safe manual review UI absent. |
| Referrals | `/api/v1/me/referrals`, `db_referrals.py`, `bot_referrals.py` | Count/code exist; link is Telegram-based. Independent attribution, detailed history and rewards presentation need adapters. |
| Blog | Stitch index/article mockups | No CMS/blog endpoints found in WSGI dispatcher; implement maintainable content and stable slugs if required. |
| Admin | `/api/v1/admin/explore/pending`, `/moderate`; bot-side `bot_admin.py`, reporting/support repositories | Broader web admin, audit coverage, strong web admin authorization and safe controls are absent. Existing bot functionality is not automatically web-accessible. |
| Notifications/support | `db_support.py`, `bot_support.py`; notification mockups | No corresponding web routes found; implement only where required, with ownership and moderation. |
| Installable PWA / RTL / LTR | Stitch specifies RTL/LTR, existing Mini App is RTL | Manifest, service worker, offline policy, responsive routing and bilingual behavior need implementation; never cache private responses indiscriminately. |

## 4. Telegram dependencies and removal boundaries

- `miniapp/index.html` loads Telegram's SDK with self-hosted fallback;
  `src/main.tsx` initializes it. `src/lib/telegram.ts` handles initData,
  unsafe profile display, platform detection, viewport/theme, haptics, links,
  sharing and clipboard fallback. Development can read signed initData from a
  URL. `src/api.ts` sends `X-Telegram-Init-Data` on JSON and downloads.
- `App.tsx` gates access on Telegram presence; `AccountTab.tsx` constructs bot
  links for purchases, support and referrals and reads the Telegram profile.
  Library, Review and Explore components use haptics; `SourcePanel.tsx` uses
  Telegram link opening; `index.css` references the Telegram viewport. Existing
  UI tests simulate the SDK and will need independent-browser cases.
- `webapp_api.py` imports `telegram_auth.py`; the latter validates HMAC and
  age with the bot token. `/me/subscription` exposes channel requirements.
  API admin authorization uses IDs configured as Telegram user IDs. Replace the
  web path only after a trustworthy independent identity is available; do not
  accept arbitrary browser-supplied user IDs.
- `bot.py`, `bot_jobs.py`, `bot_documents.py`, `bot_learning.py`,
  `bot_wallet.py`, `bot_referrals.py`, `bot_support.py`, `bot_admin.py`,
  `bot_ui.py`, `bot_deps.py`, `telegram_transfer.py`, `telegram_text.py`,
  `subscription.py` and `gate_resume.py` implement Telegram interaction,
  delivery, membership or routing. `jobs.Job.message` carries a Telethon
  message; progress and file delivery are Telegram-specific. `launcher.py`,
  `__main__.py`, `instance_lock.py`, `passenger_wsgi.py` and deployment service
  configuration manage the bot lifecycle. Other domain/repository files retain
  historical Telegram names or identifiers; a text match alone is not a runtime
  dependency and removing those fields would risk data loss.
- Preserve the bot where backward compatibility is needed, but isolate web
  startup, notifications and worker delivery from it. Avoid deleting old
  Telegram IDs, ledger records, referral attribution, file references or the
  existing SDK until the independent flow and data migration are proven.

## 5. Data, billing and migration risks

`migrations/v3/001_baseline.sql` makes `users.telegram_id` the integer primary
key and many tables refer to it as `user_id`: submissions/transcriptions,
ledger/holds, payments and more. Later migrations add payment snapshots and
entitlement links, credit allocations, document/library data, learning,
referrals, persisted binary artifacts, study packs, review/Explore and reward
redemptions. `db.py` composes repositories; `db_core.py` applies SQL files by
sorted **filename**, records names in `schema_migrations`, enables SQLite WAL
and uses serialized write transactions. The two `016_*.sql` files are distinct
filenames; never identify migration state solely by numeric prefix.

An email match or user-supplied Telegram ID cannot safely prove ownership. Design
an additive web credential/identity mapping to the existing internal user key,
with a verified, single-use linking challenge, collision and recovery handling,
unique constraints and explicit rollback. Decide how new web-only accounts get
non-colliding IDs without impersonating historical Telegram users; audit all
integer-ID assumptions before choosing a strategy. A linked account must see the
same packs, transcripts, payment/ledger/holds, questions and referrals; never
copy, overwrite or merge balances based solely on an unverified identifier.
Admin privileges must be separately provisioned and checked server-side.

Billing is lot-aware, append-only integer seconds (`db_billing.py`,
`billing.py`, allocation migrations); holds are tied to submissions and
settled or released once. Existing media processing reserves duration, saves the
transcript and settles before notes; raw-text/non-audio booklet generation
reserves 600 seconds and settles after successful delivery, releasing on failure.
A local-ASR transcript is not proof of duration: a web pricing policy must be
explicitly chosen and enforced server-side rather than trusting client duration
or balance. Preserve the existing policy unless a deliberate product decision
changes it. `db_payments.py` snapshots plan terms and `review_payment` performs
transactional review/credit and referral handling; a receipt alone is not
credit. Maintain payment idempotency and audit, and don't treat a frontend
redirect as verification.

Before migrations: consistent SQLite and private-file backups, inventory and
foreign-key checks, fresh/populated/replay tests, restoration rehearsal, and
reconciliation of balances, open holds, payment states and accessible artifact
hashes. Private assets can be on disk or referenced through DB artifacts,
transcripts, documents or blobs (`_read_asset`); copying only the SQLite file
is insufficient. Do not edit applied migrations or `migrations/v2/`.

## 6. Jobs, pipeline and deployment

`jobs.py` implements a bounded, per-user round-robin in-memory queue with asyncio
workers, state transitions and metrics. `bot_jobs.py` admits submissions,
creates packs, attaches `event.message`, sends progress, invokes processing and
Telegram delivery. Raw text exists as a bot path with length validation, but
its work is placed in in-memory `job.meta`; it is not a durable web queue.
Submissions and artifacts have database persistence, but pending queue entries,
in-flight state and process-local progress are not a durable multi-process job
protocol. Startup recovery handles interrupted work/holds rather than providing
transparent replay. WSGI requests use `asyncio.run` and a DB broker, not an
independent background worker. `web_wsgi.py` therefore cannot process jobs by
itself. `passenger_wsgi.py` bot watchdog is not an independent web worker.

Extract a transport-neutral service around existing pipeline and persistence
rather than duplicating prompts or generation. Persist bounded transcript input,
owner, idempotency key, status and actual stage before acknowledging work;
use an atomic SQLite claim/lease or another hosting-compatible durable approach,
with single-instance and multi-process ownership, crash recovery, concurrency
caps, orderly shutdown and no double charging. Determine the delivery-success
boundary for downloadable assets before settling non-audio holds. Test failure
at each transition, replay, lease expiry, duplicate submissions, cancellation,
credit races, private asset access and worker restart. Expose real states, not
invented percentages. Preserve Global Outline, provider routing, validations,
structured-note rendering and PDF/DOCX logic; review existing HTML artifact
support independently rather than promising every output.

## 7. TinyASR and external services

The Stitch `tinyasr` and model screens are designs; searching application source
found no TinyASR model, JavaScript/WASM runtime, worker, OPFS/IndexedDB model
cache or implementation. A runtime and model specification, model license,
download origin/integrity, supported languages/devices, memory requirements,
offline policy and real API documentation must be supplied/verified before
implementation. Decode supported audio or extract audio from video locally,
fail explicitly on unsupported codecs and send only the resulting transcript
and required metadata. A browser-side model cannot be assumed to run offline
until its real dependencies and cache behavior have been tested. No actual
recognition was tested in this audit.

Payment gateway credentials/provider, email or SMS delivery for recovery and
verification, LLM credentials and production hosting/worker topology are not
established by source inspection. Manual payment approval exists in the bot;
web payment creation, callback validation and administrative review need
explicit implementation and test-environment simulations. Blog CRUD/public
publishing and most admin surfaces are absent from the existing web dispatcher.

## 8. File-level implementation sequence and dependencies

The following names describe planned files or changes, **not existing endpoints**.
Confirm exact names and schemas in implementation; no proposed URL below should
be read as an implemented route.

1. **Baseline and data safety:** `tests/test_webapp_api.py`, migration and billing
   tests, `docs/DEPLOYMENT.md`: establish isolated fixtures, backups, account and
   ledger/asset reconciliation, and current bot compatibility. Depends on a copy
   of representative non-production data; do not modify live data.
2. **Identity foundation:** add a new filename-sorted `migrations/v3/` migration
   after 044 and a narrow credential/session/link repository; update
   `gamas_bot/db.py`/`db_core.py` only where required. Add password hashing,
   verification/recovery, rate limits, secure HttpOnly SameSite cookies, CSRF,
   session rotation/revocation and verified linking in dedicated auth modules;
   integrate into `webapp_api.py` with tests for takeover, expiry, replay and
   authorization. Decide email/SMS provider and web-only ID allocation first.
   Preserve Telegram auth only as a separately controlled compatibility path.
3. **Web shell:** adapt `miniapp/src/main.tsx`, `App.tsx`, `api.ts`,
   `lib/telegram.ts`, `index.html`, `vite.config.ts`, styles and components to
   the supplied Stitch system; create real routes/auth guards and server-backed
   states. Replace bot links with supported web operations; preserve SDK support
   only if intentionally serving the legacy Mini App. Use a configurable API
   base/proxy with explicit origin and CSRF policy. Depends on identity.
4. **Existing data features:** adapt `features/library/`, `review/`, `explore/`
   and `account/` to Stitch and session auth; add pagination/error/empty states,
   ownership and cross-user tests. Reuse `db_study_packs.py`, `db_review.py`,
   `db_rewards.py`, `db_referrals.py` and existing API handlers. Depends on 2–3.
5. **Durable generation:** refactor the reusable parts of `bot_jobs.py` and
   `bot_documents.py` behind a transport-neutral service, retaining `notes.py`,
   `booklet/`, `booklet_outline.py`, synthesis/verification and exporters.
   Add additive job persistence/worker and authenticated create/status/result
   adapters in `webapp_api.py`; update `jobs.py` only as needed. Test billing,
   queue admission, recovery and results. Depends on 1–2 and a verified hosting
   worker strategy; don't start the bot from the web app.
6. **Local ASR/editor:** after obtaining and validating a real runtime, add a
   dedicated worker/model storage module and import/editor screens under
   `miniapp/src/`; add transcript draft support only if needed and submit text
   to the service from 5. Test offline cache reuse, model integrity, codecs,
   local-only media and memory/unsupported browsers. Depends on runtime and 5.
7. **Payments/referrals/admin/blog:** expose small authenticated adapters over
   `db_payments.py`, `db_referrals.py`, `db_support.py`, `db_reporting.py` and
   existing Explore moderation. Add provider verification and audit/role checks,
   not client-trusted state. Add a small maintainable blog repository and public
   rendering only after choosing authoring and deployment model. Add matching
   Stitch screens, ownership and negative authorization tests. Depends on 2;
   payments also require provider/approval policy and billing reconciliation.
8. **PWA/deployment:** add manifest, versioned assets and carefully scoped service
   worker to `miniapp/`, support nested routes at the WSGI/reverse proxy and
   document HTTPS, cookies, secrets, DB/private assets, worker and backup in
   `.env.example`, `docs/CONFIGURATION.md`, `docs/DEPLOYMENT.md` and
   `docs/CHANGELOG.md`. Avoid caching authenticated data. Depends on stable
   routes and auth. Validate PWA, RTL/LTR, browser refresh and security headers.
9. **Release gate:** frontend typecheck/build/lint/component/API tests; backend
   full suite, migration replay/populated tests, ownership/auth, billing/payment,
   pipeline and worker crash/race tests; end-to-end registration, session,
   local transcription, job, download, library, answer and wallet flows using
   test accounts and test providers. Reconcile existing records and rollback
   from backups before enabling production traffic.

The existing `API_CONTRACT.md`, `ARCHITECTURE.md`, `DATABASE_DESIGN.md`,
`docs/WEB_INTEGRATION_STATUS.md` and `docs/DEPLOYMENT.md` describe the current
Telegram-oriented system and should be updated alongside actual changes, not
used to declare planned web capabilities complete.
