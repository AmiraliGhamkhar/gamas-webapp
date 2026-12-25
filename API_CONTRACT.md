# API Contract

The JSON API is served by `gamas/webapp_api.py` (stdlib WSGI, no framework)
from the same origin as the standalone WSGI website, and is consumed by the
browser frontend in `web/`. Unrecognized API paths return `404`, rather than the SPA shell.

## Authentication

Every private request authenticates exclusively with an opaque HttpOnly
``gamas_session`` cookie issued by the [web sessions](#web-sessions) routes.
The browser never sends a ``user_id``; ownership always comes from the validated
session (a foreign id resolves to ``404``). Telegram ``initData`` and related
headers are not accepted. Existing historical identity records are preserved;
web accounts remain additive rows.

Every ``/api/*`` route except health routes, public blog GET routes and the web
authentication/session routes requires a valid web session, otherwise
``401 Unauthorized`` with ``{"error": "authentication_required"}`` or
``{"error": "session_expired"}`` (expired cookies are cleared).

Cookie-authenticated state-changing requests (``POST``/``PUT``/``PATCH``/``DELETE``)
additionally require the double-submit CSRF pair: ``X-CSRF-Token`` must equal
the readable ``gamas_csrf`` cookie and hash to the session's stored
``csrf_hash``; failure is ``403 {"error": "csrf"}``.

Administrative routes additionally require an administrative **role**
(`gamas/web_rbac.py`); otherwise `403 Forbidden` with
`{"error": "forbidden"}` — before any handler runs, for known and unknown
admin paths alike. The effective role is the highest of the persisted `role`
column on `internal_users` (`user` < `admin` < `super_admin`, migration 051)
and membership of the ownership key in `ADMIN_IDS`, which maps to
`super_admin` so existing operators keep every permission they already had.
See [docs/PERMISSIONS.md](docs/PERMISSIONS.md) for the capability map.

## Web sessions

Independent web identity served by `gamas/web_auth.py` (migration 047).
Passwords are stored as salted scrypt digests; session cookies carry opaque
secrets of which only the sha256 digest is persisted. Session tokens are never
accepted from `localStorage` or request bodies — only from the cookie.

| Route | Request | Response |
| --- | --- | --- |
| `GET /api/v1/auth/session` | — | `{"authenticated", "user", "csrf_token", "session_expired"}`. Restores a session from the cookie; always issues/echoes the `gamas_csrf` cookie and clears a dead `gamas_session` cookie. |
| `POST /api/v1/auth/register` | `{"email", "password", "display_name"?, "referral_code"?}` | `201 {"user", "csrf_token", "verification_sent"}` + session cookies. `verification_sent` reports whether a verification code was actually handed to the delivery provider. `400 {"error": "invalid_email"\|"weak_password"}`, `409 {"error": "email_taken"}`. |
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
for credential and OTP endpoints, shared by all web processes on the host — see
[Rate limiting](docs/SECURITY.md#rate-limiting)).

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
(the web app's `lib/markdown.tsx`, which produces React nodes only and never
interprets raw HTML). These endpoints are public and read-only; the complete
write lifecycle lives behind the administrative API below.

## Credits («اعتبار») and deprecated second fields

Every balance, price and grant is exposed in **credits**, the only unit the
product shows. One credit is 6 internal ledger seconds (`gamas/credits.py`;
see [BILLING.md](docs/BILLING.md#the-unit-and-the-tariffs)). Tariffs: booklet
generation **100** credits, each generated question **5**, export free.
Balances and grants are converted rounding **down** (never overstated);
prices and required amounts rounding **up** (never understated). Every tariff
is a whole number of credits, so the two agree on all current prices.

The older `*_seconds` fields (`credit_seconds`, `price_seconds`,
`price_per_question_seconds`, `required_seconds`, `available_seconds`,
`purchased_seconds`, `reserved_seconds`, `amount_seconds`,
`credit_seconds_granted`) and the plan `hours` field are **deprecated**: they
are still returned unchanged for older clients and will be removed in a later
release. New clients must read the credit fields named below.

## Booklet jobs

Job admission is durable and priced server-side (see
[BILLING.md](docs/BILLING.md#transaction-integrity-migration-049_credit_integritysql)).
`text_booklet` is the only durable-job type. Its text is either pasted by the
user or produced by TinyASR in the browser and then edited; only that UTF-8 text,
a title and booklet settings are posted. The API accepts no audio/video, blob,
recording, file path or model input. For recordings see [Media routes](#media-routes).
Every route below is owner-scoped: identity comes from the validated session
cookie, never from the body. Cookie-authenticated
mutations require the double-submit CSRF pair.

| Route | Response |
| --- | --- |
| `POST /api/v1/jobs` | body `{raw_text, title?, file_name?, language?, note_mode?, output_formats?, idempotency_key?}`. `201` `{job, deduplicated: false, price_credits, price_seconds}`; a replay of the same `(user, idempotency_key)` returns `200` with `deduplicated: true` and the same job. `402` `{error: "insufficient_balance", required_credits, available_credits, price_credits, required_seconds, available_seconds, price_seconds}` when the balance is short (nothing is created); `403 user_banned`; `429 queue_capacity`; `400` for a malformed body. `user_id`, `billed_seconds` and any price in the body are ignored. |
| `GET /api/v1/jobs` | `{jobs: [...], limit, offset}` for the caller; optional `status` (comma-separated `queued,running,retry_wait,completed,failed,cancelled`) and `limit`/`offset` paging. |
| `GET /api/v1/jobs/<job_id>` | `{job}` or `404 job_not_found` (another account's job is also `404`). |
| `POST /api/v1/jobs/<job_id>/cancel` (legacy `/api/v1/jobs/cancel` with `{job_id}` also supported) | cancels a non-running job, closes its submission and releases its reservation exactly once. `404`/`409` on unknown or non-cancellable jobs. |
| `POST /api/v1/jobs/<job_id>/retry` | Empty body. A policy-eligible failed text job gets a **new** server-priced admission; `201 {job, deduplicated, price_credits, price_seconds}`. Replays/concurrent retries return `200` with the same successor. `404` for non-owner/missing job, `409 job_not_retryable`, `402 insufficient_balance`, `429 queue_capacity`, `403 user_banned`. No terminal row or ledger history is reset. |

A `job` object is `{job_id, job_type, status, stage, progress, progress_message,
attempts, max_attempts, error_code, safe_error_message, submission_id,
created_at, updated_at, started_at, finished_at, reserved_credits, reserved_seconds (deprecated), billing_status,
can_retry, result_reference}`. Timestamps are UTC strings; start/completion/error
fields are nullable. `result_reference` is null until completion, then a
whitelisted object with `pack_id`, `asset_ids`, `submission_id`, `title` where
available. A completed `document_ingestion` (or legacy `media_transcription`
document/deck) job whose source had pages or slides with no text layer also
carries `skipped_image_pages: {unit: "page"|"slide", count, pages, message}`
(`count` is exact; `pages` lists at most 50 one-based numbers; `message` is a
Persian sentence such as «۳ صفحه فقط تصویر بود و متنی از آن خوانده نشد») and
`source_warnings: [{code, message}]` (at most 8; codes `skipped_image_pages`,
`legacy_media_omitted`). Both keys are absent when nothing was skipped. No payload, private filesystem path, provider details or credentials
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

The browser sends only the text, title and allowlisted settings, never raw
media. The server stores the text and the worker sends it to the configured LLM
provider ([data flows](ARCHITECTURE.md#media-privacy-and-retention)). Its SHA-256 idempotency key covers the exact normalized request fields,
so a lost response can be safely replayed. Same user + same request recovers the
original job, including after refresh. Changing the request creates a different
key. The panel stores only the latest job ID under an owner-scoped browser key,
restores it through an authorized API read (or discovers a recent text job), and
polls sequentially at 2 seconds, backing off to 15 seconds on network errors.
Job requests have a 30-second response-header timeout. Timers and requests are
cancelled on unmount; polling stops at terminal state or 401/403/404. Downloads
use the Library asset routes below, not a second job-output endpoint.

## Media routes

Session-cookie authentication; mutations require CSRF. All ids are owner-scoped.
No response names a recognition provider or lists attempts.

| Route | Body → response |
| --- | --- |
| `GET /api/v1/media/info` | `{available, media_available, local_available, external_available, max_file_size_bytes, max_duration_seconds, local_max_duration_seconds, extensions, kinds, document_max_pages, document_max_chars, price_credits, price_seconds}` (`price_credits` is the booklet tariff; `price_seconds` deprecated). `available` is always `true` (documents need no speech service); use `media_available` for audio/video. `kinds` lists per kind (`audio`, `video`, `presentation`, `document`) its extensions, size limit and availability. |
| `POST /api/v1/media/uploads` | `{filename, mime_type, total_bytes}` → `201 {upload_id, chunk_size, chunk_count}` |
| `PUT /api/v1/media/uploads/{id}/chunks/{index}` | raw bytes → `{received_bytes}`; replaying a chunk is safe |
| `POST /api/v1/media/uploads/{id}/commit` | detects the kind from the bytes (extension only claims it; `content_mismatch` otherwise), checks archive bombs for ZIP formats, refuses a video with no audio; returns `kind`; replay-safe |
| `POST /api/v1/media/uploads/{id}/abandon` | discards an unsubmitted upload |
| `POST /api/v1/media/transcribe` | `{upload_id, language: "fa"\|"en", title, output_formats: ["pdf","docx"], external_consent: bool}` → `{job, deduplicated}` |
| `GET /api/v1/media/jobs/{job_id}/transcript` | `{text}`, or `404` until it exists |

`language` is the spoken language; the booklet is written in Persian. Audio and
video are admitted as `media_transcription` jobs; documents and decks as
`document_ingestion` jobs (migration 063; same payload and lifecycle). Jobs
admitted as `media_transcription` for a document or deck before 063 keep
running and keep their type. Read, cancel and retry either through
`/api/v1/jobs`; the transcript route serves both.
Stages `extracting_audio` (video), `extracting_text` (documents and decks),
`preparing_audio`, `waiting_for_transcriber` and `transcribing` precede the
booklet stages. Speech consent and speech-service availability are required only
for audio, video and decks with embedded media. Documents: PDF (text layer only;
refused when more than half the pages have no text), DOCX, TXT, MD, HTML, RTF,
ODT, EPUB; legacy `.doc`/`.odp`/`.pps`/`.ppsx` are refused. Ingestion is
text-layer only (no OCR): image-only pages/slides are counted and reported in
`result_reference.skipped_image_pages` instead of being skipped silently, and a
deck whose every slide is image-only with no narration fails with
`document_no_text`. Legacy `.ppt` is converted to pptx; the converter drops
embedded sound, so a `.ppt` that embeds sound is refused at commit (and again at
`/transcribe`) with `400 legacy_presentation_audio` ("save as pptx") whether or
not a speech service is configured. A deck becomes slide text, speaker notes and the transcript
of each slide's embedded audio/video, in slide order. Over-limit sources are
refused (`input_too_large`), never truncated. Every kind costs the flat booklet
tariff, reserved at admission.

## Account

| Route | Response |
| --- | --- |
| `GET /api/v1/me` | `{"user_id", "credits", "credit_seconds", "reward_points", "free_uses", "banned"}`. `credits` is the ledger balance (`available_seconds()`, never a stored counter) floored to whole credits; `credit_seconds` is deprecated. `free_uses` is `{"quiz": bool}`. |
| `GET /api/v1/me/credits` | `{"credits", "credit_seconds", "free_uses"}` |
| `GET /api/v1/me/credits/events` | `{"events": [...], "limit", "offset"}` — the caller's own credit movements from `financial_events` (`event_id`, `source`, `user_id`, `amount_credits`, `amount_seconds` (deprecated), `transaction_type`, `reference_kind`, `reference_id`, `status`, `description`, `created_at`). |
| `GET /api/v1/me/plan` | `{"unlimited", "credits", "credit_seconds", "expires_at", "plan"}`; `plan` is the latest approved purchase `{"code", "credits", "hours" (deprecated), "price", "original_price", "validity_days", "purchased_at"}` or `null`. `expires_at` is the earliest expiry among live credit lots and is `null` when none of them expires (purchased packs and the free grant never do; only an admin grant with `validity_days` or a custom plan can). `plan.validity_days` is `null` for a credit pack (no time limit). |
| `GET /api/v1/plans` | `{"plans": [{"code", "credits", "hours" (deprecated), "price", "original_price", "validity_days"}], "tariffs": {"booklet_credits", "question_credits", "export_credits"}}` — packs read from the `plans` table (`credits` column, falling back to `hours` × 600 for a legacy row), priced > 0 only. `price`/`original_price` are the Toman checkout amounts; `tariffs` are what operations cost in credits. `validity_days` is `null` = no time limit; purchased packs (`pack_1000`, `pack_10000`) are always `null` (purchased credits never expire). |
| `GET /api/v1/me/payments` | `{"payments": [...], "methods": ["gateway"\|"card", ...], "gateway_enabled": bool, "gateway_provider": str\|null, "gateway_sandbox": bool, "card_enabled": bool, "card_transfer": {"card_number", "card_holder", "bank_name"\|null, "sheba"\|null}\|null, "receipt_max_bytes": int}` — caller's latest 50 payment rows (card-to-card receipts and online web gateway orders), with `callback_token`, `gateway_authority`, `gateway_card_hash`, `idempotency_key`, `receipt_path` and `receipt_hash` redacted. `methods` lists only methods that are both enabled by `PAYMENT_METHODS` and configured (gateway credentials; a 16-digit `PAYMENT_CARD_NUMBER` plus `PAYMENT_CARD_HOLDER`). Each payment carries `amount_toman`, `amount_rial` (always `amount_toman × 10`), `purchased_credits` (`purchased_seconds` deprecated), `purchased_validity_days` (`null` = no time limit — every pack order; a number only on a custom-plan order or a historical purchase whose credit already expired), `payment_channel` (`manual` = card to card), `can_cancel`, `can_verify`, `can_upload_receipt`, `can_resubmit`, and for card orders `has_receipt`, `receipt_submitted_at`, `receipt_reference`, `receipt_card_last4`, `receipt_paid_at`, `resubmission_of`, `reviewed_at` and — only when `rejected` — the reviewer's `review_reason`. |
| `POST /api/v1/me/payments` | body `{"plan_code": str, "method"?: "gateway"\|"card", "idempotency_key"?: str, "resubmit_of"?: int}` (CSRF required on cookie sessions). `method` defaults to `gateway`; `400 invalid_method` otherwise. **Card (`method: "card"`)**: creates or replays a `manual` order in `awaiting_payment` with the frozen plan price and `amount_rial`, rate limited per user, and returns `201` (or `200` with `reused: true`) `{"payment": {...}, "card_transfer": {...}, "redirect_url": null, "reused": bool}`; `503 card_payment_unavailable` when the card method is disabled or unconfigured; `resubmit_of` must name the caller's own `rejected` card order for the same plan (`409 invalid_resubmission`). **Gateway**: Resolves plan & price strictly from server `plans`; rejects any client-supplied `price`, `amount`, `amount_toman`, `amount_rial`, `seconds`, `hours`, or `credits` (`400 client_price_forbidden`). Creates or replays the gateway order, requests a session from the configured provider, and returns `201` (or `200` with `reused: true`) `{"payment": {...}, "redirect_url": str, "reused": bool}`. Returns `409 open_payment_exists` when another plan is already open, `409 idempotency_conflict` when an idempotency key is reused for a different plan, `503 payment_gateway_unavailable` when no gateway is configured or `PAYMENT_METHODS` excludes it, or `502 gateway_request_failed` on upstream gateway initiation failure. |
| `GET /api/v1/me/payments/{payment_id}` | `{"payment": {...}, "credits": int, "credit_seconds": int}` for an order owned by the caller (`404` otherwise). Plain reads never mark an un-submitted session as failed. |
| `POST /api/v1/me/payments/{payment_id}/cancel` | Cancels an open (`pending`/`processing`) gateway order, or a card order still in `awaiting_payment` with no receipt, owned by the caller (`200 {"payment": {...}}`, or `409 payment_not_cancellable` once a receipt was submitted or the order is terminal). |
| `POST /api/v1/me/payments/{payment_id}/receipt` | `multipart/form-data` (CSRF required): file field `receipt` (`image/jpeg`, `image/png` or `image/webp`, at most `MAX_PAYMENT_RECEIPT_BYTES`) plus optional text fields `reference` (4–40 of `[0-9A-Za-z-]`, Persian digits accepted), `card_last4` (4 digits) and `paid_at` (ISO 8601 with offset, within the last 30 days). The image signature is checked and the file canonically re-encoded to JPEG in the private `RECEIPT_DIR` (`0600`, never under a web root); the duplicate check, the `awaiting_payment → pending_review` transition and an audit row commit together. `200 {"payment": {...}}`. Errors: `404` (not the caller's order), `409 not_card_payment`/`receipt_not_accepted`/`duplicate_receipt`, `400 receipt_required`/`invalid_upload`/`invalid_receipt_image`/`invalid_reference`/`invalid_card_last4`/`invalid_paid_at`, `413 receipt_too_large`, `415 unsupported_media_type`/`unsupported_receipt_type`, `429 rate_limited`. A rejected order is terminal: resubmit by creating a new card order with `resubmit_of`. |
| `POST /api/v1/me/payments/{payment_id}/verify` | Performs an authenticated server-to-server gateway verification/inquiry for a `processing` or `verification_failed` gateway order owned by the caller (`200 {"payment": {...}, "result": str, "credited": bool, "credits": int, "credit_seconds": int}`). Idempotent (`already_paid`, `credited: false`) if already settled. |
| `GET /api/v1/payments/callback` | Unauthenticated top-level browser return target invoked by ZarinPal (`?token=...&Authority=...&Status=OK\|NOK`) or Zibal (`?token=...&trackId=...&success=1\|0&status=...&orderId=...`). Never trusts browser query parameters as proof of payment: verifies server-to-server against the gateway with the snapshotted `amount_rial`, settles the `ledger` credit atomically inside `BEGIN IMMEDIATE` on first verification, and returns `303 See Other` to `/app/wallet?payment_result=<paid\|already_paid\|cancelled\|failed\|amount_mismatch\|verification_failed\|invalid_callback>&payment_id=<id>`. |
| `GET /api/v1/me/referrals` | `{"invited_count": int, "referral_code": string}`. The stable code is used in web registration links (`/register?ref=<code>`); it is not an account ID. |

## Library (Study Packs)

| Route | Response |
| --- | --- |
| `GET /api/v1/library` | `{"packs": [...], "limit": int, "offset": int, "total": int}`; `limit` defaults to 50 and clamps to 1–200, `offset` defaults to 0 and clamps to nonnegative values |
| `POST /api/v1/library` (`{"title", "source_type"}`) | `201 {"pack": {...}}` |
| `GET /api/v1/library/{pack_id}` | `{"pack", "assets", "question_count"}` |
| `DELETE /api/v1/library/{pack_id}` | `{"deleted": true, "pack_id": ...}` |
| `GET /api/v1/library/{pack_id}/assets` | `{"assets": [...]}` |
| `GET /api/v1/library/{pack_id}/download/{asset_id}` | binary stream, `Content-Disposition: attachment`, `Cache-Control: private, no-store` |

A returned pack's `status` is `processing`, `ready`, `partial`, or `failed`;
`processing` is in progress and the other values are terminal. Document ingestion
can create a ready pack without a queued job (the web API has no document
upload route). A `source_type` is the
stored source label, not a guarantee that a particular output asset exists.

Deleting a pack is a soft delete. Downloads resolve the asset inside the caller's own pack, re-check the owning row
of every reference (artifact/transcription/document blob) and refuse path escapes.

## Booklet editor and question generator (private, per Study Pack)

Every route checks that the pack belongs to the session user and is not
deleted (another user's ids answer `404`). Mutations need the CSRF header.
Request bodies over 256 KiB are refused with `413`.

| Route | Response |
| --- | --- |
| `GET /api/v1/booklets/{pack_id}/editor` | `{"pack": {"pack_id", "title", "status"}, "sections": [...], "questions": [...], "limits": {...}}`; sections are seeded once from the stored booklet; `409 {"error": "booklet_not_editable"}` when the pack has no structured booklet |
| `PUT /api/v1/booklets/{pack_id}/sections/{section_id}` (`{"heading", "body_md", "version", "tables"?}`) | `{"section"}`; `409 {"error": "version_conflict", "current": {...}}` when `version` is stale. `tables`, when present, replaces the section's tables in the same versioned edit (omit it to keep them) |
| `POST /api/v1/booklets/{pack_id}/sections` (`{"heading", "body_md"?, "after_section_id"?}`) | `201 {"section", "sections"}`; inserted after `after_section_id` (omitted: at the start), later sections move down; `400 unknown_section` for an anchor that is not this pack's; `409 section_limit` past 200 sections |
| `DELETE /api/v1/booklets/{pack_id}/sections/{section_id}?version=N` | `{"deleted": true, "section_id", "detached_questions"}`; `400 version_required` without `version`; `409 version_conflict` with `current` when stale; `409 last_section` for a booklet's only section. The section's questions are **kept and detached** (`section_id = null`, version bumped); they stay in the question list and the export |
| `POST /api/v1/booklets/{pack_id}/sections/reorder` (`{"section_ids": [...]}`) | `{"sections"}`; the ids must be exactly the current set, else `409 section_set_changed`. Order is not content: section versions do not change, so an open edit is never turned into a conflict by a move |
| `GET /api/v1/booklets/{pack_id}/exports` | `{"exports": [{"export_no", "job_id", "created_at", "files": [{"export_id", "format", "filename", "content_type", "byte_size", "sha256"}]}], "latest": {...} \| null, "keep"}` newest first |
| `GET /api/v1/booklets/{pack_id}/exports/{export_id}/download` | the file (`Content-Disposition: attachment`, `Cache-Control: private, no-store`); `404` for another user's or a pruned export |
| `POST /api/v1/booklets/{pack_id}/questions` (question fields, optional `section_id`) | `201 {"question"}`; `409 question_limit` past 500 questions |
| `PUT /api/v1/booklets/{pack_id}/questions/{question_id}` (question fields + `version`) | `{"question"}`; `409 version_conflict` with `current` |
| `DELETE /api/v1/booklets/{pack_id}/questions/{question_id}` | `{"deleted": true, "question_id"}` |
| `POST /api/v1/booklets/{pack_id}/questions/reorder` (`{"question_ids": [...]}`) | `{"questions"}`; the ids must be exactly the current set, else `409 question_set_changed` |
| `POST /api/v1/booklets/{pack_id}/questions/generate` | `201 {"job", "deduplicated", "price_credits", "price_seconds"}` (`200` on an idempotent replay); `price_credits` = 5 × requested questions; only accepted questions are settled. `402` carries `required_credits`/`available_credits`/`price_credits` (plus deprecated second mirrors). |
| `POST /api/v1/booklets/{pack_id}/questions/{question_id}/regenerate` (`{"difficulty"?, "explanations"?, "idempotency_key"?}`) | same as generate, for one question replaced in place |
| `POST /api/v1/booklets/{pack_id}/export` (`{"output_formats": ["pdf", "docx"]}`) | `201 {"job", "deduplicated"}`; the completed job's `result_reference` carries `export_no`, `formats` and `pruned_exports` |

Section: `{"section_id", "position", "heading", "body_md", "version", "updated_at"}`.
`body_md` is a safe subset: blank-line separated paragraphs and `- ` bullets;
nothing else is interpreted. Headings are at most 200 characters and bodies at
most 40,000; longer input is refused (`400 field_too_long`), never truncated.
Definitions, formulas and other section fields are preserved unchanged.

Every section also carries `"tables": [{"caption", "headers", "rows"}]`, the
section's tables as the export renders them (a legacy `table` first). A saved
`tables` list is refused, never trimmed, when it has more than 10 tables, a
table with more than 12 columns or 100 rows (`400 table_too_large`), no
columns or rows (`400 table_empty`), an empty column title
(`400 table_header_required`), a row whose cell count differs from the header
(`400 invalid_table`), or a caption/title over 200 or a cell over 4,000
characters (`400 field_too_long`). A row whose cells are all empty is dropped
by the renderer. `limits` reports these bounds (`max_sections`,
`max_tables_per_section`, `max_table_columns`, `max_table_rows`,
`max_table_cell_chars`, `max_heading_chars`, `max_body_chars`).

Editor exports are versioned: each export job stores a new `export_no` (shared
by its formats, file names end in ` - ویرایش N`) in private storage and never
replaces an earlier export or the pack's own booklet files (the Library
download keeps the original booklet). The newest `BOOKLET_EXPORT_KEEP`
(default 5) exports are kept; older ones are deleted when a new one is stored.

Every editor write (`POST`, `PUT`, `DELETE` above) spends one unit of the
user's `EDITOR_WRITES_PER_MINUTE` budget (default 120, sliding one-minute
window shared by the web processes); over budget is answered
`429 {"error": "rate_limited", "retry_after"}` with a `Retry-After` header in
seconds. Reads and downloads are not charged.

Question: `{"question_id", "pack_id", "section_id", "position", "qtype",
"difficulty", "stem", "options", "correct_index", "answer", "explanation",
"origin", "version", "updated_at"}`. `qtype` is `mcq`, `true_false`,
`short_answer`, `essay` or `fill_blank`; `difficulty` is `easy`, `medium` or
`hard`; `origin` is `generated` or `manual`. `mcq` has exactly four unique
`options` and one `correct_index`; `true_false` options are `["درست", "نادرست"]`;
the other types use `answer`.

Generate body: `{"counts": {"mcq": 5, ...}, "difficulty": "medium",
"explanations": true, "section_ids": [...], "idempotency_key"?}`. At most 20
per type and 40 per request; an empty `section_ids` uses every section; the
selected text may not exceed 48,000 characters (`413 source_too_large`). The
price is computed on the server: 15 ledger seconds per requested question are
reserved at admission (`402 insufficient_balance` otherwise) and only accepted
questions are settled. The worker calls the configured LLM router (task
`QUESTION_GENERATION`), validates a strict JSON shape (one correct option,
unique options, cited section, evidence quoted from that section, answer
supported by the section, Persian text — technical tokens such as
`O(n log n)`, `DNA`, `pH 7.4` are allowed in options and short answers),
re-requests missing items at most twice, and stores accepted questions linked
to their section. A job that yields no valid question fails with
`question_quality` and its reservation is released. Completed jobs expose
`result_reference.question_ids`, `requested`, `generated` and `quality`; a
failed `question_quality` job exposes `result_reference.quality` only (every
other failed job keeps `result_reference: null`):

```json
"quality": {
  "accepted": 8,
  "rejected": 2,
  "rejected_by_reason": {"evidence_not_in_source": 2},
  "invalid_responses": 0,
  "summary": "۸ سؤال پذیرفته شد، ۲ سؤال به دلیل نبود شاهد در متن رد شد"
}
```

`rejected_by_reason` counts model items across all rounds by reason code
(`evidence_not_in_source`, `answer_not_in_source`, `not_persian`,
`stem_invalid`, `explanation_invalid`, `duplicate_stem`, `unknown_section`,
`mcq_*`, `true_false_missing`, `answer_missing`, `blank_missing`,
`not_object`, `unknown_type`, `unrequested_type`); `invalid_responses` counts
model responses without a `questions` array. `summary` is a short Persian
sentence for display. `quality` is absent when a retried job found its
questions already stored. Counts only — no question text is returned.

Export re-renders the edited booklet through the existing PDF/DOCX pipeline:
edited sections replace the stored ones and editor questions are appended to
the practice questions. The new files replace the pack's downloads; a failed
export keeps the pack `ready` with its previous files. Export is free.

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
response. `explain` is the four weighted ranking components (`gamas/explore_recommender.py`),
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

Served by `gamas/web_admin.py`, delegated from the web frontend's WSGI router for
every `path.startswith("/api/v1/admin/")`. Every route requires a web session and the CSRF pair on mutations, plus an
administrative role resolved
server-side; super-admin-only capabilities are noted per row and enforced
independently of the caller's other permissions. State changes append a row to
the `audit` table (see [docs/PERMISSIONS.md](docs/PERMISSIONS.md)). Errors are
`{"error": code}`; unknown admin paths are `404` for admins.

### Overview & operational status

`period` is `today`, `24h`, `1d`, `7d` (default), `30d` or `all`; anything else
is `400 invalid_period`.

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/overview?period=` | `{period, users, processing, payments, health, queue, blog, pending_review_payments}` |
| `GET /api/v1/admin/status` | `{health, queue, runtime_metrics, blog, pending_review_payments, schema_version, providers}`; `providers` is `{llm: {mode, primary, fallback, order, providers, problems}, asr: {mode, primary, fallback, order, external_transfer_allowed, consent_required, providers}}` — slugs, models, hostnames, booleans, limits and ASR health only, never a key, header value or full base URL (`null` when unavailable). |

### Users (role & moderation)

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/users?limit=&offset=&q=` | `{users, limit, offset, total}`; limit 20 (1–100). `q` matches ownership id, username, first name or email. Each user carries `available_credits` (`available_seconds` deprecated). Admin payment rows carry `purchased_credits` and credit events `amount_credits`. |
| `GET /api/v1/admin/users/{id}` | `{user, credit_events}` (latest 20 events); `404` unknown. |
| `POST /api/v1/admin/users/{id}/ban` `{"banned": bool}` | `{user_id, banned}`. Any admin, only against a lower-ranked account; `403 self_ban`/`forbidden`. |
| `POST /api/v1/admin/users/{id}/role` `{"role": "user"\|"admin"\|"super_admin"}` | `{user_id, role, previous_role}` — **super admin only**, with the anti-escalation rules in [Permissions](docs/PERMISSIONS.md). |

### Jobs & payments

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/jobs?status=&limit=&offset=` | `{jobs, limit, offset, total, queue}`; limit 25 (1–100); `status` is one durable job status. |
| `GET /api/v1/admin/payments?status=&limit=&offset=` | `{payments, limit, offset, total, pending_review}`; limit 25 (1–100). Receipt paths are not returned, only `has_receipt` plus the payer metadata `receipt_submitted_at`, `receipt_reference`, `receipt_card_last4`, `receipt_paid_at`, `resubmission_of` and `amount_rial`. |
| `POST /api/v1/admin/payments/{id}/review` `{"approved": bool, "reason"?}` | `{payment_id, status: "approved"\|"rejected"}`. **Any admin.** Manual payments with a receipt in `pending`/`pending_review` only. `reason` is required to reject and is shown to the payer. Approval, ledger credit, referral reward and audit commit in one transaction; repeating the same decision returns `200 {..., "replayed": true}` without a second credit. `404 not_found`, `409 invalid_state` (e.g. the opposite decision after review)/`payment_snapshot_invalid`. |
| `GET /api/v1/admin/payments/{id}/receipt` | **Any admin** (`admin.payments.review`). The stored receipt as `image/jpeg` with `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`, `Content-Disposition: inline` and a sandboxed CSP. Only a single-link regular file inside `RECEIPT_DIR` with an image signature is served; `404 not_found`/`receipt_not_found` otherwise. Receipts have no public URL. |

### Credit transactions

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/credit-events?user_id=&limit=&offset=` | `{events, limit, offset, total}`; limit 50 (1–200). |
| `POST /api/v1/admin/credits/grant` `{"user_id", "credits", "note", "validity_days"?}` | `{user_id, credits, available_credits, seconds, available_seconds}` — **super admin only.** `user_id` is the ownership key; `credits` 1–5,256,000; `note` 1–200 characters; `validity_days` 1–3650, optional — omitted means the granted credit never expires. The deprecated `seconds` field is still accepted from older clients when it is a whole number of credits (multiple of 6); otherwise `400 invalid_credits`. |

### Explore moderation

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/explore/pending` | `{"items": [...]}` (up to 50 `pending` questions, oldest first) |
| `POST /api/v1/admin/explore/moderate` (`{"question_id", "action": "approve"\|"reject"}`) | `{"question_id", "status"}`; `400 invalid_payload`, `404 not_found` |

### Blog CMS

Article payloads everywhere are `article_id`, `slug`, `title`, `body_text`,
`body_format` (`markdown` | `plain`), `excerpt`, `category`, `tags[]`,
`cover_url`, `reading_minutes`, `seo_title`, `seo_description`, `author_name`,
`author_user_id`, `status` (`draft` | `published` | `archived`), `created_at`,
`updated_at`, `published_at` (null until first publication).

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/blog?status=&q=&limit=&offset=` | `{articles, limit, offset, total, counts: {draft, published, archived}}` — all statuses, newest first; limit 25 (1–100). |
| `GET /api/v1/admin/blog/{id}` | `{article}`, `404` unknown. |
| `POST /api/v1/admin/blog` | `201 {article}` — **create a draft.** Required `title`; `slug` is generated when absent. |
| `PUT /api/v1/admin/blog/{id}` | `{article}` — any provided field; `slug` changes re-validate uniqueness; setting `status` runs the same transition guards as the dedicated actions. |
| `DELETE /api/v1/admin/blog/{id}` | `{"deleted": true}` — **super admin only** (hard delete, audited); `404` for unknown ids so probing never confirms existence. |
| `POST /api/v1/admin/blog/{id}/publish` | `{article}`; sets `published_at` to now. |
| `POST /api/v1/admin/blog/{id}/unpublish` | `{article}`; back to draft, `published_at` retained. |
| `POST /api/v1/admin/blog/{id}/archive` | `{article}`; `published_at` retained. |

Text validation applies to **every** write: control-character stripping (with
the ZWNJ exception for Persian), no `<script>`/`on...=`/`javascript:`/`data:`
payloads, 4–200 title, ≤ 160 slug, ≤ 12,000 body, ≤ 512 per tag, ≤ 20 tags,
≤ 10 categories, ≤ 200 chars in every other string. `content_url`/`cover_url`
must be http(s) or site-relative.

### Categories

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/blog/categories` | `{categories: [{name, article_count, published_count}]}` — derived live from articles. |
| `POST /api/v1/admin/blog/categories/rename` `{"from", "to"}` | `{renamed}`; `404 not_found` when nothing changed, `400 invalid_category`. |

### Reports & audit

| Route | Response |
| --- | --- |
| `GET /api/v1/admin/reports?period=` | `{report, engines}`; `period` as for overview. |
| `GET /api/v1/admin/audit?limit=&offset=` | `{entries, limit, offset, total}`; limit 50 (1–200), newest first. |

## Rewards

| Route | Response |
| --- | --- |
| `GET /api/v1/rewards/balance` | `{"balance": int, "history": [...]}` (latest 50 ledger entries) |
| `GET /api/v1/rewards/catalog` | `{"catalog": [...]}` — enabled rewards only; each item carries `credits` (0 for cosmetic rewards; `credit_seconds` deprecated) |
| `POST /api/v1/rewards/redeem` (`{"reward_code", "idempotency_key"?}`) | `{"balance", "credits_granted", "available_credits", "credit_seconds_granted", "available_seconds", ...}` (second fields deprecated). Redemption writes the points debit, the credit lot and the redemption row in one `BEGIN IMMEDIATE` transaction, so an `idempotency_key` replay grants nothing twice and the response reports only what the ledger holds. |

## Errors

`400` malformed/invalid JSON or payload (body capped at 1 MiB), `401` failed
web-session validation, `403` non-admin on an admin route, `404` unknown id or a
row owned by somebody else, `500` unexpected failure with no internal detail.
