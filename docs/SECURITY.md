# Security

## Operational rules

- Keep `.env`, SQLite databases, uploaded inputs, receipts and private artifacts outside public document roots. Restrict filesystem permissions and back up private files together with the database.
- Never commit provider credentials or user content. Keep LLM, payment and OTP credentials in the private environment/secret manager.
- Private API requests authenticate through opaque HttpOnly web-session cookies. Mutations require the CSRF pair; role/ownership checks are enforced server-side.
- Do not put account identity in request bodies or process-global mutable state. Every repository/service call receives explicit owner identity.
- The TinyASR transcription path runs in the browser. Do not add a backend STT queue or upload raw audio/video for transcription. Text submitted for booklets is sent to third-party LLM providers ([data flows and retention](../ARCHITECTURE.md#media-privacy-and-retention)).
- Preserve legacy account identifiers, ownership relationships and financial history. Do not mass-convert historical IDs or delete identity rows as part of transport removal.

## Data handling

| Data | Current handling |
| --- | --- |
| Passwords and session credentials | Password digests use salted scrypt; only session-token digests are stored. Raw session cookies are HttpOnly and never stored in browser localStorage. |
| Audio/video | Browser TinyASR does not upload it. `/app/media` uploads are stored privately, kept until deleted manually, and sent to an external ASR only with consent ([data flows](../ARCHITECTURE.md#media-privacy-and-retention)). |
| Study inputs and artifacts | Submitted text and generated artifacts are stored under private, owner-scoped paths or database records. Downloads re-check pack and asset ownership and reject path traversal. |
| Payment receipts | Stored in a private receipt directory, validated/re-encoded, size bounded and excluded from client responses except a receipt-present flag. |
| Ledger and payment history | Transactional, idempotent repository operations; preserve append-only history. |
| Legacy identifiers | Historical `users.telegram_id` primary keys/provider metadata may remain in the schema for ownership continuity; there is no active Telegram authentication or transport runtime. |

## Response headers

`gamas.web.security_headers.with_security_headers` (re-exported from `gamas.webapp_api`) wraps the whole WSGI app, so every response (API JSON, admin, SPA shell, static files, redirects, range/416 replies) carries:

- `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `X-Frame-Options: DENY`.
- `Strict-Transport-Security: max-age=31536000; includeSubDomains`, only when the request arrived over HTTPS (`wsgi.url_scheme` or `X-Forwarded-Proto`, the same detection as the `Secure` cookie flag).
- `Content-Security-Policy`, **enforced**, on inline HTML documents and on JavaScript responses (a dedicated or service worker is governed by its own script response). Attachment downloads (generated learning/review HTML keeps its own stricter meta CSP) never get it. See [Content-Security-Policy](#content-security-policy).

A header a handler sets itself is never duplicated or overridden.

See [Permissions](PERMISSIONS.md), [Identity preservation](IDENTITY_TRANSITION.md) and [Operations](OPERATIONS.md).

## Rate limiting

Budgets are sliding one-minute windows. Only accepted requests count.

| Requests | Key | Default per minute |
| --- | --- | --- |
| Register, login, logout, password change (and other auth `POST`s) | client address | 30 |
| Email verification/resend, password recovery/verify/reset | client address | 20 |
| Gateway payment callback | client address | 20 |
| Payment creation; payment verification | user (separate windows) | 20 each |

Login lockout (5 failures, 15 minutes) and the one-time-code caps (5 attempts,
60 s resend cooldown, 10 issues per hour) are stored per account and are
independent of these budgets.

**Storage.** All web processes on the host share
`<DB_PATH>.ratelimit.sqlite3` (mode `0600`). Each check is atomic. A row expires
after its window and is removed by the next accepted request; the file is capped
at 16 MiB. It holds client addresses and user ids, needs no backup, and may be
deleted at any time (which resets the budgets). The directory must be writable
and on a local filesystem.

**If the file is locked, full, unwritable or corrupt**, requests are still
served: each process applies the same limits on its own, so the effective budget
is up to *limit × processes* until it works again. A warning
(`shared rate-limit store ... unavailable`) is logged at most once a minute. A
corrupt file does not repair itself: delete it.

**Client address.** `REMOTE_ADDR` is used and forwarding headers are ignored.
If a reverse proxy or CDN makes `REMOTE_ADDR` its own address, all visitors
share one budget until you list it in `GAMAS_TRUSTED_PROXIES` (IPs/CIDRs). Then,
for requests coming from a listed address only, the rightmost unlisted
`X-Forwarded-For` entry is used. Requirements:

- every listed proxy appends to or overwrites `X-Forwarded-For` with bare IP
  addresses (no ports);
- the list contains only your proxies (every published edge range for a CDN),
  never client networks; `/0` is refused;
- the application cannot be reached from a listed address by anyone else.

`Forwarded`, `X-Real-IP` and CDN-specific headers are never read. A server that
passes an empty `REMOTE_ADDR` (some Unix-socket setups) puts all visitors in one
budget.

**Settings** (`.env.example`): `GAMAS_RATE_LIMIT_STORE` (`shared` or `memory`),
`GAMAS_RATE_LIMIT_{CREDENTIAL,OTP,PAYMENT}_PER_MINUTE` (1-1000),
`GAMAS_TRUSTED_PROXIES`. They are read once per process: restart after changing.

Booklet editor writes have a separate **per-user** budget
(`EDITOR_WRITES_PER_MINUTE`, default 120, bucket `editor` in the same store),
answered `429 {"error": "rate_limited", "retry_after"}` with `Retry-After`.

**Limits of this control.** It is per address, so clients behind one NAT share a
budget, and a client with many addresses (for example an IPv6 /64) gets one per
address. It covers one host only.

## Content-Security-Policy

Built by `spa_content_security_policy` in `gamas/web/security_headers.py`.

| Directive | Value | Why |
| --- | --- | --- |
| `default-src` | `'self'` | Fallback for anything not listed |
| `script-src` | `'self' 'wasm-unsafe-eval'` | Vite bundles and the audio worklet; WebAssembly compilation for TinyASR (not `eval`) |
| `style-src` | `'self' 'sha256-…'` | Built CSS, plus the hash of the inline style in `offline.html`. React style props use the CSSOM and need nothing |
| `img-src` | `'self' data:` | Bundled images and one inline SVG texture; `GAMAS_CSP_IMG_SRC` adds origins |
| `font-src` | `'self'` | Self-hosted fonts |
| `connect-src` | `'self'` | API, model downloads, service worker; `GAMAS_CSP_CONNECT_SRC` adds origins |
| `media-src` | `'self' blob:` | Reading the duration of a chosen recording |
| `worker-src` | `'self' blob:` | Service worker, recognition worker, its multithread helper |
| `manifest-src` | `'self'` | PWA manifest |
| `frame-src`, `object-src` | `'none'` | No frames or plugins |
| `base-uri`, `form-action` | `'self'` | No base hijack or off-site form posts. Payment redirects are navigations and are unaffected |
| `frame-ancestors` | `'none'` | No embedding |

A front proxy or CDN must not inject scripts (analytics, challenge pages, email
obfuscation) or add a second policy: both would be blocked or intersected.
There is no violation-report endpoint.

**Check on staging** (not covered by the headless Chromium run): Safari/iOS and
Firefox; microphone recording with a real device; installing the PWA and
updating from the previous release; a real payment-gateway redirect and return;
published blog posts that use external images; any proxy-injected content.

No server here sends COOP/COEP, so TinyASR runs single-threaded. If a proxy adds
them, the multithread helper starts under this policy, but model loading in the
upstream multithreaded runtime trapped in testing, with or without CSP.
