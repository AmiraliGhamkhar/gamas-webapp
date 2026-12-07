# API Contract

The JSON API is served by `gamas_bot/webapp_api.py` (stdlib WSGI, no framework)
from the same origin as the bot's Passenger app, and is consumed by the Mini App
in `miniapp/`. Unrecognized API paths return `404`, rather than the SPA shell.

## Authentication

Two independent credentials authenticate a request; the browser never sends a
`user_id`, and ownership always comes from the validated credential (a foreign
id resolves to `404`):

1. **Web session** (the independent web frontend): an opaque HttpOnly
   `gamas_session` cookie issued by the [web sessions](#web-sessions) routes.
2. **Telegram `initData`** (the bot's Mini App): the `X-Telegram-Init-Data`
   header, validated server-side with HMAC-SHA256 against `TELEGRAM_BOT_TOKEN`
   (`gamas_bot/telegram_auth.py`): sorted payload, constant-time compare,
   `auth_date` freshness, `user.id` required. Missing, expired or tampered
   data is `401 Unauthorized`. Historical Telegram account identity records
   are preserved; web accounts are additive rows.

Every `/api/*` route except the health routes, the public blog GET routes and
the web session routes below requires one of the two credentials, else
`401 Unauthorized` with `{"error": "authentication_required"}` (no credential)
or `{"error": "session_expired"}` (a dead session cookie, which is also
cleared).

Cookie-authenticated state-changing requests (`POST`/`PUT`/`PATCH`/`DELETE`)
additionally require the double-submit CSRF pair: `X-CSRF-Token` must equal the
readable `gamas_csrf` cookie and hash to the session's stored `csrf_hash`;
failure is `403 {"error": "csrf"}`. Requests authenticated by `initData` carry
an explicit header and are exempt.

Administrative routes additionally require an administrative **role**
(`gamas_bot/web_rbac.py`); otherwise `403 Forbidden` with
`{"error": "forbidden"}` — before any handler runs, for known and unknown
admin paths alike. The effective role is the highest of the persisted `role`
column on `internal_users` (`user` < `admin` < `super_admin`, migration 051)
and membership of the ownership key in `ADMIN_IDS`, which maps to
`super_admin` so existing operators keep every permission they already had.
See [docs/PERMISSIONS.md](docs/PERMISSIONS.md) for the capability map.

## Web sessions

Independent web identity served by `gamas_bot/web_auth.py` (migration 047).
Passwords are stored as salted scrypt digests; session cookies carry opaque
secrets of which only the sha256 digest is persisted. Session tokens are never
accepted from `localStorage` or request bodies — only from the cookie.

| Route | Request | Response |
| --- | --- | --- |
| `GET /api/v1/auth/session` | — | `{"authenticated", "user", "csrf_token", "session_expired"}`. Restores a session from the cookie; always issues/echoes the `gamas_csrf` cookie and clears a dead `gamas_session` cookie. |
| `POST /api/v1/auth/register` | `{"email", "password", "display_name"?}` | `201 {"user", "csrf_token", "verification_sent"}` + session cookies. `verification_sent` reports whether a verification code was actually handed to the delivery provider. `400 {"error": "invalid_email"\|"weak_password"}`, `409 {"error": "email_taken"}`. |
| `POST /api/v1/auth/login` | `{"email", "password"}` | `200 {"user", "csrf_token"}` + session cookies. `401 {"error": "invalid_credentials"}` (generic for unknown email and wrong password), `429 {"error": "locked"}` after 5 failures (15-minute lock). |
| `POST /api/v1/auth/logout` | — | `200 {"ok": true}`, revokes the session and clears both cookies. Idempotent. |
| `POST /api/v1/auth/verify/email` | `{"email", "code"}` | `200 {"ok": true}` or `400 {"error": "invalid_code"}`. |
| `POST /api/v1/auth/verify/email/resend` | `{"email"}` | `202 {"status": "accepted"}` or `503 {"error": "delivery_unavailable"}`. |
| `POST /api/v1/auth/password/recovery` | `{"email"}` | `202 {"status": "accepted"}` (identical for unknown emails) or `503 {"error": "delivery_unavailable"}`. |
| `POST /api/v1/auth/password/recovery/verify` | `{"email", "code"}` | `200 {"reset_token"}` or `400 {"error": "invalid_code"}`. |
| `POST /api/v1/auth/password/reset` | `{"reset_token", "password"}` | `200 {"ok": true}`; revokes every session of the account. `400 {"error": "invalid_token"\|"weak_password"}`. |
| `POST /api/v1/auth/password/change` | `{"current_password", "new_password"}` | `200 {"ok": true}` (session required); other sessions are revoked. `400 {"error": "invalid_credentials"\|"weak_password"}`. |

The `user` payload is `{"user_id", "email", "display_name", "email_verified",
"admin", "role"}`. `user_id` is the account's ownership key (synthetic negative
for web accounts); `admin` is true when `role` is `admin` or `super_admin`, and
`role` is the server-resolved role (`user` | `admin` | `super_admin`). The
client mirrors these facts for rendering only — every administrative route
re-resolves the role server-side. Registration and
`session` rotate the CSRF token, and authentication rotates the session token
itself (a presented session is revoked at login — session fixation protection).
All auth mutations require the CSRF pair. Every auth `POST` is additionally
rate limited per client IP (`429 {"error": "rate_limited"}`; separate budgets
for credential and OTP endpoints).

One-time codes (email verification, password recovery) are 6-digit, one-use
(enforced atomically, so concurrent verifications can never both succeed),
expiring (10 minutes), attempt-capped (5), with a 60-second resend cooldown
and a 10-codes-per-hour per-account budget; they are stored as scrypt digests
and only delivered through a configured `OtpSender` (SMTP or JSON HTTP in
production — see [Configuration](docs/CONFIGURATION.md#one-time-code-delivery)).
With no provider configured the delivery-dependent routes answer `503
delivery_unavailable` instead of pretending a message was sent. Email
verification is a trust marker: it is never required to sign in.

## Health

| Route | Response |
| --- | --- |
| `GET`/`HEAD /api/health` | `200 {"status": "ok"}` |
| `GET`/`HEAD /api/v1/health` | `200 {"status": "ok"}` |
| `GET`/`HEAD /api/v1/healthz` | `200 {"status": "ok", "db": "ok", "time": "<UTC ISO-8601>"}`; `503 {"status":"error","db":"down"}` when the database check fails |

## Public blog

| Route | Response |
| --- | --- |
| `GET /api/v1/blog?limit=&offset=&category=&tag=` | `{articles, limit, offset, total}`; limit defaults to 20 and clamps to 1–50; offset clamps to 0–1,000,000. Only published articles whose publication time is not in the future appear; `category` (exact) and `tag` (membership) narrow the page. Listing omits the body. |
| `GET /api/v1/blog/{slug}` | `{article}` including `body_text` and `body_format`, or 404 for absent, draft, archived, future or invalid slugs. Slugs consist of lowercase letters/digits (Persian letters included) separated by single hyphens, at most 160 characters. |
| `GET /api/v1/blog/taxonomy` | `{categories: [{name, count}], tags: [{name, count}]}` computed over **published** articles only. |

Articles include `slug`, `title`, `excerpt`, `category`, `tags`, `cover_url`,
`reading_minutes`, `seo_title`, `seo_description`, `author_name`,
`published_at`, `updated_at`, and `body_format` (`markdown` for CMS content,
`plain` for legacy rows). `body_text` is stored as Markdown source or plain
text — never trusted HTML; clients render it through an allowlist renderer
(the miniapp's `lib/markdown.tsx`, which produces React nodes only and never
interprets raw HTML). These endpoints are public and read-only; the complete
write lifecycle lives behind the administrative API below.

## Booklet jobs

Job admission is durable and priced server-side (see
[BILLING.md](docs/BILLING.md#transaction-integrity-migration-049_credit_integritysql)).
`text_booklet` is the only production web durable-job type: the browser runs
TinyASR locally, the user edits and approves the transcript, and only that
approved UTF-8 text and selected booklet settings are posted. The backend queue
rejects `media_transcription`; it accepts no audio/video, blob, recording, file
path, or model input for transcription. Document and presentation booklet job
types are not enabled until a real worker handler and frontend contract exist.
Every route below is owner-scoped: identity comes from the validated session
cookie or Telegram `initData`, never from the body. Cookie-authenticated
mutations require the double-submit CSRF pair.

| Route | Response |
| --- | --- |
| `POST /api/v1/jobs` | body `{raw_text, title?, file_name?, language?, note_mode?, output_formats?, idempotency_key?}`. `201` `{job, deduplicated: false, price_seconds}`; a replay of the same `(user, idempotency_key)` returns `200` with `deduplicated: true` and the same job. `402` `{error: "insufficient_balance", required_seconds, available_seconds, price_seconds}` when the balance is short (nothing is created); `403 user_banned`; `429 queue_capacity`; `400` for a malformed body. `user_id`, `billed_seconds` and any price in the body are ignored. |
| `GET /api/v1/jobs` | `{jobs: [...], limit, offset}` for the caller; optional `status` (comma-separated `queued,running,retry_wait,completed,failed,cancelled`) and `limit`/`offset` paging. |
| `GET /api/v1/jobs/<job_id>` | `{job}` or `404 job_not_found` (another account's job is also `404`). |
| `POST /api/v1/jobs/<job_id>/cancel` (legacy `/api/v1/jobs/cancel` with `{job_id}` also supported) | cancels a non-running job, closes its submission and releases its reservation exactly once. `404`/`409` on unknown or non-cancellable jobs. |
| `POST /api/v1/jobs/<job_id>/retry` | Empty body. A policy-eligible failed text job gets a **new** server-priced admission; `201 {job, deduplicated, price_seconds}`. Replays/concurrent retries return `200` with the same successor. `404` for non-owner/missing job, `409 job_not_retryable`, `402 insufficient_balance`, `429 queue_capacity`, `403 user_banned`. No terminal row or ledger history is reset. |

A `job` object is `{job_id, job_type, status, stage, progress, progress_message,
attempts, max_attempts, error_code, safe_error_message, submission_id,
created_at, updated_at, started_at, finished_at, reserved_seconds, billing_status,
can_retry, result_reference}`. Timestamps are UTC strings; start/completion/error
fields are nullable. `result_reference` is null until completion, then a
whitelisted object with `pack_id`, `asset_ids`, `submission_id`, `title` where
available. No payload, private filesystem path, provider details or credentials
are returned. Progress/stage/message come from the worker; the UI displays stage
text rather than inventing a percentage or ETA.

Input rules: UTF-8 JSON object, nonblank `raw_text`, no NUL or invalid Unicode;
HTTP body at most 1 MiB (`413 payload_too_large` above that). Transcript validation
also enforces the 2 MiB service cap without truncation. Large inputs spill into
private `job_inputs/` beside the database rather than exceeding the compact job
JSON limit. Title is a string of at most 200 characters; filename is sanitized to
a basename. `language` is `auto`, `fa`, or `fa-IR`; `note_mode` is empty/default or
`full`; `output_formats` is a nonempty list containing `pdf` and/or `docx` (default
PDF). HTML, automatic quiz settings and provider overrides are not supported by
this operation. Unknown body fields cannot change identity, price or permissions.
Idempotency keys are at most 160 characters with no control characters; the
`retry:` namespace is reserved for server-generated manual retry admissions.

Manual retry eligibility: failed text booklet, reservation released (or none),
and a transient failure code (`timeout`, `connection_error`, `database_busy`,
`http_transport`, `llm_transient`, `io_error`, `lease_expired`). Permanent quality,
input and credential errors, running/completed/cancelled jobs, and already
settled jobs are not eligible. Automatic retries remain the existing worker policy.

The browser sends only edited transcript and allowlisted settings, never raw
media. Its SHA-256 idempotency key covers the exact normalized request fields,
so a lost response can be safely replayed. Same user + same request recovers the
original job, including after refresh. Changing the request creates a different
key. The panel stores only the latest job ID under an owner-scoped browser key,
restores it through an authorized API read (or discovers a recent text job), and
polls sequentially at 2 seconds, backing off to 15 seconds on network errors.
Job requests have a 30-second response-header timeout. Timers and requests are
cancelled on unmount; polling stops at terminal state or 401/403/404. Downloads
use the Library asset routes below, not a second job-output endpoint.

## Account

| Route | Response |
| --- | --- |
| `GET /api/me`, `GET /api/v1/me` | `{"user_id", "credit_seconds", "reward_points", "free_uses", "banned", "bot_username"}`. `credit_seconds` is `available_seconds()` from the ledger, never a stored counter. `free_uses` is `{"quiz": bool}`. |
| `GET /api/v1/me/credits` | `{"credit_seconds", "free_uses"}` |
| `GET /api/v1/me/credits/events` | `{"events": [...], "limit", "offset"}` — the caller's own credit movements from `financial_events` (`event_id`, `source`, `user_id`, `amount_seconds`, `transaction_type`, `reference_kind`, `reference_id`, `status`, `description`, `created_at`). |
| `GET /api/v1/me/subscription` | `{"required_channel", "channel_url", "required"}` — `required_channel` is `null` when the gate is off |
| `GET /api/v1/me/plan` | current plan code/title, active window (`expires_at`), and `unlimited` |
| `GET /api/v1/plans` | `{"plans": [{"code", "hours", "price", "original_price", "validity_days"}]}` — read from the `plans` table, priced > 0 only |
| `GET /api/v1/me/payments` | `{"payments": [...], "gateway_enabled": bool, "gateway_provider": str\|null, "gateway_sandbox": bool}` — caller's latest 50 payment rows (both manual Telegram receipts and online web gateway orders), with `callback_token`, `gateway_authority`, `gateway_card_hash`, and `idempotency_key` redacted. |
| `POST /api/v1/me/payments` | body `{"plan_code": str, "idempotency_key"?: str}` (CSRF required on cookie sessions). Resolves plan & price strictly from server `plans`; rejects any client-supplied `price`, `amount`, `amount_toman`, `amount_rial`, `seconds`, `hours`, or `credits` (`400 client_price_forbidden`). Creates or replays the gateway order, requests a session from the configured provider, and returns `201` (or `200` with `reused: true`) `{"payment": {...}, "redirect_url": str, "reused": bool}`. Returns `409 open_payment_exists` when another plan is already open, `409 idempotency_conflict` when an idempotency key is reused for a different plan, `503 payment_gateway_disabled` when no gateway is configured, or `502 gateway_request_failed` on upstream gateway initiation failure. |
| `GET /api/v1/me/payments/{payment_id}` | `{"payment": {...}, "credit_seconds": int}` for an order owned by the caller (`404` otherwise). Plain reads never mark an un-submitted session as failed. |
| `POST /api/v1/me/payments/{payment_id}/cancel` | Cancels an open (`pending`/`processing`) gateway order owned by the caller (`200 {"payment": {...}}`, or `409 cannot_cancel` if already terminal/manual). |
| `POST /api/v1/me/payments/{payment_id}/verify` | Performs an authenticated server-to-server gateway verification/inquiry for a `processing` or `verification_failed` gateway order owned by the caller (`200 {"payment": {...}, "result": str, "credited": bool, "credit_seconds": int}`). Idempotent (`already_paid`, `credited: false`) if already settled. |
| `GET /api/v1/payments/callback` | Unauthenticated top-level browser return target invoked by ZarinPal (`?token=...&Authority=...&Status=OK\|NOK`) or Zibal (`?token=...&trackId=...&success=1\|0&status=...&orderId=...`). Never trusts browser query parameters as proof of payment: verifies server-to-server against the gateway with the snapshotted `amount_rial`, settles the `ledger` credit atomically inside `BEGIN IMMEDIATE` on first verification, and returns `303 See Other` to `/app/wallet?payment_result=<paid\|already_paid\|cancelled\|failed\|amount_mismatch\|verification_failed\|invalid_callback>&payment_id=<id>`. |
| `GET /api/v1/me/referrals` | `{"invited_count": int, "referral_code": string}`. The stable code is used in `https://t.me/<bot>?start=ref_<code>` links; it is not the Telegram user id. |

## Library (Study Packs)

| Route | Response |
| --- | --- |
| `GET /api/packs`, `GET /api/v1/library` | `{"packs": [...], "limit": int, "offset": int, "total": int}`; `limit` defaults to 50 and clamps to 1–200, `offset` defaults to 0 and clamps to nonnegative values |
| `POST /api/packs` (`{"title", "source_type"}`) | `201 {"pack": {...}}` |
| `GET /api/packs/{pack_id}`, `GET /api/v1/library/{pack_id}` | `{"pack", "assets", "question_count"}` |
| `DELETE /api/v1/library/{pack_id}` | `{"deleted": true, "pack_id": ...}` |
| `GET /api/v1/library/{pack_id}/assets` | `{"assets": [...]}` |
| `GET /api/v1/library/{pack_id}/download/{asset_id}` | binary stream, `Content-Disposition: attachment`, `Cache-Control: private, no-store` |
| `GET /api/assets/{asset_id}/download` | the same stream for an asset the caller owns |

A returned pack's `status` is `processing`, `ready`, `partial`, or `failed`;
`processing` is in progress and the other values are terminal. Document ingestion
can create a ready pack without a queued media job. A `source_type` is the
stored source label, not a guarantee that a particular output asset exists.

Downloads resolve the asset inside the caller's own pack, re-check the owning row
of every reference (artifact/transcription/document blob) and refuse path escapes.

## Review (private, per Study Pack)

| Route | Response |
| --- | --- |
| `GET /api/v1/review/groups` | `{"groups": [...], "limit", "offset", "total"}` — one group per Study Pack, plus explicit legacy groups for questions that predate packs |
| `GET /api/v1/review/questions` | `{"questions", "limit", "offset", "total"}`; filter with `?pack_id=`, `?group_key=pack:{id}` or `?group_key=legacy:{item_id}` |
| `GET /api/v1/review/questions/{question_id}` | `{"question": {...}}` |
| `POST /api/v1/review/answers` (`{"question_id", "chosen_index"}`) | `{"is_correct", "correct_index", "explanation"}` — answering twice is idempotent, never a `500` |
| `POST /api/v1/review/share` (`{"question_id"}`) | `201` on a new publication request, `200 {"already_shared": true, ...}` on a repeat |

`correct_index`/`explanation` are only returned once the question has been
answered; an unanswered question never exposes the key.

## Explore (public curated question bank)

| Route | Response |
| --- | --- |
| `GET /api/v1/explore/feed?limit=&cursor=` | `{"items": [...], "next_cursor": "<opaque>", "has_more": bool}` — never a bank count, index or progress value. `limit` is clamped to `1…20` (default `12`). Pass the previous `next_cursor` to continue the session; `next_cursor` is `""` and `has_more` is `false` when nothing unseen remains. |
| `POST /api/v1/explore/answers` (`{"question_id", "chosen_index", "dwell_ms"}`) | `{"is_correct", "correct_index", "explanation", "points_awarded", "source", "verified"}`; only a first-time correct answer to an approved question earns points. `source` is the same citation object the feed carries (or `null`). |
| `POST /api/v1/explore/engagement`, `POST /api/v1/explore/impressions` (`{"question_id", "dwell_ms", "source_opened"}`) | `{"recorded": true}` — stores signal `2` (dwell > 8 s **or** the source panel was opened), `1` (skip < 3 s) or `0`; engagement never grants points |

### Feed item shape

```json
{
  "question_id": 12,
  "topic": "زیست‌شناسی",
  "difficulty": "easy",
  "question_text": "…",
  "options": ["…", "…", "…", "…"],
  "verified": true,
  "source": {
    "source_type": "textbook",
    "source_title": "Biology 2e",
    "source_author": "OpenStax",
    "source_institution": "Rice University",
    "source_url": "https://openstax.org/details/books/biology-2e",
    "source_year": "2018",
    "source_page_or_section": "Chapters on cells",
    "evidence_level": "textbook",
    "verified": "true"
  },
  "explain": {"affinity": 0.6, "quality": 1, "freshness": 0.9, "discovery": 0.2, "score": 0.78}
}
```

`source` is `null` and `verified` is `false` for a question whose citation is not
complete, safe (`https`, no credentials) and in a known evidence tier. The client
must render such a question as *awaiting verification*, never as sourced.
`correct_index` and `explanation` never appear in a feed item — only in the answer
response. `explain` is the four weighted ranking components (`gamas_bot/explore_recommender.py`),
exposed so a ranking can be inspected in production instead of guessed at.

### Cursor semantics

The cursor is an opaque, URL-safe base64 token (not an offset, not a
`question_id`). It carries the ids already served in the session and the topic
of the last cards, so:

* a prefetched page can never repeat a card that is still on screen, even though
  no impression has been recorded for it yet;
* the "at most two cards on the same topic" rule holds across page boundaries;
* a truncated or forged cursor degrades to a fresh session (the SQL seen-filter
  still prevents repeats from the user's own history) instead of erroring.

Pagination is stable because the seen-question filter and the ranking are both
deterministic for a fixed database state; the served-id set closes the window
between "served" and "impressioned".

## Administrative API

Served by `gamas_bot/web_admin.py`, delegated from the Mini App WSGI router for
every `path.startswith("/api/v1/admin/")`. Every route requires a session (or
`initData`), the CSRF pair on mutations, and an administrative role resolved
server-side; super-admin-only capabilities are noted per row and enforced
independently of the caller's other permissions. State changes write an
attributable, append-only row to `internal_users_audit_events` (see
[docs/PERMISSIONS.md](docs/PERMISSIONS.md)).

### Overview & operational status

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/overview?days=1\|7\|30` | `{period, users, processing, payments, health, queue, blog, pending_review_payments}` — real counts from the billing, queue, payments, health and blog repositories; `days` clamps to 1–30, default 7. |
| `GET /api/v1/admin/status` | Live process/queue/database snapshot: `{queue, health, payments, credits, blog, system}` (the web process's queue views are `null`; SQLite reports `rows`/`wal_bytes`, and `db_bytes` is null because the live size probe is not portable). |

### Users (role & moderation)

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/users?limit=&offset=&q=` | `{users, limit, offset, total}` — newest first, latest 20 by default (clamped 1–50 / 0–1,000,000), `q` matches email/username/display name case-insensitively. |
| `GET /api/v1/admin/users/{id}` | `{user: {..., role, available_seconds, delivered_seconds, banned, is_unlimited, plan}, payments, credit_events, audit_events}`; `404` for unknown ids (all admin ids are real accounts), `403` without permission. |
| `POST /api/v1/admin/users/{id}/ban` `{"banned": true\|false}` | `{user_id, banned}` — **super admin only.** |
| `PUT /api/v1/admin/users/{id}/role` `{"role": "user"\|"admin"\|"super_admin"}` | `{user_id, role, previous_role}` — **super admin only.** Nobody may assign `super_admin` (the ambient role is already that, or comes from `ADMIN_IDS`), demote themselves, demote the last remaining super admin, or touch a role outside this table. The old role is written to the audit event before the row changes, so every change is attributable. |

### Jobs & payments

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/jobs?status=&limit=&offset=` | `{jobs, limit, offset, total}` — delivery state per row (`delivered` / `partial` / `undelivered`, `delivered_at`, `partial_detail`), newest first. |
| `GET /api/v1/admin/payments?status=&limit=&offset=` | `{payments, limit, offset, total}` — every row of `payments` including `receipt_url` and `admin_notes`. |
| `GET /api/v1/admin/payments/reviewable?limit=` | `{payments}` — manual payments that actually have a receipt and are still `pending` (or `expired` and expired < 7 days ago). |
| `POST /api/v1/admin/payments/{id}/approve` `{"credit_seconds"?}` | `{payment_id, status}` — idempotent for an already-approved row; writes an `admin_financial_events` entry (super admin + `payments.approve` only). |
| `POST /api/v1/admin/payments/{id}/deny` `{"reason"}` | `{payment_id, status}` — non-empty reason, same idempotency and accounting rules. |

### Credit transactions

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/credit-events?limit=&offset=` | `{events, limit, offset, total}` — newest 50 first, clamped 1–200 / 0–1,000,000. |
| `POST /api/v1/admin/credits/grant` `{"user_id", "seconds", "reason"}` | `{balance}` — **super admin only.** `user_id` may be a positive `internal_users.id` or a negative web-account id (resolved, `404` if unknown); `seconds` > 0 and ≤ 31,536,000; reason non-empty. The lot, the ledger credit and the audit event commit in one transaction. |

### Explore moderation

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/explore/pending` | `{"items": [...]}` (latest 50 `pending` questions) |
| `POST /api/v1/admin/explore/moderate` (`{"question_id", "action": "approve"\|"reject"}`) | `{"question_id", "status"}`, `404` for an unknown id, `409` when a concurrent moderator already resolved it. `rejections` is capped at 10/day per user and an approval never resurrects a rejected question. |

### Blog CMS

Article payloads everywhere are `article_id`, `slug`, `title`, `body_text`,
`body_format` (`markdown` | `plain`), `excerpt`, `category`, `tags[]`,
`cover_url`, `reading_minutes`, `seo_title`, `seo_description`, `author_name`,
`author_user_id`, `status` (`draft` | `published` | `archived`), `created_at`,
`updated_at`, `published_at` (null until first publication).

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/blog?status=&q=&limit=&offset=` | `{articles, limit, offset, total, counts: {draft, published, archived}}` — all statuses, newest first. |
| `GET /api/v1/admin/blog/{id}` | `{article}`, `404` unknown. |
| `POST /api/v1/admin/blog` | `201 {article}` — **create a draft.** Required `title`; `slug` is generated when absent. |
| `PUT /api/v1/admin/blog/{id}` | `{article}` — any provided field; `slug` changes re-validate uniqueness; setting `status` runs the same transition guards as the dedicated actions. |
| `DELETE /api/v1/admin/blog/{id}` | `{"deleted": true}` — **super admin only** (hard delete, audited); `404` for unknown ids so probing never confirms existence. |
| `POST /api/v1/admin/blog/{id}/publish` | `{article}` — draft or archived → published. A future `publish_at` schedules `published_at` without exposing the row publicly. |
| `POST /api/v1/admin/blog/{id}/unpublish` | `{article}` — published → draft, `published_at` preserved for the audit trail. |
| `POST /api/v1/admin/blog/{id}/archive` | `{article}` — draft → archived. |
| `POST /api/v1/admin/blog/{id}/restore` | `{article}` — archived → draft. |
| `POST /api/v1/admin/blog/{id}/preview-token` | `{token, expires_in}` — 5-minute one-use signed preview grant. |
| `GET /api/v1/blog/preview?token=...` | `{article}` — the sole route outside `/admin/` that can read non-published rows; expired/invalid tokens are `400`/`404`. |

Text validation applies to **every** write: control-character stripping (with
the ZWNJ exception for Persian), no `<script>`/`on...=`/`javascript:`/`data:`
payloads, 4–200 title, ≤ 160 slug, ≤ 12,000 body, ≤ 512 per tag, ≤ 20 tags,
≤ 10 categories, ≤ 200 chars in every other string. `content_url`/`cover_url`
must be http(s) or site-relative.

### Categories

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/blog/categories` | `{categories: [{name, article_count, published_count}]}` — derived live from articles. |
| `PATCH /api/v1/admin/blog/categories` `{"from", "to"}` | `{categories}` — rename everywhere in one transaction (`404` unknown source, `409` empty/duplicate destination). |

### Reports & audit

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/reports` | `{jobs, delivered_jobs, credits, credit_grants, payments, users, revenue, blog, explore}` — the same reporting repository behind `overview`. |
| `GET /api/v1/admin/audit?limit=&offset=` | `{entries: [{action, admin_id, detail, subject_user, created_at}], limit, offset, total}` — newest 50 first. `action` is a fixed enum (`article_create/update/publish/unpublish/archive/restore/delete`, `credit_grant`, `payment_approve/deny`, `role_change`, `user_ban/unban`, `explore_moderate`, `blog_category_rename`); `admin_id` is `NULL` only for system-written financial entries. |

## Rewards

| Route | Response |
| --- | --- |
| `GET /api/v1/rewards/balance` | `{"balance": int, "history": [...]}` (latest 50 ledger entries) |
| `GET /api/v1/rewards/catalog` | `{"catalog": [...]}` — enabled rewards only |
| `POST /api/v1/rewards/redeem` (`{"reward_code", "idempotency_key"?}`) | `{"balance", "credit_seconds_granted", "available_seconds", ...}`. Redemption writes the points debit, the credit lot and the redemption row in one `BEGIN IMMEDIATE` transaction, so an `idempotency_key` replay grants nothing twice and the response reports only what the ledger holds. |

## Errors

`400` malformed/invalid JSON or payload (body capped at 1 MiB), `401` failed
`initData` validation, `403` non-admin on an admin route, `404` unknown id or a
row owned by somebody else, `500` unexpected failure with no internal detail.
