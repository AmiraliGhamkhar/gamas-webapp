# Web booklet integration — current verification status

> Describes the browser-local path only. Server transcription at `/app/media` was added later; see [data flows](../ARCHITECTURE.md#media-privacy-and-retention).

This document records the current standalone web booklet boundary and the
latest local automated checks. It is not a production deployment or live
provider certification. Runtime entry points and the wider architecture are
summarized in [Architecture](../ARCHITECTURE.md); routes are specified in
[API_CONTRACT.md](../API_CONTRACT.md).

## Execution path

`passenger_wsgi.py` imports `web_wsgi.application`. The WSGI API authenticates
web sessions, authorizes owners, validates and admits a bounded text booklet job
to the durable SQLite queue. It does **not** execute generation in the request.
A separately supervised `python -m gamas.job_worker` claims work, calls the
reusable booklet pipeline, validates PDF/DOCX output, persists private artifacts
and settles the associated credit reservation. Owner-scoped Library routes
serve completed files. See [Deployment](DEPLOYMENT.md) and
[Booklet pipeline](BOOKLET_PIPELINE.md).

The web queue receives a transcript/text the user explicitly reviewed and
submitted, plus allowlisted settings. TinyASR decodes and transcribes locally in
the browser; raw audio/video is not uploaded for server transcription. No
backend speech provider is called
([data flows](../ARCHITECTURE.md#media-privacy-and-retention)). The test counts
below are a snapshot from the change that wrote them, not the current totals.

## Current automated checks

The CI-maintained backend regression selection currently includes session/auth,
CSRF, billing/payment, admin/CMS, identity reconciliation, booklet jobs and
rendering, document extraction, LLM and repository tests. In the latest local
run for this change:

- Maintained backend selection: **480 passed, 118 subtests passed**.
- Frontend Vitest: **210 passed across 23 files**.
- TypeScript and production frontend build: passed.
- Requirements synchronization, Ruff, mypy and Python byte-compilation: passed.
- Fresh database migration check: **53 migrations applied and 53 application
tables verified**.
- A one-shot standalone worker initialized a temporary database and exited
  successfully without a queued job.

These are deterministic local checks, not a full historical test-tree pass or
proof of real-provider output quality. CI has an additional clean-wheel install
and import smoke check; this local verification did not independently repeat
that full clean-wheel job.

## Not verified in production

No production host, real OTP/payment/LLM credential, migration of production
data, backup restore, live booklet request, or real desktop/mobile browser was
used here. Automated browser tests do not certify WASM/model download,
transcription accuracy, device memory limits or codec support. Verify these
separately in staging before making production-readiness claims.

## Preservation constraints

Keep the WSGI app and queue worker as separately supervised services sharing
the same configured database and private storage roots. Preserve session,
CSRF, server-side authorization, owner isolation, durable queue recovery,
credit/ledger integrity, private artifacts and legacy ownership history. The
identity bridge is not a canonical-ID cutover; see
[Identity cutover](IDENTITY_CUTOVER.md). Do not restore a removed Telegram
runtime to satisfy old test reports or historical audit text.
