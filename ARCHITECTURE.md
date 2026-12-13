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

- **Web/API and identity** — `gamas/webapp_api.py`, the `gamas/api/` package,
  `web_auth.py`, `web_rbac.py`, `web_admin.py` and `study_storage.py`. Private
  requests use opaque HttpOnly web-session cookies; mutations use CSRF
  protection. Ownership is resolved server-side and administrative roles are
  checked on every protected route. `webapp_api.make_wsgi_app` is a thin
  composer: it builds the per-app services, wraps each request in a
  `RequestContext` and dispatches it through the route table in
  `gamas/api/routes.py` (see [HTTP layer](#http-layer)).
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
- **Providers and billing** — `llm.py`, `llm_profiles.py`, `llm_quota.py`,
  `payment_gateway.py`, `billing.py` and repositories implement provider
  routing, plan/payment flows and append-only credit/reward accounting.
- **Persistence and private files** — `db.py` and `db_*` repositories use
  versioned SQL migrations and SQLite WAL. Database, uploads, payment receipts,
  job inputs and generated artifacts must remain outside public document roots.
- **Frontend/PWA** — `web/` is the React/TypeScript/Vite browser client.
  Public pages, authenticated study/library/review/account screens and
  role-gated admin/CMS screens use same-origin API paths. The service worker
  must not cache private API responses; TinyASR binaries/models are managed by
  the browser storage subsystem rather than the web server's session cache.


## HTTP layer

```text
with_security_headers (outermost, gamas/api/security.py)
  └─ make_wsgi_app.app ── RequestContext(environ, start_response, services, method, path)
       └─ Router.dispatch (gamas/api/router.py)
            1. PUBLIC routes (method + path): health, blog, plans, payment callback, auth/session
            2. non-/api/ path → static.serve_spa (SPA mount, ranges, gzip)
            3. unknown /api/ path → 404 before any credential check
            4. /api/v1/auth/*: POST only (404 otherwise) → per-IP budget + anonymous CSRF → AUTH_FORM route
            5. session gate (401) + session-bound CSRF for mutations (403) → SESSION routes, else 404
```

Each domain module in `gamas/api/` (`health`, `blog`, `library`, `review`,
`explore`, `jobs`, `admin`, `payments`, `auth`, `account`, `static`) exports a
`ROUTES` tuple of `route(methods, path-or-regex, handler, auth=...)` rows, the
same shape as `web_admin._ROUTES`; `routes.py` concatenates them. A handler
takes the `RequestContext` (settings, session/user, `ctx.run(...)` database
runner, gateway, OTP sender, limiters, lazily parsed body/query) and returns
the WSGI body, or `None` to fall through to the next route. Shared plumbing is
in `api/http.py` (cookies, CSRF check, sliding-window limiters, byte ranges,
gzip) and `api/gates.py`. `_API_PATHS`/`_API_PATH_PATTERNS` are derived from
the table, and `tests/test_api_route_contract.py` requires a snapshot row for
every route. `/api/v1/admin/*` is a single route into `web_admin.handle`,
which keeps its own permission-aware table.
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
