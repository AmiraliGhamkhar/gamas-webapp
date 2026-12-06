# Web booklet integration verification

## Execution map and scope

Inspection found an existing shared engine, not a missing generation engine.
Telegram intake/delivery is in `bot_jobs.py`, `bot_documents.py`, `artifacts.py`
and `bot_learning.py`; the reusable entry point is `booklet_service.py`.
Web intake/admission is `webapp_api.py` / `job_service.py`, execution and recovery
are `job_worker.py` / `db_jobs.py`, and private Library access is
`db_library.py`, `db_study_packs.py` and the owner-checking API download resolver.

The common content path uses `document_model.py` for normalization,
`textnorm.py` for Persian display/comparison normalization, `booklet/outline.py`
and planning/coverage modules for global source ranges, `semantic_segments.py`
and `notes.py` for provider-aware chunking/section writing, and `llm.py` with
`llm_profiles.py` / `llm_quota.py` for provider routing, deadlines, bounded retry,
error classification and usage/request accounting. Existing prompt construction,
merge, grounding, coverage, repair, verification and source-preserving recovery
remain in the booklet/notes implementation. No prompt or provider routing policy
was rewritten. `learning.py` and Telegram learning adapters remain the separate
quiz-generation path; booklet generation does not automatically purchase a quiz.

The verified defect was that the durable text processor declared completion
without producing the requested files. The new output adapter closes that gap;
see `BOOKLET_PIPELINE.md` for the service contract, lifecycle and replay limits.

## Changed files

- `gamas_bot/job_service.py`: validated input contract, early option checks,
  bounded off-loop input loading/hash checks, original transcript persistence,
  submission ownership check, output-before-settlement/completion sequencing.
- `gamas_bot/booklet_output.py`: reusable Web output adapter, existing renderers,
  validation, durable BLOBs, idempotent Library asset references and status.
- `gamas_bot/artifact_validation.py`: reject text-empty PDFs and actually open
  DOCX packages, allowing useful short/table-only documents.
- `tests/test_durable_job_queue.py`: real renderer integration, retry after
  provider failure and simulated output interruption, hold/asset idempotence,
  owner isolation and Telegram-free module checks.
- `tests/test_booklet_web_contract.py`: short/long input, rejected unsupported
  options and corrupt/empty/useful DOCX fixtures.
- `docs/BOOKLET_PIPELINE.md`, `docs/CHANGELOG.md`, this report: flow, contract,
  migration guidance and verification limitations.

## Checks run

- Targeted pytest run across service, contract, durable worker, LLM, pipeline,
  outline, coverage invariant, recovery, rendering and Web API: **250 passed,
  8 subtests passed**.
- After final output-failure status handling, contract + durable queue + config
  consistency: **54 passed, 218 subtests passed**.
- Additional pipeline rendering, packing/resilience, source completeness,
  verification workflow and Telegram jobs: **60 passed**.
- Selected unittest service/contract modules: **7 passed**.
- Ruff on all changed Python files: passed.
- `compileall` for package/new contract test: passed.
- Requirements synchronization check and `git diff --check`: passed.
- Mypy invocation for changed runtime modules traversed dependencies and failed
  on two untouched errors: `db_reporting.py:689` missing
  `reconcile_orphaned_reservations`, and `db.py:108` incompatible billing protocol
  (`refund_seconds` signature). No changed-module errors were reported.
- Full pytest attempted, but exceeded the 180-second execution window at about
  44%, without a reported failure at that point. **Not a full-suite pass.** Full
  unittest discovery and the full repository verification gate were not run.

## Artifact evaluation and quality limits

The worker integration generated actual Persian PDF and DOCX bytes from a real
`StructuredNotes` fixture, parsed them with the production validators and saved
and read them from the real SQLite artifact store. Both format assets appeared
in the correct Library pack; another account could read neither assets nor
BLOBs. A simulated interruption after persistence left the hold uncharged and
the pack non-ready; replay produced exactly two asset references and settled the
600-second tariff once. Existing representative rendering tests also executed,
including document content/layout inspection for short, long and mixed-script
notes. Test artifacts are temporary and are not committed.

These are deterministic fixture/mock-provider checks, **not an evaluation of new
live LLM-generated scientific content**. No live provider call or credential was
used. Original coverage, outline, formal-Persian prompts, terminology and repair
requirements were preserved and regression-tested, not certified as scientifically
accurate for arbitrary lectures. DOCX opening was checked through python-docx,
not desktop Word/LibreOffice. The new long-transcript contract test checks input
preservation; existing pipeline tests exercise outline/chunk coverage separately.

No migration, dependency, tariff or provider configuration change is required.
Retries currently regenerate notes and files rather than checkpoint-resuming a
section. Private intermediate BLOBs can remain after a failed attempt. Existing
queued text jobs requesting previously unimplemented formats now fail explicitly;
clients should request PDF/DOCX and use the stored structured notes for Web views.

## Web Job API / frontend integration follow-up

The transcript panel is now connected, not a settings-only placeholder. The
session/CSRF transport sends only text/title/language/full-mode/format and a stable
request hash as its idempotency key. It never receives or sends the audio Blob.
Job types and runtime response guards live in the shared frontend service layer.
The panel restores an owner-scoped job ID (or finds a recent owned text job),
displays worker stages, polls sequentially with bounded error backoff, stops at
terminal/authorization outcomes, and cancels requests/timers on unmount. Completed
jobs fetch their existing Library manifest and download the persisted assets.
Unsupported HTML and automatic quiz controls and audio-duration pricing were
removed; the server remains the authority for tariff and reserved credit.

The API now returns `started_at`, a whitelisted `result_reference` and `can_retry`.
Resource-specific cancel routes coexist with the legacy cancel route. Manual
retry only admits eligible transient failed jobs with released/no reservation;
a new job/submission/hold is created through the existing admission service.
A stable server-generated retry key gives one successor per failed job. Permanent
input/quality/auth failures, completed/cancelled/active and settled jobs cannot be
reset through this operation. Client keys cannot use the reserved retry namespace.
Long Web transcripts spill to private, checksum-protected source files beside
the database. No migration or tariff/provider policy change is needed.

Additional files changed for this follow-up:

- `gamas_bot/webapp_api.py`, `gamas_bot/job_service.py`: routes, safe projections,
  admission validation/large source storage and retry policy.
- `miniapp/src/features/tinyasr/BookletPanel.tsx` and
  `TinyAsrTranscribePage.tsx`: explicit transcript submission and job recovery/UI.
- `miniapp/src/services/api.ts`, `contracts.ts`, `jobContract.ts`, `apiClient.ts`:
  shared request/response methods, runtime guards and optional request deadlines.
- `tests/test_web_booklet_journey.py`: real cookie/CSRF/SQLite/worker/pipeline/
  renderer/Library journey, duplicates, insufficient credits, invalid bodies,
  queue saturation, retry, cancel and owner isolation.
- `miniapp/src/test/booklet_jobs.test.tsx`, `apiClient.test.ts`: UI/transport
  regression tests using mocked API/network responses, not production mock routes.
- `API_CONTRACT.md`, `docs/DEPLOYMENT.md`, `docs/WEB_INTEGRATION_STATUS.md`,
  `docs/CHANGELOG.md`: current contracts, worker launch and deployment prerequisites.

Verification for this follow-up:

- Backend targeted pytest: **100 passed, 218 subtests passed**, including five
  new cookie-authenticated Web journey tests and existing Telegram job tests.
- Entire frontend Vitest suite: **82 passed** across nine files.
- Frontend TypeScript + Vite production build: passed.
- Changed Python Ruff, compileall, requirements sync and diff whitespace checks:
  passed. No new dependencies were added.

The end-to-end test uses the **actual pipeline orchestration and finalizer** with
its existing injected structuring collaborator returning source-preserving
fallback notes. It observes durable `running/structuring` progress and creates,
parses, stores and downloads real PDF/DOCX bytes. This verifies orchestration and
artifact handling, not live model quality. Browser refresh/network behavior is
exercised in jsdom, not a live browser with TinyASR WASM/model assets. Live LLM
credentials, downloaded TinyASR assets, real audio recognition, and deployment
process supervision remain external verification requirements. The standalone
worker must be launched separately; WSGI alone only enqueues work. A fresh full
backend suite and mypy were not rerun for this follow-up; the earlier full-suite
and mypy limitations above still apply. No real user's audio or credentials were
used or uploaded during testing.
