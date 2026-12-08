# Gamas Web Application

Gamas is a Persian-first study workspace. Users can paste study text, extract text from PDF/DOCX/PPTX files, generate source-grounded booklets, review questions, explore learning material, manage credits and payments, and use the account and support features available in the web application. TinyASR transcription runs in the browser; raw audio/video is not uploaded to the backend for transcription.

## Architecture

- `web_wsgi.py` / `passenger_wsgi.py` serve the same-origin React application and WSGI API. Private endpoints use web-session cookies and CSRF protection only.
- `gamas_bot.webapp_api` is a thin HTTP boundary over auth, account, billing, library, review, Explore, rewards, blog and booklet-job services.
- `gamas_bot.db_*` repositories and versioned SQL migrations preserve account ownership and durable business records.
- `gamas_bot.job_service` validates and admits text booklet jobs (including text extracted in the browser from supported documents); `gamas_bot.job_worker` independently claims and processes the durable queue. Jobs retain leases, heartbeats, retry/recovery behavior, cancellation, owner isolation, artifact storage and credit reservation/settlement.
- `gamas_bot.booklet` contains the reusable planning, Global Outline, provider routing/fallback, synthesis, verification and repair pipeline. PDF/DOCX renderers and document extraction remain separate services.

There is no Telegram client, bot startup process, session, intake/delivery worker or Telegram authentication path. Historical account IDs and Telegram-origin records remain in the database schema so existing ownership and history are not rewritten.

## Providers and inputs

LLM provider routing supports Gemini, AvalAI and OpenRouter. Configure provider credentials and application paths in `.env`; see [Configuration](docs/CONFIGURATION.md) and [Providers](docs/PROVIDERS.md). The web booklet queue accepts text and supported study documents, not raw audio/video. Browser TinyASR is an independent client-side feature.

## Local development

Python 3.11 or newer and Node.js/npm are required.

```bash
python -m venv .venv
source .venv/bin/activate             # PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -e '.[dev]'
cp .env.example .env                  # PowerShell: Copy-Item .env.example .env
cd miniapp
npm ci
npm run dev -- --host 0.0.0.0
```

The WSGI frontend expects the built `miniapp/dist` bundle. Run `npm run build` to create it. Run the independent booklet worker with:

```bash
python -m gamas_bot.job_worker
```

Deploy the WSGI application and the worker as separate processes; Passenger must not run worker jobs inside web requests. See [Deployment](docs/DEPLOYMENT.md).

## Tests

```bash
# Maintained Python regression selection is listed in .github/workflows/tests.yml
cd miniapp && npm test && npm run build
```

Some historical test modules still import the removed transport and cannot collect against this backend. CI explicitly runs the maintained web-auth, booklet, document, billing and repository regression selection; the legacy modules are not a supported test gate.
