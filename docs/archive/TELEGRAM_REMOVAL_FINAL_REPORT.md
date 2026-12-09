# Telegram-to-Web migration: historical audit report

> **Historical snapshot (2026-12-08, earlier branch/worktree). Superseded by
> subsequent repository changes and tests.** The recorded inventory, paths,
> status, and test results are not current. Preserve for audit history only;
> use the current [Architecture](../../ARCHITECTURE.md), [Deployment](../../docs/DEPLOYMENT.md),
> and [Testing](../../docs/TESTING.md) documents for present behavior.

**Audit status at the time: INCOMPLETE — NOT A PRODUCTION SIGN-OFF.** This report records repository evidence and executed checks. The requested exhaustive semantic classification and production data/deployment verification remain outstanding; failures and unknowns are deliberately not marked passed.

**Repository/branch:** `AmiraliGhamkhar/gamas-webapp`, branch `arena/65141a7f-gamas-webapp`, based on `87e43e15fa0721e066c1ba75514464753fe16ec8`.
**Evidence date:** 2026-12-08 UTC. Worktree contains extensive ongoing migration changes; this report does not imply they are committed, deployed, or applied to production.

## Executive finding

- The visible Telegram bot entry point, launcher, bot handlers, Telegram authentication/transfer modules and systemd bot unit are deleted from this worktree. `requirements.txt`/project configuration no longer include Telethon/cryptg; web startup and the job worker are separate entry points. The remaining job worker is intended for durable booklet generation, not Telegram processing.
- Web sessions, cookie/CSRF authorization, user-facing API and browser-local TinyASR remain. `job_service.register_default_handlers()` registers `text_booklet`; `media_transcription` is explicitly rejected by the job API/repository/worker. The retained `gamas_bot.stt` provider implementation is still code in the repository; the audit found no call site to `transcribe()` in the narrow search beyond its definition, but a complete dynamic proof that no route/plugin can invoke it has not been completed. `media_worker` remains for local file conversion/extraction and is not itself an STT job queue.
- A real web booklet journey test passed (registration/session → enqueue → worker → private PDF/DOCX library/download), including duplicate submission, cancellation, queue-capacity behavior and cross-account visibility checks. Selected backend security suites also passed. However important existing queue and production-readiness test modules fail during collection because they import deleted Telegram bot modules or removed API test helpers. Full backend pytest is not green.
- No production database, deployed host, secrets, external provider, or browser/device environment was accessed. Migration 052 adds nullable canonical-owner bridges; it does **not** establish completed canonical identity cutover. No live before/after integrity conclusion can be made for users, balances/ledger, payments, library/artifacts, quizzes, referrals, or administrative records.
- Repository scan counted 834 matching lines in 169 tracked files (regex and method below). This is a locator inventory, not proof that every occurrence has been individually adjudicated. Many are historical identity/schema terminology and stale tests/docs; the source tree still has active SQL/schema column names such as `users.telegram_id` that preserve the legacy ownership key. Zero matches is neither the objective nor the current result.

## Scope and remaining-match classification

Scanner: `git ls-files` text contents, case-insensitive regex `telegram|telethon|cryptg|initdata|webappdata|bot.?token|api.?id|api.?hash`; binary/unreadable files excluded. Result: **594 tracked paths examined, 169 paths / 834 matching lines**. Approximate extension totals: Python 564, Markdown 177, SQL 84, YAML 6, JSON 2, TOML 1. The scanner intentionally overmatches names/comments and does not establish runtime reachability.

Classification by repository role (the per-path inventory is below):

1. **CI guard/diagnostic (1 file, 6 lines):** `.github/workflows/tests.yml` contains forbidden-package checks and success/error messages. This is intentional evidence/guard code, not a Telegram dependency.
2. **Docs, historical reports, and archive (36 files, 179 lines):** descriptions of the former transport, old audits, migration history, and a few currently maintained web/operations docs. Historical material should remain identified as historical; outdated operational links/claims still need a line-by-line accuracy pass. No current Telegram login/action has been confirmed from these text matches alone.
3. **Application code (27 files, 143 lines):** mostly the legacy ownership key (`telegram_id`), tables/columns and queries used by web ownership/billing/referrals/admin/library, persisted Telegram message IDs, migration compatibility, and comments/docsstrings referring to old message-size/client behavior. These are data-compatibility or dead/commentary references, **not evidence of active Telegram client authentication or transport**. They remain consequential: ownership is still keyed through the legacy field in application queries, so canonical cutover is pending. Individual comments and references have not all been reviewed yet.
4. **Historical migrations (33 files, 84 lines):** immutable v2/v3 schemas and historical ownership/account migration references, including the new 052 bridge. Retain for replay/audit; not a runtime Telegram client. 052's nullable canonical columns/triggers are transitional and do not prove live rows are complete or cut over.
5. **Tests (67 files, 403 lines):** legacy fixtures, test names and assertions, auth-init-data tests, old bot imports and migration/identity expectations. Many are stale/uncollectable after removal. These are not runtime features, but the collection failures are release blockers until tests are ported or otherwise validly retired without weakening coverage.
6. **Scripts (4 files, 18 lines):** import-v2, administrative/report benchmarks and smoke tooling mention historical IDs or transport scope. Must be considered migration/maintenance tools, not automatically live dependencies.
7. **Metadata/config (1 file, 1 line):** `pyproject.toml` explanatory comment. No active credential setting found in the checked web settings path; no independent secret-store/deployment inventory was available.

The path inventory below classifies matches by location only. It is **not** the required completed per-occurrence semantic review. Match counts are occurrences of matching lines per file, not counts of individual symbols. Search of untracked files is not included in this count.

## Runtime/dependency/routes/deployment findings

- Deleted tracked paths in this worktree include `gamas_bot/bot.py`, bot handler modules, `gamas_bot/telegram_auth.py`, `telegram_transfer.py`, `telegram_text.py`, `gamas_bot/launcher.py`, `gamas_bot/__main__.py`, legacy in-memory `gamas_bot/jobs.py`, `scripts/ensure_running.py`, and `deploy/gamas-bot.service`. No replacement Telegram process appears in the reviewed service definition; `deploy/gamas-job-worker.service` launches `python -m gamas_bot.job_worker --sync-plans`.
- Dependency/config review previously removed `Telethon`/`cryptg` and Telegram credentials from active settings. CI includes negative import/dependency checks. A full clean wheel install from CI was **not run in this audit turn**; historical evidence of package sync/build checks is not equivalent to a production install.
- Web authentication is cookie/session-based; CSRF token pairing is enforced for writes. Telegram init-data auth and bot routes were removed from the current entry point. Historical references remain in test modules/docs and should not be confused with reachable routes. A complete current route-table crawl plus deployment ingress verification remains outstanding.
- `gamas_bot.job_service.ALL_JOB_TYPES` contains only `text_booklet`; `register_default_handlers` registers `text_booklet`; submission and storage reject `media_transcription`. This is a durable SQLite job queue for booklet processing. HTTP endpoints and in-browser Web Workers are not backend job queues. No active server-side STT queue was found; however the STT adapter remains importable and a full call-graph proof is still needed before asserting server-side STT is impossible.

## Booklet queue/artifact/API validation

Executed `tests/test_web_booklet_journey.py`, `tests/test_booklet_recovery.py`, `tests/test_booklet_service.py`, `tests/test_identity_reconciliation.py`, and `tests/test_receipt_files.py`: **37 passed**. The journey exercises authenticated admission and CSRF, server-side pricing/credit reservation, duplicate idempotency, worker completion, private PDF/DOCX artifacts, Library/status/download, cross-user denial, cancellation, queue capacity and retry admission. Recovery tests in `test_booklet_recovery.py` cover content/provider fallback, not process-crash queue recovery. Receipt tests cover file size/type/root/link handling and safe re-encoding.

**Not established by this run:** process termination/crash recovery, lease expiry/retry settlement, all idempotency races, real provider behavior, production artifact filesystem permissions/backup, or every credit/ledger transition. The comprehensive `tests/test_durable_job_queue.py` is currently uncollectable because it imports deleted `gamas_bot.bot` (and legacy job modules). `tests/test_production_readiness_regressions.py` is uncollectable because it imports removed `telegram_auth`; `tests/test_credit_integrity.py` expects `BOT_TOKEN` from a changed helper module. These are exact test blockers, not passes.

## TinyASR and source-media boundary

`docs/TINYASR.md` and `miniapp/src/tinyasr/*` describe local browser decoding, SHA-256 verified resumable download, IndexedDB/OPFS persistence and worker inference. The frontend suite historically passed 210 tests across 23 files, TypeScript and production build in an earlier validation run; model download/integrity/offline/recovery and service-worker behavior have unit coverage. **No model download against the pinned upstream, real browser inference, browser storage eviction/quota/private mode, microphone device, offline reload, or network-panel media-egress check was executed in this audit.** Do not treat docs or mocked browser APIs as proof of device behavior. The local source-media boundary is documented and tested in application logic, but needs a browser network capture to verify end-to-end that raw media is never posted. Booklet submission remains an explicit text submission.

## Database/migrations and identity integrity

- Migration 052 adds nullable `canonical_user_id` columns/indexes/triggers alongside legacy ownership columns. Automated test `tests/test_migration_schema.py` passed in the focused suite, and `tests/test_identity_reconciliation.py` passed its isolated SQLite mapping/backup checks. These are synthetic/local DB checks only.
- This is a bridge, not a cutover. Current app queries still use `users.telegram_id` and legacy IDs in joins; `docs/IDENTITY_CUTOVER.md` and `scripts/identity_reconciliation.py` are present, but the production reconciliation/backup/restore was not performed. No DB credential or production snapshot was available/used.
- Therefore no claim of preserved or reconciled production users, owners, balances, ledger, payments, library/artifacts, quizzes, referrals or admin records is supportable. Before cutover, obtain an authorized production backup, reconcile counts/owners/foreign keys and financial totals before/after, validate artifact references and rollback, and record an approved cutover plan.

## Security review (source-level, not penetration testing)

Observed in code/tests: opaque expiring server sessions; scrypt password/OTP hashes; CSRF double-submit bound to the session; auth rate limits/lockouts; RBAC checks; per-user job/library ownership checks; private asset resolution and `private, no-store` attachment downloads; 1 MiB JSON size ceiling for job submission; receipt file allowlist/size/root validation; worker service uses a dedicated account, `UMask=0077`, systemd sandboxing. Selected auth/admin/payment/API tests passed below.

Cautions: app-level common headers include `X-Content-Type-Options: nosniff`, `Referrer-Policy`, and a restrictive `Permissions-Policy`; no evidence here verifies production TLS/HSTS, CSP/frame policy, reverse proxy headers, secure cookie flags under deployed HTTPS, file-system ACLs, secret rotation, session revocation in production, or admin account recovery. Source code review is not a penetration test; body-size controls at API level do not bound reverse-proxy/request buffering. Re-run secret scanning against deployment systems and validate exact production configuration before sign-off.

## Executed validation and failures

| Command/check | Result |
|---|---|
| `.venv/bin/python -m pytest -q tests/test_config.py tests/test_config_consistency.py tests/test_logging_config.py tests/test_migration_schema.py tests/test_shared_transport_isolation.py tests/test_web_wsgi.py` | **115 passed, 203 subtests passed** (rerun after fixing stale logging assertion). |
| `.venv/bin/python -m pytest -q tests/test_web_auth.py tests/test_web_auth_hardening.py tests/test_web_admin.py tests/test_webapp_api.py` | **56 passed, 29 subtests passed**. |
| `.venv/bin/python -m pytest -q tests/test_web_booklet_journey.py tests/test_booklet_recovery.py tests/test_booklet_service.py tests/test_identity_reconciliation.py tests/test_receipt_files.py` | **37 passed**. |
| `.venv/bin/python -m pytest -q tests/test_durable_job_queue.py ... tests/test_credit_integrity.py` | **Collection failed**: `test_durable_job_queue.py` imports removed `gamas_bot.bot`; `test_credit_integrity.py` imports absent `BOT_TOKEN` from `tests.test_webapp_api`. No tests from that command ran. |
| `.venv/bin/python -m pytest -q tests/test_production_readiness_regressions.py` | **Collection failed**: imports removed `gamas_bot.telegram_auth`. No tests ran. |
| `.venv/bin/python -m pytest -q` (earlier broad run) | **Collection failed, 52 errors** including stale deleted bot/text/jobs imports. No full pytest completion. |
| `.venv/bin/python -m unittest discover -s tests -q` (earlier) | **1,141 tests; 8 failures, 57 errors**, and caused provider/network probes. Not repeated. |
| `git diff --check && .venv/bin/python -m compileall -q gamas_bot scripts` | **Passed** (no output, exit 0). |
| Frontend `npm ci && npm test && npx tsc -b && npm run build` (earlier) | **Passed historically**: 23 files / 210 tests, typecheck/build. npm reported **6 audit vulnerabilities** (3 moderate, 1 high, 2 critical). Not rerun after the latest backend-only test edit. |

None of the failed or unexecuted suites is reported as passed. No live migration, real service deployment, clean production wheel install, or browser/device test is claimed.

## Release blockers / required next actions

1. Repair/port stale backend tests so the durable queue, credit-integrity and production-readiness suites collect and run with meaningful assertions; investigate all 52 broad pytest collection errors and the previously observed unittest failures. Do not simply skip these tests or remove assertions.
2. Finish a line-by-line semantic classification of all 834 current tracked matches and scan untracked files, deleted-path references, lockfiles, release/deployment assets and route tables. Resolve active stale test/doc claims and any remaining runtime transport findings.
3. Execute queue-level crash/lease recovery, retry/terminal failure, idempotency race, cancellation and credit settlement tests after repairing collection failures. Confirm worker recovery at process restart in an isolated temporary database.
4. Run TinyASR checks in a supported browser: pinned model download/hash/corruption recovery, reload/offline after install, quota/eviction paths, microphone permissions, and network capture proving raw media never leaves device.
5. Complete an approved production DB before/after reconciliation and rollback rehearsal across every requested entity class. Keep legacy key until the migration owner approves canonical identity cutover.
6. Inspect deployment secrets, reverse-proxy/TLS/security headers, cookie settings, private artifact ACLs, backups, systemd service activation and actual enabled services on target host. No deployment or live-data claims until evidenced.
7. Re-run frontend audit/build, full maintainable backend suite, migration replay/integrity suite, clean installation check and web-without-Telegram-credentials startup after fixes; record exact output and npm vulnerability remediation/acceptance.

## Worktree change inventory

Status is captured as observed in this audit worktree; `M` modified tracked path, `D` deleted tracked path, `??` newly added untracked path. This is not a claim these changes have been deployed.

### Modified (91)

- `.env.example`
- `.github/workflows/tests.yml`
- `AGENTS.md`
- `API_CONTRACT.md`
- `ARCHITECTURE.md`
- `E2E_VALIDATION_REPORT.md`
- `PRODUCTION_READINESS_REPORT.md`
- `README.md`
- `VALIDATION_REPORT.md`
- `deploy/gamas-job-worker.service`
- `docs/ADMIN.md`
- `docs/BILLING.md`
- `docs/BOOKLET_PIPELINE.md`
- `docs/CONFIGURATION.md`
- `docs/DEPLOYMENT.md`
- `docs/DEVELOPMENT.md`
- `docs/FEATURES.md`
- `docs/IDENTITY_TRANSITION.md`
- `docs/OPERATIONS.md`
- `docs/PROVIDERS.md`
- `docs/PWA.md`
- `docs/README.md`
- `docs/SECURITY.md`
- `docs/TESTING.md`
- `docs/TROUBLESHOOTING.md`
- `docs/WEB_BOOKLET_VERIFICATION.md`
- `docs/WEB_INTEGRATION_STATUS.md`
- `docs/WEB_MIGRATION_AUDIT.md`
- `docs/archive/AUDIT_PHASE_8_ROLLOUT.md`
- `gamas_bot/__init__.py`
- `gamas_bot/artifacts.py`
- `gamas_bot/booklet/fallback.py`
- `gamas_bot/config.py`
- `gamas_bot/cpu_pool.py`
- `gamas_bot/db_jobs.py`
- `gamas_bot/doc_extract.py`
- `gamas_bot/document/components.py`
- `gamas_bot/fileio.py`
- `gamas_bot/instance_lock.py`
- `gamas_bot/job_service.py`
- `gamas_bot/job_worker.py`
- `gamas_bot/learning.py`
- `gamas_bot/logging_config.py`
- `gamas_bot/maintenance.py`
- `gamas_bot/media_worker.py`
- `gamas_bot/presentations.py`
- `gamas_bot/protocols.py`
- `gamas_bot/web_auth.py`
- `gamas_bot/webapp_api.py`
- `miniapp/public/sw.js`
- `miniapp/src/auth/AuthContext.tsx`
- `miniapp/src/features/explore/SourcePanel.tsx`
- `miniapp/src/features/review/ReviewTab.tsx`
- `miniapp/src/lib/share.ts`
- `miniapp/src/pages/admin/AdminPaymentsPage.tsx`
- `miniapp/src/pages/admin/AdminReportsPage.tsx`
- `miniapp/src/pages/admin/AdminUsersPage.tsx`
- `miniapp/src/pages/app/AppLayout.tsx`
- `miniapp/src/pages/app/ProfilePage.tsx`
- `miniapp/src/pages/app/ReferralsPage.tsx`
- `miniapp/src/pages/app/RewardsPage.tsx`
- `miniapp/src/pages/app/WalletPage.tsx`
- `miniapp/src/pages/auth/AuthPages.tsx`
- `miniapp/src/services/api.ts`
- `miniapp/src/services/contracts.ts`
- `miniapp/src/test/apiClient.test.ts`
- `miniapp/src/test/app.test.tsx`
- `miniapp/src/test/auth.test.tsx`
- `miniapp/src/test/booklet_jobs.test.tsx`
- `miniapp/src/test/explore_feed.test.tsx`
- `miniapp/src/test/production_readiness.test.tsx`
- `miniapp/src/test/pwa_service_worker.test.ts`
- `miniapp/src/test/redeem.test.tsx`
- `miniapp/src/test/wallet_checkout.test.tsx`
- `miniapp/src/test/website.test.tsx`
- `passenger_wsgi.py`
- `pyproject.toml`
- `requirements.txt`
- `scripts/cpanel_preflight.py`
- `scripts/sync_requirements.py`
- `tests/support.py`
- `tests/test_config.py`
- `tests/test_config_consistency.py`
- `tests/test_cpanel_preflight.py`
- `tests/test_logging_config.py`
- `tests/test_migration_schema.py`
- `tests/test_shared_transport_isolation.py`
- `tests/test_web_auth.py`
- `tests/test_web_wsgi.py`
- `tests/test_webapp_api.py`
- `web_wsgi.py`

### Deleted (27)

- `deploy/gamas-bot.service`
- `gamas_bot/__main__.py`
- `gamas_bot/bot.py`
- `gamas_bot/bot_admin.py`
- `gamas_bot/bot_deps.py`
- `gamas_bot/bot_documents.py`
- `gamas_bot/bot_jobs.py`
- `gamas_bot/bot_learning.py`
- `gamas_bot/bot_referrals.py`
- `gamas_bot/bot_support.py`
- `gamas_bot/bot_ui.py`
- `gamas_bot/bot_wallet.py`
- `gamas_bot/conversation_state.py`
- `gamas_bot/gate_resume.py`
- `gamas_bot/intake.py`
- `gamas_bot/jobs.py`
- `gamas_bot/launcher.py`
- `gamas_bot/progress.py`
- `gamas_bot/routing.py`
- `gamas_bot/subscription.py`
- `gamas_bot/telegram_auth.py`
- `gamas_bot/telegram_text.py`
- `gamas_bot/telegram_transfer.py`
- `gamas_bot/texts.py`
- `scripts/concurrency_bench.py`
- `scripts/ensure_running.py`
- `tests/test_api_v1.py`

### Added (untracked) (7)

- `docs/IDENTITY_CUTOVER.md`
- `gamas_bot/receipt_files.py`
- `migrations/v3/052_canonical_ownership_bridge.sql`
- `scripts/identity_reconciliation.py`
- `tests/test_identity_reconciliation.py`
- `tests/test_receipt_files.py`
- `docs/TELEGRAM_REMOVAL_FINAL_REPORT.md` (this report; created after the original worktree snapshot)

## Remaining-match file inventory (classification by repository role)

### CI negative assertions/diagnostics — 1 files / 6 matching lines

`.github/workflows/tests.yml` (6)

### Current/archive documentation and historical reports — 36 files / 179 matching lines

`AGENTS.md` (2); `API_CONTRACT.md` (1); `ARCHITECTURE.md` (5); `DATABASE_DESIGN.md` (6); `E2E_VALIDATION_REPORT.md` (14); `PRODUCTION_READINESS_REPORT.md` (27); `README.md` (1); `VALIDATION_REPORT.md` (7); `docs/ADMIN.md` (1); `docs/BILLING.md` (2); `docs/BOOKLET_PIPELINE.md` (2); `docs/CHANGELOG.md` (5); `docs/CONFIGURATION.md` (3); `docs/DEPLOYMENT.md` (4); `docs/DEVELOPMENT.md` (3); `docs/IDENTITY_TRANSITION.md` (2); `docs/OPERATIONS.md` (1); `docs/PROVIDERS.md` (2); `docs/SECURITY.md` (1); `docs/TESTING.md` (2); `docs/TROUBLESHOOTING.md` (2); `docs/WEB_BOOKLET_VERIFICATION.md` (1); `docs/WEB_INTEGRATION_STATUS.md` (1); `docs/WEB_MIGRATION_AUDIT.md` (3); `docs/archive/AUDIT_CAPACITY_PLAN.md` (2); `docs/archive/AUDIT_MINIAPP_REVIEW.md` (7); `docs/archive/AUDIT_PHASE_0_AUDIT.md` (10); `docs/archive/AUDIT_PHASE_0_PIPELINE.md` (14); `docs/archive/AUDIT_PHASE_8_ROLLOUT.md` (1); `docs/archive/AUDIT_REPORT.md` (7); `docs/archive/AUDIT_architecture.md` (5); `docs/archive/AUDIT_findings.json` (2); `docs/archive/AUDIT_notes.md` (3); `docs/archive/CHANGELOG_HISTORY.md` (12); `docs/archive/PRODUCTION_READINESS.md` (17); `stitch-reference/stitch_gamas_edtech_platform_redesign/gamas_design_system.md` (1)

### Application code: legacy identity/data queries or non-runtime comments/limits — 27 files / 143 matching lines

`gamas_bot/billing.py` (3); `gamas_bot/booklet/limits.py` (3); `gamas_bot/booklet/models.py` (1); `gamas_bot/booklet_service.py` (1); `gamas_bot/cpu_pool.py` (1); `gamas_bot/db.py` (1); `gamas_bot/db_billing.py` (8); `gamas_bot/db_core.py` (1); `gamas_bot/db_jobs.py` (1); `gamas_bot/db_library.py` (1); `gamas_bot/db_referrals.py` (5); `gamas_bot/db_reporting.py` (5); `gamas_bot/db_support.py` (6); `gamas_bot/db_users.py` (68); `gamas_bot/doc_extract.py` (2); `gamas_bot/document/__init__.py` (1); `gamas_bot/docx_export.py` (1); `gamas_bot/llm.py` (1); `gamas_bot/logging_config.py` (1); `gamas_bot/media.py` (1); `gamas_bot/office.py` (2); `gamas_bot/presentations.py` (1); `gamas_bot/protocols.py` (5); `gamas_bot/textnorm.py` (1); `gamas_bot/titles.py` (3); `gamas_bot/web_admin.py` (11); `gamas_bot/web_auth.py` (8)

### Historical and bridge schema/identity columns — 33 files / 84 matching lines

`migrations/v2/001_initial.sql` (1); `migrations/v2/003_billing_and_credentials.sql` (3); `migrations/v2/004_production_hardening.sql` (2); `migrations/v2/005_special_users_and_plan_panel.sql` (1); `migrations/v3/001_baseline.sql` (5); `migrations/v3/002_special_users.sql` (1); `migrations/v3/005_payments_and_support.sql` (2); `migrations/v3/010_library.sql` (1); `migrations/v3/012_learning.sql` (2); `migrations/v3/013_admin_hubs_documents.sql` (3); `migrations/v3/014_free_use_recovery.sql` (2); `migrations/v3/015_learning_charge_recovery.sql` (1); `migrations/v3/016_office_library_kind.sql` (4); `migrations/v3/016_subscription_enforcement.sql` (2); `migrations/v3/017_document_image_source.sql` (1); `migrations/v3/018_membership_gate_deferral.sql` (1); `migrations/v3/019_referrals.sql` (4); `migrations/v3/023_broadcast_runs.sql` (1); `migrations/v3/024_user_balances.sql` (1); `migrations/v3/026_gamas2_studio.sql` (2); `migrations/v3/027_persisted_booklet_files.sql` (2); `migrations/v3/033_review_html_artifacts.sql` (1); `migrations/v3/035_html_learning_and_delivered_library.sql` (4); `migrations/v3/037_study_packs.sql` (3); `migrations/v3/038_review_and_explore.sql` (2); `migrations/v3/041_reward_redemptions.sql` (1); `migrations/v3/043_drop_retired_free_deck_gift.sql` (1); `migrations/v3/045_internal_identity_foundation.sql` (9); `migrations/v3/047_web_sessions.sql` (14); `migrations/v3/048_durable_jobs.sql` (4); `migrations/v3/049_credit_integrity.sql` (1); `migrations/v3/050_web_payments.sql` (1); `migrations/v3/051_rbac_and_blog_cms.sql` (1)

### Metadata/configuration/other — 1 files / 1 matching lines

`pyproject.toml` (1)

### Import/maintenance/benchmark tooling — 4 files / 18 matching lines

`scripts/admin_report_bench.py` (1); `scripts/document_chunk_bench.py` (1); `scripts/import_v2.py` (15); `scripts/smoke_avalai.py` (1)

### Tests (many retain legacy fixtures/claims; not all are runnable) — 67 files / 403 matching lines

`tests/support.py` (35); `tests/test_acceptance_mission.py` (4); `tests/test_admin_hubs.py` (3); `tests/test_admin_reporting.py` (8); `tests/test_booklet_packing_and_resilience.py` (3); `tests/test_booklet_service.py` (1); `tests/test_booklet_wallet_ux.py` (2); `tests/test_bot.py` (40); `tests/test_bot_ux.py` (1); `tests/test_capacity_improvements.py` (6); `tests/test_concurrency_and_failover.py` (1); `tests/test_config.py` (8); `tests/test_config_consistency.py` (3); `tests/test_cpanel_preflight.py` (2); `tests/test_credit_integrity.py` (7); `tests/test_db_billing.py` (4); `tests/test_diarization.py` (1); `tests/test_document_ingestion.py` (3); `tests/test_document_model.py` (1); `tests/test_download_reservations.py` (7); `tests/test_durable_job_queue.py` (15); `tests/test_explore_academic_feed.py` (3); `tests/test_explore_and_rewards.py` (5); `tests/test_explore_seed_bank.py` (3); `tests/test_fileio.py` (4); `tests/test_free_uses.py` (3); `tests/test_hardening.py` (3); `tests/test_hardening_large.py` (8); `tests/test_import_smoke.py` (4); `tests/test_import_v2.py` (10); `tests/test_internal_identity_migration.py` (6); `tests/test_launcher.py` (5); `tests/test_learning.py` (6); `tests/test_learning_html_and_library.py` (5); `tests/test_library.py` (6); `tests/test_llm_perf.py` (2); `tests/test_main.py` (15); `tests/test_migration_schema.py` (6); `tests/test_money_invariants.py` (1); `tests/test_normalized_source.py` (1); `tests/test_note_acceptance_and_prompt_safety.py` (9); `tests/test_note_provider_compatibility.py` (3); `tests/test_notes.py` (1); `tests/test_office.py` (1); `tests/test_office_flow.py` (3); `tests/test_office_notes.py` (1); `tests/test_payment_states.py` (1); `tests/test_payment_workflow.py` (4); `tests/test_production_readiness_regressions.py` (23); `tests/test_progress_bars.py` (8); `tests/test_provider_contracts_and_quality.py` (3); `tests/test_reaudit_workflows.py` (10); `tests/test_referrals.py` (4); `tests/test_review_study_packs.py` (6); `tests/test_reward_redemption.py` (4); `tests/test_scientific_booklet_overhaul.py` (1); `tests/test_shared_transport_isolation.py` (10); `tests/test_solid_architecture.py` (3); `tests/test_study_pack_pipeline.py` (5); `tests/test_subscription.py` (6); `tests/test_support.py` (10); `tests/test_texts.py` (3); `tests/test_transport_neutral_maintenance.py` (2); `tests/test_user_identity.py` (21); `tests/test_web_auth.py` (7); `tests/test_web_payments.py` (1); `tests/test_workflow_regressions.py` (2)
