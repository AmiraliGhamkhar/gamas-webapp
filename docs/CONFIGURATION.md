# Configuration

`.env.example` is the authoritative inventory of supported environment
variables and their code defaults. Copy it to `.env`, set only the values your
deployment needs, and keep credentials private. Process environment variables
override `.env`; settings are loaded at startup, so restart after edits.

Run `python scripts/cpanel_preflight.py --offline` for local environment diagnostics. It does not verify live provider credentials. The default database is
`data/gamas_v3.db`; set `DB_PATH` only when deliberately selecting another
location, and include that path in backups.

## Where the settings code lives

`gamas/config.py` is the composition root: it exposes `Settings` (one frozen
dataclass with one field per setting), `from_env`, `from_web_env` and the
`check*` validators, and it re-exports every constant and helper the rest of
the code imports from it. The parsing itself lives in `gamas/settings/`:

| Module | Owns |
| --- | --- |
| `primitives.py` | the only readers of `os.environ` (`env_int`, `env_float`, `env_bool`, path anchoring, `PROJECT_DIR`) |
| `constants.py` | shipped defaults, model ids, provider policy tables and `PLAN_ENV_FIELDS` |
| `resolvers.py` | one raw string to one validated value (`NOTE_QUALITY_GATE`, `NOTE_PDF_ENGINE`, ...) |
| `providers.py` | `NOTE_PROVIDERS` routing, base-URL healing, `NoteRoute` |
| `auth`, `storage`, `limits`, `presentation`, `notes`, `raw_text`, `office`, `payments`, `learning`, `retention`, `support`, `llm`, `workers` | one frozen dataclass plus its `from_env` parser per domain |
| `domains.py` | `DOMAINS`, `ALIASES` and the `settings.<domain>` views |

Every setting is still read as a flat attribute (`settings.note_concurrency`),
so existing code and operator scripts are unaffected. Domains are also
available as typed views: `settings.notes.note_concurrency`,
`settings.storage.db_path`, `settings.payments.plan_values`.

Adding a setting means adding one field and one line to the domain that owns
it, plus a `.env.example` entry: `tests/test_config_consistency.py` fails if a
variable the code reads is undocumented (or a documented one is unread), and
`tests/test_settings_domains.py` fails if a `Settings` field belongs to no
domain or to two.

## Configuration by topic

- **Text-generation provider credentials, model overrides, route order, quotas
  and fallback behavior:** [Providers](PROVIDERS.md). These LLM routes generate
  booklet content; they are not speech recognizers.
- **Speech recognition:** browser TinyASR stays on-device (build-time
  `VITE_TINYASR_*` asset locations). Server transcription (`/app/media`) uses
  the `ASR_*`, server `TINYASR_*`, `DEEPGRAM_*` and `SPEECHMATICS_*` variables;
  see [Providers: server speech-to-text](PROVIDERS.md#server-speech-to-text-providers).
  `AUDIO_PREPROCESS` and `AUDIO_STEREO` are library-only.

## Choosing providers

Both pipelines keep their historic policy unless you opt in to an explicit
order. Keys stay in the environment; the admin status page shows which
providers are configured without revealing any secret.

| Goal | Settings |
| --- | --- |
| Booklets through any OpenAI-compatible API (OpenAI, OpenRouter, vLLM, Ollama) | `LLM_PROVIDER=openai_compatible`, `OPENAI_COMPAT_BASE_URL` (with `/v1`), `OPENAI_COMPAT_MODEL`, optional `OPENAI_COMPAT_API_KEY`, `OPENAI_COMPAT_HEADERS`, `OPENAI_COMPAT_TIMEOUT_SECONDS`, `OPENAI_COMPAT_STRUCTURED_OUTPUT`, `OPENAI_COMPAT_CONTEXT_TOKENS` / `OPENAI_COMPAT_MAX_OUTPUT_TOKENS` |
| Booklets through Gemini or AvalAI first | `LLM_PROVIDER=gemini` (or `avalai`) plus that provider's `*_API_KEY` |
| A fallback chain | `LLM_FALLBACK=gemini,avalai` (ordered; `none` = no fallback) |
| Historic task-priority routing | leave `LLM_PROVIDER` unset; `NOTE_PROVIDERS` applies |
| Speech-to-text through one provider | `ASR_PROVIDER=tinyasr\|deepgram\|speechmatics` (+ its key; external providers also need `ASR_ALLOW_EXTERNAL_TRANSFER=true` and user consent) |
| Speech-to-text fallback | `ASR_FALLBACK=speechmatics,tinyasr` |
| Per-provider ASR deadlines | `DEEPGRAM_TIMEOUT_SECONDS`, `SPEECHMATICS_TIMEOUT_SECONDS` (0 = `ASR_EXTERNAL_REQUEST_TIMEOUT`) |

A selected provider that cannot run (missing key, base URL, model, transfer
switch, or a Deepgram model without Persian such as `nova-2`) is reported by
name by `--check`, at startup and on the admin status page, and skipped at
runtime. Credentials in `OPENAI_COMPAT_BASE_URL`, or plain HTTP to a public
host, refuse startup. The application has no runtime (database-stored)
provider settings: change these variables and restart.
- **Credit packs, pack prices and operation tariffs (credits):** [Billing](BILLING.md#credit-packs).
  `PLAN_*` overrides are described by the plan catalog in code and reflected in
  `.env.example`.
- **Host sizing, retention, backups, runtime toggles and monitoring:**
  [Operations](OPERATIONS.md).
- **Install, process supervision and web application deployment:**
  [Deployment](DEPLOYMENT.md).
- **Document request/output budgets and booklet pipeline settings:**
  [Booklet pipeline](BOOKLET_PIPELINE.md#4-the-limit-taxonomy) and
  [Providers](PROVIDERS.md).

## Independent web identity

`ADMIN_IDS` is a comma-separated allowlist of internal account ownership IDs
that receive `super_admin`; it is not a Telegram-ID list. Register an initial
web account, read its `user_id` from the authenticated account response, then
add that ID to the private environment and restart the WSGI/worker processes.
Do not convert legacy Telegram IDs into admin grants automatically.

Web registration, login, sessions and password recovery are served by
`gamas/webapp_api.py` over opaque, HttpOnly session cookies with
double-submit CSRF (see [API contract](../API_CONTRACT.md#web-sessions)). There is
no Telegram `initData` authentication path, Telegram client, bot startup, or
Telegram delivery mode. The web process and durable worker require no Telegram
credentials or SDK. Web accounts continue to use the existing ownership key;
legacy identity and transaction rows are not rewritten (see
[Identity transition](IDENTITY_TRANSITION.md)). Legacy Telegram ownership columns
are retained as historical database compatibility fields, not as a supported
login or messaging interface.

### One-time-code delivery

OTP codes (email verification and password recovery) travel through the
provider-independent `OtpSender` interface in `gamas/otp_delivery.py`.
`GAMAS_OTP_PROVIDER` selects the channel (`auto` by default: smtp, then http,
then the outbox):

- **`smtp` — production** (any SMTP relay: cPanel mail, Amazon SES SMTP,
  Postmark, …). Required: `GAMAS_OTP_SMTP_HOST`, `GAMAS_OTP_SMTP_FROM`.
  Optional: `GAMAS_OTP_SMTP_PORT` (587), `GAMAS_OTP_SMTP_USER` +
  `GAMAS_OTP_SMTP_PASSWORD` (both or neither), `GAMAS_OTP_SMTP_STARTTLS` (1),
  `GAMAS_OTP_SMTP_SSL` (0; implicit TLS, mutually exclusive with STARTTLS),
  `GAMAS_OTP_SMTP_TIMEOUT_SECONDS` (10), `GAMAS_OTP_SMTP_MAX_ATTEMPTS` (2,
  transient failures only).
- **`http` — production** (any JSON delivery API: Resend, Brevo, Mailgun, …).
  Required: `GAMAS_OTP_HTTP_URL`, `GAMAS_OTP_HTTP_API_KEY`. Optional:
  `GAMAS_OTP_HTTP_AUTH_HEADER` (`Authorization`), `GAMAS_OTP_HTTP_AUTH_SCHEME`
  (`Bearer`; empty for raw header keys like `X-API-Key`), `GAMAS_OTP_HTTP_FROM`,
  `GAMAS_OTP_HTTP_TEMPLATE` (the provider's JSON request body; string values
  may contain `{to}`, `{subject}`, `{text}`, `{code}`, `{purpose}` and
  `{from}`, substituted with correct JSON escaping), `GAMAS_OTP_HTTP_TIMEOUT_SECONDS`
  (10), `GAMAS_OTP_HTTP_MAX_ATTEMPTS` (2). The endpoint must be HTTPS; plain
  HTTP is accepted for loopback hosts only, for integration tests.
- **`outbox` — development/test only.** `GAMAS_OTP_OUTBOX_DIR` names a private
  directory that receives each delivered code as a `0600` file; it must never
  be web-reachable. The outbox is **refused at startup when `GAMAS_ENV` is
  `production`** (or `prod`) — development and production delivery cannot
  cross.

With no provider configured the dependent flows answer `503
delivery_unavailable` honestly (`password/recovery`, `verify/email/resend`),
and registration simply leaves the account unverified. Present-but-invalid
configuration (missing host/key, bad port, outbox in production) fails fast at
startup with an error naming the offending variable; error messages and logs
never carry codes or credentials.

Codes are 6 digits from `secrets`, stored only as scrypt digests, valid 10
minutes, single-use (race-proof), attempt-capped (5), with a 60-second resend
cooldown and a 10-codes-per-hour per-account budget.

**Required production environment variables** (supply the credential values
separately; they are not in this repository):

```
GAMAS_ENV=production
GAMAS_OTP_PROVIDER=smtp            # or http
GAMAS_OTP_SMTP_HOST=smtp.provider.example
GAMAS_OTP_SMTP_FROM="Gamas <no-reply@yourdomain.example>"
GAMAS_OTP_SMTP_USER=…              # if the relay authenticates
GAMAS_OTP_SMTP_PASSWORD=…
```

**Staging verification checklist** — do not report production OTP delivery as
working until all of these pass with the real provider credentials:

1. `python -m unittest tests.test_otp_delivery` passes (provider contract and
   local SMTP/HTTP integration).
2. One real code is delivered to a staging inbox within the SMTP/HTTP timeout,
   and `sender.last_status.outcome` is `delivered`.
3. The verification and password-recovery flows complete end to end against
   the staging database with the production provider configuration.
4. The outbox is not configured on the production host, and
   `GAMAS_ENV=production` refuses to start if it is.

## Web origin and private paths

The public website and API are same-origin under `/`; browser requests use
relative `/api/v1/*` paths. Configure the WSGI host to serve the built
`web/dist` assets and keep the SQLite database, uploads, receipts and
artifacts outside all public document roots. See [Deployment](DEPLOYMENT.md).

## Learning validation

Generated quizzes require nonempty source text and valid `medium` or `hard`
difficulty by default. Persian and English aliases are normalized; malformed
question/option data and unrecognized difficulty values are rejected. Legacy
reader options do not weaken the production generation contract.

## Booklet question generator

The editor's review-question generator (`question_generation` jobs) calls the
LLM router as task `QUESTION_GENERATION`, with the provider order, fallback and
budgets described in [Providers](PROVIDERS.md#task-priorities).

| Variable | Default | Meaning |
| --- | --- | --- |
| `QUESTION_MAX_OUTPUT_TOKENS` | `8192` | Output-token ceiling of one generation round (256–32768). |
| `QUESTION_REQUEST_TIMEOUT_SECONDS` | `0` | Per-request deadline; `0` uses `NOTE_REQUEST_TIMEOUT_SECONDS`. |
| `QUESTION_EVIDENCE_MATCH` | `0.85` | Share of the quoted evidence's tokens that must occur in the cited section when the quote is not verbatim. |
| `QUESTION_ANSWER_OVERLAP` | `0.6` | Share of a short-answer/fill-in answer's tokens that must occur in the cited section. |

The two grounding shares must lie in `(0, 1]` (`0.85`, not `85`); any other
value is reported by `--check` and refuses web/worker startup instead of being
clamped. A `QUESTION_MAX_OUTPUT_TOKENS` that cannot be produced within the
deadline is an advisory. The essay sample answer (0.4) and the correct MCQ
option (0.5) keep fixed shares.

Grounding compares a folded form of both texts: Arabic/Persian letter variants
(`ي`/`ی`, `ك`/`ک`, presentation forms), ZWNJ, tatweel, diacritics, bidi marks
and Persian/Arabic/Latin digits (including `٫`) are normalized, so a correct
item is not rejected for spelling. Options and short answers may be technical
Latin tokens (formulas, units, code, numbers, abbreviations such as
`O(n log n)`, `DNA`, `pH 7.4`, `x^2`) or one foreign term (`Dijkstra`,
`Bellman-Ford`); a phrase of two or more foreign words with no Persian is
rejected as `not_persian` when the cited section is Persian.

Tune the shares offline before changing them in production:

```bash
python -m scripts.eval_question_grounding                      # shipped defaults
python -m scripts.eval_question_grounding --evidence-match 0.8 --answer-overlap 0.5
python -m scripts.eval_question_grounding --check --json path/to/fixture.json
```

The harness replays recorded model outputs (`tests/fixtures/question_grounding`)
through the real validator and prints accepted/rejected counts per reason; no
model is called.

## Booklet editor

| Variable | Default | Meaning |
| --- | --- | --- |
| `BOOKLET_EXPORT_KEEP` | `5` | Versioned editor exports kept per booklet (1–50). Each export is stored as a new version; when a new one is stored, the oldest beyond this count are deleted. Exports never replace the pack's original booklet files. |
| `EDITOR_WRITES_PER_MINUTE` | `120` | Per-user budget of booklet editor write requests (section/question/table saves, add, delete, reorder, generate, export) in a sliding one-minute window (1–1000). Over budget is answered `429` with `Retry-After`. The budget uses the shared rate-limit store (`GAMAS_RATE_LIMIT_STORE`). |

Editor bounds are fixed in code and refuse overflow (never truncate): 200
sections per booklet, 10 tables per section, 12 columns and 100 rows per table,
4,000 characters per cell, 200 per heading/caption, 40,000 per section body.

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
  standalone worker (`python -m gamas.job_worker`) waits for in-flight jobs
  before cancelling and releasing their leases back to `queued`.

## Document uploads

Text-layer documents uploaded through `/api/v1/media/*` are extracted in a
child process with a memory cap and a kill timeout:

- `DOCUMENT_MAX_FILE_SIZE_BYTES` (default 50 MiB): upload size limit for documents.
- `DOCUMENT_MAX_PAGES` (default `500`): page limit; larger PDFs are refused before text is read.
- `DOCUMENT_MAX_CHARS` (default `600000`): extracted character limit; refused, never truncated.
- `DOCUMENT_EXTRACT_TIMEOUT_SECONDS` (default `300`): extraction deadline.

Video audio is extracted with the bundled PyAV media worker (no system ffmpeg).
Presentation narration is capped by `MAX_MEDIA_DURATION_SECONDS`.

## Checkout methods and card-to-card payments

- `PAYMENT_METHODS` (default `gateway,card`): which checkout methods the web
  wallet offers; `none` disables purchases. A method is shown only when it is
  also configured (gateway credentials below; card details here).
- `PAYMENT_CARD_NUMBER` (16 digits, separators ignored) and
  `PAYMENT_CARD_HOLDER` enable card-to-card (کارت به کارت). Optional
  `PAYMENT_CARD_BANK` (older name `PAYMENT_BANK_NAME`) and `PAYMENT_SHEBA`
  (`IR` + 24 digits; invalid values are hidden) are shown to the payer.
- `RECEIPT_DIR` (private, outside any web root), `MAX_PAYMENT_RECEIPT_BYTES`
  and `RECEIPT_RETENTION_DAYS` bound receipt storage. See
  [Billing](BILLING.md#checkout-methods).

## Online web payment gateways

`gamas/payment_gateway.py` implements stdlib-only (`urllib.request`) adapters
for Iranian Shaparak aggregators so the WSGI app requires no third-party payment
SDKs:

- `GAMAS_PAYMENT_PROVIDER` (default `disabled`): `disabled` (or empty),
  `zarinpal`, `zarinpal_sandbox`, `zibal`, `zibal_sandbox`, or `sandbox_mock`
  (local/automated test double).
- `GAMAS_PAYMENT_CALLBACK_BASE_URL`: public HTTPS origin used to construct
  `/api/v1/payments/callback` (falls back to `WEBAPP_URL` when unset). Must be
  `https://` when `GAMAS_ENV=production`.
- `GAMAS_PAYMENT_TIMEOUT_SECONDS` (default `15`, clamped `3..60`): socket timeout
  for outbound gateway `request`/`verify`/`inquiry` calls.
- **ZarinPal v4**: `ZARINPAL_MERCHANT_ID` (36-char UUID), optional
  `ZARINPAL_SANDBOX=1` (non-production only), and optional endpoint overrides
  `ZARINPAL_API_BASE_URL` / `ZARINPAL_STARTPAY_BASE_URL`. Sends explicit
  `currency: "IRR"` with `amount = price_toman * 10`.
- **Zibal v1**: `ZIBAL_MERCHANT` (merchant key; `"zibal"` is Zibal's sandbox
  merchant and is blocked in production) and optional `ZIBAL_BASE_URL`. Sends
  Rial amounts and reconciles `result == 201` via `/v1/inquiry` so amount/order
  checks are never bypassed.
- **Production fail-closed guard**: When `GAMAS_ENV=production`, startup/config
  resolution raises `PaymentGatewayConfigError` if `sandbox_mock`,
  `zarinpal_sandbox`, `zibal_sandbox`, `ZARINPAL_SANDBOX=1`,
  `ZIBAL_MERCHANT=zibal`, or a non-HTTPS callback base URL is configured.


