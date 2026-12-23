# Final architecture synchronization audit

> **Historical snapshot (2026-12-09). Not current.** The blockers below (legacy
> speech-credential preflight failure, failing queue tests, "54 migrations") no
> longer describe the tree. `gamas/asr/` still exists but is unreachable. See
> [Architecture](../ARCHITECTURE.md#media-privacy-and-retention).

**Audit date:** 2026-12-09 (UTC)  
**Scope:** current repository checkout and its current working tree. This is an automated repository audit, not a production deployment certification.  
**Branch:** `arena/8b799247-gamas-webapp` (active)

## Executive status

Telegram is not a supported web or backend runtime: there are no Telegram frontend APIs, routes, package dependencies, bot entry point or bot service in the current tree. Historical ownership schemas and migration/audit records remain. The standalone web application, same-origin WSGI API and separate durable booklet worker are the intended product architecture.

**Release/deployment readiness: BLOCKED.** The full backend suite currently has eight failures from generic queue tests using unsupported job types; the durable queue was tightened to allow only `text_booklet`. Offline deployment preflight also fails because configuration still demands obsolete server-side speech-recognition credentials. Legacy server STT code/configuration remains present, despite TinyASR being the only supported recognizer. Do not treat this audit as proof that the no-server-STT requirement is met.

No production database or production service was accessed. No real-device/browser or live-provider tests were run. No destructive migration or production ownership rewrite was performed.

## Final intended architecture and verified boundary

- **Browser:** React/Vite standalone PWA; web-account authentication through server-issued HttpOnly cookies and CSRF tokens; TinyASR WebAssembly in a Worker for speech recognition; browser-side audio/video decoding; local transcript editing and drafts; supported document text extraction; explicit user submission of transcript text for booklet jobs.
- **WSGI/API:** HTTP, web authentication/authorization, account/profile, billing/payments, library, learning, and booklet-job admission. It must not execute long booklet-generation work inline.
- **Worker:** separate `gamas.job_worker` process on the same SQLite database and private artifact/input storage as WSGI. Durable jobs use leases, heartbeats, retries/recovery, cancellation, ownership checks, credit holds/settlement, and final artifact references.
- **Current supported queue job type:** `text_booklet`. Migration `053_booklet_only_queue.sql` and `gamas/db_jobs.py` restrict admissions/claims. Document or presentation source workflows must normalize/extract supported content before using the text-booklet boundary; no production handler for `document_booklet` or `presentation_booklet` is registered.
- **Media preservation:** media probing, decoding, extraction and conversion are not recognition. `gamas/media.py` and `gamas/media_worker.py` remain necessary media/document utilities; no such utility is deleted by this documentation audit.
- **PWA storage/cache:** TinyASR model/runtime persistence uses OPFS with IndexedDB and ephemeral-memory capability fallback. The service worker does not cache private API routes or private downloads; only qualifying public blog GETs may use the bounded public cache. Credential-bearing requests bypass that cache. Audio/model data are not put in the service-worker cache.

## Deleted, modified, and preserved files

### Deleted/removed

- `gamas/artifacts.py` is deleted in the current working tree; repository searches show no remaining Python imports of it.
- Earlier Telegram retirement removed the bot runtime and Telegram transport modules/services. The prior final report names `gamas_bot/bot.py`, bot handler modules, `gamas_bot/telegram_auth.py`, `telegram_transfer.py`, `telegram_text.py`, `gamas_bot/launcher.py`, `gamas_bot/__main__.py`, `gamas_bot/jobs.py`, `scripts/ensure_running.py`, and `deploy/gamas-bot.service`. None are tracked in the current checkout. Their historical removal record is retained under `docs/archive/TELEGRAM_REMOVAL_FINAL_REPORT.md`.
- The former current-path `docs/TELEGRAM_REMOVAL_FINAL_REPORT.md` is moved into `docs/archive/` (renamed, not discarded).
- No Telegram SDK dependency was found in `pyproject.toml`, `requirements.txt`, `web/package.json`, or `web/package-lock.json`; no dependency was removed during this audit.

### Modified in the current working tree at audit time

The tree contains cumulative work from earlier turns as well as this documentation synchronization. This inventory is from `git diff --name-only HEAD`; it is not a claim that every file was changed in this turn.

- **Environment/docs:** `.env.example`, `DATABASE_DESIGN.md`, `docs/BILLING.md`, `docs/BOOKLET_PIPELINE.md`, `docs/CONFIGURATION.md`, `docs/DEPLOYMENT.md`, `docs/PROVIDERS.md`, `docs/README.md`, `docs/archive/README.md`, `docs/archive/TELEGRAM_REMOVAL_FINAL_REPORT.md`.
- **Application/data:** `gamas/billing.py`, `gamas/booklet/limits.py`, `gamas/booklet/models.py`, `gamas/booklet_service.py`, `gamas/config.py`, `gamas/cpu_pool.py`, `gamas/db.py`, `gamas/db_billing.py`, `gamas/db_jobs.py`, `gamas/db_library.py`, `gamas/db_support.py`, `gamas/db_users.py`, `gamas/doc_extract.py`, `gamas/document/__init__.py`, `gamas/docx_export.py`, `gamas/job_service.py`, `gamas/llm.py`, `gamas/media.py`, `gamas/office.py`, `gamas/presentations.py`, `gamas/protocols.py`, `gamas/textnorm.py`, `gamas/titles.py`.
- **Scripts/tests:** `scripts/document_chunk_bench.py`, `scripts/import_v2.py`, `scripts/probe_note_providers.py`, `scripts/smoke_avalai.py`, `tests/support.py`, `tests/test_booklet_packing_and_resilience.py`, `tests/test_concurrency_and_failover.py`, `tests/test_config.py`, `tests/test_config_consistency.py`, `tests/test_diarization.py`, `tests/test_internal_identity_migration.py`, `tests/test_note_acceptance_and_prompt_safety.py`, `tests/test_note_provider_compatibility.py`, `tests/test_office.py`, `tests/test_office_notes.py`, `tests/test_review_sheet.py`, `tests/test_support.py`, `tests/test_user_identity.py`, `tests/test_web_auth.py`, `tests/test_web_payments.py`, `tests/test_web_wsgi.py`.
- **Web:** `web/public/sw.js`, `web/src/features/explore/ExploreTab.tsx`, `web/src/features/explore/SourcePanel.tsx`, `web/src/test/pwa_service_worker.test.ts`.
- `migrations/v3/053_booklet_only_queue.sql` is a new, currently untracked migration file and is included in the fresh-database replay check below.

### Preserved

- Historical SQL migration files under `migrations/v2/` and `migrations/v3/` remain untouched by this audit. The current schema and financial/user history are not dropped or rewritten.
- Archived audit reports, historical changelog entries, historical identity columns, Telegram-origin record metadata, and migration compatibility tests remain. `docs/archive/README.md` explicitly says archive files are history, not current operating instructions; root validation reports also label themselves historical snapshots.
- `gamas/media.py`, `gamas/media_worker.py`, document extraction/rendering, TinyASR, web auth, and PWA assets remain.

## Dependency, environment, CI, and deployment

- `requirements.txt` matches the canonical project dependencies: `python -m scripts.sync_requirements --check` passed. `pip check` passed. The manifests contain no Telethon/cryptg package requirement and the frontend contains no Telegram package dependency.
- CI is configured in `.github/workflows/tests.yml` for Python 3.11–3.13, Python dependency/type/lint/test/migration gates, and frontend TypeScript/build/tests. Its import guards intentionally ensure Telethon is not installed/loaded.
- `gh run list --branch arena/8b799247-gamas-webapp --limit 10` returned no runs. **Hosted CI status: no run available to report**, not “green.”
- Offline deployment preflight was executed and **failed**: 22 checks, 1 failed, 2 warnings. The fatal check says no Speechmatics, Deepgram or OpenAI-compatible STT provider is configured. This is a stale requirement incompatible with the stated TinyASR-only product contract. Note generation credentials are also absent (reported as a warning); preflight was run against this sandbox, not production configuration.
- The WSGI process and `deploy/gamas-job-worker.service` are intended to use shared DB/private paths, but deployment readiness is not established by a service-file review alone. No live host/path/permission check was performed.

## Telegram reference inventory and classification

A tracked-text scan used `git grep -I -n -i -E 'telegram|telethon|cryptg|initdata|webappdata|bot.?token|api.?id|api.?hash'`. It found **490 matching lines in 114 tracked paths**. Counts overlap categories only by path group, not by semantic defect:

| Location group | Matching lines | Classification |
|---|---:|---|
| `migrations/v2/` | 7 | Historical schema/import compatibility. Preserve. |
| `migrations/v3/` | 84 | Historical schema and exact legacy identity mapping. Preserve; do not represent as a runtime transport. |
| `docs/archive/` | 102 | Historical audit evidence. Archive index marks it non-authoritative. |
| Other current docs | 33 | Changelog/history and explanations of retained legacy IDs; some current docs were synchronized in this audit. |
| `gamas/` | 74 | Mostly active queries using `users.telegram_id`, compatibility metadata and logging scrub patterns. These are **identity/ownership cutover defects or transitional dependencies**, not proof of a Telegram client. |
| `tests/` | 106 | Mix of migration/identity fixtures and intentional negative tests; several test fixtures carried synthetic Telegram credentials and were cleaned in this audit. Existing historical identity tests remain intentionally. |
| `scripts/` | 17 | Import/reconciliation scripts and historical names/compatibility logic. Review per command before retiring. |
| `.github/workflows/` | 6 | Intentional negative dependency/import guards. |
| Root reports/design reference | 60 | Historical snapshots and retained historical design references; not current runtime evidence. |
| `stitch-reference/` | 1 | Design reference artifact, not runtime code. |

A focused scan of `web/src`, `web/public`, the web manifests and lockfile found **no Telegram-specific frontend SDK/runtime/navigation/payment/storage reference**. Generic browser PWA behavior remains. A complete semantic review of all 497 occurrences is not claimed; the grouped findings and unresolved runtime risks above describe what remains.

## TinyASR and server-recognition verification

- Frontend automated tests exercise TinyASR integrity, model storage/download/resume, worker lifecycle, media decoding, offline routing and local drafts. Booklet UI tests assert transcript text/settings submission rather than source audio/video.
- The service worker's actual source is executed in automated tests; private APIs are network-only, and credential-bearing blog requests are not shared through Cache Storage.
- **Unresolved defect:** `gamas/stt.py` and server-STT provider configuration remain, as does a preflight requirement for those credentials. Although the currently supported browser booklet flow submits text and the queue rejects `media_transcription`, that is not sufficient proof that every backend route/fallback path is absent. The “no server transcription fallback” acceptance criterion is not satisfied by this audit.

## Database and queue verification

- **Fresh migration + replay check:** passed on an isolated temporary database. All 54 SQL migration files were recorded, reconnect/replay produced the same migration list, application-table inventory matched, `PRAGMA integrity_check` returned `ok`, and `PRAGMA foreign_key_check` returned 0 rows.
- This is fresh-schema test evidence only. It does not verify a populated/production database, backup/restore, balances, receipts, artifacts, referral mappings, admin mappings, or the migration runner’s crash atomicity.
- `scripts/identity_reconciliation.py` was attempted against the checkout’s `data/gamas_v3.db` and exited 1 because that local file lacks many expected v3 ownership tables. **It is not a production database and yielded no reconciliation results.**
- Queue allowlist currently admits/claims only `text_booklet`, with a SQLite trigger migration to reject unsupported job-type inserts/updates. The full test suite exposes eight generic infrastructure tests that enqueue their own types (`batch`, `fast`, `media`, `flaky`, etc.). These tests must be repaired to preserve their lease/retry/concurrency assertions under the production allowlist; they were not deleted or skipped.

## Verification results (executed)

| Gate | Result |
|---|---|
| Python byte-compilation: `.venv/bin/python -m compileall -q gamas scripts tests passenger_wsgi.py web_wsgi.py` | **Passed** |
| Dependency consistency: `pip check` and `scripts.sync_requirements --check` | **Passed** |
| Backend tests: `.venv/bin/python -m pytest -q` | **Failed:** 2,191 passed, 634 subtests passed, 8 failed (all in `tests/test_durable_job_queue.py`, due unsupported generic test job types); 305.18 s |
| Ruff: `.venv/bin/ruff check .` | **Not run:** executable absent from `.venv` (exit 127) |
| Mypy: `.venv/bin/python -m mypy` | **Not run:** module absent from `.venv` |
| Import smoke (`web_wsgi`, web API/auth/admin, worker/service, DB) | **Passed** |
| Fresh migration + replay/table inventory/integrity/FK checks | **Passed:** 54 migrations, equal replay, table inventory matches, integrity `ok`, 0 FK violations |
| Deployment preflight: `scripts/cpanel_preflight.py --offline` | **Failed:** 22 checks, 1 fatal legacy-STT configuration failure, 2 warnings |
| Frontend tests: `cd web && npm test -- --run` | **Passed:** 23 files, 211 tests |
| Frontend production build: `cd web && npm run build` | **Passed:** TypeScript project build, Vite build, service-worker stamping |
| Hosted CI | **No run returned** for the current branch |
| Production / real devices / live providers | **Not tested** |

The two changed test-fixture files were adjusted to stop supplying fake Telegram credentials. `tests/test_config.py` still supplies a synthetic **STT-only** key because the current legacy configuration checker treats server STT as required. The final targeted rerun of `tests/test_config.py tests/test_config_consistency.py tests/test_booklet_packing_and_resilience.py` passed: **106 passed, 206 subtests passed**. The full backend result predates these fixture/documentation adjustments and remains the only full-suite result.

## Remaining risks and required next work

1. Remove dormant server STT adapters/provider credentials/config and make clean TinyASR-only preflight pass; add regression coverage that source media can never reach a backend transcription route or fallback.
2. Repair the eight durable-queue infrastructure tests without weakening assertions or expanding the production allowlist.
3. Install/run Ruff and mypy; record exact results. Obtain a hosted CI run on this branch.
4. Complete a production ownership reconciliation, financial/payment/referral/admin/artifact review, consistent SQLite backup and isolated restore rehearsal before canonical identity cutover. The checkout DB is not sufficient.
5. Audit migration runner crash atomicity and document operational recovery; fresh migration replay is not a populated-data rollback test.
6. Perform real browser/device tests for Android/desktop installation, reload/session restore, microphone permission, IndexedDB/OPFS persistence, offline model inference and private file download behavior.
7. Review each remaining tracked Telegram reference before deleting legacy schema fields. Keep historical migrations and owner metadata until a separate approved destructive migration proves no dependent query or record remains.

## Deployment decision

**Not ready for production sign-off.** Automated frontend/build and fresh-schema checks pass, but backend tests are not green, deployment preflight fails, static Python lint/type checks were unavailable, identity reconciliation was not possible on the local database, hosted CI had no run, and no production or real-device verification occurred.
