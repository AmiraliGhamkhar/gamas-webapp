# Gamas Web Application

Gamas is a Persian-first study workspace. Paste class notes or transcribe recordings right in your browser, then turn them into source-cited booklets and practice questions. TinyASR runs locally in the browser so audio never has to leave your machine. If you prefer, you can also upload audio, video, PowerPoint decks (narrated or not), or text-layer documents (PDF, DOCX, TXT, MD, HTML, RTF, ODT, EPUB). Submitted booklet text is stored on the server and sent to the configured LLM provider; details live in [Media, privacy and retention](ARCHITECTURE.md#media-privacy-and-retention).

## Architecture

- `web_wsgi.py` / `passenger_wsgi.py` serve the same-origin React application and WSGI API. Private endpoints use web-session cookies and CSRF protection only.
- `gamas.webapp_api` is a thin HTTP boundary over auth, account, billing, library, review, Explore, rewards, blog and booklet-job services.
- `gamas.db_*` repositories and versioned SQL migrations preserve account ownership and durable business records.
- `gamas.job_service` validates and admits text booklet jobs; `gamas.job_worker` independently claims and processes the durable queue. Jobs retain leases, heartbeats, retry/recovery behavior, cancellation, owner isolation, artifact storage and credit reservation/settlement.
- `gamas.booklet` contains the reusable planning, Global Outline, provider routing/fallback, synthesis, verification and repair pipeline. PDF/DOCX renderers are separate services.

There is no Telegram bot, client, session, or Telegram login path anywhere in this runtime. Legacy Telegram IDs stay in the database schema only so existing account ownership and billing history remain intact.

## Providers and inputs

LLM provider routing supports Gemini, AvalAI and OpenRouter. Configure provider credentials and application paths in `.env`; see [Configuration](docs/CONFIGURATION.md) and [Providers](docs/PROVIDERS.md). LLM routing also supports a generic OpenAI-compatible provider. The web queue accepts booklet text and any-input upload jobs (audio, video, presentations, documents) through the `/api/v1/media/*` routes; scanned PDFs are refused because there is no OCR.

## Local development

Python 3.11 or newer and Node.js/npm are required.

```bash
python -m venv .venv
source .venv/bin/activate             # PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -e '.[dev]'
cp .env.example .env                  # PowerShell: Copy-Item .env.example .env
cd web
npm ci
npm run dev -- --host 0.0.0.0
```

The WSGI frontend expects the built `web/dist` bundle. Run `npm run build` to create it. Run the independent booklet worker with:

```bash
python -m gamas.job_worker
```

Deploy the WSGI application and the worker as separate processes; Passenger must not run worker jobs inside web requests. See [Deployment](docs/DEPLOYMENT.md).

## Tests

```bash
python -m pytest -q
cd web && npm test && npm run build
```

See [Testing](docs/TESTING.md) and [`.github/workflows/tests.yml`](.github/workflows/tests.yml) for the full verification pipeline.

## License

Proprietary; all rights reserved. See [LICENSE](LICENSE) (`LicenseRef-Proprietary` in `pyproject.toml`).
