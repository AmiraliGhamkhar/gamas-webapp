# GAMAS Standalone Web Application — End-to-End Validation Report

> **Historical snapshot (2026-12-06, earlier checkout/branch).** Results and
> findings below describe that exact source state, not the current branch. Some
> entry points, tests and application behavior have since changed. For current
> architecture and validation, see [Architecture](../../ARCHITECTURE.md),
> [Web migration audit](../WEB_MIGRATION_AUDIT.md) and
> [Testing](../TESTING.md); do not use this report as a release gate.

**Date:** 2026-12-06 · **Branch:** `arena/64618a94-gamas-webapp` @ `4ea91ae` (from `main`)
**Environment:** Linux x86_64, Python 3.11.2, Node 22.22.3, npm 10.9.8, SQLite 3.40.1, 2 CPU / 3.9 GB RAM
**Scope:** backend (`gamas_bot/webapp_api.py`, `web_auth.py`), frontend (`miniapp/`), migrations (`migrations/v3`), tests, deployment config. All data was produced on **isolated test databases** (`data/e2e_validate.db`, temp dirs); no pre-existing or user data was deleted or overwritten (the repository was a fresh clone with no `data/` directory).

> **Honesty rule applied throughout:** functionality that was not actually executed in this session is marked *not verified* — never as complete. Two steps of the requested journey cannot be completed by any client because the server-side feature does not exist (see Blockers B1, B2).

---

## 1. Executive summary

| Area | Result |
| --- | --- |
| Python test suite (`pytest -q`) | **2613 passed, 601 subtests passed, 0 failed, 2 skipped** (5 m 14 s) |
| Python test suite (`unittest discover`) | **Ran 2159 tests — OK** (4 m 40 s) |
| Frontend tests (`vitest run`) | **74 passed / 74** (8 files, 13.7 s) |
| TypeScript build (`tsc -b`) | **Pass, 0 errors** |
| Production build (`vite build`) | **Pass** — 3.7 s, JS 338.9 kB raw / 108.6 kB gzip, CSS 35.5 kB / 8.5 kB |
| Lint (ruff) / Type check (mypy) / byte-compile | **All pass** (ruff clean, mypy 109 files clean) |
| Live E2E journey (25 steps + security + perf) | **66 passed, 5 failed, 2 skipped, 9 info** |
| Migration scenarios (fresh / populated / legacy Telegram / linked web) | **11/11 passed** + 41 dedicated migration tests passed |
| Dependency audit — npm production deps | **0 vulnerabilities** |
| Dependency audit — npm dev toolchain | **6 vulnerabilities (2 critical, 1 high, 3 moderate)** — dev-only |
| Dependency audit — Python (`pip-audit`, PyPI service) | **No known vulnerabilities** |
| Standalone (no Telegram) verification | **Confirmed:** no Telegram SDK/login/WebApp in bundle or HTML; no bot process started; all auth via web session cookies |

**The application is genuinely standalone for the flows it implements.** However it is **not production-ready** for the full requested journey: booklet generation jobs do not exist for web (B1), the TinyASR model files cannot be served by the WSGI app as deployed (B2), and no web account can be granted admin through configuration (B3).

---

## 2. Implemented features (verified live unless noted)

### Identity & sessions (`gamas_bot/web_auth.py`, `/api/v1/auth/*`)
- Registration → 201 with immediate session; duplicate email → 409. *(live)*
- Email OTP verification via `GAMAS_OTP_OUTBOX_DIR` dev outbox; `email_verified` flips in session. *(live)*
- Login (enumeration-resistant `invalid_credentials`), logout with revocation, session restore (`GET /api/v1/auth/session`). *(live)*
- Session cookies: opaque random token, **sha256 digest stored** (DB leak ⇒ no usable cookie), `HttpOnly`, `SameSite=Lax`, `Secure` when behind HTTPS (`X-Forwarded-Proto` aware), 30-day TTL, touch throttling, revocable. *(code + live)*
- Double-submit CSRF: readable `gamas_csrf` cookie must equal `X-CSRF-Token` **and** hash to the session row; enforced on every cookie-authenticated mutation. *(live: 403 without/with mismatched token)*
- Password recovery (OTP → reset grant → password set → **all sessions revoked**), password change. *(unit tests; recovery HTTP flow exercised in suite)*
- Rate limits: 5 failed logins ⇒ 15-minute lock (429, correct password also locked during lock); OTP one-use, attempt-capped, 60 s resend cooldown. *(live + unit tests)*
- Passwords: salted scrypt, constant-time compare; OTP codes stored as scrypt digests. *(code)*
- Web accounts map onto the existing ownership key with **synthetic negative ids**; historical Telegram identity rows are never touched. *(live + migration scenario)*

### API (`gamas_bot/webapp_api.py`, served by `web_wsgi.py`/`passenger_wsgi.py`)
Public: `/api/health`, `/api/v1/healthz` (deep DB check), `/api/v1/plans`, `/api/v1/blog` (+ detail), auth routes.
Private (web session **or** Telegram initData): `me` / `me/plan` / `me/credits` / `me/subscription` / `me/payments` / `me/referrals`, library (`GET/POST /api/packs`, detail, assets, delete, downloads), review (groups, questions, answers, share), explore (feed cursor paging, impressions, engagement, answers with per-question unique-ledger point grant), rewards (balance + history, catalog, redeem with idempotency), admin explore moderation. *(all exercised live — see §5)*

### Frontend (`miniapp/`, Vite/React 18/TS/react-router 7)
- Public site at `/`: home, en, features, pricing, FAQ, blog index/article, login, register, recovery. Auth screens work against the real API. *(live HTTP + jsdom tests)*
- Guarded workspace `/app/*`: dashboard, library, review, explore, tinyasr, tinyasr-models, wallet, rewards, referrals, profile; `/admin/*` moderation. `AuthProvider`/`RequireAuth`; **no session token in localStorage**. *(jsdom tests + live SPA fallback)*
- Typed single transport `services/apiClient.ts`: CSRF on mutations, centralized Persian errors, session-expiry handling, cancellable requests, safe blob downloads. *(unit tests)*
- **No Telegram anywhere in the shipped build:** `dist/index.html` contains 0 `telegram` occurrences; no `telegram-web-app` script; no `X-Telegram-Init-Data` header is ever sent by the client; `main.tsx` mounts the router (legacy `App.tsx` is a 6-line wrapper); no `lib/telegram.ts`, no haptics/WebApp calls in mounted code. *(verified by grep of source and built bundle)*
- Persian TinyASR integration: pinned manifest (commit `70dc778`, SHA-256 per file), resumable/cancellable hash-verified download into OPFS (IndexedDB fallback), browser decode/resample, Web Worker recognition, local drafts (IndexedDB, **never uploaded**), transcript editor, booklet settings panel that **truthfully disables cloud generation** (no `/api/v1/jobs`). *(jsdom tests + engine smoke §6; real-browser behaviour not verified — §9)*

### Storage / migrations
- 48 versioned `migrations/v3/*.sql`, WAL mode, serialized writes, query-only reads, `schema_migrations` bookkeeping. Fresh DB yields exactly the 50 declared application tables. *(live)*

---

## 3. Missing features (requested journey items that cannot complete)

| # | Journey step | Status | Evidence |
| --- | --- | --- | --- |
| 12–13 | Create booklet-generation job & track backend job status | **Not implemented** | `POST /api/v1/jobs` → 404. `API_CONTRACT.md` § *Booklet jobs* and `docs/DEPLOYMENT.md` state no jobs API exists. `POST /api/packs` only inserts a pack row that is **born terminal `status='ready'` with 0 assets** — no worker ever transitions it. Frontend polls only while `processing/queued/…`, so it never polls a web pack. |
| 14–15 | Download the generated PDF/DOCX from web generation | **Not possible** | Web-created packs contain zero assets. The download **transport** was verified with seeded bytes (PDF + DOCX both download with `attachment` + `Cache-Control: private, no-store`; foreign/`../` storage paths → 404), but **no web code path generates these artifacts**. |
| 7–8 | Download Persian TinyASR model & persist across reload | **Blocked in production layout** | Files fetch and hash-verify via `scripts/fetch_tinyasr_assets.py` (7/7 artifacts OK), but the WSGI static handler **404s `.wasm` and `.gz`** (extension allowlist). OPFS persistence itself is browser-side and untested here. |
| 9 | Transcribe an audio file in the browser | **Engine verified, browser pipeline not** | Real WASM+model smoke test passes (§6); full browser pipeline (OPFS, AudioWorklet, `decodeAudioData`, threading) requires a real browser — none available in this sandbox. |
| 21 | Referral functionality | **Partial** | `GET /api/v1/me/referrals` issues a stable code + `invited_count` (live). **Attributing a referral (`start=ref_…`) is bot-only** — no web endpoint applies a code. |
| — | Web payments | **Read-only** | Plan catalog, current plan, credits and payment history render real data; there is **no payment creation or gateway callback** for web (documented; bot/card-to-card flow only). |
| — | Blog authoring, broader admin, PWA | **Not implemented** | Published-only public blog reads; admin = explore moderation only; no manifest/service worker. (Matches `docs/WEB_INTEGRATION_STATUS.md`.) |
| — | Production OTP delivery | **Not implemented** | Only `DevOutboxSender` (file outbox) exists. Without it: registration succeeds but accounts stay unverified; `password/recovery` & `verify/email/resend` return `503 delivery_unavailable`. Production must implement `OtpSender` (doc: `docs/CONFIGURATION.md`). |

---

## 4. Test commands and real results

### 4.1 Python suites (repo root, `.venv`)

```bash
python -m pip install -r requirements.txt pytest \
      "pypdf>=4.0,<7.0" "PyMuPDF>=1.24,<2.0" "ruff>=0.6" "mypy>=1.11"   # CI dev extras
python -m pytest -q
#   → 2613 passed, 601 subtests passed, 2 skipped in 314.25s   [0 failed]
#   (a first run before installing the CI dev extras showed 12 failures —
#    all caused by missing pypdf/PyMuPDF; rerun after install: all green)

python -m unittest discover -s tests
#   → Ran 2159 tests in 280.462s — OK

python -m gamas_bot.media_worker check
#   → {"av": "18.1.1", "ppt2pptx": "0.4.2"}   exit 0
```

### 4.2 Frontend (`miniapp/`)

```bash
npm ci                 # clean install from lockfile
npm test               # → Test Files 8 passed (8), Tests 74 passed (74), 13.7s
npx tsc -b --force     # → 0 errors
npm run build          # → ✓ built in 3.7s
                       #   index.html 0.56 kB; JS 338.93 kB (gzip 108.62 kB);
                       #   CSS 35.51 kB (gzip 8.52 kB); fonts ~145 kB; dist 35 MB
                       #   (35 MB includes the fetched GPL TinyASR assets in public/)
```
**No ESLint/tsc-frontend lint script or config exists** (`package.json` has only dev/build/preview/test; CI `.github/workflows/tests.yml` runs Python only). Frontend static analysis = `tsc` strict + the `design_lint` vitest file. *Gap, not a pass.*

### 4.3 Lint / types / consistency (CI parity)

```bash
ruff check .                      # → All checks passed!
python -m mypy                    # → Success: no issues found in 109 source files
python -m compileall -q gamas_bot scripts tests passenger_wsgi.py web_wsgi.py  # exit 0
pip check                         # → No broken requirements found
python -m scripts.sync_requirements --check  # → requirements.txt is up to date
```

### 4.4 Live end-to-end journey (`data/e2e/journey.py` against `web_wsgi` on :8000)

Result: **66 PASS / 5 FAIL / 2 SKIP / 9 INFO** (full log `data/e2e/journey_run3.log`, machine-readable `data/e2e/journey_results.json`).

| Step | Result | Detail |
| --- | --- | --- |
| 1 Homepage | PASS | SPA shell 200, 597 B, no Telegram SDK |
| 2 Register | PASS | 201, user −1, HttpOnly session cookie, duplicate → 409 |
| 3 Verify account | PASS | OTP in outbox → 200 → `email_verified: true`; replay → 400 |
| 4 Login | PASS | 200 in 47 ms; token rotates (no fixation); revoked cookie rejected |
| 5 Session restore | PASS | `authenticated: true` after re-GET (browser refresh equivalent) |
| 6 Dashboard | PASS | 12 API routes 200 in 39 ms; `me` payload sane |
| 7 Model download | **FAIL** | `/tinyasr/models/*.gz` and `/tinyasr/wasm/*.wasm` → **404** (Blocker B2) |
| 8 Model persists after reload | SKIP | needs a real browser (OPFS); jsdom covers storage fallback |
| 9 Transcribe locally | SKIP (engine PASS) | no browser in sandbox; real wasm+model smoke test passes (§6) |
| 10 No audio upload | PASS | `/api/v1/{transcribe,upload,audio,jobs}` all 404; no `FormData`/multipart in transcribe page |
| 11 Edit/submit transcript | PASS (local) | `drafts.ts` uses IndexedDB and contains **no fetch** — text never leaves device |
| 12 Create booklet job | PASS-as-gap | `/api/v1/jobs` 404 (documented); pack record created `status=ready`, 0 assets |
| 13 Track job status | INFO | polling endpoint works but web packs are born terminal; nothing runs |
| 14 PDF download | PASS (transport) | seeded PDF downloads `attachment`+`no-store`; provenance: seeded, not generated |
| 15 DOCX download | PASS (transport) | `PK…` bytes, attachment |
| 16 Personal library | PASS | `total=2`, server statuses visible |
| 17 Review questions | PASS | group listed; answer 200 `is_correct`; repeat → `already_answered`; share → pending |
| 18 Explore + answer | PASS | feed 10 approved items; answer 200 `verified=true` |
| 19 Reward consistency | PASS | balance 0 → 50 = 10 × 5 correct answers; re-answer grants **0**; ledger ref unique |
| 20 Wallet + history | PASS | plan, payments, balance + history rows |
| 21 Referral | PASS (partial) | code `2F6BPJJB`, `invited_count: 0`; attribution is bot-only (missing) |
| 22 Logout & revocation | PASS | cookie cleared, `/me` → 401 after logout; re-login OK |
| 23 Unauthorized access | PASS | all private GETs 401 without cookie; mutation without cookie 401 |
| 24 Admin authorization | **FAIL** | non-admin → 403 (correct); “admin” account → **403 — Blocker B3** |
| 25 Refresh nested routes | PASS | `/login /app /app/library /app/wallet /app/tinyasr /admin /blog /pricing` all 200 SPA; missing asset 404; unknown API 404 JSON |

Security probes inside the journey (all PASS unless noted): session rotation/rejection, CSRF missing & mismatched (403), IDOR on foreign pack/DELETE/asset/question (all 404), unauthenticated asset download (401), path traversal ×6 (`--path-as-is` incl. `%2e%2e`, `.env`, the DB file) → 404, hostile `storage_path` row → 404, login lockout (`401×5 → 429`, correct password still 429), OTP replay → 400, redemption replay with same `Idempotency-Key` → single debit (50 → 20 for a 30-point reward, `idempotent: true`), stored-XSS probe returns `application/json` only, auth errors leak no internals (≤80 B, no traceback/scrypt hash).

### 4.5 Migration scenarios (`data/e2e/migration_check.py`) — **11/11 PASS**

- **Fresh DB:** 48/48 migrations applied exactly once; 50 application tables == declared set (diff = ∅).
- **Existing populated DB:** reopen applies **no** new migrations (48 → 48, replay-safe) and preserves users/packs. Dedicated upgrade tests (`test_migration_schema.py` — populated upgrade, interrupted-replay, pre-034 upgrade, office/learning variants) all pass.
- **Legacy Telegram users:** a positive-id user with pack + reward ledger survives web-account creation untouched; balance intact (42). `test_internal_identity_migration.py`, `test_user_identity.py`, `test_import_v2.py` (legacy v2 → v3 import incl. “second run refused”) — all pass (41 tests in the migration selection).
- **Linked web accounts:** web account gets a negative id, `internal_users` bridge row, `user_identities ('web', email)` mapping (keyed by internal id); web session resolves against it. Telegram and web identities coexist without rewriting history.
- **Dedicated migration test selection:** `pytest tests/test_migration_schema.py tests/test_internal_identity_migration.py tests/test_import_v2.py tests/test_user_identity.py` → **41 passed**.

*Observation (benign, self-healing):* on first connect the balance-cache checker logs `balance cache mismatch user=<new id>` for users missing from `user_balances`, then repairs the row (`db_billing._check_user_balances`).

### 4.6 Dependency audit (re-checked now, not trusting the old report)

```bash
cd miniapp && npm audit            # → 6 vulnerabilities (3 moderate, 1 high, 2 critical)
cd miniapp && npm audit --omit=dev # → found 0 vulnerabilities
pip-audit -r requirements.txt -s pypi  # → No known vulnerabilities found
```

| Package | Severity | Scope | Advisory |
| --- | --- | --- | --- |
| `vitest` ≤4.1.10 | **critical** | dev | (via tinypool/mocker chain) |
| `tinypool` ≤2.1.1 | **critical** | dev | GHSA-5gmw-xhrv-c9v3 / GHSA-85c8-ppgw-ccpr (prototype pollution → RCE) |
| `vite` ≤6.4.3 | high | dev | via esbuild |
| `esbuild`, `vite-node`, `@vitest/mocker` | moderate | dev | path traversal / code injection in test tooling |

**Production dependency tree is clean.** The old `WEB_INTEGRATION_STATUS.md` note about npm vulnerabilities is *partially* stale: the current lockfile has **no production vulnerabilities**; the remaining 6 are dev-toolchain and need `vitest@5`/`vite` major upgrades (`npm audit fix --force`, breaking). `tests/test_dependency_security.py` passes against the lockfile.

---

## 5. Performance measurements (this host, local server)

| Metric | Result |
| --- | --- |
| Frontend initial load (HTML+JS+CSS, on-the-fly gzip) | **~20 ms** total (HTML 2 ms; JS 352 kB → 108 kB gzip; CSS 35.5 kB → 8.5 kB gzip) |
| Route navigation | Client-side (no reload). Bundle is single-chunk; jsdom tests cover route rendering. **Real-browser navigation timing not measurable here.** |
| ASR model loading | HTTP fetch of the 30.1 MB model **blocked by B2** (404); engine-side model load after download: **505 ms** (Node, real file) |
| Backend API latency (n=30) | `GET /api/v1/me` p50 **3.2 ms** / p95 3.3 ms · `healthz` p50 **1.7 ms** · explore feed p50 **6.0 ms** / p95 6.2 ms |
| Job/worker concurrency (`python -m scripts.concurrency_bench`, offline, real PyAV + WAL billing + simulated providers) | cPanel default profile: 6 jobs / 6.98 s = **0.86 jobs/s**, peak RSS 121 MB · coordinated `max_active=6`: **1.81 jobs/s** · 8-job burst: **7.38 jobs/s**, RSS 153 MB, failovers exercised (4 out, 0 in) |
| SQLite lock contention | 6 threads × 8 write requests (48 writes) in **0.09 s, 0 non-200, 0 `database is locked`**; WAL + busy_timeout=5000 + serialized write transactions hold up under web load |
| Artifact downloads | seeded PDF 3 ms (small); 30 MB model download not measurable until B2 is fixed |
| Browser memory / worker stability | **Not measurable without a browser.** jsdom covers worker-failure, download corruption/cancel/resume paths; `docs/TINYASR.md` explicitly states no device benchmark exists. |
| Real-time factor (engine) | 3 s of audio processed in **1.32 s** (RTF ≈ 0.44, single thread, synthetic audio) |

---

## 6. TinyASR engine smoke test (real artifacts, no browser)

`data/e2e/tinyasr_engine.mjs` mirrors `worker.ts` (single-thread path) against the **pinned production files** fetched by `scripts/fetch_tinyasr_assets.py` (all 7 SHA-256 verified):

```
{ "version": 9, "modelLoadMs": 505, "paraOk": true, "fileMs": 1315,
  "done": 1, "lang": "", "eventChunks": 0 }
ENGINE SMOKE TEST PASS: real wasm + real model processed audio locally
```

The WASM instantiates, `tinyasr_load` accepts the gunzipped `en-fa` model + Silero VAD, `tinyasr_set_para` accepts the paralinguistic model, and a file job runs to completion on synthetic PCM (0 event chunks expected — the audio contains no speech). **Zero network I/O.** This does *not* prove transcription accuracy, OPFS persistence, AudioWorklet capture, or multithreaded operation.

---

## 7. Security findings

### Verified controls (live + unit tests)
- Session fixation: pre-auth state carries no session cookie; login/register always issue a fresh token; revoked tokens rejected; password reset revokes all sessions.
- CSRF double-submit bound to session row; enforced on auth POSTs and all mutations.
- Broken access control / IDOR: every private read/write is scoped by the validated credential; foreign pack/asset/question → 404; admin routes → 403 for non-admins; anonymous → 401.
- Asset downloads: owner re-checked on the referenced row for every source kind (`file/artifact/transcription/document_text/library_blob`); `resolve_private_asset` refuses `../`; hostile rows → 404; responses `private, no-store` + sanitized `Content-Disposition`.
- Auth rate limits & lockout (live), OTP single-use/attempt-capped/cooldown (live replay test), enumeration-resistant login/recovery answers.
- Money/points: reward redemption idempotency key (unique per user) — live single-debit proof; explore points guarded by unique `ref_id` ledger row; `test_money_invariants.py`, `test_payment_states.py`, `test_payment_workflow.py`, `test_reward_redemption.py` all pass.
- Path traversal (HTTP + DB-stored paths), `.env`/DB/static-dotfiles not servable (extension allowlist + dotfile rejection).
- Stored XSS: user content is only ever emitted as `application/json` (live probe with `<script>` title); React escapes by default; blog `body_text` is plain text per contract.
- No secrets in errors: auth failures return ≤ 80-byte `{"error": …}` with no traceback/hash (live).
- Cookies: `HttpOnly` (session), readable CSRF, `SameSite=Lax`, `Secure` auto-enabled behind HTTPS proxies.
- File-upload validation / payment replay / job-ownership: **no such endpoints exist on web** (no upload route, no payment creation, no jobs API) — the corresponding bot-side validators are covered by the passing suite (`test_fileio.py`, `test_document_ingestion.py`, `test_payment_*`, `test_jobs.py`).

### Findings (severity-ordered)

| ID | Severity | Finding |
| --- | --- | --- |
| **B1** | **Blocker** | No `/api/v1/jobs`, no durable web job worker, no billing/output delivery for generation (documented in contract, confirmed live). Journey steps 12–15 cannot complete. |
| **B2** | **Blocker** | WSGI static allowlist omits `.wasm` and `.gz` ⇒ `/tinyasr/**` returns 404 even though files exist in `miniapp/dist`. Model download & transcription are broken in the documented single-server (Passenger) deployment. Fix: add `.wasm`/`.gz` to the allowlist in `webapp_api.py`, **or** serve `tinyasr/` from the web-server static root / a separate origin (`VITE_TINYASR_*_BASE_URL`) and document it as required. |
| **B3** | **Blocker** | Web admin is unconfigurable: `_parse_admin_ids()` drops ids `≤ 0`, while every web account is assigned a **negative** id. `ADMIN_IDS=-1` parses to `frozenset()` → every web user gets 403 on `/api/v1/admin/*` (live). The unit test passes only because it injects `admin_ids` directly into `Settings`. Needs a documented web-admin mechanism (e.g., accept negative ids / email-based admin grant). |
| **B4** | High (production) | No production OTP sender — verification & password recovery are 503/ineffective until an `OtpSender` (SMTP/provider) is implemented. |
| **B5** | Medium | No security headers from the app: no `Content-Security-Policy`, `X-Frame-Options`/`frame-ancestors`, `X-Content-Type-Options`, `Referrer-Policy`, `Strict-Transport-Security` on HTML responses (live header dump). Must be added at the reverse proxy or the app before launch. |
| **F1** | Medium (dev) | 6 npm **dev**-dependency vulnerabilities (2 critical). Production deps clean. |
| **F2** | Low | Documented benchmark `scripts/concurrency_bench.py` was rotted (passed removed `Settings.note_hedge_after`) — **fixed in this session** (2 lines deleted; ruff clean; benchmark now runs). No test covered it. |
| **F3** | Low | `Server: WSGIServer/0.2` and `HTTP/1.0` seen — dev-server artifacts only; Passenger/Apache must be used in production (as documented). |
| **F4** | Low | Stale docs: `README.md` and `passenger_wsgi.py` docstring still claim login/application screens “not yet available” / “require Telegram authentication”; `WEB_MIGRATION_AUDIT.md` describes the pre-web-auth API. Implementation is authoritative; docs should be reconciled. |
| **F5** | Info | The WSGI process transitively imports the `telethon` package (via `gamas_bot.texts` → `gamas_bot.progress`). No bot loop starts, no Telegram connection is made by web routes, and the browser bundle contains no Telegram code — but the package remains an import-time dependency of the web entry point. |
| **F6** | Info | `user_balances` cache row is missing for freshly created users until first connect-time repair (warning + self-heal). |

---

## 8. Deployment readiness

### Verdict: **Not ready for production of the full product** — ready for a *preview/beta of the standalone site subset* once B2 is addressed and the proxy headers (B5) are configured.

What is ready: auth/session/CSRF stack, public site, workspace reads, library/review/explore/rewards/wallet reads + answer flows, admin-exploration API (modulo B3), SQLite migrations, offline test suite (2613 pytest cases incl. 601 subtests; 2159 unittest cases — overlapping runners of the same suite — plus 74 frontend tests) green, prod dependency tree clean.

What blocks the requested journey end-to-end: booklet jobs/worker (B1), model serving (B2), web admin (B3), production OTP (B4), payments (missing by design for now), referral attribution (bot-only).

### Required environment variables

**Web-only deployment (works with *no* Telegram credentials — verified live):**

| Variable | Required | Purpose / notes |
| --- | --- | --- |
| `DB_PATH` | no (default `data/gamas_v3.db`) | SQLite database path (WAL) |
| `TEMP_DIR` | no (default `data/tmp`) | download/temp scratch; private assets live at `<TEMP_DIR>/../private_assets` |
| `GAMAS_OTP_OUTBOX_DIR` | dev only | file outbox for OTP codes; **must stay empty in production** until a real `OtpSender` exists (then recovery/verification are 503) |
| `ADMIN_IDS` | bot only | numeric **positive** Telegram ids; **cannot grant web admin (B3)** |
| `GAMAS_DB_REUSE` | no (default `1`) | shared connection broker; `0` = connect-per-request |
| `GAMAS_BUILD_POOL`, `GAMAS_BUILD_POOL_SIZE` | no | booklet build pool (bot side) |
| `VITE_API_BASE_URL` | no (default same-origin) | build-time; must be an HTTP(S) origin without path |
| `VITE_TINYASR_MODEL_BASE_URL`, `VITE_TINYASR_WASM_BASE_URL` | recommended | default `/tinyasr/models/`, `/tinyasr/wasm/` — **currently 404 via WSGI (B2)**; point to a serving origin or fix the allowlist |

**Bot deployment additionally needs:** `TELEGRAM_BOT_TOKEN`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `ADMIN_IDS`, ≥1 STT key (`SPEECHMATICS_API_KEY` / `DEEPGRAM_API_KEY` / `STT_OPENAI_BASE_URL`+`STT_OPENAI_API_KEY`), ≥1 note provider (`GEMINI_API_KEY`/`AVALAI_API_KEY`/`OPENROUTER_API_KEY`). `python -m gamas_bot --check` validates these offline (it fails in a web-only env — expected; it is the *bot’s* check, not the web app’s). `python -m scripts.cpanel_preflight` → 30 checks, 5 failed (all bot-credential checks), 3 warnings, everything else PASS (Python 3.11, packages, dirs/permissions, lock, media worker, disk).

### Exact cPanel deployment steps (as documented + validated deltas)

```bash
# 1. Code + Python env
cd "$HOME"
git clone https://github.com/AmiraliGhamkhar/gamas-webapp.git gamas_bot
cd "$HOME/gamas_bot"
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
pip check && python -m scripts.sync_requirements --check

# 2. Configuration
cp .env.example .env && chmod 600 .env
nano .env                       # web-only: see table above; bot: fill Telegram + STT keys

# 3. Frontend build (includes TinyASR assets — required for /tinyasr/*)
python3 scripts/fetch_tinyasr_assets.py    # 7 files, SHA-256 verified (GPL-3.0 obligations apply)
cd miniapp && npm ci && npm run build && cd ..
#    → miniapp/dist/ (Vite base "/")

# 4. Validate
python -m scripts.cpanel_preflight          # fix every FAIL relevant to your profile
python -m gamas_bot --check                 # bot deployments only
python -m pytest -q                         # optional but recommended before cutover

# 5. cPanel → Setup Python App
#    Python version      : 3.11–3.13
#    Application root    : /home/USER/gamas_bot   (outside public_html)
#    Application URL     : https://your-domain (root)
#    Startup file        : passenger_wsgi.py
#    Entry point         : application
#    → Install dependencies into the shown venv → Restart after every deploy

# 6. Permissions
chmod 600 .env; chmod 700 data

# 7. Bot only (separate process; never started by Passenger)
#    cPanel → Cron Jobs → Once Per Minute:
* * * * * /home/USER/gamas_bot/.venv/bin/python /home/USER/gamas_bot/scripts/ensure_running.py >/dev/null 2>&1

# 8. Post-deploy checks (browser or curl)
curl -f https://your-domain/api/health        # {"status":"ok"}
curl -f https://your-domain/api/v1/healthz    # {"status":"ok","db":"ok",…}
curl -f https://your-domain/                  # SPA shell
curl -fI https://your-domain/tinyasr/wasm/tinyasr.wasm   # currently 404 → B2 must be fixed first
```

**Reverse-proxy requirements (before launch):** terminate TLS; forward `X-Forwarded-Proto: https` (cookie `Secure` flag depends on it); add security headers (B5); if multithreaded TinyASR is wanted, serve `Cross-Origin-Opener-Policy: same-origin` + `Cross-Origin-Embedder-Policy: require-corp|credentialless` (documented in `docs/DEPLOYMENT.md`; single-thread is the safe default); **serve `/tinyasr/*` (`.wasm`, `.gz`)** — via allowlist fix or a static `Alias`; keep `.env`, `data/`, `private_assets/`, receipts and logs outside every web root (the WSGI handler already refuses them, verified live).

---

## 9. What was NOT verified (explicitly)

- **Real-browser behaviour:** OPFS write/persistence across reload, IndexedDB fallback selection, AudioWorklet microphone path, `decodeAudioData` of real media, `crossOriginIsolated` multithreading, download resumption against a real server, UI route navigation timings, browser memory. *No browser is installable in this sandbox* (Playwright browser CDN download fails; egress limited to GitHub/npm/PyPI hosts). jsdom tests (74) cover the storage/download/worker-failure logic only.
- **Transcription accuracy on real speech** (no committed recordings exist; fixtures are synthetic-only by policy).
- **Production cPanel host behaviour** (Passenger/Apache static handling, cron watchdog, real TLS) — steps above are per `docs/DEPLOYMENT.md` plus local validation of every command that could run offline.
- **Payment creation/replay** (no web payment endpoint exists) and **referral attribution** (bot-only) — bot-side flows covered only by the offline unit suite.
- **Email delivery** of OTP (only the dev file outbox was exercised).
- **Load beyond 2 cores / 3.9 GB RAM** (benchmarks are this host’s).

---

## 10. Remaining production blockers (priority order)

1. **B1 — Booklet jobs for web:** durable admission + worker + billing + artifact delivery (or explicitly ship without generation and keep the UI’s honest “not available” state).
2. **B2 — TinyASR asset serving:** allow `.wasm`/`.gz` in the static handler (2-extension change) *or* mandate an external static origin; then re-run journey step 7 (hash-verified 30.1 MB download + Range/resume).
3. **B3 — Web admin authorization:** make a web (negative-id) account administrable via configuration; today `/api/v1/admin/*` is unreachable in production.
4. **B4 — Production OTP sender** (`OtpSender` implementation + secret/config) or verification/recovery stay 503.
5. **B5 — Security headers** (CSP, frame-ancestors, nosniff, referrer policy, HSTS) at app or proxy.
6. **Payments for web** (if online purchase is in scope) and **web referral attribution** (if referrals must work without the bot).
7. **F1 — dev-dependency upgrades** (vitest 5 / vite 7) to clear the 2 critical dev advisories; add frontend lint to CI (currently absent).
8. **Real-browser QA pass** (desktop + mobile) for TinyASR and route/memory behaviour before calling the transcription feature production-ready — the repository’s own docs already refuse that claim.
9. **Doc reconciliation (F4)** so README/entry-point docstrings match the implemented web auth.

---

### Appendix — artifacts produced by this validation (all under gitignored `data/`)

| File | Content |
| --- | --- |
| `data/e2e/journey.py`, `seed.py`, `migration_check.py` | reproducible E2E / migration harnesses |
| `data/e2e/journey_run3.log`, `journey_results.json` | full journey output (66 P / 5 F / 2 S / 9 I) |
| `data/e2e/concurrency_bench.json` | offline pipeline concurrency benchmark output |
| `data/e2e/tinyasr_engine.mjs` | real wasm+model engine smoke test |
| `data/e2e_validate.db`, `data/e2e_otp_outbox/`, `data/private_assets/` | isolated test database/fixtures (safe to delete) |

*Session change to tracked source: `scripts/concurrency_bench.py` — removed two stale `note_hedge_after=0.0` kwargs so the documented benchmark runs again (ruff clean). No other tracked file was modified; no user data was deleted or overwritten.*