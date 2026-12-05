# Standalone web integration status

This is an incomplete integration, not a production deployment guide. The
supplied Google Stitch ZIP was a set of static HTML design exports, now retained
unchanged under `stitch-reference/stitch_gamas_edtech_platform_redesign/`.
It contains sample content, nonfunctional controls and externally loaded assets;
**do not deploy it as an operational application**. It is not a React project,
contains no TinyASR implementation and has no API integration.

The `miniapp/` Vite/React/TypeScript build now mounts a public website based on
the Stitch reference, with Persian and English homepages and public blog reads.
Login, application and admin routes are explicitly unavailable. The older
Telegram Mini App components remain in source but are not mounted by this build.
The build and tests do not establish that the requested full application works. The backend is a Python stdlib WSGI application with SQLite
and numbered migrations. Private API authentication validates Telegram
`initData` using the bot token; database users are keyed by `telegram_id`.
The existing booklet pipeline and queue are bot-oriented, not exposed as a web
job API. Passenger now serves the frontend at root without starting the bot.

## Work in this change

- Preserve the supplied design exports for subsequent integration.
- Add `web_wsgi.py`, an API/static WSGI entry point that does not invoke the
  bot launcher. It intentionally preserves existing Telegram authentication;
  it is **not** independent web login and does not start job workers.
- Add tests for its health endpoint and rejection of unauthenticated API calls.
- Subsequent work added public read-only blog endpoints and additive identity
  mapping groundwork. Independent web sessions and account linking remain absent;
  see [Identity transition](IDENTITY_TRANSITION.md).

## Feature map and remaining blockers

| Feature | Existing backend surface | Status |
| --- | --- | --- |
| Web registration/login/session/recovery | No independent web authentication in `webapp_api.py` | Not implemented. Needs secure credentials and sessions, CSRF protection, verification/recovery, and a verified account-linking mechanism preserving existing user IDs. |
| Dashboard/account | `/api/v1/me`, `/api/v1/me/plan`, `/api/v1/me/credits` | Existing Telegram API only; Stitch not connected. |
| Local ASR | No TinyASR code in supplied export | Not implemented; actual model/runtime and licensing must be supplied and inspected. No source media should be uploaded for transcription. |
| Transcript/booklet/jobs/download | Library download routes exist; no web transcript/job creation or job status route | Not implemented. A durable worker and authenticated adapter must reuse the existing pipeline and ledger semantics. |
| Library and review | `/api/v1/library`, library assets/downloads, `/api/v1/review/groups`, `questions`, `answers` | Existing Telegram API only; Stitch not connected. |
| Explore | `/api/v1/explore/feed`, `answers`, engagement and admin moderation | Existing Telegram API only; Stitch not connected. |
| Wallet/payments | `/api/v1/plans`, `/api/v1/me/credits`, `/api/v1/me/payments` | Read-only API exists; no web payment creation/verification was found. |
| Referrals | `/api/v1/me/referrals` | Limited existing Telegram API; no independent linking or web referral flow. |
| Blog/admin | Explore moderation API only; no blog CMS found in this API | Not implemented. Admin authentication/authorization must be enforced server-side. |
| PWA | No PWA configuration in supplied exports or existing Mini App | Not implemented. |

Existing Telegram API behavior must not be treated as proof that these features
work in the new interface. No live account, external payment, LLM provider,
local ASR, generation job, or end-to-end flow was tested in this change.

## Local commands

For development only (the stdlib server is not a production server):

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt pytest
.venv/bin/python -c 'from wsgiref.simple_server import make_server; from web_wsgi import application; make_server("0.0.0.0", 8000, application).serve_forever()'
```

In a second terminal, the existing Telegram Mini App can be built/run with:

```sh
cd miniapp
npm ci
npm run dev
```

Vite proxies `/api` to port 8000. The public website's typed client uses
`VITE_API_BASE_URL` from `miniapp/.env.example`: leave it empty for same-origin
requests, or configure an explicit HTTP(S) origin (HTTPS in production). The
current backend does not implement cross-origin CORS or web sessions. The client
uses browser credentials and refuses mutations without a caller-supplied CSRF
header/token; no server CSRF protocol exists yet and no private web operations
are enabled. Existing API configuration is described by `.env.example` and
`docs/CONFIGURATION.md`; authenticated backend requests still require
`TELEGRAM_BOT_TOKEN` and valid Telegram initData. Configure the existing database and
private assets paths as documented there. No new environment variable is added.
Use an isolated test database, never a production database, during development.
For production, a WSGI server and same-origin HTTPS reverse proxy are required;
this entry point alone does not supply independent sessions, workers or the new
frontend.

## Verification performed

- `pytest -q tests/test_web_wsgi.py tests/test_webapp_api.py`: 7 passed.
- `npm ci`, `npm run build` (includes TypeScript), `npm test`: build succeeded;
  21 existing Mini App tests passed. npm reported 6 dependency vulnerabilities
  (3 moderate, 1 high, 2 critical); they have not been remediated here.
- Full backend suite, lint, migration checks, end-to-end tests and external
  services were not run. No claim of production readiness is made.
