# Deployment

Gamas runs as a standalone web application with an independently managed booklet worker. There is no Telegram process, bot session, watchdog, or message-delivery service.

## Components

1. **WSGI frontend/API** — Passenger or another WSGI host serves `passenger_wsgi.py`; it mounts `web_wsgi.application`. Build the frontend first (`cd web && npm ci && npm run build`). The WSGI process serves HTTP only and does not start the worker or call model providers for queued work.
2. **Booklet worker** — run `python -m gamas.job_worker` as a separate systemd service or supervised process. It handles durable booklet jobs, including lease recovery, retries, cancellation, persisted artifacts and credit settlement. `--once` claims at most one available job; `--sync-plans` refreshes the configured plan catalog; `--maintenance` runs maintenance only.
3. **SQLite and private storage** — keep `.env`, the database, job inputs, receipts and artifacts outside public document roots. Back up the database and private artifact directory together. Do not rewrite legacy user IDs or delete historical Telegram-origin rows as part of deployment.

The repository includes `deploy/gamas-job-worker.service` as a sample worker unit. Adjust its user, paths, environment file and write permissions for the host. The web server and worker must use the same database and private artifact roots.

## Configuration and startup checks

Copy `.env.example` to `.env`, set the provider credentials required for your deployment, and restrict file permissions (`chmod 600 .env`). Configure an OTP delivery provider before enabling verification/recovery flows. Do not add Telegram bot credentials; the application does not consume them.

Run the environment preflight before starting services:

```bash
python scripts/cpanel_preflight.py --offline
```

The exit code is `1` only when a check reports `FAIL`; warnings do not block.
No speech-recognition credential or provider is required. The preflight checks
Python and packages, configuration, storage permissions, the worker lock and
media-library tooling.

Run a one-shot worker smoke check against an isolated test database before production rollout:

```bash
python -m gamas.job_worker --once
```

## Production rollout sequence

1. Provision a dedicated Linux account and a release directory. Put `.env`, the
   SQLite database, temporary uploads/job inputs, payment receipts and generated
   artifacts in private writable paths outside the public web root. Install the
   supported Python version and Node.js/npm; configure a real backup destination.
2. Install the Python app dependencies from the checked-in metadata and build
   the browser app from the repository root:

   ```bash
   python -m venv .venv
   . .venv/bin/activate
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   cd web
   npm ci
   python ../scripts/fetch_tinyasr_assets.py
   npm run build
   cd ..
   ```

   The TinyASR fetch step downloads only the pinned browser assets described in
   [TinyASR](TINYASR.md); review its license and serve them from the configured
   same-origin or approved HTTPS asset path. Do not commit downloaded model
   binaries or expose private user files in `web/public`.
3. Copy `.env.example` to `.env`, set private paths, `GAMAS_ENV=production`,
   required LLM credentials, an OTP delivery provider, payment settings if
   checkout is enabled, and the initial web `ADMIN_IDS` after registering the
   account. Web session secrets are generated randomly and stored as digests;
   configure HTTPS at the WSGI host/reverse proxy and forward the trusted HTTPS
   scheme so session cookies receive the `Secure` flag. Keep `.env`
   owner-readable only. Do not configure development OTP outbox or payment
   sandbox modes in production. If a proxy or CDN hides visitor addresses, set
   `GAMAS_TRUSTED_PROXIES` ([Rate limiting](SECURITY.md#rate-limiting)).
4. Run the offline preflight against the production configuration, and take a
   verified backup before applying migrations. The application applies additive
   SQL migrations when the database connects; use this explicit one-off command
   to migrate without starting a worker or claiming a queued job:

   ```bash
   python scripts/cpanel_preflight.py --offline
   python - <<'PY'
   import asyncio
   from gamas.config import from_env
   from gamas.db import Database

   async def main():
       db = Database(from_env().db_path)
       try:
           await db.connect()
       finally:
           await db.close()

   asyncio.run(main())
   PY
   ```

   `DB_PATH` and all private data roots must be identical for WSGI and worker
   processes. Review additive migration output and the rollback plan; do not run
   destructive identity rewrites.
5. Configure the WSGI host to import `passenger_wsgi.application` (or
   `web_wsgi.application`), serve the built `web/dist` SPA, pass the private
   environment through to the process, and route `/api/*` to the same WSGI
   application. Ensure SPA deep links work and the API is not cached by a CDN.
6. Install and enable `deploy/gamas-job-worker.service` after adjusting its
   account, working directory, virtualenv and environment-file paths. Start the
   WSGI host and worker as separate supervised processes; never add worker
   execution to a request hook or web startup callback.
7. Verify `/api/v1/healthz`, login/session and CSRF behavior, a small queued job
   through completion, owner-scoped artifact download, worker logs and admin
   queue visibility. Then verify backup/restore on an isolated copy. Live OTP,
   payment and LLM checks require staging credentials and must be recorded
   separately from automated test results.

## Operational notes

- Allow outbound HTTPS to the configured LLM, payment and OTP providers.
- Keep the booklet queue bounded and size worker concurrency for the available memory and provider limits.
- Monitor worker logs and the admin job dashboard for repeated failures or lease recovery.
- TinyASR runs in the browser; server transcription is optional ([setup](CPANEL.md#speech-recognition)). Uploaded media and submitted text are stored on the server, and text is sent to the configured LLM provider; reflect this in your privacy notice ([data flows](../ARCHITECTURE.md#media-privacy-and-retention)).
- Schedule retention maintenance (for example a daily cron running `python -m gamas.job_worker --maintenance`); the worker does not run it by itself.
- Upgrading from a release with earlier `/api/v1/media/*` routes: restart web and worker together and review [data left by server transcription](CPANEL.md#data-left-by-server-transcription).
- Preserve the database and private artifacts through application upgrades. Review additive migrations and identity ownership before any storage migration.
