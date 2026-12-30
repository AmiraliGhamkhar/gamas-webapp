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
  ├─ or paste study text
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

## Media, privacy and retention

This section is the reference for how media and study text move through the
system. There are two recognition paths: **server transcription** (`/app/media`)
and **browser-local TinyASR** (`/app/tinyasr`).

| Stage | What happens | What leaves the device |
| --- | --- | --- |
| Browser-local processing | An audio/video file or microphone stream is decoded and recognized in a Web Worker. | Nothing from the media. |
| Server media upload | The user uploads a file in chunks and submits it. | The whole audio/video file, to this server. |
| Server recognition | The worker extracts 16 kHz audio with PyAV and runs TinyASR on the host, one job at a time. | Nothing leaves the server. |
| External ASR fallback | Only with per-request consent, when the local model is busy, unsuitable or fails; or when no local model is configured. | The extracted audio, to Deepgram or Speechmatics. |
| Booklet submission | Automatic for server transcription; explicit for text from the browser. | Text and booklet settings. |
| Text-generation providers | The worker sends the text to the configured LLM routes (Gemini, AvalAI, OpenRouter). | Study text leaves the server for a third party. |
| Browser model download | The browser fetches the TinyASR runtime and models. | A normal asset request. |

**Consent.** External recognition needs `external_consent: true` on that
request and `ASR_ALLOW_EXTERNAL_TRANSFER=true`; without consent a job waits for
the local model. Ordinary users are never shown provider names or attempt
details. There is no separate consent step for the LLM routes, so the
operator's privacy notice must say that text is processed by them.

**Retention in the browser.** Source media is not written to browser storage.
Transcript drafts stay in IndexedDB until deleted. Models stay in
OPFS/IndexedDB.

**Retention on the server.**

| Data | Where | Removal |
| --- | --- | --- |
| Uploaded media and extracted audio | `ASR_MEDIA_DIR` (default `data/media_audio`), mode-restricted, never served | **Kept indefinitely.** No automatic deletion is implemented; `ASR_RETAINED_AUDIO_DAYS` only records metadata. Unsubmitted uploads are evicted when the user starts new ones. |
| Submitted text (queue input) | `jobs.payload`, or a private file in `job_inputs/` above 32 KiB | Terminal job rows and input files are removed after 90 days **when maintenance runs** |
| Transcripts and notes | `transcriptions` | Kept indefinitely by default; `TRANSCRIPT_RETENTION_DAYS > 0` removes finished ones during maintenance |
| Generated PDF/DOCX and Library packs | Artifact tables | Deleting a pack is a soft delete (`study_packs.deleted_at`) |

The worker does not run retention maintenance on its own. Schedule
`python -m gamas.job_worker --maintenance` (or
`python scripts/gamas_maintenance.py`); see [Operations](docs/OPERATIONS.md).

## Components

- **Web/API and identity** — `gamas/webapp_api.py`, `web_auth.py`,
  `web_rbac.py`, `web_admin.py` and `study_storage.py`. Private requests use
  opaque HttpOnly web-session cookies; mutations use CSRF protection. Ownership
  is resolved server-side and administrative roles are checked on every
  protected route.
- **Durable jobs** — `job_service.py`, `db_jobs.py` and `job_worker.py` separate
  admission from processing. SQLite persists job state and recovery data. The
  queue admits `text_booklet`, `media_transcription` (audio/video),
  `document_ingestion` (documents and decks), `question_generation` and
  `booklet_export`; SQLite triggers (migration `063`) enforce the same rule.
- **Booklet editor and questions** — `booklet_editor.py` (editable section
  model, export assembly), `question_gen.py` (request rules, prompt, strict
  source-grounded validation), `question_jobs.py` (durable processors),
  `db_editor.py` (owner-checked, versioned persistence) and
  `web/routes/editor.py`.
- **Booklet generation** — `booklet/`, `notes.py` and `notes_evidence.py`
  provide planning, provider routing/fallback, synthesis, verification and
  repair. The worker calls this pipeline and hands validated content to
  renderers.
- **Document extraction and rendering** — `doc_extract.py`, `document/`,
  `docx_export.py`, `notes_pdf.py`, `notes_typst.py`, `review_sheet_html.py`,
  `learning_html.py` and related modules. PDF/DOCX **output** is used by the
  worker. PDF/DOCX/PPTX **input** extraction is served through the `/api/v1/media/uploads`
  document/deck ingestion flow (scanned PDFs without selectable text are refused
  honestly without OCR).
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
  versioned SQL migrations and SQLite WAL. `persistence/` is the thin db layer
  (driver error aliases, SQL dialect, async session API over `db_core`, and
  blocking helpers for the side-store files); nothing outside it and the
  repositories imports the driver or touches raw connections — see
  [DB layer](docs/DB_LAYER.md). Database, uploads, payment receipts,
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
