# Configuration

`.env.example` is the authoritative inventory of supported environment
variables and their code defaults. Copy it to `.env`, set only the values your
deployment needs, and keep credentials private. Process environment variables
override `.env`; settings are loaded at startup, so restart after edits.

Run `python -m gamas_bot --check` for offline configuration diagnostics. It
does not verify live provider credentials. The default database is
`data/gamas_v3.db`; set `DB_PATH` only when deliberately selecting another
location, and include that path in backups.

## Configuration by topic

- **Provider credentials, model overrides, route order, quotas and fallback
  behavior:** [Providers](PROVIDERS.md). The dedicated variables and their
  defaults are in `.env.example`; retired generic variables do not activate a
  route.
- **Plan prices, durations and billing behavior:** [Billing](BILLING.md#the-unit-and-standard-catalog).
  `PLAN_*` overrides are described by the plan catalog in code and reflected in
  `.env.example`.
- **Host sizing, retention, backups, runtime toggles and monitoring:**
  [Operations](OPERATIONS.md).
- **Install, process supervision and Mini App deployment:**
  [Deployment](DEPLOYMENT.md).
- **Document request/output budgets and booklet pipeline settings:**
  [Booklet pipeline](BOOKLET_PIPELINE.md#4-the-limit-taxonomy) and
  [Providers](PROVIDERS.md).

## Independent web identity

Web registration, login, sessions and password recovery are served by
`gamas_bot/webapp_api.py` over opaque, HttpOnly session cookies with
double-submit CSRF (see [API contract](../API_CONTRACT.md#web-sessions)); the
Telegram `initData` path remains supported for the bot's Mini App. Web
accounts join the existing ownership keys and never rewrite historical
Telegram identity records; see [Identity transition](IDENTITY_TRANSITION.md).

- `GAMAS_OTP_OUTBOX_DIR` selects the one-time-code delivery channel for web
  email verification and password recovery. Empty (the default) means no
  delivery provider is configured: `password/recovery`, `verify/email/resend`
  and friends answer `503 delivery_unavailable` instead of pretending a
  message was sent, and registration simply leaves the account unverified.
  Setting a directory enables the development outbox: each delivered code is
  written as a `0600` file that must never be web-reachable. Production must
  integrate a real email provider (`OtpSender` in `gamas_bot/web_auth.py`).

## Mini App URL and Telegram settings

Configure the Mini App launch URL in BotFather's **Menu Button** settings; the
bot does not create an inline Mini App button.

- `WEBAPP_URL` is retained as a legacy deployment-origin setting. Setting it
  does not add a button to bot messages.
- `BOT_USERNAME` is the bot username without `@` (default `Gamas_bot`). The
  Mini App uses it to build invite, share, support and credit-purchase deep links.
- Passenger serves the public site under `/`; same-origin API requests use
  relative `/api/v1/*` paths. The legacy Mini App is not mounted by this build.

See [Deployment](DEPLOYMENT.md#telegram-botfather-configuration-mini-app) for
BotFather and build instructions.

## Learning validation

Generated quizzes require nonempty source text and valid `medium` or `hard`
difficulty by default. Persian and English aliases are normalized; malformed
question/option data and unrecognized difficulty values are rejected. Legacy
reader options do not weaken the production generation contract.

## Durable job queue

The SQLite-backed durable queue (`jobs` table, migration `048_durable_jobs.sql`)
reuses `MAX_ACTIVE_JOBS`, `MAX_ACTIVE_JOBS_PER_USER`, and `MAX_QUEUED_JOBS` for
worker concurrency and global backlog ceilings, and adds the following optional
tuning variables (all have safe defaults for a 2 GB cPanel/shared Linux host):

- `JOB_LEASE_SECONDS` (default `120`, range `10..3600`): lease duration held by
  a claimed running job before crash recovery reclaims it.
- `JOB_HEARTBEAT_INTERVAL_SECONDS` (default `30`, range `1..1800`): interval
  between lease-renewal heartbeats; must be strictly less than
  `JOB_LEASE_SECONDS` (recommended `<= JOB_LEASE_SECONDS / 2`).
- `JOB_POLL_INTERVAL_SECONDS` (default `2`, range `0.1..60`): maximum idle poll
  interval when no job wakes a worker locally.
- `JOB_RECOVERY_INTERVAL_SECONDS` (default `30`, range `1..600`): interval
  between expired-lease recovery sweeps.
- `JOB_DEFAULT_MAX_ATTEMPTS` (default `3`, range `1..20`): default total claim
  attempts (initial execution plus retries) for newly submitted durable jobs.
- `JOB_RETRY_BASE_SECONDS` (default `10`, range `0..600`) and
  `JOB_RETRY_MAX_SECONDS` (default `300`, range `1..86400`): bounds for
  exponential backoff with jitter on transient failures.
- `JOB_MAX_PENDING_PER_USER` (default `3`, range `1..100`): per-user active
  (`queued` + `running` + `retry_wait`) job limit enforced at admission.
- `JOB_MAX_PAYLOAD_BYTES` (default `65536`, range `1024..1048576`): maximum
  serialized UTF-8 JSON size per job payload.
- `JOB_SHUTDOWN_GRACE_SECONDS` (default `30`, range `0..300`): time a stopping
  standalone worker (`python -m gamas_bot.job_worker`) waits for in-flight jobs
  before cancelling and releasing their leases back to `queued`.

