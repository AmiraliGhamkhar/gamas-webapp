# Standalone web integration status

The independent web frontend is implemented and wired to the typed JSON API in
`API_CONTRACT.md`. The supplied Google Stitch exports remain under
`stitch-reference/` as the visual reference; the runnable product is the
`miniapp/` Vite/React/TypeScript build.

## What is connected

- **Identity**: `gamas_bot/web_auth.py` serves registration, login, logout,
  session restoration, email OTP verification/resend, password recovery and
  password change. Sessions are opaque HttpOnly cookies; state-changing
  requests carry the double-submit CSRF pair. Historical Telegram account
  identity records are untouched (see
  [Identity transition](IDENTITY_TRANSITION.md)).
- **API**: `gamas_bot/webapp_api.py` (served by `web_wsgi.py` at `/api/`) exposes
  the account, credits, subscription, plans, payments, referrals, study-pack
  library and private asset downloads, review, explore, rewards, public blog and
  admin moderation routes. Every private route accepts either a web session
  cookie or Telegram `initData`; ownership always comes from the validated
  credential.
- **Frontend**: `miniapp/src/services/apiClient.ts` is the single typed,
  cookie-authenticated transport (CSRF on mutations, centralized Persian errors,
  session-expiry handling, cancellable requests, safe binary downloads).
  `AuthProvider`/`RequireAuth` guard the workspace and admin routes. Dashboard,
  wallet, referrals, rewards, library, review, explore, profile, blog and admin
  screens render server data with loading, empty, error+retry, unauthorized and
  expired-session states. No session token is written to `localStorage`.
- **Removed from the web build**: the Telegram WebApp SDK, `initData` headers,
  haptics, bot-gated navigation and Telegram-only sharing/clipboard paths.
  Sharing uses the browser Web Share API with a clipboard fallback.

## Local TinyASR transcription

`miniapp/src/tinyasr/` and `miniapp/src/features/tinyasr/` implement browser-only
Persian/English recognition against the pinned TinyASR commit. Model/runtime
files are fetched once into OPFS (IndexedDB fallback) with SHA-256 verification,
resumable and cancellable downloads; media is decoded and resampled in the
browser and recognized in a Web Worker. The model manager, transcript editor,
local drafts and booklet settings are wired into `/app/tinyasr` and
`/app/tinyasr-models`. Multithreading is gated on `crossOriginIsolated` and
`SharedArrayBuffer` with a single-thread fallback. Details, license obligations
and the exact worker protocol are in [TinyASR](TINYASR.md).

Not yet verified: real browser runs (OPFS, AudioWorklet, WASM, threading,
download resumption, transcription accuracy on desktop/mobile hardware). The
jsdom tests cover storage fallback, download resumption/corruption/cancellation,
integrity and worker-failure paths only.

## Remaining blockers

| Feature | Status |
| --- | --- |
| Web jobs / booklet generation | Connected end to end: TinyASR edited text → cookie/CSRF jobs API → durable queue → existing booklet core → validated PDF/DOCX → private Library downloads. Owner-scoped create/list/get/cancel and policy-limited retry are typed in the frontend; the panel restores jobs and polls actual stages. Run `python -m gamas_bot.job_worker` separately; WSGI never runs LLM work. Tested offline with deterministic structuring and real files; live provider and real WASM recognition still require deployment verification. |
| Web payments | Connected end to end: server-priced plan catalog → `POST /api/v1/me/payments` (cookie+CSRF, idempotent, anti-tamper guard) → ZarinPal v4 / Zibal v1 / non-prod `sandbox_mock` redirect → `GET /api/v1/payments/callback` server-to-server verification → atomic `BEGIN IMMEDIATE` `ledger` credit + referral bonus → `/app/wallet` receipt banner, open-order cancel/verify recovery, and filtered transaction history. Live merchant credentials (`ZARINPAL_MERCHANT_ID` or `ZIBAL_MERCHANT`) and public `GAMAS_PAYMENT_CALLBACK_BASE_URL` require staging/production deployment verification. |
| Blog authoring | Public published-only listing/detail only; authenticated authoring, publishing and media handling are not implemented. |
| Admin | Explore moderation only; broader admin surfaces are not exposed. |
| PWA | Implemented — [PWA](PWA.md): manifest, icons, offline shell, versioned caches, safe update flow. |

## Local commands

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt pytest
.venv/bin/python -c 'from wsgiref.simple_server import make_server; from web_wsgi import application; make_server("0.0.0.0", 8000, application).serve_forever'
```

In a second terminal:

```sh
cd miniapp
npm ci
npm run dev   # proxies /api to 127.0.0.1:8000
npm test
npm run build
```

`VITE_API_BASE_URL` stays empty for same-origin requests; an explicit value
must be an HTTP(S) origin without a path. Use an isolated test database, never a
production one. Production needs a WSGI server and same-origin HTTPS reverse
proxy; the stdlib server above is for development only.
