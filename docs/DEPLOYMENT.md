# Deployment

Gamas Bot deploys as one long-running Telegram client process plus one Passenger
WSGI app (Mini App + API) on the same host. Supported platforms: **shared Linux
hosting (cPanel)** and **Windows (PowerShell)**. There is no separate Node.js
production server, no web framework, and no external database.

## Telegram-independent initialization and maintenance

Explore data and retention are managed outside Passenger/WSGI and do not require
Telegram. After deploying a fresh database, initialize the curated Explore bank
once with the same environment and database path as the web app:

```sh
.venv/bin/python -m scripts.gamas_maintenance --seed-explore
```

The seed operation is transactional and idempotent. Schedule maintenance daily
(or at a frequency appropriate to your retention settings):

```sh
.venv/bin/python -m scripts.gamas_maintenance --maintenance
```

This performs bounded retained-data/transcript/receipt/session/OTP cleanup,
expires stale gateway payments, prunes old terminal jobs, and checkpoints the
SQLite WAL. It uses the same repository and configured database as the web app.
For a worker-hosted operation, `python -m gamas_bot.job_worker --maintenance`
performs the same sweep; `--seed-explore` also seeds before maintenance.
Passenger imports and serves requests only; do not put these commands in WSGI
startup hooks.

### cPanel scheduled maintenance and worker supervision

Use cPanel Cron Jobs for the daily maintenance command above. For the durable
worker, use the cPanel **Terminal** / supported background-process interface to
start `.../.venv/bin/python -m gamas_bot.job_worker` and configure the host's
process monitor/watchdog to restart that exact command if it exits. If the
provider does not permit persistent processes, schedule
`.../.venv/bin/python -m gamas_bot.job_worker --once` at a frequent interval
with an execution window adequate for a job (the worker safely exits if another
worker owns its lock). Do not use a web request or Passenger startup as a
watchdog. Worker shutdown is signal-aware and releases in-flight leases for
safe retry; OS lock ownership is released on process exit/crash.

### systemd worker supervision

On a systemd host, install `deploy/gamas-job-worker.service` after adapting its
user, checkout, environment and writable data paths. Enable it with
`systemctl enable --now gamas-job-worker`; systemd restarts unexpected exits and
SIGTERM triggers graceful worker shutdown. Schedule
`scripts.gamas_maintenance --maintenance` separately with a systemd timer or
cron; maintenance is not coupled to worker or Telegram availability.

## Web booklet worker status

The Web API durably admits transcript-only jobs; a separate process executes
those jobs through the existing booklet core:

```sh
python -m gamas_bot.job_worker          # long-running service
python -m gamas_bot.job_worker --once   # one claim, suitable for a scheduled runner
```

Use the same environment, private database and provider configuration as the
WSGI app. Supervise the long-running command independently (or schedule `--once`
with an execution window sufficient for document generation). The worker claims
Web/system jobs, maintains leases/heartbeats, and recovers expired leases; it does
not start Telethon. WSGI/Passenger never launches a worker or executes LLM work in
a request. Without a running/scheduled worker, accepted jobs remain queued.
Back up private `job_inputs/` beside the database together with SQLite: these are
full transcript sources for long queued jobs and retries, not disposable scratch
files. Keep that directory outside the public static root and retain it until
associated jobs can no longer be retried. No new database migration is required.
See [Web integration status](WEB_INTEGRATION_STATUS.md) for external prerequisites.

## Local TinyASR assets

The browser transcription feature needs the GPL-3.0-or-later TinyASR runtime and
model files. They are not committed. Fetch and verify them with:

```bash
python3 scripts/fetch_tinyasr_assets.py   # writes miniapp/public/tinyasr/
```

The miniapp then serves them at `/tinyasr/models/...` and `/tinyasr/wasm/...`,
which is what `miniapp/src/tinyasr/manifest.ts` expects by default. For
production, copy `miniapp/public/tinyasr/` to `miniapp/dist/tinyasr/` (the SPA
layer publishes `.wasm`/`.tzf`/`.gz`) or set
`VITE_TINYASR_MODEL_BASE_URL` / `VITE_TINYASR_WASM_BASE_URL` to an HTTPS origin
and rebuild. Redistributing those files triggers GPL-3.0-or-later obligations.

Multi-threaded recognition additionally needs the page to be cross-origin
isolated: serve `Cross-Origin-Opener-Policy: same-origin` and
`Cross-Origin-Embedder-Policy: require-corp` (or `credentialless`) on the app
and on the asset origin. Without those headers the app automatically uses the
single-threaded WASM build; it never assumes `SharedArrayBuffer` is usable.
Asset responses should also send `Accept-Ranges: bytes` so an interrupted model
download can resume.

## Platform requirements

- Python 3.11–3.13
- Terminal/SSH, cron or Task Scheduler, background processes, outbound TCP 443
  to Telegram and the AI providers
- PyAV wheels/install support for the selected Python/platform (media decode/encode runs in the bundled Python worker; no system `ffmpeg` executable is required)

Install outside every web root (`public_html`, `www`, `htdocs`, `httpdocs`).
Keep `.env` at `chmod 600` and `data/` at `chmod 700`.

Set `TELEGRAM_BOT_TOKEN`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, numeric
`ADMIN_IDS`, and at least one STT key. The complete variable inventory is
[`.env.example`](../.env.example); see [Configuration](CONFIGURATION.md) for the
setup map. Restart after every `.env` change.

## cPanel deployment

### Install

```bash
cd "$HOME"
git clone https://github.com/AmiraliGhamkhar/Gamas_bot.git gamas_bot
cd "$HOME/gamas_bot"
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
nano .env
```

Use the interpreter that cPanel → Setup Python App shows if `python3.11` is
missing (for example
`/home/USER/virtualenv/gamas_bot/3.11/bin/python`), or one from
`ls /opt/alt/python*/bin/python3*`.

### Validate

```bash
python -m scripts.cpanel_preflight
python -m gamas_bot --check
python -m gamas_bot
```

`cpanel_preflight` checks Python version, packages, permissions, free disk,
web-root placement, the instance lock and Telegram reachability, and prints
`PASS`/`WARN`/`FAIL`. Fix every `FAIL`. Then send `/start` and a short voice
note; check the transcript button on the final results screen. Stop with
**Ctrl+C** and wait for `stopped` before enabling cron.

For low-memory profiles, apply the tested settings in [Operations](OPERATIONS.md#host-sizing) before preflight.

### Cron watchdog (once per minute)

cPanel → Cron Jobs → Add New Cron Job, common settings **Once Per Minute**.
Command field, replacing `USER`:

```bash
/home/USER/gamas_bot/.venv/bin/python /home/USER/gamas_bot/scripts/ensure_running.py >/dev/null 2>&1
```

Equivalent crontab line:

```cron
* * * * * /home/USER/gamas_bot/.venv/bin/python /home/USER/gamas_bot/scripts/ensure_running.py >/dev/null 2>&1
```

The watchdog refuses a second instance, throttles failed restarts (45 s), and
defers the spawn while free memory is below 64 MiB. Use the absolute
interpreter path: cron has no activated virtualenv and no `PATH` from your
shell.

### cPanel Python App (root frontend and API)

`passenger_wsgi.py` exports `application` from `web_wsgi.py`. It serves the
built frontend at `/`, static assets from `miniapp/dist/`, and the API at
`/api/`. It does not start the Telegram bot or a worker. Extensionless frontend
routes return the SPA shell; unknown API paths and missing assets return 404.
The shallow health check is `GET /api/health` (deep DB check `/api/v1/healthz`).

**Scope:** the build serves the public React website, the independent web
session screens (register, login, recovery, logout) and the authenticated
workspace/admin screens, all against the typed `/api/v1/*` web API with
cookie sessions and CSRF. Booklet submission/status/Library downloads are wired;
the separate worker above must be running for generation. There is no Web payment
gateway, so online purchase remains unavailable. The legacy bot can still be run separately when required; the
cron watchdog above is for that bot, not for Passenger.

**cPanel “Setup Python App” configuration**

| Field | Value |
| --- | --- |
| Python version | 3.11–3.13 |
| Application root | `/home/USER/gamas_bot` (repository root, outside `public_html`) |
| Application URL | HTTPS domain/subdomain root |
| Application startup file | `passenger_wsgi.py` |
| Application entry point | `application` |

Install dependencies in the app virtualenv and build the frontend:

```bash
cd /home/USER/gamas_bot
.venv/bin/pip install -r requirements.txt
cd miniapp
npm ci
npm run build
```

Place the resulting `miniapp/dist/` at that exact path outside `public_html`;
its Vite base is `/`. Restart the Python App with cPanel's **Restart** control
after each code, dependency, environment or frontend build update. Passenger
only serves the dist directory; keep `.env`, databases, private assets, logs,
sessions and receipts outside it and outside the public web root. Terminate
TLS at the configured HTTPS host and configure the hosting proxy securely.
The frontend ships an installable PWA: `miniapp/dist/` carries `manifest.webmanifest`,
the service worker (`sw.js`), icons and `offline.html`, and the Python layer
publishes them with the types and `no-store` caching described in [PWA](PWA.md).
The worker never caches authenticated API responses, private downloads or
TinyASR model artifacts. There
is a separate durable job worker launcher as documented above; never start
long-running work inside a Passenger request.

The public website does not load the Telegram SDK, and the legacy Mini App
source is not mounted by this frontend entry point.
For updates and rollback, use [Operations](OPERATIONS.md#updates).

### Permissions and disk

```bash
chmod 600 .env
chmod 700 data
du -sh data            # database, session, receipts, logs
df -h "$HOME"
```

## Windows deployment (PowerShell)

### Install

```powershell
git clone https://github.com/AmiraliGhamkhar/Gamas_bot.git
Set-Location Gamas_bot
py -3.12 -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install --upgrade pip
.\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

Install somewhere private, for example `C:\gamas\Gamas_bot` — not inside a
OneDrive/Dropbox folder or any folder shared with other accounts.

Edit `.env` using [Configuration](CONFIGURATION.md) and `.env.example` as the
settings reference. `ADMIN_IDS` must contain numeric Telegram user IDs, not
usernames.

### Check, then run

```powershell
.\\.venv\\Scripts\\python.exe -m gamas_bot --check
.\\.venv\\Scripts\\python.exe -m gamas_bot
```

`--check` is offline: it verifies packages, configuration, paths and the
effective provider order, but not live keys. Fix every `FAIL`, review every
`WARN`. Then send `/start` and a short voice note. Stop with **Ctrl+C** and
wait for shutdown.

### Keep it running after a reboot (Task Scheduler)

```powershell
$py     = "$PWD\.venv\Scripts\python.exe"
$script = "$PWD\scripts\ensure_running.py"
schtasks /Create /SC MINUTE /MO 1 /TN "GamasBot" /TR "`"$py`" `"$script`"" /F
Start-ScheduledTask -TaskName "GamasBot"
```

Remove before maintenance with
`Unregister-ScheduledTask -TaskName "GamasBot" -Confirm:$false`.

For safe updates and rollback, use [Operations](OPERATIONS.md#updates).

## Telegram BotFather configuration (Mini App)

The current public website build does not mount the legacy Telegram Mini App.
Do not point a BotFather Mini App menu at this build expecting the former
Review, Library, Explore or Account tabs. A separately maintained legacy
frontend deployment is required until independent web features are available.

For API health routes and responses, see [API contract](../API_CONTRACT.md#health).
For passive monitoring, see [Operations](OPERATIONS.md#monitoring).

## Smoke test checklist

1. `python -m gamas_bot --check` passes and the bot starts without startup errors.
2. `/start` responds and a supported short audio upload completes transcription.
3. The public website opens at `/`; the blog reads from the public API.
4. Protected API requests require authentication; independent login is not yet available.
5. Payment, admin and referral bot workflows must be tested separately.

For supported features and tab behavior, see [Features](FEATURES.md).

## Related

- [Operations](OPERATIONS.md) — start/stop, updates, backups and restore, logs,
  monitoring, retention and host sizing.
- [Troubleshooting](TROUBLESHOOTING.md) — symptom → fix reference.
- [Configuration](CONFIGURATION.md) and [`.env.example`](../.env.example) — setup map and variable inventory.
- [Providers](PROVIDERS.md) — model routes, quotas and fallback behavior.
