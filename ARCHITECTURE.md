# Gamas Web Application architecture

Gamas is a standalone Persian-first web application with a Python backend
package (`gamas/`), a React/TypeScript/Vite PWA frontend (`web/`), SQLite
persistence, and an independently supervised booklet worker.

## Runtime entry points

| Entry point | Responsibility |
| --- | --- |
| `passenger_wsgi.py` | WSGI host adapter importing `web_wsgi.application`. |
| `web_wsgi.py` | Creates the same-origin SPA and JSON API application. Handles HTTP requests only; it does not run queued generation. |
| `python -m gamas.job_worker` | Independently supervised process that claims and executes durable booklet jobs. Supports `--once`, `--sync-plans` and maintenance options. |
| `python -m gamas.media_worker check` | Local media-runtime diagnostic used by preflight/CI. It is not a web or queue worker entry point. |

There is no Telegram client, bot executable, Telegram session, watchdog, or
Telegram authentication path in the supported runtime. Historical Telegram
identity and transaction records remain storage metadata and are not evidence
of an active integration.

## Request and generation flow

```text
Browser / installable PWA
  ├─ local TinyASR: decode + recognize audio in browser worker; edit transcript
  └─ same-origin HTTP (web session cookie + CSRF for mutations)
       ↓
     WSGI / Web API ── account, authorization, billing, validation
       ↓ durable admission (SQLite)
     Booklet job queue ── leases, idempotency, retries, cancellation
       ↓ separate supervised process
     Booklet worker ── LLM providers → verified content → PDF/DOCX renderers
       ↓ private persistent storage
     Owner-scoped Library download API
```

The WSGI boundary authenticates requests and admits bounded work; it never
executes long-running booklet generation synchronously. The separate worker
claims durable jobs and handles leases/heartbeats, retry/recovery, cancellation,
credit reservation/settlement, artifact validation and private storage. Both
processes must use the same database and private data roots. A worker outage
can delay generation but does not make the website perform that work inline.

TinyASR inference, audio decoding and model storage are browser-local. Raw
recording/audio/video is not uploaded to the server for this booklet workflow;
only a transcript the user has reviewed and explicitly submitted, plus
allowlisted settings, enters the web queue. Reusable server-side speech-provider adapters/config remain for presentation
or media integrations, but the current web booklet queue does not invoke them.
They are not the TinyASR implementation or a fallback for browser
transcription.

## Components

- **Web/API and identity** — `gamas/webapp_api.py`, `web_auth.py`,
  `web_rbac.py`, `web_admin.py` and `study_storage.py`. Private requests use
  opaque HttpOnly web-session cookies; mutations use CSRF protection. Ownership
  is resolved server-side and administrative roles are checked on every
  protected route.
- **Durable jobs** — `job_service.py`, `db_jobs.py` and `job_worker.py` separate
  admission from processing. SQLite persists job state and recovery data. The
  queue accepts the enabled web booklet job contract, not arbitrary audio or
  video transcription uploads.
- **Booklet generation** — `booklet/`, `notes.py` and `notes_evidence.py`
  provide planning, provider routing/fallback, synthesis, verification and
  repair. The worker calls this pipeline and hands validated content to
  renderers.
- **Document extraction and rendering** — `doc_extract.py`, `document/`,
  `docx_export.py`, `notes_pdf.py`, `notes_typst.py`, `review_sheet_html.py`,
  `learning_html.py` and related modules handle supported study documents and
  PDF/DOCX outputs. These libraries remain production dependencies.
- **Providers and billing** — the `llm/` package, `llm_profiles.py`,
  `llm_quota.py`, `payment_gateway.py`, `billing.py` and repositories implement
  provider routing, plan/payment flows and append-only credit/reward
  accounting. `llm/` is split by concern: `errors` (error hierarchy and
  provider error parsing), `transport` (bounded body/stream reads, the one POST
  shape), `dialects` (per-wire-format request building and response parsing),
  `request_adjustment` (ordered `RejectionRule`s within the bounded
  compatibility budget), `routing` (route order, capacity/quota reservation,
  failover, cooldowns), `completion`/`streaming` (one-route attempts), plus
  `budget`, `json_output`, `redaction`, `telemetry` and `state`. Provider
  differences live in `llm_profiles.ProviderCapabilityProfile`; `gamas.llm`
  re-exports the historic public and private names.
- **Persistence and private files** — `db.py` and `db_*` repositories use
  versioned SQL migrations and SQLite WAL. Database, uploads, payment receipts,
  job inputs and generated artifacts must remain outside public document roots.
- **Frontend/PWA** — `web/` is the React/TypeScript/Vite browser client.
  Public pages, authenticated study/library/review/account screens and
  role-gated admin/CMS screens use same-origin API paths. The service worker
  must not cache private API responses; TinyASR binaries/models are managed by
  the browser storage subsystem rather than the web server's session cache.

## External services and operations

At deployment, outbound HTTPS may be required for configured LLM providers,
OTP delivery and payment gateways. SQLite and private filesystem storage are
application-managed; this design does not require a message broker, external
relational database, Telegram service, or system-wide office suite. PDF/media
runtime requirements and configuration are detailed in
[Deployment](docs/DEPLOYMENT.md), [Configuration](docs/CONFIGURATION.md),
and [Operations](docs/OPERATIONS.md).

The WSGI site and booklet worker are separately supervised. Health checks,
backups, log monitoring and storage permissions remain operational
requirements. See [API_CONTRACT.md](API_CONTRACT.md) for HTTP contracts and
[docs/BOOKLET_PIPELINE.md](docs/BOOKLET_PIPELINE.md) for generation invariants.
