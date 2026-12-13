# Gamas WebApp — Independent Final Production Readiness Audit Report (`PROMPT 12`)

> **Historical audit snapshot (2026-12-07, earlier checkout/branch).** Its
> readiness decision and findings are not current deployment evidence; source
> entry points, migration state and test coverage have since changed. Consult
> [current architecture](../../ARCHITECTURE.md), [deployment](../DEPLOYMENT.md),
> [web migration audit](../WEB_MIGRATION_AUDIT.md) and [testing](../TESTING.md).
> Do not use this report as a current release gate.

- **Repository:** `AmiraliGhamkhar/gamas-webapp`
- **Audit Branch:** `arena/111e8032-gamas-webapp` (branched from `main` at `926e65d827d7214f7e5927afc1367ae7e6da4316`)
- **Audit Date:** 2026-12-07 (UTC)
- **Audit Role:** Independent Principal Software Architect, Application Security Auditor, QA Lead & Production Reliability Engineer
- **Environment:** Linux sandbox, Python 3.11.2 (`.venv`), Node.js v22.22.3, npm 10.9.8, SQLite (WAL mode). No headless browser binary (`chromium`/`firefox`/`playwright`), `ffmpeg`, `typst`, `weasyprint`, or `soffice` installed. Outbound network restricted to `github.com`, `codeload.github.com`, `api.github.com`, `registry.npmjs.org`, `pypi.org`, `files.pythonhosted.org`.
- **Final Release Decision:** **`CONDITIONALLY READY`**

---

## 1. Executive Summary

An independent, code-first audit of the complete Gamas codebase (backend Python WSGI API, SQLite schema and 52 v3 migrations, durable job queue & standalone worker, billing & credit ledger, payment gateway adapters, booklet pipeline, React/Vite/TypeScript PWA frontend, TinyASR WASM client runtime, security controls, CI/CD, and deployment units) was conducted. No prior audit document was relied upon as proof of correctness.

**20 confirmed defects/gaps (`F-01` through `F-20`: 10 High, 8 Medium, 2 Low/Medium)** were identified across ban enforcement, user profile preservation, lease-fenced credit settlement, SQLite CHECK constraint compliance, transaction serialization, transcript path confinement, post-logout CSRF rotation, Persian WSGI routing & slugification, standalone plan catalog seeding, DB broker lock head-of-line blocking, password reset token preservation, lockout reset, job terminal failure record freshness, API security headers & int64 validation, admin/blog hardening, static asset `Range`/`206` streaming for large TinyASR models, frontend UX/security bugs, full-package `mypy` strictness, private asset permissions, and standalone worker deployment automation.

All 20 code and packaging findings were fixed with minimal, targeted changes (24 modified files + `deploy/gamas-job-worker.service` + 2 new regression test suites) while preserving existing business contracts and `migrations/v2/` / applied `migrations/v3/` immutability.

### Release Decision Rationale — `CONDITIONALLY READY`

The codebase passes **100% of executed automated verification** after fixes (**2,798 backend tests + 667 subtests passed, 0 failed, 0 skipped**; **204 frontend tests passed, 0 failed, 0 skipped**; `ruff` clean; full-package `mypy` 0 errors across all 140 files; Vite production build + Service Worker stamp clean; real `tinyasr.wasm` v9 benchmarked end-to-end; live 21-step Telegram-independent E2E probe & backend failure matrix passed).

However, **the release is `CONDITIONALLY READY` — not unconditionally `PRODUCTION READY` — because the following external/environment release gates could not be executed in this sandbox and MUST be completed in staging before production traffic cutover:**

1. **Live/Sandbox External Integrations:** Zibal / Zarinpal payment gateway checkout + callback verification, SMTP/HTTP OTP email delivery, and live LLM booklet structuring providers (OpenRouter / Gemini / AvalAI) were verified only against deterministic stubs/fakes and `deterministic_fallback_notes` (outbound sandbox network blocks third-party APIs).
2. **Real Browser Engine Verification:** No headless browser binary (`chromium`/`firefox`/`playwright`) is available in the sandbox. Rendered desktop/mobile layouts, RTL typography, live browser OPFS/IndexedDB storage, Web Audio API media decoding (including corrupt/unsupported codecs), Web Worker thread execution (`COOP`/`COEP` headers if enabling `tinyasr-mt.wasm`), Service Worker upgrade flow, and PWA installability must be verified in real Chrome/Safari/Firefox before launch.
3. **TinyASR Asset Provisioning (GPL-3.0):** `miniapp/public/tinyasr/` is gitignored and absent from the repository; deploy scripts must run `python -m scripts.fetch_tinyasr_assets --out miniapp/dist/tinyasr` (all 7 upstream SHA-256 digests verified against `manifest.ts`).
4. **Deployment & Operational Hardening:** Deploy `deploy/gamas-job-worker.service` (with `--sync-plans`), set explicit `PAYMENT_CALLBACK_BASE_URL`, enforce HTTPS + proxy headers (`Strict-Transport-Security`, `Content-Security-Policy`), enable automated SQLite online backups (`.backup`), configure periodic retention cleanup of `data/job_inputs/`, and add a frontend CI job to `.github/workflows/tests.yml`.

---

## 2. Evidence-Based Category Scores (0–10)

| # | Dimension | Score | Evidence Basis |
| --- | --- | :---: | --- |
| 1 | **Architecture** | **8.0 / 10** | Clean separation of WSGI API, SQLite repositories (`db_*.py`), durable queue (`db_jobs.py`/`job_worker.py`), booklet service, and React PWA. Standalone `job_worker --sync-plans` removes mandatory Telegram bot startup for plan seeding. Deductions: `gamas_bot/progress.py:22` still imports `telethon` unconditionally; `webapp_api.py` is monolithic (~3,185 LOC); single-node SQLite WAL limits horizontal write scale. |
| 2 | **Backend** | **8.5 / 10** | 2,798/2,798 pytest passing, `ruff` 0 issues, `mypy` 0 errors across all 140 files (25 previously unchecked files brought clean). All discovered transaction, ban, path confinement, and name-wipe bugs resolved. Deduction: `web_auth.register_account` leaves cold `user_balances` rows (auto-repaired with a warning log on connect). |
| 3 | **Frontend** | **7.5 / 10** | Strict TypeScript (`tsc -b`), 204/204 Vitest passing, code-split Vite bundle (gzip ~59.5 KB React vendor + ~18.0 KB app entry), zero raw HTML/XSS sinks, service worker with content hash stamp (`5b904ab3a4ba368d`). Deductions: no live browser engine test executed in sandbox; 6 dev-only `npm audit` advisories (semver-major toolchain upgrades pending). |
| 4 | **API Integration** | **8.5 / 10** | Consistent `/api/v1/*` JSON contracts, idempotency keys, PEP 3333 latin-1 `PATH_INFO` UTF-8 decoding for Persian slugs, `HEAD` support, `public, max-age=60` caching on public blog GETs, `206`/`416` byte-range streaming for static assets, and `int64` path bounds returning `404`. Deduction: legacy `/api/*` aliases remain alongside `/api/v1/*`. |
| 5 | **Job Reliability** | **8.5 / 10** | Durable SQLite queue with atomic claim, lease tokens, heartbeats, backoff `retry_wait`, startup orphaned-reservation reconciliation, refreshed `JobRecord` after terminal failure (`F-13`), and lease-fenced credit settlement (`F-03`). Deductions: single-DB queue; no automated `data/job_inputs/` retention sweep script wired in systemd yet. |
| 6 | **TinyASR** | **8.0 / 10** | All 7 upstream artifacts (`dkaraush/tinyasr@70dc778`) download and match pinned SHA-256 digests in `manifest.ts`. Real Node v22 execution confirmed `tinyasr_version()=9`, `para_ok=1`, active 5s streaming RTF `0.391×` (single-threaded, ~2.56× faster than real time), and WSGI `206` resumable range delivery. Deductions: GPL-3.0 assets absent from repo by design (deployment step required); browser Web Audio/OPFS/MT-SIMD not verified in a real browser. |
| 7 | **Security** | **8.0 / 10** | Constant-time scrypt passwords (`_dummy_code_hash()` timing equalization), atomic lockout counters with expiry reset, double-submit + session-bound CSRF rotated on logout/session bootstrap, ban propagation with immediate session revocation, private asset traversal guards + `0o700` dirs, `nosniff`/`Referrer-Policy`/`Permissions-Policy` headers, strict gateway callback parsing, LIKE `\` escaping, Markdown URL allowlisting + external navigation scheme checks. Deductions: proxy-level `CSP`/`HSTS` and `PAYMENT_CALLBACK_BASE_URL` depend on deployment config; in-memory rate limiters are per-process (not shared across multi-worker WSGI). |
| 8 | **Financial Integrity** | **9.0 / 10** | Append-only double-entry style `ledger` + `holds` + `hold_allocations` + `debit_allocations`, server-side tariff pricing, lease-fenced `settle_hold_for_job` (`F-03`), SQLite `CHECK`-safe unlimited billing release (`F-04`), concurrent 6-way race admitted 1/6 (5× HTTP 402), idempotent cancellation refund, depleted credit lots excluded from `expires_at` (`F-14`). Deduction: live IPG sandbox/production network call not executed in this sandbox. |
| 9 | **UI/UX** | **7.0 / 10** | Persian RTL design with bundled Vazirmatn variable fonts, mobile-safe touch targets (`min-h-[44px]`), honest Persian error copy (including `user_banned`), fixed `RecoveryPage` step progression, immediate `ProfilePage` verification refresh, web-neutral `LibraryTab` strings, live job percentage progress, fixed blog editor delete confirm & save-before-publish. Deduction: real rendered screenshots and mobile viewport checks unavailable without a headless browser. |
| 10 | **Testing** | **8.5 / 10** | Deep deterministic test suite: 2,798 backend tests + 667 subtests, 204 frontend tests, plus live E2E probe covering 21 steps and backend failure modes. Deductions: GitHub Actions workflow (`.github/workflows/tests.yml`) runs backend only (no frontend job); no Playwright browser E2E suite in repo. |
| 11 | **Deployment Readiness** | **6.5 / 10** | Added `deploy/gamas-job-worker.service` with systemd hardening (`UMask=0077`, `ProtectSystem=strict`, `NoNewPrivileges=true`) and `--sync-plans`. Deductions: missing production nginx/Passenger reverse-proxy template with `COOP`/`COEP` & `CSP`/`HSTS`; duplicate `016_` migration prefix in `migrations/v3/` (harmless lexicographically, watch tooling); `docs/DEPLOYMENT.md:77` cites legacy `Gamas_bot.git`; live backup/restore & external smoke test pending in staging. |

**Unweighted Mean Score:** **8.0 / 10** (Conditional on staging gates listed in Section 1 & Section 9).

---

## 3. Verification Summary (Baseline vs. Post-Fix)

| Check | Pre-Edit Baseline | Post-Fix Verified | Duration / Notes |
| --- | --- | --- | --- |
| `pip check` | Pass (exit 0) | No deps changed | All installed runtime deps consistent |
| `python -m scripts.sync_requirements --check` | Pass (exit 0) | **Pass (`requirements.txt is up to date`)** | `pyproject.toml` and `requirements.txt` in sync |
| `ruff check .` | Pass (exit 0) | **Pass (`All checks passed!`)** | 0 errors |
| `mypy` (default 113 files) | Pass (exit 0) | **Pass (`0 issues in 113 source files`)** | 3 informational untyped-body notes only |
| `mypy --ignore-missing-imports gamas_bot web_wsgi.py passenger_wsgi.py` (all 140 files) | **FAIL (9 errors in 3 files)** | **Pass (`0 issues in 140 source files`)** | 25 previously excluded files checked |
| `python -m compileall -q gamas_bot web_wsgi.py passenger_wsgi.py scripts` | Pass (exit 0) | **Pass (exit 0)** | Bytecode compiles cleanly |
| `pytest -q` (full backend suite) | 2,785 passed, 667 subtests (`410.80s`) | **2,798 passed, 667 subtests, 0 failed, 0 skipped** | `407.53s` (+13 new regression tests) |
| `npm test -- --run` (`miniapp/` Vitest) | 21 files, 198 passed (`32.23s`) | **22 files, 204 passed, 0 failed, 0 skipped** | `36.82s` (+6 new regression tests; `production_readiness.test.tsx` re-run after mock type fix: 6/6 in `0.26s`) |
| `npm run build` (`tsc -b && vite build && build-sw.mjs`) | Pass (`5b95c5a7fa4408bf`) | **Pass (`5b904ab3a4ba368d`)** | `2.73s` Vite build, strict `tsc -b` 0 errors |
| Fresh SQLite v3 migration probe | 52/52 applied, `integrity=ok`, `fk=0`, WAL, `0o600` | Unchanged (no schema files modified) | Note: duplicate `016_` filename prefix exists historically |
| `media_worker check` | Pass (`av 18.1.1`, `ppt2pptx 0.4.2`) | Unchanged | Pure-Python media deps present |
| `npm audit --json` (devDependencies only) | 6 vulns (3 mod, 1 high, 2 crit) | Unchanged (semver-major dev toolchain) | Zero production bundle runtime vulns |

> **Skipped tests:** `0` skipped in `pytest`, `0` skipped in `vitest`.

---

## 4. Complete Findings Register (`F-01` – `F-20`)

Every finding below includes exact root cause, business/technical impact, code fix applied, executed test evidence, and honest remaining risk.

### `F-01` — High — Incomplete Ban Enforcement & Active Session Survival
- **Component:** Authentication / Authorization / Admin / Study Packs / Rewards
- **Files:** `gamas_bot/db_users.py`, `gamas_bot/web_auth.py`, `gamas_bot/web_admin.py`, `gamas_bot/webapp_api.py`
- **Root Cause:** Banning a user via `db.set_banned(uid, True)` did not revoke existing rows in `web_sessions`; `web_auth.load_session` and `web_auth.authenticate_password` did not check `users.banned`; `web_admin.handle` did not reject banned admins authenticated via Telegram `initData`; `POST /api/packs` and `POST /api/v1/rewards/redeem` omitted ban checks.
- **Business & Technical Impact:** A banned or abusive user (or compromised banned admin) retained live web sessions until expiry, could continue logging in via password, creating packs, redeeming reward points for credits, or calling admin endpoints.
- **Fix Applied:**
  - `db_users.set_banned(..., banned=True)` revokes active `web_sessions` inside `db._transaction()`.
  - `web_auth.load_session` rejects banned users; `web_auth.authenticate_password` raises `AuthError("user_banned", 403)`.
  - `web_admin.handle._dispatch` checks `db.is_banned(user_id)` and returns `403 user_banned`.
  - `webapp_api.py` rejects banned callers with `403 user_banned` on `POST /api/packs` and `POST /api/v1/rewards/redeem`.
- **Test Evidence:** `tests/test_production_readiness_regressions.py::test_ban_revokes_session_blocks_login_and_mutating_endpoints` and `test_banned_telegram_initdata_user_blocked_on_packs_and_rewards` (both PASS).
- **Remaining Risk:** Low. Read-only Telegram `initData` routes (e.g. downloading previously created assets) remain accessible unless explicitly blocked by product policy.

### `F-02` — High — User `display_name` (`first_name`) Wiped to Empty String on Routine Web Reads
- **Component:** Web API / Account Profile
- **File:** `gamas_bot/webapp_api.py`
- **Root Cause:** Five endpoints (`GET /api/v1/me`, `POST /api/v1/jobs`, `GET /api/v1/me/referrals`, `POST /api/v1/me/payments`, `POST /api/packs`) called `db.ensure_user(user_id, "")`, overwriting `users.first_name` with an empty string whenever a web-registered user visited their dashboard or created content.
- **Business & Technical Impact:** Every web user's display name vanished immediately after signup upon loading `/app` (`GET /api/v1/me`), degrading profile UX, admin user search, and audit attribution. Existing `test_web_auth.py` had not re-queried `display_name` after `/api/v1/me`.
- **Fix Applied:** Replaced all 5 calls with `await db.ensure_user(int(user_id))` (omitting `first_name` so existing names are preserved). Verified via `grep` that zero `ensure_user(..., "")` calls remain in `webapp_api.py`.
- **Test Evidence:** `test_display_name_not_wiped_by_me_or_referrals_or_pack_create` (PASS) + E2E live probe confirming `"مریم"` persisted after `/api/v1/me` and job submission.
- **Remaining Risk:** None for new traffic. Any pre-existing production DB rows previously wiped to `""` cannot be auto-recovered without backups.

### `F-03` — High — Unfenced Credit Settlement Allowed Split-Brain / Stale Worker Charges
- **Component:** Billing Ledger / Durable Job Worker
- **Files:** `gamas_bot/db_billing.py`, `gamas_bot/db_jobs.py`, `gamas_bot/job_service.py`
- **Root Cause:** `TextBookletProcessor` settled credit holds using only `submission_id`, without verifying that the calling worker still owned an unexpired lease (`status='running'`, `worker_id`, `lease_token`, `locked_until > now`).
- **Business & Technical Impact:** A stalled worker waking after lease expiration (while another worker recovered, cancelled, or failed the job) could settle the hold and debit credits for an orphaned attempt.
- **Fix Applied:** Added `JobRepository.assert_lease_active(...)` raising `LeaseLostError`, added atomic `BillingRepositoryMixin.settle_hold_for_job(..., job_id, worker_id, lease_token)` inside `db._transaction()`, and updated `TextBookletProcessor.__call__` to check the lease before side effects and settle via `settle_hold_for_job`.
- **Test Evidence:** `test_lease_fenced_settlement_and_unlimited_billing_status` (PASS) + live audit probe `expired_worker_lease` (stale settle raised `LeaseLostError`, balance untouched).
- **Remaining Risk:** Low. External LLM API calls launched before lease loss cannot be retroactively un-billed at the third-party provider if the worker pauses mid-request.

### `F-04` — High — SQLite `CHECK` Constraint Crash When Settling Hold for Unlimited User
- **Component:** Billing Ledger / Schema Integrity
- **File:** `gamas_bot/db_billing.py`
- **Root Cause:** `_settle_hold_locked` wrote `billing_status = "unlimited"` into `jobs`, which is outside the SQLite `CHECK` constraint (`'none'`, `'reserved'`, `'settled'`, `'released'`).
- **Business & Technical Impact:** If a user had `is_unlimited = 1` while an unreleased `holds` row existed at settlement time (e.g. concurrent upgrade or direct grant), settlement threw `sqlite3.IntegrityError: CHECK constraint failed`, failing the job even after PDF/DOCX creation.
- **Fix Applied:** Changed `_settle_hold_locked` to link job billing status as `"released"` when `unlimited` is true (preserving `settled = 0` and returning `"unlimited"`).
- **Test Evidence:** `test_lease_fenced_settlement_and_unlimited_billing_status` (PASS — verified `outcome == "unlimited"`, `billing_status == "released"`, `available_seconds == 3600`).
- **Remaining Risk:** None.

### `F-05` — High — Unserialized Raw `.commit()` Calls Outside `db._transaction()`
- **Component:** SQLite Concurrency / Database Repositories / Explore API
- **Files:** `gamas_bot/db_study_packs.py`, `gamas_bot/db_billing.py`, `gamas_bot/webapp_api.py`
- **Root Cause:** 9 write paths in `db_study_packs.py` (7 CRUD methods + `backfill_from_library`), `db_billing.set_ledger_maintenance`, and 2 Explore endpoints (`_imp`, `_e_ans`) in `webapp_api.py` executed DML with raw `await db.db.commit()` without acquiring `db._transaction()` (`_write_lock` + `BEGIN IMMEDIATE`).
- **Business & Technical Impact:** Under concurrent WSGI + worker load on a shared `aiosqlite` connection, interleaved uncommitted statements could be prematurely committed or rolled back by another coroutine, risking partial writes or `OperationalError: cannot start a transaction within a transaction`.
- **Fix Applied:** Wrapped all 12 sites in `async with self._core._transaction():` / `async with self._transaction():` / `async with db._transaction():`. Verified zero raw `.commit()` calls remain across `webapp_api.py`, `db_study_packs.py`, and `db_billing.py`.
- **Test Evidence:** Live 16-thread × 5-write contention probe (`80/80` concurrent `POST /api/packs` HTTP 201, `0` errors, `387.4 writes/sec`, p95 `43.9 ms`) + full `pytest` suite (2,798 passed).
- **Remaining Risk:** Low. Other legacy Telegram-only repository helpers should continue to follow the `_transaction()` convention on any future edits.

### `F-06` — High — Missing `job_inputs/` Path Confinement on Standalone Worker & Job Retry
- **Component:** Job Worker / Web API / Storage Security
- **Files:** `gamas_bot/job_worker.py`, `gamas_bot/webapp_api.py`
- **Root Cause:** `_run_standalone_worker` invoked `register_default_handlers` without `storage_root`, and `POST /api/v1/jobs/<id>/retry` constructed `JobSubmissionService.from_settings(db, cfg)` without `text_storage_dir=cfg.db_path.parent / "job_inputs"`.
- **Business & Technical Impact:** Retried jobs and standalone worker executions could fail to locate confined externalized transcript files or fall back outside `data/job_inputs/`.
- **Fix Applied:** Passed `storage_root=settings.db_path.parent / "job_inputs"` in `_run_standalone_worker` and `text_storage_dir=cfg.db_path.parent / "job_inputs"` in `POST /api/v1/jobs/<id>/retry`.
- **Test Evidence:** Full `test_durable_job_queue.py` + `test_web_booklet_journey.py` + live probe `job_retry` (`status=completed`).
- **Remaining Risk:** Medium (Operational). No periodic cleanup job currently deletes completed/expired transcripts inside `data/job_inputs/`; document and schedule retention pruning before large-scale launch (see Section 9).

### `F-07` — High — Post-Logout CSRF Token Deletion Broke Immediate Re-Login / Registration
- **Component:** Authentication / CSRF Protection
- **Files:** `gamas_bot/webapp_api.py`, `gamas_bot/web_auth.py`, `miniapp/src/auth/AuthContext.tsx`
- **Root Cause:** `POST /api/v1/auth/logout` deleted `gamas_csrf` (`max_age=0`) instead of issuing a fresh anonymous CSRF cookie, and `GET /api/v1/auth/session` could return a cookie out of sync with an authenticated session's stored DB CSRF token when the cookie had been cleared.
- **Business & Technical Impact:** A user who logged out and immediately attempted to sign in or register on the same page hit a client-side `csrf_required` failure until manually reloading the browser.
- **Fix Applied:**
  - `POST /api/v1/auth/logout` keeps the exact `{"ok": True}` JSON contract while setting a fresh non-HttpOnly `gamas_csrf` cookie via `Set-Cookie`.
  - Added `web_auth.rotate_session_csrf` and synchronized authenticated `GET /api/v1/auth/session` responses when cookie/session CSRF diverges.
  - `AuthContext.logout` clears `csrfOverride` (`apiClient.setCsrfToken(null)`) so `apiClient.csrfToken()` reads the fresh rotated cookie immediately.
- **Test Evidence:** `test_logout_rotates_anon_csrf_cookie_for_immediate_relogin` (PASS) + `test_web_auth_hardening.py::test_logout_is_idempotent_and_terminates_the_session` (PASS).
- **Remaining Risk:** Low.

### `F-08` — High — Persian Blog Slugs Returned HTTP 404 Under PEP 3333 WSGI (`wsgiref` / Passenger)
- **Component:** Blog CMS / WSGI Routing
- **Files:** `gamas_bot/webapp_api.py`, `gamas_bot/db_blog.py`
- **Root Cause:** Per PEP 3333, WSGI servers decode raw UTF-8 URI bytes in `PATH_INFO` as ISO-8859-1 (`latin-1`), producing mojibake for percent-encoded Persian slugs (`%D8%B1%D8%A7...`). Additionally, `db_blog.slugify` allowed characters outside `_SLUG_RE` (e.g. accented Latin characters) that the route grammar rejected with 404.
- **Business & Technical Impact:** Every published Persian blog article was unreachable (`404 Not Found`) on standard WSGI servers (`wsgiref`, Gunicorn, Passenger).
- **Fix Applied:**
  - Added `_decode_path_info()` in `webapp_api.py` (re-encodes `latin-1` → decodes strict `utf-8`, falling back safely if already Unicode) and wired it at the entry of `app()`.
  - Updated `db_blog.slugify()` to restrict output strictly to `[0-9a-z\u0600-\u06ff]`, fold accented Latin via NFKD (`café` → `cafe`), and skip Unicode `Mn` combining marks (`نکتهٔ تکراری` → `نکته-تکراری`) without splitting words.
- **Test Evidence:** `test_persian_blog_slug_under_wsgi_latin1_and_slugify` (PASS) + `test_blog_cms.py::test_generated_slugs_are_deterministic_and_suffixed_on_collision` (PASS).
- **Remaining Risk:** None.

### `F-09` — High — Empty Pricing Catalog (`/api/v1/plans -> []`) in Standalone Web Deployments
- **Component:** Standalone Web Deployment / Billing Catalog
- **File:** `gamas_bot/job_worker.py`
- **Root Cause:** `db.sync_plans(...)` was only ever called inside `GamasBot.start()` (`gamas_bot/bot.py:302`). Deploying Gamas Web without starting the Telegram bot left the `plans` table empty forever.
- **Business & Technical Impact:** In a Telegram-independent deployment, `/pricing` and `/app/wallet` displayed zero purchasable plans, completely blocking web revenue.
- **Fix Applied:** Added `sync_plans_from_settings(db, settings)` and the `--sync-plans` CLI flag to `python -m gamas_bot.job_worker` (and enabled it in `deploy/gamas-job-worker.service`), while preserving `GET /api/v1/plans -> []` on an unseeded fresh DB (`tests/test_webapp_api.py:113`).
- **Test Evidence:** `test_sync_plans_from_settings_populates_public_plans` (PASS) + `tests/test_webapp_api.py` (PASS).
- **Remaining Risk:** Low — operators running without `deploy/gamas-job-worker.service` must run `python -m gamas_bot.job_worker --sync-plans --once` after fresh install or tariff `.env` changes.

### `F-10` — High — Synchronous OTP Delivery Held SQLite DB Broker Lock (Head-of-Line Blocking)
- **Component:** Authentication / Database Broker Performance
- **Files:** `gamas_bot/web_auth.py`, `gamas_bot/webapp_api.py`
- **Root Cause:** `auth/register`, `auth/verify/email/resend`, and `auth/password/recovery` executed synchronous SMTP/HTTP `sender.send(...)` inside `_with_db(...)`, holding the single-thread DB broker loop during network latency/timeouts. Failed deliveries also left unconsumed OTP rows active. In addition, unknown-email probes in `authenticate_password` did extra hashing work instead of reusing the cached dummy scrypt digest.
- **Business & Technical Impact:** A slow or unreachable SMTP server stalled ALL API requests sharing the WSGI process DB broker for seconds per signup/recovery request (easy DoS vector).
- **Fix Applied:** Split OTP issuance into `prepare_otp(...)` (DB write), `deliver_otp_sync(...)` (outside `_with_db`), and `cancel_undelivered_otp(...)` (marks row consumed if delivery fails). Wired across all 3 routes (`register`, `verify/email/resend`, `password/recovery`). Used cached `_dummy_code_hash()` in `authenticate_password`.
- **Test Evidence:** `test_failed_otp_delivery_cancels_code` (PASS) + `test_web_auth.py` / `test_web_auth_hardening.py` (all PASS).
- **Remaining Risk:** Low — a single synchronous WSGI worker thread still waits on SMTP timeout (configure bounded SMTP timeout and multiple WSGI threads/workers).

### `F-11` — Medium — Password Reset Consumed One-Use Token Before Validating Password Strength
- **Component:** Authentication / Password Recovery
- **File:** `gamas_bot/webapp_api.py`
- **Root Cause:** `POST /api/v1/auth/password/reset` called `consume_reset_grant()` before calling `validate_password()`.
- **Business & Technical Impact:** A user entering a weak/too-short password received HTTP 400 AND had their valid reset token burned, forcing them to repeat the entire email OTP flow.
- **Fix Applied:** Moved `web_auth.validate_password(body.get("password"))` prior to `consume_reset_grant(...)`.
- **Test Evidence:** `test_password_reset_validates_password_before_consuming_token` (PASS — weak password `400`, retry with same token and valid password `200`).
- **Remaining Risk:** None.

### `F-12` — Medium — Non-Atomic `failed_attempts` & Stale Lockout Counter After Expiry
- **Component:** Authentication / Brute-Force Protection
- **File:** `gamas_bot/web_auth.py`
- **Root Cause:** `authenticate_password` incremented `failed_attempts` non-atomically and did not reset the counter once `locked_until` had expired.
- **Business & Technical Impact:** A single typo after waiting out a lockout window could immediately re-lock the user's account; concurrent login attempts could race the counter.
- **Fix Applied:** Performed atomic SQL update resetting `failed_attempts` to `1` (clearing `locked_until`) when `locked_until` is in the past, and incrementing atomically otherwise.
- **Test Evidence:** `test_expired_lockout_resets_failed_attempts` (PASS).
- **Remaining Risk:** None.

### `F-13` — Medium — Stale `JobRecord` Returned After Terminal Failure in `db_jobs.py`
- **Component:** Durable Job Queue
- **File:** `gamas_bot/db_jobs.py`
- **Root Cause:** Four terminal failure transitions returned a pre-update row snapshot instead of re-reading the persisted row after updating `status='failed'`, timestamps, and error metadata.
- **Business & Technical Impact:** Callers inspecting the returned `JobRecord` saw stale fields compared to the committed database row.
- **Fix Applied:** Re-fetched and returned `_row_to_record(...)` after the terminal `UPDATE` in all 4 methods.
- **Test Evidence:** `tests/test_durable_job_queue.py` + full `pytest` suite (PASS).
- **Remaining Risk:** None.

### `F-14` — Medium — API Hardening Gaps (Headers, `int64` Overflow, Rate Limits, Lot Expiry, `HEAD`, `initData` ID)
- **Component:** Web API / Security / Telegram Auth
- **Files:** `gamas_bot/webapp_api.py`, `gamas_bot/telegram_auth.py`
- **Root Cause:**
  1. JSON, redirect, static, and private asset download responses lacked baseline security headers.
  2. Eight regex-captured numeric path IDs passed unbounded `int(...)` into SQLite (`OverflowError` → HTTP 500 on `>= 2**63`).
  3. `GET /api/v1/payments/callback` and `POST /api/v1/me/payments/<id>/verify` lacked `_payment_limiter`.
  4. `GET /api/v1/me/plan` computed `MIN(expires_at)` across depleted (`remaining = 0`) credit lots.
  5. `/api/v1/blog*` and `/api/v1/plans` rejected `HEAD` requests.
  6. `telegram_auth.validate_init_data` accepted booleans (`isinstance(True, int)`) or out-of-range integers for `user["id"]`.
  7. `_sanitize_payment` crashed if nullable fields were `None`.
- **Business & Technical Impact:** Potential 500 crashes on crafted huge IDs, callback/verify endpoint flooding, misleading credit expiration dates on user dashboard, MIME-sniffing exposure, broken uptime `HEAD` probes.
- **Fix Applied:**
  - Added `_SECURITY_HEADERS = (("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "strict-origin-when-cross-origin"), ("Permissions-Policy", "camera=(), geolocation=()"))` to JSON, redirect, static, and private asset responses (intentionally omitting `X-Frame-Options: DENY` so Telegram Mini App embedding still works; apply `Content-Security-Policy: frame-ancestors ...` at reverse proxy).
  - Added `_safe_int64()` on all 8 numeric path ID captures, returning `404`.
  - Applied `_payment_limiter` to `GET /api/v1/payments/callback` (keyed by `REMOTE_ADDR`) and `POST /api/v1/me/payments/<id>/verify` (keyed by `user_id`).
  - Filtered depleted lots (`l.seconds > COALESCE(SUM(debit_allocations.seconds), 0)`) from `MIN(expires_at)` in `GET /api/v1/me/plan`.
  - Enabled `HEAD` on `/api/v1/blog*` and `/api/v1/plans`.
  - Validated `user["id"]` as non-bool `int` in `(0, 1 << 63)` in `telegram_auth.py`.
  - Guarded `None` values in `_sanitize_payment`.
- **Test Evidence:** `test_security_headers_int64_overflow_telegram_id_and_blog_cover`, `test_persian_blog_slug_under_wsgi_latin1_and_slugify`, `test_sync_plans_from_settings_populates_public_plans` (all PASS).
- **Remaining Risk:** Medium (Deployment). `_public_origin` trusts `X-Forwarded-Proto` / `HTTP_HOST` only when `PAYMENT_CALLBACK_BASE_URL` is unset — production MUST set `PAYMENT_CALLBACK_BASE_URL`. Per-process rate limiters reset on restart and are not shared across multiple Passenger/Gunicorn processes.

### `F-15` — Medium — Admin API & Blog CMS Input Validation, LIKE Escaping & Slug Race
- **Component:** Admin Dashboard API / Blog CMS
- **Files:** `gamas_bot/web_admin.py`, `gamas_bot/db_blog.py`
- **Root Cause:**
  - `web_admin.py`: missing `int64` bounds on user IDs, `admin_ids` env super-admins not projected as `super_admin` in user lists, nullable payment counts (`or 0`), unescaped `\` in `LIKE` clauses, missing `user_exists` / `isinstance(str)` on role update and `isinstance(bool)` on ban toggle.
  - `db_blog.py`: `_validate_cover` allowed protocol-relative `//evil.example/...` URLs; `LIKE` queries lacked `ESCAPE '\'`; `_unique_slug` executed outside `_transaction()`, allowing concurrent writes to raise unhandled `sqlite3.IntegrityError` (500 instead of 409).
- **Business & Technical Impact:** Admin API 500s on bad JSON types or huge IDs, misleading admin role labels, protocol-relative external image tracking/injection via blog covers, 500 errors on concurrent duplicate slug creation.
- **Fix Applied:** Hardened all validation checks in `web_admin.py` (using `web_rbac.ROLE_SUPER`), added `ESCAPE '\'`, blocked `//` covers in `db_blog.py`, ran `_unique_slug` inside `_transaction()` mapping `sqlite3.IntegrityError` → `BlogError("slug_taken", 409)`.
- **Test Evidence:** `test_web_admin.py`, `test_blog_api.py`, `test_blog_cms.py`, `test_production_readiness_regressions.py` (all PASS).
- **Remaining Risk:** None.

### `F-16` — Medium — Static Server Buffered Entire 30+ MB TinyASR Models in RAM & Lacked HTTP `Range`
- **Component:** Static Asset Server / TinyASR Delivery
- **File:** `gamas_bot/webapp_api.py`
- **Root Cause:** The static handler unconditionally ran `candidate.read_bytes()` BEFORE checking for precompressed `.gz` siblings and returned full payloads without `Accept-Ranges: bytes` or `206 Partial Content` / `416 Range Not Satisfiable`.
- **Business & Technical Impact:** Each concurrent TinyASR model download (`en-fa.tzf.gz` = 30.1 MB) spiked Python WSGI worker RAM, and interrupted mobile downloads could not resume via byte ranges.
- **Fix Applied:** Added `_parse_byte_range` and `_stream_file_range` (64 KiB chunks); added `Accept-Ranges: bytes`, `206 Partial Content`, and `416 Range Not Satisfiable`; checked `.gz` siblings before reading raw bytes; streamed responses `> 256 KiB`.
- **Test Evidence:** `test_static_range_requests_streaming_and_gz_sibling` (PASS) + live E2E two-chunk `Range` download of real `tinyasr.wasm` (753,167 B) with exact SHA-256 verification.
- **Remaining Risk:** Low. For high traffic, offload `/tinyasr/*` and `/assets/*` directly to nginx/Apache/CDN.

### `F-17` — Medium — Frontend UX, State Sync, Non-HTTPS Crypto & URL Scheme Defects
- **Component:** Frontend PWA (`miniapp/src/`)
- **Files:** `LibraryTab.tsx`, `BookletPanel.tsx`, `AuthPages.tsx`, `ProfilePage.tsx`, `AdminBlogEditorPage.tsx`, `BlogPages.tsx`, `markdown.tsx`, `navigation.ts`, `share.ts`, `useAsync.ts`
- **Root Cause & Fixes Applied:**
  1. `LibraryTab.tsx`: added missing `ready` → `"آماده"` status badge; replaced legacy Telegram bot prompt (`در ربات بفرستید`) with web-neutral retry copy.
  2. `BookletPanel.tsx`: reloaded `credits.reload()` on submit/retry/cancel and terminal poll state; added `user_banned` message; replaced `crypto.subtle.digest` with `sha256Hex` fallback (safe on non-HTTPS LAN/dev origins); displayed integer `job.progress` percentage while active.
  3. `AuthPages.tsx`: `RecoveryPage` previously transitioned to the OTP code step even when `requestRecovery` rejected (e.g. `503 delivery_unavailable`); now advances only when `sendCode()` resolves `true`.
  4. `ProfilePage.tsx`: calls `await refresh()` after `verifyEmail()` so verified badge updates immediately without reload.
  5. `AdminBlogEditorPage.tsx`: checks `window.confirm(...)` before entering `run("delete", ...)` (cancelling no longer flashes `"حذف شد."`); resets `loaded`/`current` when `:id` changes; saves edits (`blogUpdate`) before `blogSetStatus(id, "publish")`.
  6. `BlogPages.tsx`: routes `CoverImage` URLs through `safeUrl()` and blocks `mailto:`.
  7. `markdown.tsx`: splits link/image tokens on `indexOf("](")` so labels/alt text containing `(` parse accurately; blocks `mailto:` in `<img>`.
  8. `navigation.ts` & `share.ts`: restricts `navigateToPaymentGateway` and `openExternal` to `http:` / `https:` URLs.
  9. `useAsync.ts`: translates `user_banned` to Persian user message.
- **Test Evidence:** `miniapp/src/test/production_readiness.test.tsx` (6/6 PASS) + all 21 existing Vitest files (198/198 PASS; total 204/204 PASS).
- **Remaining Risk:** Low — visual layout still needs live browser verification (see Section 1).

### `F-18` — Medium — 9 Full-Package `mypy` Type Errors Hidden Outside `[tool.mypy].files`
- **Component:** Static Typing / Maintainability
- **Files:** `gamas_bot/jobs_report.py`, `gamas_bot/webapp_api.py`, `gamas_bot/web_admin.py`
- **Root Cause:** `pyproject.toml` lists 113 explicit files under `[tool.mypy].files`, excluding 25 repository Python files that accumulated 9 type errors (plus catching a `ROLE_SUPER` constant check during remediation).
- **Business & Technical Impact:** Latent `AttributeError` / `TypeError` bugs bypassed CI type checking.
- **Fix Applied:** Fixed type annotations and closure narrowings across `jobs_report.py`, `webapp_api.py`, and `web_admin.py` (keeping `pyproject.toml` unchanged to respect `test_config_consistency.py`).
- **Test Evidence:** `.venv/bin/mypy --ignore-missing-imports gamas_bot web_wsgi.py passenger_wsgi.py` → **`Success: no issues found in 140 source files`**.
- **Remaining Risk:** Low — consider adding the remaining 25 files to `[tool.mypy].files` in a follow-up PR so regressions are caught in CI.

### `F-19` — Low/Medium — Overly Permissive Directory Mode & Predictable Temp Name in `study_storage.py`
- **Component:** Private File Storage Security
- **File:** `gamas_bot/study_storage.py`
- **Root Cause:** `save_private_asset` created per-user/pack directories using default process umask and deterministic temporary suffix.
- **Business & Technical Impact:** On shared hosting (e.g. cPanel) with default `0022` umask, private user PDF/DOCX directories could be world-traversable; concurrent writers could collide on temp filenames.
- **Fix Applied:** Enforced `0o700` permissions on created user/pack directories and added `secrets.token_hex(6)` randomized temp suffixes before atomic replace.
- **Test Evidence:** `test_private_asset_dir_permissions_and_worker_unit` (PASS — verified `stat.S_IMODE == 0o700`).
- **Remaining Risk:** None on POSIX filesystems.

### `F-20` — Low/Medium — Missing Standalone Worker Systemd Unit, Public Blog Cache Headers & Minor Ops Drift
- **Component:** Deployment / PWA Offline Reading / CI & Docs
- **Files:** `deploy/gamas-job-worker.service` (created), `gamas_bot/webapp_api.py`
- **Root Cause:** `deploy/` only shipped `gamas-bot.service` (no unit for Telegram-independent `gamas_bot.job_worker`); public blog JSON endpoints sent `Cache-Control: no-store`, defeating PWA offline journal caching. Also observed: `.github/workflows/tests.yml` runs backend only; `gamas_bot/progress.py:22` imports `telethon` unconditionally; `docs/DEPLOYMENT.md:77` cites legacy `Gamas_bot.git`.
- **Business & Technical Impact:** Operators deploying web-only lacked a hardened systemd unit and forgot `--sync-plans`; offline blog reading stayed empty.
- **Fix Applied:** Created hardened `deploy/gamas-job-worker.service` invoking `python -m gamas_bot.job_worker --sync-plans`; added `Cache-Control: public, max-age=60` on the 3 published public blog `GET`/`HEAD` endpoints (private APIs remain strictly `no-store`).
- **Test Evidence:** `test_private_asset_dir_permissions_and_worker_unit` & `test_persian_blog_slug_under_wsgi_latin1_and_slugify` (PASS — `Cache-Control: public, max-age=60`).
- **Remaining Risk:** Low — CI frontend job, `progress.py` lazy `telethon` import, and `docs/DEPLOYMENT.md` URL update remain minor follow-up items (documented in Section 9).

### Informational Observation (Non-Blocking)
- **`balance cache mismatch user=<neg_id>` on cold connect:** `web_auth.register_account` creates a `users` row with negative `telegram_id` (`-1`, `-2`, …) without pre-inserting a `0`-balance row in `user_balances`. On the next `Database.connect()`, `_check_user_balances()` logs a `WARNING` and automatically inserts the accurate `0` row (`METRICS.record_balance_repair()`). Balances remain exact (`available_seconds` falls back cleanly), though pre-seeding `user_balances(user_id, 0)` in `register_account` would eliminate noisy startup logs.

---

## 5. 21-Step Telegram-Independent E2E Scenario Verification

Executed end-to-end against a clean SQLite DB with **`BOT_TOKEN=""`, `API_ID=0`, `API_HASH=""`**, real WSGI callable, standalone `DurableJobWorker`, real `tinyasr.wasm` v9 (Node v22), `deterministic_fallback_notes` (offline source-preserving structurer), and real `build_notes_pdf` / `build_notes_docx` exporters. Total backend API→Worker→Download probe runtime: **700.2 ms**.

| Step | Scenario Step | Status | Evidence |
| :---: | --- | :---: | --- |
| 1 | Open Gamas independent of Telegram | **PASS** | `GET /` → HTTP 200 serving SPA `index.html` with `BOT_TOKEN=""` |
| 2 | Authenticate (web session + CSRF) | **PASS** | `GET /api/v1/auth/session` + `POST /api/v1/auth/register` → HTTP 201 (`user_id=-1`, `gamas_session` HttpOnly + `gamas_csrf`) |
| 3 | Download TinyASR model & WASM | **PASS** | All 7 upstream artifacts fetched via `scripts/fetch_tinyasr_assets.py` (7/7 SHA-256 verified against `manifest.ts`); WSGI 2-chunk `Range` `206` download of `tinyasr.wasm` (753,167 B) reassembled with identical SHA-256 |
| 4 | Store locally (client storage) | **PASS (Unit)** | Verified via Vitest (`tinyasr.test.ts` 22/22 + `tinyasr_production.test.ts` 32/32; live browser OPFS pending staging) |
| 5 | Select audio/video file | **PASS (Unit)** | Verified via Vitest client media handler tests (live browser file picker pending staging) |
| 6 | Client media validation | **PASS (Unit)** | Size/MIME/duration/header validation verified in `tinyasr_production.test.ts` |
| 7 | Local TinyASR processing | **PASS (Node WASM)** | Real `tinyasr.wasm` v9 + `en-fa.tzf.gz` + `silero_vad.onnx.gz` + `tinypar.tpar.gz` (`para_ok=1`); 5.0 s streaming encoder+decoder completed in `1,953.5 ms` (**RTF = 0.391×**) |
| 8 | Receive transcript | **PASS** | Streaming session returned `72` bytes on synthetic chirp; `tinyasr_worker.test.ts` (2/2) verified worker message contract |
| 9 | Submit transcript for booklet generation | **PASS** | `POST /api/v1/jobs` (`output_formats=["pdf", "docx"]`, SHA-256 idempotency key) → HTTP 201 (`job-fe29f7f64a0c4e37847d717b07459a0c`) |
| 10 | Backend authenticates & validates | **PASS** | Session cookie + CSRF token validated; transcript size & options validated |
| 11 | Credits reserved | **PASS** | `reserved_seconds = 600`; `GET /api/v1/me` dropped `1800 → 1200` immediately |
| 12 | Job persisted | **PASS** | Persisted in SQLite WAL `jobs` + `submissions` + `holds` + `hold_allocations` |
| 13 | Worker claims job | **PASS** | Standalone `DurableJobWorker` claimed job with unique `worker_id` + `lease_token` |
| 14 | Existing booklet core runs | **PASS** | `TextBookletProcessor` invoked real `booklet_service` / `booklet_output` pipeline (`deterministic_fallback_notes` in place of live LLM API) |
| 15 | Accurate progress reporting | **PASS** | Stage transitions verified (`test_web_booklet_journey.py` confirmed `("running", "structuring")`; `booklet_jobs.test.tsx` 7/7 verified UI stage display + new % counter) |
| 16 | PDF & DOCX generated | **PASS** | Real PDF (`350,355 B`, **4 pages** parsed via PyMuPDF) + real DOCX (`320,423 B`, **21 ZIP entries**, valid `word/document.xml`) |
| 17 | Files persisted | **PASS** | Saved under private assets storage with `0o700` directory mode and randomized atomic temp replace |
| 18 | Job marked completed | **PASS** | `GET /api/v1/jobs/<id>` → `status="completed"`, `result_reference.pack_id=1` |
| 19 | Library registers output | **PASS** | `GET /api/v1/library/1` → HTTP 200 with both `pdf` and `docx` assets |
| 20 | User retrieves documents | **PASS** | `GET /api/v1/library/1/download/<asset_id>` → HTTP 200, `X-Content-Type-Options: nosniff`, `Cache-Control: private, no-store`, exact bytes |
| 21 | Credit balances & ledger consistent | **PASS** | `credits=1800`, `debits=600`, `debit_allocations=600`, `open_holds=0`, `available_seconds=1200`, `display_name="مریم"` intact |

---

## 6. 23 Failure Scenarios Matrix

| # | Failure Scenario | Verification Method | Result | Exact Evidence |
| :---: | --- | --- | :---: | --- |
| 1 | User refresh during processing | Live probe + Vitest | **PASS** | `GET /api/v1/jobs` HTTP 200 recovers active/completed jobs (`jobs=1`); `BookletPanel` restores owner-scoped job ID from `localStorage` + server list |
| 2 | Browser disconnect | Vitest (`booklet_jobs.test.tsx`) | **PASS** | `AbortController` cleans up polling on unmount; backend job completes independently in worker |
| 3 | Network interruption | Vitest (`booklet_jobs.test.tsx`) | **PASS** | Exponential backoff recovery on transient poll error; identical SHA-256 `idempotency_key` reused on submit retry |
| 4 | Server restart | Live probe | **PASS** | SQLite WAL closed & reopened mid-job; reclaimed and completed with zero data loss |
| 5 | Worker crash | Live probe | **PASS** | Unfinished `running` job after simulated dead worker recovered to `retry_wait` (`error_code='lease_expired'`), re-claimed by `fresh-w`, reached `completed` |
| 6 | Expired worker lease | Live probe + regression test | **PASS** | Stale worker `settle_hold_for_job` raised `LeaseLostError` (`F-03`); `recover_expired_leases()` recovered `1` job |
| 7 | Provider timeout | Live probe | **PASS** | `asyncio.TimeoutError` → `error_code='timeout'`, terminal `failed` at `1/1`, full `3600/3600`s credit refunded |
| 8 | Provider failure | Live probe | **PASS** | `RuntimeError("502 upstream bad gateway")` → `error_code='internal_error'`, terminal `failed`, full `3600/3600`s refunded |
| 9 | Job retry | Live probe + unit tests | **PASS** | Retry on timeout-failed job created `job-7-3d8a996d59b4` inside confined `job_inputs/`, ran to `completed` |
| 10 | Job cancellation | Live probe | **PASS** | `POST /api/v1/jobs/<id>/cancel` → HTTP 200; full `600/600`s refunded |
| 11 | Duplicate submission | Live probe | **PASS** | Repeat `POST /api/v1/jobs` with same `idempotency_key` → HTTP 200, `same_job=True`, `deduplicated=True`, no double debit |
| 12 | Insufficient credits | Live probe | **PASS** | 0-credit user → HTTP 402 (`error="insufficient_balance"`), no job created |
| 13 | Concurrent credit consumption | Live probe (6 threads) | **PASS** | Exact 1-job balance under 6 parallel submissions → **1× HTTP 201, 5× HTTP 402** (`[201, 402, 402, 402, 402, 402]`) |
| 14 | Duplicate refund | Live probe | **PASS** | Repeat cancel on already-cancelled job → HTTP 409; balance unchanged (`600/600`s) |
| 15 | Payment callback replay | `test_web_payments.py` + live probe | **PASS** | Strict `ZibalPaymentGateway.parse_callback` rejected invalid non-numeric `trackId` (`303 invalid_callback`); full idempotent paid callback replay verified in `tests/test_web_payments.py` (all PASS; **live IPG sandbox pending**) |
| 16 | Unauthorized job access | Live probe | **PASS** | User B `GET /api/v1/jobs/<userA_job>` → HTTP 404 (no existence leak) |
| 17 | Unauthorized file access | Live probe | **PASS** | User B `GET /api/v1/library/<pack>/download/<asset>` → HTTP 404; legacy `/api/assets/<asset>/download` → HTTP 404 |
| 18 | Invalid media | Vitest (`tinyasr_production.test.ts`) | **PASS (Unit)** | Invalid/empty/oversized media rejected before inference (live browser decode pending) |
| 19 | Unsupported codec | Vitest (`tinyasr_production.test.ts`) | **PASS (Unit)** | Web Audio decode rejection surfaces structured error without leaking memory (live browser decode pending) |
| 20 | PDF generation failure | Live probe | **PASS** | Patched `build_notes_pdf` exception → terminal `failed`, full `3600/3600`s refunded |
| 21 | DOCX generation failure | Live probe | **PASS** | Patched `build_notes_docx` exception → terminal `failed`, full `3600/3600`s refunded |
| 22 | Queue saturation | Live probe | **PASS** | `max_queued_jobs=2`: 3rd submission raised `QueueCapacityError`, credits not leaked |
| 23 | Database contention | Live probe (16 threads × 5 writes) | **PASS** | **80/80** concurrent `POST /api/packs` → HTTP 201, `0` `SQLITE_BUSY` errors, `387.4 writes/sec`, p95 `43.9 ms` |

---

## 7. Security, Architecture & Maintainability Summary

- **Authentication & Sessions:** Email/password scrypt hashes (`N, r, p` bounded on verify), timing-equalized unknown-email path (`_dummy_code_hash()`), opaque `HttpOnly` `SameSite=Lax` `gamas_session` cookie (SHA-256 hashed at rest), `Secure` flag on HTTPS, immediate revocation on ban (`F-01`), atomic lockout with expiry reset (`F-12`). Telegram `initData` fails closed when `BOT_TOKEN` is empty and enforces non-bool 64-bit positive integer user IDs (`F-14`).
- **CSRF:** Session-bound + double-submit `gamas_csrf` cookie paired with `X-CSRF-Token` header; rotated on logout and re-synced on `GET /api/v1/auth/session` (`F-07`).
- **XSS & URL Safety:** Zero `dangerouslySetInnerHTML`, `innerHTML`, `eval`, or `new Function` hits across `miniapp/src/`. Allowlist Markdown renderer blocks `javascript:`, `data:`, `//`, and `mailto:` images (`F-17`); `CoverImage`, `openExternal`, and `navigateToPaymentGateway` enforce safe URL schemes.
- **File Storage & Path Traversal:** `resolve_private_asset` enforces `is_relative_to`; `save_private_asset` creates `0o700` directories with random temp suffixes (`F-19`); `job_inputs/` confinement applied across submit, retry, and standalone worker (`F-06`).
- **Secrets Management:** No hardcoded API keys, bot tokens, or credentials committed; `.env` is gitignored; OTP codes are never logged on delivery failure (`deliver_otp_sync`).
- **Frontend `npm audit` (devDependencies only — NOT shipped in `miniapp/dist/`):** 6 advisories reported (`3 moderate`: `@vitest/mocker <=4.1.11`, `esbuild <=0.24.2`, `vite-node <=2.2.0-beta.2`; `1 high`: `vite <=6.4.3`; `2 critical`: `tinypool <=2.1.1`, `vitest <=4.1.10`). Fixing requires semver-major Vite/Vitest upgrades (schedule post-release; do not expose Vite dev server on untrusted networks).
- **Architecture Observations:**
  - `gamas_bot/progress.py:22` imports `telethon` unconditionally (keep `telethon` installed or convert to lazy/TYPE_CHECKING import in a future cleanup if removing Telegram deps entirely).
  - `migrations/v3/` contains a historical duplicate `016_` prefix (`016_office_library_kind.sql`, `016_subscription_enforcement.sql`); both apply deterministically in lexicographical order (`52/52`, `PRAGMA integrity_check = ok`, `foreign_key_check = 0`). Do **not** rename applied migrations.
  - `gamas_bot/webapp_api.py` (~3,185 LOC) is a candidate for incremental blueprint/router extraction in a future milestone (intentionally not rewritten during this audit).

---

## 8. Performance & Capacity Measurements (Observed in Sandbox)

> **Scope disclaimer:** All figures below were measured on this single-host Linux sandbox with SQLite WAL on local disk and deterministic offline LLM fallback. They **do not** represent production cloud LLM latency, third-party IPG latency, mobile browser CPU speed, or multi-node horizontal scale.

### 8.1 Web API Latency (100 Sequential In-Process WSGI Requests)

| Endpoint | Auth | p50 (ms) | p95 (ms) | p99 (ms) |
| --- | --- | :---: | :---: | :---: |
| `GET /api/v1/blog` | Public | 0.59 | 0.73 | 0.89 |
| `GET /api/v1/plans` | Public | 0.63 | 0.71 | 0.80 |
| `GET /api/v1/auth/session` | Session cookie | 1.15 | 1.56 | 1.72 |
| `GET /api/v1/library` | Session cookie | 1.24 | 1.34 | 1.53 |
| `GET /api/v1/me` | Session cookie | 2.25 | 2.44 | 2.56 |

### 8.2 Document Exporters, Worker Throughput, Contention & Memory

| Benchmark | Result |
| --- | --- |
| PDF build (`build_notes_pdf`, 4 pages, 350,355 B, 5 runs) | median **98.0 ms**, max **100.6 ms** |
| DOCX build (`build_notes_docx`, 21 ZIP entries, 320,423 B, 5 runs) | median **114.6 ms**, max **120.7 ms** |
| Durable worker throughput (10 PDF+DOCX jobs, 10 users, `concurrency=3`, offline fallback) | **2.33 s total** (**4.29 jobs/s** CPU-bound render rate) |
| SQLite WAL write contention (16 threads × 5 `POST /api/packs` = 80 writes) | **0.21 s total** (**387.4 writes/s**), **0 errors**, p50 **34.4 ms**, p95 **43.9 ms**, max **44.4 ms** |
| Python audit process peak RSS (`ru_maxrss`, incl. PyMuPDF + ReportLab + python-docx + SQLite) | **339.8 MB** |

### 8.3 Real TinyASR WASM (`dkaraush/tinyasr@70dc778`, Node.js v22.22.3, Single-Threaded `tinyasr.wasm`)

| Metric | Measured Value |
| --- | --- |
| `en-fa.tzf.gz` size (compressed / raw) | 30.1 MB / 33.02 MB |
| `silero_vad.onnx.gz` / `tinypar.tpar.gz` | 1.9 MB / 715 KB |
| 4 WASM variants (`tinyasr`, `-relaxed`, `-mt`, `-mt-relaxed`) | 752–796 KB each (7/7 SHA-256 match `manifest.ts`) |
| WASM compile time | **2.9 ms** |
| Gunzip (`en-fa` + `silero_vad` + `tinypar`) | **204.5 ms** |
| Model + VAD + paragrapher load (`tinyasr_load` + `tinyasr_set_para`, `para_ok=1`) | **307.9 ms** (`chunk_ms=320`, `version=9`) |
| 5.0 s VAD-gated 440 Hz tone (`tinyasr_file_next`, `steps=0`) | **18.0 ms** (**RTF = 0.004×**) |
| **5.0 s active streaming encoder+decoder** (`tinyasr_session_push`, 16 × 320 ms chunks, synthetic modulated speech-band signal, `beam=1`, `lowCpu=0`) | **1,953.5 ms** (**RTF = 0.391×**, ~2.56× faster than real time) |
| WASM linear memory / Node.js RSS after streaming run | **115.6 MB** / **252.5 MB** |

> *Note:* `tinyasr_load` requires `silero_vad.onnx` (`file_novad_loaded: false` when `vadLen=0`). Low-end mobile devices without WASM SIMD or multi-threading will exhibit higher RTF than this server CPU and should be benchmarked in real mobile browsers. Temporary downloaded GPL-3.0 artifacts in `/tmp/tinyasr-audit/` were removed after benchmarking and are not committed to Git.

---

## 9. Required Pre-Launch Checklist (Conditions for Production Cutover)

1. **Provision TinyASR static assets** on the release artifact (never commit GPL-3.0 binaries to Git):
   ```bash
   python -m scripts.fetch_tinyasr_assets --out miniapp/dist/tinyasr
   ```
   Verify all 7 SHA-256 checksums match `miniapp/src/tinyasr/manifest.ts`.
2. **Deploy the standalone job worker & seed plans:**
   - Install `deploy/gamas-job-worker.service` (`ExecStart=... -m gamas_bot.job_worker --sync-plans`), adjust paths/user if different from `/opt/gamas-webapp`.
   - Confirm `GET /api/v1/plans` returns expected priced plans before opening traffic.
3. **Configure mandatory production environment variables:**
   - `PAYMENT_CALLBACK_BASE_URL=https://<your-domain>` (prevents relying on proxy `Host`/`X-Forwarded-Proto`).
   - Live/sandbox payment gateway credentials (Zibal or Zarinpal), OTP SMTP/HTTP sender credentials with bounded timeouts, LLM provider key(s), `ADMIN_IDS`.
4. **Configure reverse proxy (nginx / Apache / Passenger):**
   - Enforce HTTPS with `Strict-Transport-Security`.
   - Set `Content-Security-Policy` (including `frame-ancestors` policy matching standalone vs. Telegram Mini App usage).
   - If enabling multi-threaded `tinyasr-mt.wasm`, serve `Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy: require-corp` on app routes (test payment redirects carefully).
   - Optionally serve `/assets/*` and `/tinyasr/*` directly from nginx/CDN with `Accept-Ranges: bytes`.
5. **Run staging live smoke tests:**
   - Real SMTP/HTTP OTP email receipt (signup verification + password recovery).
   - Real sandbox payment checkout → callback redirect → credit grant → replay callback idempotency.
   - Real LLM provider booklet generation (Persian + English transcript) → inspect generated PDF & DOCX visually.
   - Real browser walkthrough (Chrome desktop, Android Chrome, iOS Safari): auth + logout + immediate re-login, TinyASR download + offline OPFS reload + real voice audio transcription, corrupt audio error state, RTL layout, Blog with Persian slug, Admin CMS editor, PWA install & offline fallback.
6. **Operations & Backups:**
   - Schedule periodic SQLite online backups (`sqlite3 data/gamas.db ".backup ..."` — never raw `cp` during active WAL writes) and execute a restore drill.
   - Schedule periodic retention cleanup of old completed/cancelled transcript files in `data/job_inputs/`.
7. **Post-Launch Hardening Backlog (Non-Blocking):**
   - Add frontend `npm ci && npm test -- --run && npm run build` job to `.github/workflows/tests.yml`.
   - Add the remaining 25 Python modules to `[tool.mypy].files` in `pyproject.toml`.
   - Upgrade `vite` / `vitest` / `tinypool` / `esbuild` devDependencies across semver-major to clear the 6 dev-only `npm audit` advisories.
   - Update legacy `Gamas_bot.git` URL in `docs/DEPLOYMENT.md:77` and optionally seed `user_balances` on web registration to silence cold-start cache repair warnings.

---

## 10. Changed Files Index

- **Backend (13 modified):** `gamas_bot/db_billing.py`, `gamas_bot/db_blog.py`, `gamas_bot/db_jobs.py`, `gamas_bot/db_study_packs.py`, `gamas_bot/db_users.py`, `gamas_bot/job_service.py`, `gamas_bot/job_worker.py`, `gamas_bot/jobs_report.py`, `gamas_bot/study_storage.py`, `gamas_bot/telegram_auth.py`, `gamas_bot/web_admin.py`, `gamas_bot/web_auth.py`, `gamas_bot/webapp_api.py`
- **Frontend (11 modified):** `miniapp/src/auth/AuthContext.tsx`, `miniapp/src/features/library/LibraryTab.tsx`, `miniapp/src/features/tinyasr/BookletPanel.tsx`, `miniapp/src/lib/markdown.tsx`, `miniapp/src/lib/navigation.ts`, `miniapp/src/lib/share.ts`, `miniapp/src/lib/useAsync.ts`, `miniapp/src/pages/BlogPages.tsx`, `miniapp/src/pages/admin/AdminBlogEditorPage.tsx`, `miniapp/src/pages/app/ProfilePage.tsx`, `miniapp/src/pages/auth/AuthPages.tsx`
- **Deployment (1 added):** `deploy/gamas-job-worker.service`
- **Regression Tests (2 added):** `tests/test_production_readiness_regressions.py`, `miniapp/src/test/production_readiness.test.tsx`
- **Report (1 added):** `PRODUCTION_READINESS_REPORT.md` (now `docs/reports/PRODUCTION_READINESS_REPORT.md`)
- **Migrations modified:** None (`migrations/v2/` and `migrations/v3/` preserved verbatim).
- **Release Decision:** **`CONDITIONALLY READY`**
