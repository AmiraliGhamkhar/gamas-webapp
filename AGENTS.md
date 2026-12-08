# Maintainer guide

Gamas is a standalone Persian-first web application with a React/Vite frontend,
Python WSGI API, SQLite persistence and a separately supervised booklet worker.
The Python package retains the historical `gamas_bot` namespace for
compatibility; do not infer or reintroduce a Telegram runtime from that name.
Read the relevant [guide](docs/README.md) and code before editing. Code is the
source of truth; update documentation that disagrees.

## Platform and runtime

- Python 3.11–3.13; Node.js 22 for the current frontend toolchain.
- Production entry points: `passenger_wsgi.py` / `web_wsgi.application` for
  HTTP, and `python -m gamas_bot.job_worker` as a separate durable job worker.
- SQLite WAL, PyAV, bounded asyncio work and private persistent filesystem
  storage. No Telegram client, bot process, watchdog or Telegram secrets.
- Runtime Python dependencies are declared in `pyproject.toml`; regenerate
  `requirements.txt` with `python -m scripts.sync_requirements`.
- Do not modify production `.env`, `data/`, receipts or backups. Historical
  migrations and identity/ownership data are preservation-sensitive.

## Request handling and jobs

- WSGI handles HTTP, session/authentication, authorization and bounded job
  admission only. Never run long booklet generation inside a web request.
- The separate worker owns durable claim/lease/heartbeat/retry/recovery,
  cancellation, artifact finalization and credit settlement. Keep its service
  and the WSGI service on the same database and private storage roots.
- Jobs have isolated state and explicit lifecycle. Admission and billing changes
  are atomic/idempotent; capacity overflow is refused clearly.
- Keep stage/provider caps independent; release slots in `finally` and make
  release idempotent. Never hold one slot while waiting for another.
- Never block the event loop: use `fileio.run_file_io` or bounded threads for
  files and bounded child processes with fixed argv and no shell for media.
- Bound uploads, source text, drafts, request bodies, timeouts and outputs.
  Refuse overflow; never silently truncate.
- Serialize `BEGIN IMMEDIATE` writes; reporting uses the query-only connection.
  Foreign keys on; IDs exact int64.

## Security and identity

- Secrets only from environment/`.env`; redact errors. Logs carry references,
  IDs, counts and durations—not keys, prompts, transcript/document text or
  receipts.
- Private paths stay outside web roots; use restrictive permissions; validate
  receipt paths and image signatures before storage.
- Authentication comes from the opaque web-session cookie, not client-supplied
  identity. Mutations require CSRF; authorization and owner checks run on the
  server for every protected request.
- Admin authorization fails closed. Keep `ADMIN_IDS` semantics aligned with
  web account ownership IDs until a reviewed replacement is implemented.
- Preserve legacy identity mappings, ledger history, referrals, job ownership
  and artifacts. Never infer account ownership from email or rewrite IDs without
  a reviewed mapping, inventory and recovery plan.
- TinyASR decoding/inference is browser-local. Do not add an implicit server
  audio-upload/STT fallback to the web booklet path.

## Billing and documents

- Credit is an integer-second, lot-aware append-only ledger. Never rewrite
  history; preserve earliest-expiry allocations and held lots. Refunds must be
  idempotent and auditable.
- Receipt approval, credit and audit commit together. Client-supplied price or
  billing fields are never authoritative.
- Keep booklet source grounding, completeness and repair gates. Preserve source
  order, numbers, units and ZWNJ; display normalization must stay idempotent.
- Store logical Unicode order—never reversed BiDi. PDF and DOCX render from the
  same validated domain model.
- Excel values are literal strings, never executable formulas. Document
  ingestion is text-layer only unless a separate OCR feature is explicitly
  designed and tested.

## Verification

Run the focused Python tests relevant to the change, then the CI-maintained
regression list in `.github/workflows/tests.yml`. For frontend changes run
`cd miniapp && npm test && npm run build`. The workflow also checks dependency
consistency, Ruff, mypy, byte compilation, clean wheel imports, migration/table
integrity and frontend build/tests. Do not claim a full historical pytest suite
passes unless full collection and execution actually succeed. Live provider,
production deployment and real-browser/device checks are separate validations
and must be reported as such.
