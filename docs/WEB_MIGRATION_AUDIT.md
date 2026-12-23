# Standalone web migration audit — current state

> Describes the browser-local path only. Server transcription at `/app/media` was added later; see [data flows](../ARCHITECTURE.md#media-privacy-and-retention).

This document supersedes the pre-migration inventory below in Git history. It
records the current repository-level architecture and known deployment boundary;
it is not a production smoke-test report. Code and the current API/deployment
guides remain authoritative. The identity transition is deliberately incomplete
and is documented separately in [Identity transition](IDENTITY_TRANSITION.md)
and [Identity cutover](IDENTITY_CUTOVER.md).

## Current architecture

```text
Browser / PWA ── web session + CSRF ──> same-origin WSGI API
   ├─ TinyASR: local decode/inference and transcript editing
   └─ reviewed transcript + settings ──> durable SQLite booklet queue
                                            ↓
                                  separate booklet worker
                                            ↓
                               LLM → verify → PDF/DOCX
                                            ↓
                               private owner-scoped library
```

`passenger_wsgi.py` imports `web_wsgi.application`, which creates the SPA/API
handler from `gamas.webapp_api`. WSGI serves requests and admits bounded
jobs; it does not execute generation synchronously. `python -m
gamas.job_worker` is the independent worker entry point. The backend lives in the canonical `gamas` package and the frontend in `web/`; there is no Telegram client,
command, service, authentication path or runtime dependency. Legacy identity
columns and Telegram-origin rows are historical storage data and must not be
rewritten as part of routine deployment.

## Authentication and browser boundary

The API uses opaque HttpOnly web-session cookies for private requests and a
CSRF pair for mutations. User identity is derived from the validated session;
owner isolation and administrative role checks run on the server. The frontend
uses same-origin `/api/v1/*` routes. See [API contract](../API_CONTRACT.md),
[Permissions](PERMISSIONS.md) and [Security](SECURITY.md).

TinyASR runtime/model storage and inference are browser-local. The web booklet
queue accepts only the explicitly reviewed transcript and allowlisted settings;
it does not accept raw audio/video for transcription. Remote LLM, OTP and
payment services are separate configured integrations. The server-side ASR code
in `gamas/asr/` is dormant: nothing calls it.

## Runtime and deployment inventory

| Concern | Current implementation |
| --- | --- |
| Website/API | WSGI `passenger_wsgi.py` → `web_wsgi.application`; built React app and same-origin API. |
| Booklet work | Durable SQLite queue and separate `python -m gamas.job_worker` process. |
| State | Versioned SQLite migrations; legacy ownership keys and business history are preserved. |
| Artifacts | Private persistent directories; owner-scoped download through the API. |
| External providers | Configurable LLM, OTP and payment integrations; deployment credentials are external secrets. |
| Browser speech | TinyASR local to the browser; submitted booklet payload contains reviewed text, not source media. |
| CI | Python dependency/import, lint/type/compile, worker, migration and maintained regressions; separate frontend type/build/test job. |

Specific routes and authorization rules are maintained in `API_CONTRACT.md`.
Deployment, configuration, operations, testing and feature behavior are
maintained in `docs/DEPLOYMENT.md`, `docs/CONFIGURATION.md`,
`docs/OPERATIONS.md`, `docs/TESTING.md` and `docs/FEATURES.md`.

## Remaining boundaries and verification

- The ownership bridge still uses historical ownership keys for repositories
  and web accounts. Migration 052 is not a completed canonical-ID cutover.
  Reconciliation inventory, operator review and staged rollback evidence are
  prerequisites for any destructive identity change.
- CI and local tests do not establish that an external provider is configured,
  that a production host is correctly supervised, or that payments/OTP work
  against live credentials.
- Automated browser tests do not replace real desktop/mobile checks of WASM,
  audio codecs, storage quota, offline behavior, or model performance.
- Production deployment, restore-from-backup, worker recovery on the target
  host and real user/device flows remain operator verification tasks.

Do not restore removed Telegram dependencies/services to satisfy old audit
snapshots. Historical material under `docs/archive/` is retained as historical
context, not an operational instruction set.
