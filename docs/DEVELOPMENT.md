# Development

See [Architecture](../ARCHITECTURE.md) for runtime boundaries and data flow. This guide maps the standalone web application and its worker.

## Code map (`gamas/`)

| Area | Modules |
| --- | --- |
| Web startup/config | `web_wsgi.py`, `passenger_wsgi.py`, `config`, `logging_config` |
| HTTP and identity | `webapp_api` (composer), `api/` (router, gates, one module per API domain), `web_auth`, `web_rbac`, `web_admin`, `otp_delivery` |
| Durable booklet jobs | `job_service`, `job_worker`, `db_jobs`, `protocols`, `maintenance` |
| Booklet domain | `booklet/`, `booklet_service`, `notes`, `notes_evidence`, `booklet_output`, `billing` |
| Text and document extraction | `doc_extract`, `document_model`, `presentations`, `textnorm`, `transcript` |
| Rendering and office | `document/`, `docx_export`, `notes_pdf`, `notes_typst`, `pdf_export`, `office`, `office_ai`, `office_notes` |
| Quiz, review and Explore | `learning`, `learning_html`, `review_sheet`, `review_sheet_html`, `explore_*`, `rewards` |
| Persistence | `db` facade, `db_core`, `db_*` repositories, versioned migrations |
| Browser app | `web/` (React, TypeScript, Vite, browser TinyASR) |

There is no Telegram client, bot composition root, Telegram event router, session manager, intake/delivery worker, Telegram auth module or watchdog. The durable server queue is for booklet generation and directly required operations only.

## Maintainer invariants

The canonical engineering and security rules are in [Maintainer guide](../AGENTS.md). HTTP handlers stay thin and live in the `gamas/api/` module of their domain: add a route by appending a `route(...)` row to that module's `ROUTES` and a row to `tests/test_api_route_contract.py` (the coverage tests fail otherwise); domain services depend on repository protocols; identity is explicit per call, never global mutable state. Queue state and credit reservations/settlements remain durable and transactional.

## Dependencies and checks

`pyproject.toml` is the single Python dependency source; `requirements.txt` is generated:

```bash
python -m scripts.sync_requirements --check
.venv/bin/ruff check gamas scripts
.venv/bin/pytest -q <focused-web-or-domain-test-files>
cd web && npm test && npm run build
```

Telethon is not a runtime or development dependency. Test selection should cover cookie/CSRF auth, booklet jobs, account ownership, billing/ledger, document extraction, rendering, providers, quiz/review, Explore, blog, admin and artifact storage.

## Migrations

SQL migrations are additive and versioned under `migrations/v3/`. Preserve existing business data and ownership keys; do not renumber synthetic web-account IDs or blindly replace legacy `users.telegram_id` references. Any identity-schema migration requires a separately audited mapping, collision handling and rollback plan.
