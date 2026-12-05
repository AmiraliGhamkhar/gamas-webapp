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
