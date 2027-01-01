# Gamas Full-Stack Code Audit & SOLID Remediation Plan

Audit date: 2027-01-01 (against `HEAD` `a0b6faa`, PR #56).
Scope: Backend (`gamas/`, `scripts/`, WSGI), Frontend (`web/src/`, `web/public/`, CSS, `package.json`), Database (`migrations/`, `gamas/persistence/`, `gamas/db_*.py`), Security, PWA, and CI/Quality Gates.

This document is structured as an executable engineering backlog for an AI coding agent. Work through items in priority order (`P0` -> `P1` -> `P2` -> `P3`). Keep each task in an isolated commit or PR and run the listed verification commands before moving to the next item.

---

## Executive Summary

| Domain | P0 Critical | P1 High | P2 Medium | P3 Low |
| --- | ---: | ---: | ---: | ---: |
| Frontend & PWA Bugs | 2 | 2 | 0 | 0 |
| Backend Bugs & Security | 0 | 2 | 0 | 0 |
| Database & Persistence | 0 | 2 | 3 | 0 |
| Backend SOLID & Code Quality | 0 | 2 | 3 | 0 |
| Frontend SOLID & Bundle Quality | 0 | 1 | 3 | 1 |
| **Total** | **2** | **9** | **9** | **1** |

---

## 1. Critical & High Functional Bugs

### `BUG-01` [P0 Critical] — `/checkout` Is a Disconnected Mock Wired to Live `/pricing` CTAs
- **Locations**:
  - `web/src/components/ui/ink-orbit-pricing.tsx:208` (`ctaTo: "/checkout?plan=..."`)
  - `web/src/app/WebApp.tsx:205` (`<Route path="/checkout" element={<CheckoutPage />} />`)
  - `web/src/pages/CheckoutPage.tsx:109-154`
- **Problem**:
  1. Clicking any pricing CTA on `/pricing` sends real users to `/checkout`.
  2. `CheckoutPage.tsx:124-154` (`handleSubmit`) never calls any backend payment endpoint. It runs `window.setTimeout(..., 600)` and shows a fake confirmation toast ("رسید واریز ثبت شد" or "در حال اتصال به درگاه امن") without creating an order, redirecting to a payment gateway, or uploading a card-to-card receipt.
  3. `CheckoutPage.tsx:115-120` hardcodes client-side promo codes (`GAMAS10`, `STUDENT10`) with a 10% discount that does not exist in the server-priced billing backend (`docs/BILLING.md`).
  4. `/checkout` is mounted outside `<RequireAuth>`, allowing unauthenticated visitors to submit fake payment forms.
- **Remediation**:
  1. Wrap `/checkout` in `<RequireAuth>` (or redirect pricing CTAs directly to `/app/wallet?plan=...` if `WalletPage` + `CardToCardPayment` is the canonical checkout surface).
  2. If keeping `/checkout`, remove `FALLBACK_PLANS` hardcoding where possible, remove the fake `GAMAS10`/`STUDENT10` client discount, and wire `handleSubmit` to the real backend checkout and card-to-card API methods in `web/src/services/api.ts`.
  3. Add Vitest integration tests covering both gateway redirect and card-to-card submission errors and success states.
- **Verification**:
  - `cd web && npx vitest run src/test/card_to_card.test.tsx` (plus new `checkout.test.tsx`)
  - Verify `CheckoutPage.tsx` contains zero `setTimeout` mocks and zero hardcoded promo codes.

### `BUG-02` [P0 Critical] — PWA Service Worker Does Not Precache `/theme-init.js`
- **Locations**:
  - `web/index.html:7` (`<script src="/theme-init.js"></script>`)
  - `web/public/sw.js:35` (`SHELL_FALLBACK_URLS = ["/", "/index.html"]`)
  - `web/scripts/build-sw.mjs`
- **Problem**:
  - `index.html` loads `/theme-init.js` as a render-blocking script before first paint, but neither `sw.js` nor `build-sw.mjs` includes `/theme-init.js` in the precached shell list. When launched offline, `/theme-init.js` fails to load from Cache Storage.
- **Remediation**:
  1. Add `"/theme-init.js"` to the precached shell URLs in `web/public/sw.js` and verify `web/scripts/build-sw.mjs` includes it in the build hash calculation.
  2. Add a service-worker unit test asserting `/theme-init.js` is cached on `install`.
- **Verification**:
  - `cd web && npm run build && npx vitest run`

### `BUG-03` [P1 High] — Suppressed `react-hooks/exhaustive-deps` Across Polling & Data-Fetching Views
- **Locations**:
  - `web/src/features/library/LibraryTab.tsx:241, 509`
  - `web/src/features/media/MediaPage.tsx:200, 495`
  - `web/src/features/review/ReviewTab.tsx:360`
  - `web/src/pages/app/WalletPage.tsx:169`
  - `web/src/features/editor/SectionEditor.tsx:77`
  - `web/src/lib/useAsync.ts:145`
  - `web/src/pwa/useInstallPrompt.ts:86`
- **Problem**:
  - Nine `eslint-disable-next-line react-hooks/exhaustive-deps` suppressions hide missing hook dependencies in components that run timers, polling loops, and async fetches. This creates stale-closure bugs when filters, `packId`, or auth state change mid-flight.
- **Remediation**:
  - Stabilize callbacks with `useCallback` or ref-backed latest-callback wrappers, ensure every async `useEffect` passes an `AbortController` signal and aborts on cleanup, and remove the `eslint-disable` comments.
- **Verification**:
  - `cd web && npx eslint src/` returns 0 warnings/errors and `grep -rn "react-hooks/exhaustive-deps" web/src/` returns 0 matches.

### `BUG-04` [P1 High] — Uncleaned Event Listeners & Silent Empty `catch` Blocks in Frontend
- **Locations**:
  - Listeners without teardown: `web/src/pwa/register.ts:44, 54, 80`, `web/src/tinyasr/runtimeManager.ts:48`
  - Empty `catch {}` blocks: `web/src/components/ui/animated-theme-toggler.tsx:24, 107`, `web/src/features/tinyasr/TinyAsrTranscribePage.tsx:149`, `web/src/lib/navigation.ts:13`
- **Problem**:
  - `register.ts` attaches `statechange`, `updatefound`, and `controllerchange` listeners without a cleanup/idempotency guard if `registerServiceWorker()` is called more than once (e.g., HMR or tests).
  - Empty `catch` blocks silently discard `localStorage`, audio, or URL-parsing failures without fallback logging or typed error handling.
- **Remediation**:
  - Guard `register.ts` registration with a module-level idempotency flag and return a teardown function.
  - Replace empty `catch {}` blocks with explicit narrow handling or structured fallback comments explaining why the error is expected (e.g., `QuotaExceededError` / private browsing).
- **Verification**:
  - `cd web && npx vitest run && npx tsc -b`

### `BUG-05` [P1 High] — Silent Broad `except Exception: pass/continue` in Backend Media & File I/O
- **Locations**:
  - `gamas/media_worker.py:140, 257, 363, 433, 455`
  - `gamas/fileio.py:38, 59, 64`
  - `gamas/media.py:189, 195`
  - `gamas/document/qa.py:300`
  - `gamas/jobs_report.py:82`
- **Problem**:
  - Twelve blocks catch bare `Exception` and execute only `pass` or `continue` with no logging, masking codec failures, filesystem permission errors, and corrupted media metadata during production debugging.
- **Remediation**:
  - Narrow each `except` clause to the specific expected exceptions (e.g., `(OSError, ValueError, av.AVError)`) and emit a `logger.debug(...)` or `logger.warning(...)` entry with context.
- **Verification**:
  - `pytest tests/` passes and AST check for silent `except Exception: pass/continue` drops to 0.

### `SEC-01` [P1 High] — Upstream Dependency Advisories Expiring `2027-01-31`
- **Locations**:
  - `docs/quality/pip-audit-ignore.txt`
  - `gamas/llm/_json.py`
- **Problem**:
  - Five known vulnerabilities are currently ignored until `2027-01-31`: `PYSEC-2026-4403`, `PYSEC-2026-4404`, `PYSEC-2026-4405`, `PYSEC-2026-4406` (`orjson 3.13.0`, used to parse LLM responses partly influenced by user text) and `CVE-2026-137940` (`Pillow 13.0.0`).
- **Remediation**:
  - Check PyPI for patched `orjson` and `Pillow` releases before `2027-01-31`. If `orjson` remains unpatched, switch `gamas/llm/_json.py` parsing of external provider responses to Python's stdlib `json` (safe from `orjson` heap-overflow/hash-collision advisories) and remove the `orjson` dependency or constrain its surface.
- **Verification**:
  - `python3 -m scripts.pip_audit_gate` exits 0 with reduced or empty ignore list.

---

## 2. Database & Persistence Issues

### `DB-01` [P1 High] — Missing Indexes on Foreign Key Columns
- **Locations**:
  - `migrations/v3/001_baseline.sql` (`holds.submission_id`)
  - `migrations/v3/004_credit_allocations.sql` (`debit_allocations.debit_id`, `hold_allocations.submission_id`)
  - `migrations/v3/015_learning_charge_recovery.sql` (`learning_charges.debit_id`)
  - `migrations/v3/026_gamas2_studio.sql` (`speaker_names.submission_id`, `submission_artifacts.submission_id`)
  - Plus legacy v2 tables (`payment_requests.plan_id`, `entitlements.plan_id`, `entitlements.payment_id`, `usage_reservations.submission_id`, `usage_ledger.reservation_id`).
- **Problem**:
  - Audit identified 47 FK column declarations without a leading index. In SQLite, unindexed foreign keys cause full table scans on `DELETE`/`UPDATE` cascade checks and on joins by `submission_id` or `debit_id` as tables grow.
- **Remediation**:
  - Audit active v3 tables via `EXPLAIN QUERY PLAN` on billing, studio, and job-cleanup queries, then add a new idempotent migration (`migrations/v3/066_fk_indexes.sql`) creating `CREATE INDEX IF NOT EXISTS` for every active unindexed FK column.
- **Verification**:
  - `pytest tests/test_migrations*.py` passes on both fresh and migrated databases.

### `DB-02` [P1 High] — Direct SQLite Connections & Dialect Leakage Outside `gamas/persistence/`
- **Locations**:
  - Direct SQLite outside DB layer: `gamas/llm_quota.py:55-71`, `gamas/web/limiters.py:154-194`
  - SQLite-specific SQL (`INSERT OR IGNORE`, `PRAGMA`) outside dialect adapters: `gamas/db_core.py` (15 occurrences), `gamas/db_reporting.py` (9), `gamas/db_library.py` (7), `gamas/db_users.py` (3), `gamas/db_referrals.py` (2)
- **Problem**:
  - Violates the persistence boundary documented in `docs/DB_LAYER.md`. Hardcoded `INSERT OR IGNORE` and `PRAGMA table_info(...)` break PostgreSQL dialect portability and prevent centralized connection/locking policies.
- **Remediation**:
  1. Replace `INSERT OR IGNORE` with standard SQL `INSERT INTO ... ON CONFLICT DO NOTHING` (supported by both SQLite 3.24+ and PostgreSQL).
  2. Route `PRAGMA` introspection calls (`db_library.py:105`) through `gamas/persistence/dialect.py`.
  3. Extract a shared `QuotaStore` / `RateLimitStore` interface for `llm_quota.py` and `limiters.py` so SQLite stays behind a swappable adapter (DIP).
- **Verification**:
  - `pytest tests/` (including dialect conformance suite from PR #53) passes.

### `DB-03` [P2 Medium] — Incomplete Canonical Identity Cutover (`telegram_id` Ubiquitous)
- **Locations**:
  - 75 `telegram_id` references across `gamas/`; 0 `internal_user_id` / `canonical_user_id` references in application services.
- **Problem**:
  - Although Telegram runtime was removed and `052_canonical_ownership_bridge.sql` added `internal_users.id`, business repositories and routes still key ownership on `users.telegram_id` (using synthetic negative IDs for web accounts). This creates cognitive load and risk of ID-collision bugs.
- **Remediation**:
  - Follow the staged cutover plan in `docs/IDENTITY_CUTOVER.md`: introduce a `UserPrincipal` value object in `gamas/web/context.py` carrying `internal_user_id` alongside `legacy_user_id`, then migrate repositories one domain at a time.
- **Verification**:
  - Reconciliation script reports 0 orphaned canonical mappings; auth & ownership tests pass.

### `DB-04` [P2 Medium] — `SELECT *` Queries in `gamas/db_support.py`
- **Locations**:
  - `gamas/db_support.py:169, 179, 204, 276`
- **Problem**:
  - Every other repository uses explicit column lists (`_JOB_COLUMNS`, `_SECTION_COLUMNS`), while `db_support.py` still uses `SELECT *`, coupling row mapping to physical column order and pulling unnecessary columns.
- **Remediation**:
  - Define `_TICKET_COLUMNS` and `_MESSAGE_COLUMNS` constants in `gamas/db_support.py` and replace all four `SELECT *` queries.
- **Verification**:
  - `pytest tests/` passes and `grep -rn "SELECT \*" gamas/` returns 0 matches.

### `DB-05` [P2 Medium] — Standardize Dynamic f-String SQL Construction
- **Locations**:
  - 97 f-string SQL statements across `gamas/db_blog.py`, `gamas/db_admin_views.py`, `gamas/db_billing.py`, `gamas/asr/db.py`, `gamas/db_editor.py`, `gamas/db_jobs_*.py`.
- **Problem**:
  - While current interpolations come from internal constants (`_FIELDS`, `where`, `sets`), mixing f-strings with SQL makes static security review noisy and invites accidental user-input interpolation during future edits.
- **Remediation**:
  - Introduce a tiny internal SQL fragment helper (e.g., `gamas/persistence/sql_builder.py`) that validates column/table names against explicit frozensets and enforces parameterized predicates.
- **Verification**:
  - Add a unit test verifying rejected unknown column/table names raise `ValueError`.

---

## 3. Backend SOLID & Code Quality Violations

### `SOLID-BE-01` [P1 High] — `class Database` God Facade Violates ISP & SRP
- **Locations**:
  - `gamas/db.py:120` (`class Database`: **205 methods**, **1,254 LOC**)
  - Coupled fat repositories: `LibraryRepository` (`gamas/db_library.py`, 45 methods, 970 LOC), `PaymentsRepository` (`gamas/db_payments.py`, 38 methods, 1,156 LOC), `BillingRepository` (`gamas/db_billing.py`, 36 methods, 1,077 LOC).
- **SOLID Violation**:
  - **ISP (Interface Segregation)**: Every HTTP route handler and service depends on the entire 205-method `Database` facade even when it only needs 2 methods.
  - **SRP (Single Responsibility)**: `PaymentsRepository` and `BillingRepository` combine gateway settlement, card-to-card review, ledger accounting, and reporting queries in single 1,100-line classes.
- **Remediation**:
  1. Define domain-scoped `typing.Protocol` interfaces (e.g., `AuthStore`, `BillingStore`, `PaymentReviewStore`, `BookletEditorStore`, `JobQueueStore`) in `gamas/persistence/protocols.py`.
  2. Inject the narrow protocol into `gamas/web/routes/*` and services instead of passing `db: Database`.
  3. Split `PaymentsRepository` into `GatewayPaymentsRepository` and `ManualPaymentReviewRepository`.
  4. Deprecate thin pass-through methods on `Database` once callers inject repositories directly.
- **Verification**:
  - `mypy` and `pytest tests/` pass; method count on `Database` decreases measurably per PR.

### `SOLID-BE-02` [P1 High] — 80 Grandfathered High-Complexity Functions (`CC` up to 61)
- **Locations** (top offenders from AST + `docs/quality/complexity-baseline.txt`):
  - `gamas/notes/_pipeline.py:74` — `_structure_piece()` (**CC=61**, 194 LOC)
  - `gamas/notes/_pipeline.py:384` — `_structure_booklet()` (**CC=55**, 263 LOC)
  - `gamas/document_model.py:818` — `issues()` (**CC=52**, 65 LOC)
  - `gamas/db_reporting.py:322` — `admin_report()` (**CC=46**, 250 LOC)
  - `gamas/review_sheet.py:475` — `parse_review_plan()` (**CC=45**, 160 LOC)
  - `gamas/booklet/models.py:831` — `to_markdown()` (**CC=41**, 85 LOC)
  - `gamas/notes/_sections.py:363` — `_section_prompt_metadata()` (**CC=40**, 122 LOC)
  - `gamas/presentations.py:1078` — `read_presentation()` (**CC=38**, 152 LOC)
  - `gamas/artifact_validation.py:265, 387` — `inspect_review_html()` (F-43), `validate_learning_html_artifact()` (E-39)
  - `gamas/media_worker.py:318` — `_transcode()` (**CC=35**, 184 LOC)
  - `gamas/db_jobs_admission.py:182` — `enqueue_with_submission()` (**CC=34/E-37**, 184 LOC)
- **SOLID Violation**:
  - **SRP & OCP**: Pipeline orchestration, validation rules, error recovery, and formatting are tangled in deeply nested conditional trees.
- **Remediation**:
  - Refactor functions with `CC >= 30` first: extract pure stage helpers and rule-table validators (e.g., list of validation rule callables in `document_model.py:issues()` and `artifact_validation.py`), then remove each refactored function from `docs/quality/complexity-baseline.txt`.
- **Verification**:
  - Run CI complexity gate (`python3 -m scripts.complexity_gate` / `ruff check`) and confirm `complexity-baseline.txt` shrinks with each PR.

### `SOLID-BE-03` [P2 Medium] — Oversized Monolithic Backend Modules (>1,000 LOC)
- **Locations**:
  - `gamas/notes_typst.py` (1,615 LOC), `gamas/presentations.py` (1,542 LOC), `gamas/job_worker.py` (1,276 LOC), `gamas/office.py` (1,269 LOC), `gamas/explore_bank.py` (1,249 LOC), `gamas/document_model.py` (1,156 LOC), `gamas/booklet/completeness.py` (1,154 LOC), `gamas/transcript.py` (1,137 LOC), `gamas/notes_pdf.py` (1,065 LOC), `gamas/job_service.py` (1,012 LOC).
  - Route handlers mixing HTTP parsing with business logic: `gamas/web/routes/editor.py` (781 LOC), `gamas/web/routes/auth.py` (477 LOC).
- **Remediation**:
  - Follow the pattern already used in `gamas/docx_export/` and `gamas/booklet/verification/`: split `notes_typst.py`, `presentations.py`, and `job_worker.py` into focused sub-packages (`_render.py`, `_extract.py`, `_audio.py`, `_lease.py`, `_dispatch.py`) and move domain rules out of `routes/editor.py` into a service layer.
- **Verification**:
  - Existing unit and integration tests pass without changing public imports (`__all__` re-exports preserved).

### `SOLID-BE-04` [P2 Medium] — Finish Splitting `gamas/config.py` & Abstract `payment_gateway.py` (OCP/DIP)
- **Locations**:
  - `gamas/config.py` (1,019 LOC)
  - `gamas/payment_gateway.py` (1,029 LOC)
- **SOLID Violation**:
  - **OCP (Open/Closed) & DIP (Dependency Inversion)**: `config.py` acts as a global grab-bag despite `gamas/settings/` already existing; `payment_gateway.py` couples provider-specific HTTP/signature logic in one large module.
- **Remediation**:
  1. Complete migrating domain settings from `gamas/config.py` into `gamas/settings/` dataclasses, keeping `config.py` as a thin compatibility facade.
  2. Define a `PaymentGatewayAdapter` Protocol in `gamas/payments/base.py` and move each gateway implementation into its own adapter module registered via a factory dict.
- **Verification**:
  - `pytest tests/test_config*.py tests/test_payment*.py` passes.

### `SOLID-BE-05` [P2 Medium] — Partial `mypy` Coverage Skips Untyped Function Bodies
- **Locations**:
  - `pyproject.toml:125-145`
- **Problem**:
  - Global `mypy` config skips checking bodies of functions without annotations; strict overrides cover only a subset of packages.
- **Remediation**:
  - Incrementally add `[[tool.mypy.overrides]]` with `disallow_untyped_defs = true` and `check_untyped_defs = true` for `gamas.web.*`, `gamas.persistence.*`, and `gamas.booklet.*`.
- **Verification**:
  - `mypy gamas` exits 0.

---

## 4. Frontend SOLID, Architecture & Bundle Quality

### `SOLID-FE-01` [P1 High] — God Components Mixing API Orchestration, Polling, Form State & JSX
- **Locations**:
  - `web/src/features/library/LibraryTab.tsx` (677 LOC, 17 `useState`, 3 `useEffect`, 5 API calls)
  - `web/src/features/media/MediaPage.tsx` (565 LOC, 15 `useState`, 5 `useEffect`, 7 API calls)
  - `web/src/pages/auth/AuthPages.tsx` (514 LOC, 19 `useState`, 3 pages combined in one file)
  - `web/src/features/tinyasr/TinyAsrTranscribePage.tsx` (503 LOC, 15 `useState`, 3 `useEffect`)
  - `web/src/features/studio/BookletStudio.tsx` (486 LOC, 13 `useState`, 11 API calls)
  - `web/src/pages/app/WalletPage.tsx` (572 LOC, 8 `useState`, 4 API calls)
  - `web/src/features/review/ReviewTab.tsx` (468 LOC, 9 `useState`, 3 `useEffect`, 4 API calls)
- **SOLID Violation**:
  - **SRP**: Single React components manage network lifecycles, polling intervals, optimistic state, validation, and complex RTL UI rendering.
  - **DIP**: Components directly import concrete `api` singleton methods, making unit testing require full module mocking.
- **Remediation**:
  1. Split `AuthPages.tsx` into `LoginPage.tsx`, `RegisterPage.tsx`, and `RecoveryPage.tsx`.
  2. Extract domain hooks (`useLibraryFeed`, `useMediaIngestion`, `useBookletStudio`, `useWalletState`) encapsulating `useReducer` state machines and `AbortController`-aware API calls.
  3. Keep presentational subcomponents pure and prop-driven.
- **Verification**:
  - `cd web && npx tsc -b && npx vitest run`

### `SOLID-FE-02` [P2 Medium] — Monolithic `services/contracts.ts` (1,139 LOC) & `services/api.ts` (539 LOC)
- **Locations**:
  - `web/src/services/contracts.ts` (1,139 LOC)
  - `web/src/services/api.ts` (539 LOC)
- **SOLID Violation**:
  - **ISP**: Every feature module depends on a single global wire-type file and single API namespace.
- **Remediation**:
  - Split into domain modules (`services/contracts/{auth,booklets,billing,media,admin,explore}.ts` and matching `services/api/*.ts`), re-exporting everything from `services/contracts.ts` and `services/api.ts` so imports remain backward-compatible during migration.
- **Verification**:
  - `cd web && npx tsc -b && npx eslint src/`

### `SOLID-FE-03` [P2 Medium] — 8,564 Lines of Overlapping CSS & Legacy Warm-Paper Remnants
- **Locations**:
  - `web/src/styles/website.css` (2,509 LOC), `web/src/styles/app.css` (2,174 LOC), `web/src/styles/hero-obsidian.css` (1,287 LOC), `web/src/index.css` (1,241 LOC), `web/src/pages/checkout.css` (719 LOC), `web/src/pages/maintenance.css` (321 LOC), `web/src/pages/not-found.css` (313 LOC).
- **Problem**:
  - Rapid UI iterations (PR #54 and PR #56) layered new stylesheets (`hero-obsidian.css`, page CSS files) on top of older Warm-Paper rules in `website.css` and `app.css` (including stale comments like `Warm-Paper Glassmorphism` in `index.css:65`).
- **Remediation**:
  - Audit unused selectors with PurgeCSS/coverage tooling, remove superseded Warm-Paper rules, and keep all design tokens exclusively in `web/src/index.css`.
- **Verification**:
  - `cd web && npx vitest run src/test/design_lint.test.ts src/test/palette_contrast.test.ts && npm run build`

### `SOLID-FE-04` [P2 Medium] — Dead Components & Unused Marketing WebP Assets
- **Locations**:
  - Unused components: `web/src/components/loader-one-demo.tsx`, `web/src/components/ui/focus-cards.tsx`
  - Unused marketing `.webp` assets: `web/src/assets/marketing/hero-editorial-bg.webp`, `web/src/assets/marketing/hero-glass-sculpture.webp`, `web/src/assets/marketing/soraya-quote-source.webp`
- **Remediation**:
  - Delete unused demo/orphan components and unreferenced `.webp` files (and update `web/src/assets/ASSETS.md` accordingly), or wire them if intentionally planned.
- **Verification**:
  - `cd web && npx tsc -b && npm run build`

### `SOLID-FE-05` [P3 Low] — Three Overlapping Graphics/Animation Libraries in `web/package.json`
- **Locations**:
  - `web/package.json`: `three` (`^0.188.0`), `gsap` (`^3.15.1`), `motion` (`^15.1.0`)
  - Large custom visual components: `GradientASCII.tsx` (873 LOC), `LiquidDrag.tsx` (814 LOC), `gamasHeroScene.ts` (568 LOC)
- **Problem**:
  - Shipping both `gsap` and `motion` alongside `three` inflates bundle size and fragments animation conventions across components.
- **Remediation**:
  1. Verify via Vite bundle visualizer (`rollup-plugin-visualizer`) that `three`, `gsap`, `GradientASCII`, and `LiquidDrag` are strictly code-split into public-only lazy chunks and never loaded on `/app/*` or `/admin/*`.
  2. Standardize UI transitions on one library (`motion` or CSS transitions) and phase out the duplicate library where feasible.
- **Verification**:
  - `cd web && npm run build` and inspect `dist/assets/` chunk sizes.

---

## 5. Execution Order for the AI Remediation Agent

1. **Sprint 1 (P0 Production Safety)**: `BUG-01` (Checkout real wiring or redirect), `BUG-02` (Precache `/theme-init.js`).
2. **Sprint 2 (P1 Reliability & Data Safety)**: `BUG-03`, `BUG-04`, `BUG-05`, `SEC-01`, `DB-01`, `DB-02`.
3. **Sprint 3 (P1 SOLID Core Refactors)**: `SOLID-BE-01` (narrow DB protocols), `SOLID-BE-02` (top 15 high-CC functions), `SOLID-FE-01` (split god components & `AuthPages`).
4. **Sprint 4 (P2/P3 Hygiene & Long-Term Maintainability)**: `DB-03`, `DB-04`, `DB-05`, `SOLID-BE-03`, `SOLID-BE-04`, `SOLID-BE-05`, `SOLID-FE-02`, `SOLID-FE-03`, `SOLID-FE-04`, `SOLID-FE-05`.
