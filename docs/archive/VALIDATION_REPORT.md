# GAMAS Standalone Web Application — End-to-End Validation Report

> **Historical snapshot (2026-12-06, earlier checkout/branch).** Findings below
> include obsolete benchmark and runtime references; they do not describe the
> current branch. Current verification gates are in [docs/TESTING.md](docs/TESTING.md)
> and the executable CI workflow. Do not use this report as a current release gate.

**Date:** 2026-12-06 · **Branch:** `arena/b17fbba1-gamas-webapp` (base `aaf52d7`) · **Scope:** backend, frontend, migrations, tests, deployment configuration
**Method:** full offline gates + live E2E against an isolated WSGI instance (`DB_PATH`/`TEMP_DIR` outside the repo, no production data touched; working tree clean)

> No browser binary could be installed in this sandbox (network allowlist blocks the
> Playwright CDN), so browser-only behaviours (OPFS, AudioWorklet, WASM in-page,
> memory, real device performance) are explicitly marked **UNTESTED** below and are
> not claimed complete. Everything else was executed for real.

---

## 1. Test commands and real results

| # | Command | Result |
|---|---|---|
| 1 | `pip check` | **PASS** — no broken requirements |
| 2 | `python -m scripts.sync_requirements --check` | **PASS** — `requirements.txt` in sync with `pyproject.toml` |
| 3 | `ruff check .` | **PASS** — all checks passed |
| 4 | `python -m mypy` | **PASS** — no issues in 109 source files |
| 5 | `python -m compileall -q gamas_bot scripts tests passenger_wsgi.py web_wsgi.py` | **PASS** |
| 6 | `python -m pytest -q` | **PASS — 2613 passed + 601 subtests in 325 s (0 failures, 0 skipped)** |
| 7 | `python -m unittest discover -s tests -q` | **PASS — Ran 2159 tests, OK in 278 s** |
| 8 | `python -m gamas_bot.media_worker check` | **PASS** — `{"av": "18.1.1", "ppt2pptx": "0.4.2"}` |
| 9 | `cd miniapp && npm ci` | **PASS** — 238 packages (audit flags 6 dev-only vulns, §5) |
| 10 | `npm test` (Vitest + jsdom) | **PASS — 74/74 tests in 8 files** (auth, app, tinyasr, explore, redeem, website, apiClient, design lint) |
| 11 | `npm run build` (`tsc -b && vite build`) | **PASS** — strict TS clean; bundle 338.9 kB JS / 35.5 kB CSS (108.6 / 8.5 kB gzip) |
| 12 | CI migration-integrity block (fresh v3 DB) | **PASS** — 48 migrations applied == `migrations/v3/*.sql`; exactly 50 `APPLICATION_TABLES` |
| 13 | Migration scenario script (fresh → populated → reopen → web link → reopen) | **PASS** — see §4 |
| 14 | Focused suite `test_migration_schema`, `test_internal_identity_migration`, `test_import_v2`, `test_user_identity`, `test_web_auth`, `test_webapp_api`, `test_root_webapp`, `test_web_wsgi` | **PASS — 71 tests** |
| 15 | `pip-audit -r requirements.txt` (PyPI service **and** default OSV) | **PASS — no known vulnerabilities** |
| 16 | `npm audit` (fresh, current lockfile) | **6 vulnerabilities: 2 critical, 1 high, 3 moderate — all devDependencies** (§5) |
| 17 | `python -m scripts.cpanel_preflight` | 30 checks: 22 PASS, 5 FAIL, 3 WARN — all FAILs are absent Telegram/STT/ADMIN credentials in this sandbox (bot-side checks; web-only entry needs none of them) |
| 18 | `python -m scripts.concurrency_bench cpanel` | **FAIL — crashes immediately**: `Settings.__init__() got an unexpected keyword argument 'note_hedge_after'` (stale field at `scripts/concurrency_bench.py:272,472`; not covered by CI) |
| 19 | Node smoke of real TinyASR artifacts (`tinyasr.wasm` + gunzipped `en-fa.tzf`/`silero_vad.onnx`) | **PASS** — `tinyasr_version()=9`; model loads (236 ms); corrupt model rejected with `"model file: bad utf-8"`; file-recognition pipeline executes without crash |
| 20 | Live E2E journey + security battery + load test against `web_wsgi` (isolated DB) | See §2, §3, §6 |

Frontend "lint": there is **no ESLint config/script** in `miniapp/package.json`; the
type gate is `tsc -b` (strict). `design_lint.test.ts` enforces colour/gradient rules.

---

## 2. Complete user journey (25 steps) — what actually happened

| Step | Status | Evidence |
|---|---|---|
| 1. Public homepage | **PASS** | `GET /` → 200, 556 B HTML, p50 0.53 ms; blog renders from real API |
| 2. Register | **PASS** | 201 + session cookies; 409 `email_taken`, 400 `weak_password`/`invalid_email` verified |
| 3. Verify account | **PASS** | OTP delivered to `GAMAS_OTP_OUTBOX_DIR` (file mode 0600); verify → `email_verified: true`; **replay of used code → 400** |
| 4. Log in | **PASS** | 200; wrong password and unknown email both → generic 401 (no enumeration); 5 failures → 429 `locked`, correct password also blocked while locked |
| 5. Session restore after refresh | **PASS** | `GET /api/v1/auth/session` with cookie → 200 in 1.5 ms (p50); 30-day cookie |
| 6. Dashboard | **PASS** | `/me`, `/me/credits`, `/me/subscription`, `/me/plan`, `/plans`, `/me/payments`, `/me/referrals`, `/library` all 200, 1–6 ms |
| 7. Download Persian TinyASR model | **FAIL (deployment blocker)** | `scripts/fetch_tinyasr_assets.py` downloads **all 7 artifacts, SHA-256 verified** (35 MB) — but the WSGI static handler **404s every `/tinyasr/*` file** because `.gz` and `.wasm` are missing from the extension allowlist in `webapp_api.py`. Browser download impossible. |
| 8. Model persists after reload | **UNTESTED** (no browser) | OPFS/IndexedDB logic covered only by jsdom tests; real persistence not demonstrated |
| 9. Transcribe audio locally | **UNTESTED in browser** | Mechanics proven via Node smoke (§1 #19); jsdom covers worker protocol/failure paths; real AudioWorklet/decode/WASM-in-page not run |
| 10. No audio upload request | **PASS** | No `FormData` caller anywhere in `miniapp/src` (only a comment in `apiClient.ts`); only outbound fetches are `tinyasr/download.ts` (same-origin GETs) and the API client; no upload/multipart route exists server-side |
| 11. Edit + submit transcript | **PARTIAL** | Edit + local draft save works (`saveLocalDraft`, jsdom-tested). Cloud submit **does not exist**: the booklet button is honestly disabled ("در دسترس نیست") per `API_CONTRACT § Booklet jobs` |
| 12. Create booklet job | **MISSING** | `POST /api/v1/jobs` → 404 `{"error":"not found"}`; documented gap in contract/status docs |
| 13. Track job status | **MISSING** | no job routes at all |
| 14. Download PDF | **PASS for existing artifacts** | `GET /api/v1/library/1/download/1` → 200, correct `application/pdf`, `attachment`, `Cache-Control: private, no-store`, bytes match stored SHA-256. *Creating a new PDF through the web app is impossible (steps 12–13 missing).* |
| 15. Download DOCX | **PASS for existing artifacts** | 200, correct OOXML content-type, `PK` magic bytes; same ownership-checked route |
| 16. Personal library | **PASS** | list/detail/assets/delete + pagination (`limit/offset/total`) all correct |
| 17. Answer Review questions | **PASS** | correct/wrong verdicts with explanations; repeat → `already_answered: true` (idempotent); invalid index → 400 |
| 18. Browse Explore + submit answer | **PASS** | feed with source metadata + cursor pagination; impressions/engagement recorded; answers return verdict + `points_awarded` |
| 19. Reward point consistency | **PASS** | +10 once on correct answer; duplicate answer → `points_awarded: 0`; balance 110 == ledger sum; unique `(user_id, ref_id)` guard holds |
| 20. Wallet + transaction history | **PASS (read-only by design)** | plans with server prices, `/me/payments` history; **no purchase endpoint exists** (documented gap — wallet never fabricates purchases) |
| 21. Referral functionality | **PASS (display only)** | stable code `EZ5ANFKP` issued; `invited_count` increments when a referral row exists; invite-link construction is frontend-tested. Attribution/rewards remain bot-side; no web claim endpoint |
| 22. Logout + session revocation | **PASS** | logout → 200, cookies cleared, replayed cookie → 401 `session_expired`; password **reset revokes all sessions**; reset-token replay → 400; old password rejected after change |
| 23. Unauthorized access | **PASS** | every private route → 401 without credential; forged cookie → 401 + `Set-Cookie` cleared (`Max-Age=0`) |
| 24. Admin authorization | **BLOCKED by config bug** | Negative tests PASS (403 for everyone non-admin). Positive path works **only when `admin_ids` is injected programmatically** (pending list → approve/reject → feed, 400 invalid action, 404 missing). **`ADMIN_IDS=-1` in the environment is silently dropped** — `_parse_admin_ids` keeps only ids `> 0`, so a web account (negative id) can never be made admin. Contradicts `API_CONTRACT.md` ("they can be listed in ADMIN_IDS too"). |
| 25. Refresh nested frontend routes | **PASS** | `/app/tinyasr`, `/app/library`, `/app/wallet`, `/admin`, `/blog/study-smart`, deep nests → 200 SPA shell; requests with a file extension that don't exist → JSON 404 (never HTML for scripts) |

---

## 3. Security tests

| Test | Result |
|---|---|
| Session fixation | **PASS** — pre-set `gamas_session` treated as dead (`session_expired`); login always issues a fresh token |
| CSRF | **PASS** — missing/wrong/cross-session `X-CSRF-Token` → 403 `csrf`; no cookie → 401; auth mutations all gated; token rotates on register/session |
| Broken access control | **PASS** — all private routes 401 unauthenticated; admin routes 403 for non-admins |
| IDOR | **PASS** — user B gets 404 on user A's pack detail/assets/download/DELETE and on A's review questions (list, detail and answer) |
| Unauthorized asset downloads | **PASS** — 401 without session, 404 cross-user; owning row re-checked for every reference kind |
| Auth rate limits | **PASS** — login 5 fails → 429 for 15 min (correct password blocked too); OTP: 5-attempt cap, 60 s resend cooldown, 10-min TTL, scrypt-digested codes |
| OTP replay | **PASS** — consumed code → 400 on reuse; wrong code → 400 |
| Payment replay | **N/A on web** — no web payment-creation route exists (history read-only). Ledger/payment-state invariants covered by `test_payment_states`/`test_payment_workflow`/`test_money_invariants` (all green in §1) |
| Credit double-spend | **PASS** — redeem with same `idempotency_key` → `idempotent: true`, single debit + single 300 s grant; `max_per_user` enforced (2nd key → 400); insufficient points → 400; ledger sum == balance |
| Job ownership | **N/A on web** — no job routes; bot-side ownership covered by `test_jobs` (green) |
| Stored XSS in UGC | **PASS at render layer** — HTML payloads round-trip verbatim in JSON; **zero** `dangerouslySetInnerHTML`/`innerHTML` sinks in the frontend; React escapes by design; blog `body_text` rendered as text |
| File upload validation | **N/A on web** — no upload endpoint exists; bot-side intake covered by `test_fileio`/`test_document_ingestion` (green) |
| Path traversal | **PASS** — `../`, `%2e%2e`, backslash, NUL variants on static and API paths → 404; `.env`, `data/*.db`, `web_wsgi.py` unreachable; `resolve_private_asset` + `is_relative_to` checks in code |
| Sensitive information exposure | **PASS** — unknown API paths → JSON 404 (not SPA HTML); no stack traces; no `X-Powered-By`; session secrets stored as sha256 digests only; OTP codes never logged/echoed; static handler refuses dotfiles, DBs/logs/receipts (extension allowlist); cookies `HttpOnly` (session), `SameSite=Lax`, `Secure` when `X-Forwarded-Proto: https` |
| Telegram independence | **PASS with one caveat** — server runs with **no** `TELEGRAM_BOT_TOKEN`; forged `X-Telegram-Init-Data` → 401; frontend bundle contains **0** references to the Telegram WebApp SDK/initData; no bot process launched. **Caveat:** `web_wsgi` still *imports* the Telethon SDK transitively (`progress.py → billing.py → telethon.errors`) — the package must be installed even for a web-only deployment, though no connection is ever made |

### Security/behaviour findings (live-verified)

1. **[HIGH · functional] Web admin unreachable via configuration.** `_parse_admin_ids` (`config.py:1046`) discards ids ≤ 0; web accounts always hold negative ids. `ADMIN_IDS=-1` → empty set → admin routes 403 forever. Contract says it should work; unit tests bypass env parsing (inject `frozenset` directly), so CI never catches this. **Fix:** accept negative ids in the parser (or document + implement another admin mechanism).
2. **[MEDIUM · data loss] Display name wiped to empty.** `/api/me`, `/api/v1/me/referrals` and `POST /api/packs` call `db.ensure_user(user_id, "")`; `update_identity` treats `""` as a value and overwrites `users.first_name`. Verified live: `Bob` → `""` after one `/me/referrals` call; registered Persian/XSS names disappear after first dashboard load. **Fix:** pass `first_name=None` in those routes.
3. **[HIGH · functional] TinyASR assets 404.** `.gz` and `.wasm` are absent from the static `allowed` set in `webapp_api.py` → `/tinyasr/models/*` and `/tinyasr/wasm/*` always 404, so the Persian model can never be downloaded in this deployment (steps 7–9 blocked). No test serves these extensions.
4. **[MEDIUM] Banned users not enforced server-side on the web API.** With `users.banned=1`, `/me` reports `banned: true` but library reads, pack creation and explore answers still return 200 (the bot refuses banned users). Enforcement is UI-banner only.
5. **[LOW] Static responses lack `Accept-Ranges`/`Range` (206).** `docs/DEPLOYMENT.md` requires `Accept-Ranges: bytes` for resumable model downloads; the handler always returns full 200, so `download.ts` can never resume — it restarts from zero (documented fallback, but the resume feature is dead against this server).
6. **[LOW] No COOP/COEP headers from the app.** Multi-threaded WASM requires the hosting proxy to send them (documented); single-thread fallback engages otherwise. Must be configured in cPanel/proxy.
7. **[LOW] `scripts/concurrency_bench` crashes** (stale `note_hedge_after` Settings field) — the documented job-concurrency benchmark cannot run at all.
8. **[INFO] Log noise:** every brand-new user's first balance read logs `balance cache mismatch user=…` (self-healing repair, but misleading in production logs).
9. **[INFO] Stale docs:** `README.md:49-52` and `docs/DEPLOYMENT.md` smoke-checklist item 4 claim "independent login … not yet available" — login, workspace and admin screens exist. `docs/WEB_MIGRATION_AUDIT.md` is a historical pre-implementation audit. `passenger_wsgi.py` docstring still says "frontend and private API still require Telegram authentication".
10. **[INFO] API JSON responses are not gzipped** (static assets are). Minor bandwidth optimization available.

---

## 4. Migration status

| Scenario | Result |
|---|---|
| Fresh database | **PASS** — 48/48 `migrations/v3` applied in order; exact 50-table `APPLICATION_TABLES` match |
| Existing populated database | **PASS** — reopen is a no-op; migration set unchanged; user + pack data intact |
| Legacy Telegram users | **PASS** — positive-id user keeps `users`/`user_identities(provider='telegram')` rows untouched; migration 047's trigger (`WHEN NEW.telegram_id > 0`) only maps real Telegram ids |
| Linked web accounts | **PASS** — web registration creates additive `('web', email)` identity on a synthetic negative id in one transaction; coexists with legacy rows; login works after reopen; no business row migrated |
| Replay safety | **PASS** — re-running `Database.connect()` never re-applies or alters applied SQL; `migrations/v2` untouched |

No production/user data was deleted or overwritten (all scenarios used temp/isolated DBs).

---

## 5. Dependency audit (fresh, current lockfile)

**Python (`requirements.txt`):** `pip-audit` against **both** the PyPI vulnerability service and OSV → **0 known vulnerabilities**. `pip check` clean; `sync_requirements --check` in sync.

**npm (`miniapp/package-lock.json`):** `npm audit` → **6 vulnerabilities (2 critical, 1 high, 3 moderate)** — the `WEB_INTEGRATION_STATUS.md` warning is still current:

- `tinypool ≤2.1.1` — prototype pollution → RCE (**critical**) — via `vitest`
- `vitest ≤4.1.10` / `@vitest/mocker ≤4.1.11` — UI-server file read, mock code injection (**critical/moderate**)
- `vite ≤6.4.3` — dev-server path traversal, `server.fs` bypasses (**high**)
- `esbuild ≤0.24.2` — dev-server request disclosure (**moderate**)

**All are devDependencies** (test/build tooling); the production bundle is static files and no Node process runs in production, so runtime exposure is limited to developer machines/CI. Fixes require major bumps (`vitest@5`, `vite@8`) — plan as a maintenance task; `npm audit fix --force` would break the locked Vite 5 toolchain.

---

## 6. Performance (measured)

| Metric | Measurement |
|---|---|
| Frontend initial load | HTML 556 B + JS 108.2 kB (gzip) + CSS 8.5 kB (gzip) + fonts 102.7 kB + icons ≈ **345 kB gzip-aware over 16 files**; shell p50 0.53 ms |
| Route navigation (server side) | SPA shell p50 0.53 ms; API calls per screen 1–6 ms (below) |
| API latency (sequential, n=300) | `/me` p50 2.3 / p99 4.4 ms · `/library` p50 1.5 / p99 1.8 ms · `/explore/feed` p50 5.7 / p99 7.2 ms · `/auth/session` p50 1.5 / p99 2.2 ms · `healthz` p50 0.9 ms |
| Concurrency (threaded WSGI, shared SQLite) | 1 worker: 443 rps, p50 1.8 ms · 8 workers: 430 rps, p50 19 ms · 20 workers: **405 rps, p50 33 ms, p95 63 ms, p99 ≈ 1.0 s (single ~1.09 s lock-wait outlier); 0 errors, 0 5xx, no `database is locked`** |
| SQLite lock contention | WAL + per-process connection broker: no failed requests under the load above; balance/ledger consistent afterwards |
| ASR model loading | deploy fetch: 35 MB (7 files) in ~22 s from codeload, all hashes verified; runtime `tinyasr_load` 236 ms in Node. **Browser load time UNTESTED; download path currently 404 (finding 3)** |
| Artifact downloads | 2–3.5 ms for KB-scale PDF/DOCX; correct `Content-Length`, no-store |
| Job worker concurrency | **Not measurable on web (no jobs).** Bot-side benchmark broken (finding 7). Config caps: `MAX_ACTIVE_JOBS=3`, `MEDIA_WORKER_CONCURRENCY=1` (env-tunable) |
| Browser memory / worker stability / in-browser route nav | **UNTESTED** — jsdom covers worker-failure propagation and download corruption/cancel paths only; no device benchmark exists (docs are honest about this) |

---

## 7. Implemented vs missing features

**Implemented and E2E-verified:** public website + blog (read-only) · independent registration/e-mail OTP verification/rescue/password change · opaque HttpOnly sessions with CSRF · dashboard/credits/plan/subscription/payments/referrals reads · study-pack library (create/list/detail/delete + ownership-checked PDF/DOCX/asset downloads) · review groups/questions/answers/share · explore feed (cursor paging)/impressions/engagement/answers · rewards balance/catalog/redeem (idempotent, limits) · Explore moderation admin API (when admin is configurable) · local TinyASR pipeline in the frontend (download manager, worker protocol, drafts, editor — jsdom-level) · full offline test gates.

**Missing / blocked (do not treat as complete):**
1. **Web booklet jobs** — create/status/PDF/DOCX generation via API (`/api/v1/jobs` absent; UI button disabled). Journey steps 12–15 cannot run end-to-end.
2. **TinyASR HTTP serving** — `.gz`/`.wasm` 404 → model download, persistence, in-browser transcription all blocked in deployment (steps 7–9).
3. **Web admin via `ADMIN_IDS` env** — negative-id parsing bug (step 24).
4. **Web payments** — purchase creation/gateway callback absent (read-only wallet by design).
5. **Production e-mail delivery** — only the dev `GAMAS_OTP_OUTBOX_DIR` exists; `OtpSender` is a Protocol with no provider implementation → verification/recovery return 503 in production until one is integrated.
6. **Blog authoring/publishing, broader admin surfaces, support/notifications routes, PWA (manifest/service worker)** — not implemented (per contract).
7. **Web-side referral attribution** — display only; linking/attribution is bot-side.
8. **Real-browser TinyASR validation** (OPFS persistence, AudioWorklet, threading, resume, accuracy) — explicitly untested.

---

## 8. Deployment readiness — **NOT production-ready yet**

### Required environment variables (standalone web, Passenger)

| Variable | Web-only need |
|---|---|
| `DB_PATH` | SQLite file (default `data/gamas_v3.db`) — keep outside `public_html`, `chmod 700` dir |
| `TEMP_DIR` | temp root (private assets resolve next to it) |
| `LOG_FILE`, `LOG_LEVEL` | logging (never log prompts/transcripts/keys) |
| `GAMAS_OTP_OUTBOX_DIR` | **dev only** — OTP files; production needs a real `OtpSender` (not yet implemented) |
| `SUBSCRIPTION_REQUIRED` | `false` for web-only, or set `SUBSCRIPTION_CHANNEL` |
| `ADMIN_IDS` | **works only with positive Telegram ids today** (finding 1) — web admin needs the parser fix |
| `GAMAS_DB_REUSE` | connection broker toggle (default on) |
| Build-time | `VITE_API_BASE_URL` (empty = same-origin), optional `VITE_TINYASR_MODEL_BASE_URL` / `VITE_TINYASR_WASM_BASE_URL` |
| Bot vars (`TELEGRAM_*`, STT/LLM keys) | **not required to serve the website**; required only if the legacy bot runs on the same host |

### Exact cPanel deployment steps (as specified by the repo, with validation notes)

```bash
# 1. Code — outside every web root
cd "$HOME"
git clone https://github.com/AmiraliGhamkhar/gamas-webapp.git gamas_bot   # docs name Gamas_bot.git — verify the canonical repo URL
cd "$HOME/gamas_bot"
python3.11 -m venv .venv && . .venv/bin/activate
python -m pip install --upgrade pip && python -m pip install -r requirements.txt
cp .env.example .env && chmod 600 .env && nano .env      # see §8 variables

# 2. Offline gates (run before every deploy)
python -m scripts.sync_requirements --check && ruff check . && python -m mypy
python -m pytest -q && python -m unittest discover -s tests -q
python -m gamas_bot.media_worker check
cd miniapp && npm ci && npm test && npm run build && cd ..

# 3. TinyASR assets (GPL — fetched, never committed)   *** REQUIRED for transcription ***
python3 scripts/fetch_tinyasr_assets.py                 # writes miniapp/public/tinyasr (verified against pinned SHA-256)

# 4. cPanel → Setup Python App
#    Python 3.11–3.13 · Application root: $HOME/gamas_bot (outside public_html)
#    Application URL: HTTPS domain root · Startup file: passenger_wsgi.py · Entry point: application
#    Install requirements into the app virtualenv, then place miniapp/dist/ at its exact path
#    (step 2's build already produced it; dist/ must include tinyasr/ from step 3)

# 5. Permissions & disk
chmod 600 .env && chmod 700 data && df -h "$HOME"

# 6. Restart the Python App (cPanel → Restart) after every code/dependency/.env/frontend change
```

**Proxy configuration required (documented, not implemented in the app):**
- HTTPS termination with `X-Forwarded-Proto: https` (so cookies get `Secure`);
- `Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy: require-corp` (or `credentialless`) on the app **and** the asset origin for multi-threaded WASM;
- `Accept-Ranges: bytes` on asset responses (today the WSGI app cannot honour `Range` — finding 5);
- **Until finding 3 is fixed, `/tinyasr/*` will 404 through Passenger** — transcription cannot ship.

**Do NOT start the Telegram bot from Passenger.** The bot (optional, separate) uses the
cron watchdog `scripts/ensure_running.py` once per minute with the absolute
interpreter path. `web_wsgi`/`passenger_wsgi` never launch it.

### Remaining production blockers (priority order)

1. **Booklet jobs API + durable worker** — without it the core generation journey (steps 12–15) does not exist on the web (honestly documented, but it is the largest functional gap).
2. **TinyASR static serving 404** (`.gz`/`.wasm` allowlist) + `Range`/`Accept-Ranges` support — otherwise steps 7–9 are impossible in production.
3. **`ADMIN_IDS` parser drops negative web ids** — web admin/Explore moderation unreachable.
4. **Production `OtpSender`** — e-mail verification/recovery return 503 until a provider is integrated.
5. **Display-name wipe** (`ensure_user(user_id, "")`) — user-visible data loss on every dashboard load.
6. **Banned-user enforcement** on web API (server-side).
7. **Real-browser TinyASR validation** (OPFS/AudioWorklet/threading/memory on target devices) — feature is not yet claimable production-ready.
8. **Broken `concurrency_bench`** and stale docs (README/DEPLOYMENT/passenger docstring) — fix before relying on them operationally.
9. **npm dev-dependency majors** (vitest 5 / vite 8) — schedule; not shipped to users.
10. **No PWA, no web payments, no blog authoring** — acknowledged scope gaps.

---

*All commands above were executed in this checkout; test data lived outside the
repository (`/home/user/gamas-e2e`), and `git status` reports a clean working tree.*
