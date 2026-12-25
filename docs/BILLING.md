# Billing and payments

Credit («اعتبار») is the only unit users see for balances and the cost of
operations. The ledger itself still stores **integer seconds** and is
append-only: never edit history to repair a balance, use the audited
operations instead. Toman appears only as the payment amount of a pack at
checkout in the wallet (and in payment records); the public pricing page
lists packs in credits only.

## The unit and the tariffs

`gamas/credits.py` is the single source of truth:

* **1 credit = 6 ledger seconds** (`SECONDS_PER_CREDIT`). No table or column
  was renamed and no balance was rewritten: existing balances convert at this
  fixed rate (1 hour = 600 credits).
* `seconds_to_credits()` rounds **down** — used for balances and grants, so a
  shown balance is never overstated. A legacy remainder under 6 seconds stays
  in the ledger and still counts toward affordability; it is just not shown.
* `seconds_to_credits_ceil()` rounds **up** — used for prices and "required"
  amounts, so a cost is never understated. Every tariff is a whole number of
  credits, so both directions agree on all current prices.
* Ledger movements (`amount_credits`) floor additions and ceil deductions.

| Operation | Cost | Ledger reservation |
| --- | ---: | ---: |
| Booklet generation (any input: audio/video, documents, text, decks) | 100 credits | 600 s |
| Each generated question (reserved per requested, settled per accepted) | 5 credits | 30 s |
| Export / re-export of an edited booklet (PDF/DOCX) | free | — |
| Browser-local recognition (TinyASR) | free | — |

The question tariff was 15 s (2.5 credits); the owner rounded it to 5 credits.
The booklet tariff is unchanged (600 s = 100 credits). Tariffs are server-side
only and published read-only in `GET /api/v1/plans` → `tariffs`.

## Credit packs

Plans are credit packs (`billing.PAID_PLAN_SPECS`):

| Plan code | Credits | Ledger seconds | Validity | Toman sale price |
| --- | ---: | ---: | ---: | --- |
| `free_1h` (lifetime free grant) | 600 | 3 600 | never expires | 0 |
| `pack_1000` | 1 000 | 6 000 | **no time limit** | **owner sets `PLAN_1000_PRICE_TOMAN`** |
| `pack_10000` | 10 000 | 60 000 | **no time limit** | **owner sets `PLAN_10000_PRICE_TOMAN`** |

**Purchased credits never expire** (owner decision). A pack's
`plans.validity_days` is `NULL` ("never expires"), so an order snapshots no
validity and its approval — gateway verification or card-to-card review —
writes a credit lot with `expires_at = NULL`. The approval paths also ignore a
stale validity snapshot on a canonical pack order
(`billing.purchase_validity_days`), so no pack purchase can grant an expiring
lot. The lifetime free grant has always been non-expiring and is unchanged.
Administrator custom plans keep the validity an administrator gives them, and
an admin manual grant expires only when the admin passes `validity_days`
(default: never). The wallet and pricing pages show «بدون محدودیت زمانی».

A pack is sold only when its sale price is set; there is no built-in Toman
price. `--check` reports an unpriced pack as an advisory. Optional settings:

```dotenv
PLAN_1000_PRICE_TOMAN=...            # required to sell the 1,000-credit pack
PLAN_10000_PRICE_TOMAN=...           # required to sell the 10,000-credit pack
#PLAN_1000_ORIGINAL_PRICE_TOMAN=...  # optional list price (struck through if higher)
#PLAN_10000_ORIGINAL_PRICE_TOMAN=...
#PLAN_1000_CREDITS=1000              # pack size overrides
#PLAN_10000_CREDITS=10000
#FREE_PLAN_CREDITS=600
```

There is no validity setting. The former `PLAN_1000_VALIDITY_DAYS` /
`PLAN_10000_VALIDITY_DAYS` are no longer read; if either is still set, startup
logs `Removed pack validity settings ignored: …` and packs stay non-expiring.

The hour-based variables (`FREE_PLAN_HOURS`, `PLAN_3_*` … `PLAN_30_*`) are no
longer read. After setting prices run `python -m gamas.job_worker --sync-plans`
(a full sync): it upserts the two packs and retires the old hour-based
standard plans (`paid_3h_30d` … `paid_30h_30d`) by flipping `active`, without
touching custom plans, payment history, snapshots or balances. Until that sync
runs, the previous plans stay on sale and are shown in credits
(3 h → 1 800 credits).

Migration `060_plan_credits.sql` adds `plans.credits`, backfilled from `hours`
at the same rate (`hours × 600`). New orders snapshot `credits × 6` seconds into
`payments.purchased_seconds`; a row without `credits` falls back to `hours`.
`hours` stays in the table (kept equal to credits × 6 / 3600 by the sync) for
older readers. Administrator custom plans and manual grants (`POST
/api/v1/admin/credits/grant {"credits"}`) are expressed in credits.

Migration `061_purchased_credits_never_expire.sql` applies the no-time-limit
rule to what already exists:

- every standard (non-custom) plan row gets `validity_days = NULL`;
- every **still-live** purchase lot of a standard plan (a `credit` row linked to
  a payment, `expires_at` in the future, credit not fully debited) gets
  `expires_at = NULL` — the one ledger column the append-only guard leaves
  mutable; amounts, allocations and holds are untouched. Each lifted lot is
  audited first as `credit_expiry_removed` (system actor `0`, subject = the
  buyer) with `ledger:<id> payment:<id> plan:<code> previous_expires_at:<UTC>
  previous_validity_days:<n>`;
- open orders (`pending`, `awaiting_payment`, `pending_review`, `processing`)
  and the approved purchases whose lot was lifted drop their
  `purchased_validity_days` snapshot;
- already-expired or fully consumed lots, their payments, custom-plan
  purchases, admin grants and refunds are history and stay exactly as they
  were (a refund keeps inheriting its source lots' expiry, which is now `NULL`
  for a lifted lot).

## Web booklet charges

Browser-local recognition is free. A server audio/video job
(`media_transcription`) and a document/deck job (`document_ingestion`) each
reserve the same flat booklet tariff at admission;
there is no separate or duration-based transcription charge, including when the
external fallback is used. A user-approved transcript is submitted as text to
the durable booklet queue. The server determines the booklet tariff and reserves
credits atomically with admission; settlement/release follows the durable job
lifecycle. The flat booklet reservation is 100 credits (600 ledger seconds,
`job_service.booklet_price_seconds`) and is not client-controlled. Failed
admission does not create a charge; job failure, cancellation and recovery use
the queue's hold settlement rules.

The older duration-based transcription and narrated-presentation charging
workflow is historical. The corresponding tables and ledger history remain
preserved for existing records; they are not a supported web transcription
path. Do not infer a live server-side recognition workflow from those records.

## Learning and booklet charges

| Action | Default cost |
| --- | --- |
| Quiz, 5 / 10 / 20 questions | 50 / 100 / 200 credits (`QUIZ_COST_SECONDS_PER_QUESTION=60` = 10 credits) |
| Document/Office booklet generation without audio | 100 credits per successful build |
| Document extraction and ordinary Office exports | Free |

Quiz admission and charging are implemented in the quiz session flow. The
historical flashcard/deck tables remain for database compatibility and data
preservation; AI deck generation, manual decks, and their former free-use and
charge/refund flows are no longer active user-facing features. Do not infer
current behavior from retained historical rows or schema columns.

Quiz access checks include one active quiz and the configured rolling-hour
session limit. A user's free quiz is tracked separately; paid quiz charges use
the credit ledger. Unlimited users spend neither gifts nor credit.

## Checkout methods

```dotenv
# gateway, card, or both (default both; "none" disables purchases)
PAYMENT_METHODS=gateway,card
```

A method is offered only when it is enabled here **and** configured: the
gateway needs its provider credentials ([Configuration](CONFIGURATION.md)), the
card method needs `PAYMENT_CARD_NUMBER` and `PAYMENT_CARD_HOLDER`. The wallet
shows a method switch when both are available. Either way the browser sends only
`plan_code` (+ `method`, idempotency key); prices are never client-supplied.
Existing orders keep settling through their own channel even if a method is
later disabled.

## Purchases (card to card / کارت به کارت, manual review)

```dotenv
PAYMENT_CARD_NUMBER=...      # 16 digits; separators are ignored
PAYMENT_CARD_HOLDER=...
PAYMENT_CARD_BANK=...        # optional (PAYMENT_BANK_NAME is the older name)
PAYMENT_SHEBA=IR...          # optional; an invalid SHEBA is hidden
RECEIPT_DIR=data/receipts    # private, outside any web root
MAX_PAYMENT_RECEIPT_BYTES=5242880
```

1. **Order.** `POST /api/v1/me/payments {"plan_code", "method": "card"}`
   freezes price and size on a `manual` order (packs carry no validity) in
   `awaiting_payment` and stores the exact `amount_rial` (= Toman × 10). The
   response carries the destination card, holder, optional bank and SHEBA. The
   wallet shows the card number 4-4-4-4 left-to-right with copy buttons and the
   exact amount in Toman and Rial.
2. **Receipt.** The payer uploads one JPEG/PNG/WebP image (bounded by
   `MAX_PAYMENT_RECEIPT_BYTES`) plus optional tracking number, last four digits
   of the paying card and transfer time. The server checks the signature,
   canonically re-encodes the image to a clean JPEG (`receipt_files`), stores it
   `0600` in `RECEIPT_DIR` (`0700`), rejects an image already backing another
   live order (`duplicate_receipt`), and moves the order
   `awaiting_payment → pending_review` with an audit row in the same
   transaction. No credit yet. Upload is owner-only, CSRF-protected and rate
   limited.
3. **Review.** An admin views the receipt through the admin-only
   `GET /api/v1/admin/payments/{id}/receipt` (never a public path), compares it
   with the amount and metadata, then approves or rejects with a reason.
4. **Approve.** Approval, ledger credit, referral reward and audit commit
   together (`review_payment`); the ledger's one-credit-per-payment index and the
   replay answer make a repeated approval harmless.
5. **Reject.** The reason is shown to the payer. A rejected order is terminal
   (history is never rewritten); the payer resubmits by opening a **new** card
   order with `resubmit_of=<rejected id>`, which records the link for reviewers.

One open order per user across both channels; cancelling is allowed before the
receipt (`awaiting_payment`) and payment history stays. Payer metadata is a
reviewer aid only — it never authorizes credit. Receipt files follow
`RECEIPT_RETENTION_DAYS`; files of orders still under review are protected.
Admin procedure: [Admin](ADMIN.md#administration).

## Refunds

A refund creates a **new non-expiring lot only if every contributing lot was
non-expiring**; otherwise it inherits the earliest expiry of the contributing
lots, compared as UTC instants. Refunds require the original debit — an
untraceable refund is refused, and a failed refund stays recoverable rather than
being reported as success.

## Non-audio booklet generation

A document-note build (full or compact), raw-text booklet, Free Office booklet,
or presentation booklet without narration reserves **100 credits** (600 ledger
seconds) before note synthesis. The hold is settled only after the generated files are delivered; a
failed build or delivery releases it. Unlimited accounts remain uncharged.
Extracting/previewing a PDF or Word file and creating ordinary Office exports
remain free. Audio-bearing jobs keep their measured audio-duration tariff.

## Transaction integrity (migration `049_credit_integrity.sql`)

The ledger stays the single source of truth; migration 049 makes the
*transactions around it* enforceable in SQLite rather than by convention.

### Atomic admission

`jobs.enqueue_with_submission(..., reserved_seconds=<server tariff>)` performs
identity → balance → idempotency → capacity → `submissions` → optional
`study_packs` → reservation (`holds` + FIFO `hold_allocations`) → `jobs` **in one
`BEGIN IMMEDIATE` transaction**. The price is always server-side
(`job_service.booklet_price_seconds`: flat 100 credits = 600 s), and `jobs.reserved_seconds` /
`jobs.billing_status` are stamped in the same commit. An insufficient balance,
banned user or capacity rejection rolls the whole admission back — there is no
job without its credits and no reservation without its job.

The Web API exposes this as `POST /api/v1/jobs` (identity from the validated
web session, CSRF enforced for cookie-authenticated writes, `402` with the exact
required and available credits (plus deprecated second mirrors) when the balance is short, `201`/`200`+`deduplicated` on
replay). `GET /api/v1/jobs`, `GET /api/v1/jobs/<id>`,
`POST /api/v1/jobs/cancel` and `GET /api/v1/me/credits/events` are owner-scoped
reads/cancels.

### Reservation lifecycle

| Outcome | Hold | Ledger | `jobs.billing_status` |
| --- | --- | --- | --- |
| success | settled once, clamped to the reservation | one `debit` | `settled` |
| retryable failure | kept open for the next attempt | — | `reserved` |
| permanent failure / cancel | released once | — | `released` |
| crash while reserved | released by startup reconciliation | — | `released` |

`billing_status` only moves `none → reserved → settled|released`, enforced by
`trg_jobs_billing_status_monotonic`. Settlement and release are exactly-once
guarded `UPDATE`s, so a replayed worker attempt is a no-op instead of a second
charge. `reconcile_orphaned_reservations()` (run during worker startup)
releases reservations whose job
is terminal or whose submission has no live job.

### Exactly-once refunds

`ledger.refund_of_debit_id` plus the unique partial index
`idx_ledger_refund_of_debit` and the `ledger_refunds` row make one refund per
original debit a **database constraint**. A retry with the same amount returns
the original refund id; a different amount is rejected. `trg_ledger_refunds_bounds`
refuses a refund that exceeds or does not own its debit.

### Immutable history

`ledger_guard.writes_allowed` is `0` in production. Triggers reject updates to
financial ledger columns and all ledger/allocation deletes; `expires_at` stays
correctable (it is not an amount), and the allocations of a *live* reservation
may grow when the measured duration exceeds the admission estimate. Repairs and
imports must call `set_ledger_maintenance(True, operator=..., reason=...)`, which
writes an `audit` row for both the opening and the closing toggle.

`financial_events` (a read-only view over `ledger` ∪ `holds`) gives every
movement a stable `event_id`, transaction type (`purchase`, `adjustment`,
`reservation`, `consumption`, `refund`), reference and status for auditing.

## Online web payments (migration `050_web_payments.sql`)

Web checkout uses the exact same `plans` catalog and integer-second `ledger`
alongside the preserved manual receipt-payment flow, with strict server-side
pricing and verification:

- **Authoritative pricing & currency**: `POST /api/v1/me/payments` accepts only
  `plan_code` and an optional `idempotency_key`. Any client-supplied price or
  credit field is rejected (`400 client_price_forbidden`). Plan Toman prices are
  snapshotted into `purchased_price` and converted once on the server to integer
  Rials (`amount_rial = purchased_price * 10`, `currency = 'IRR'`).
- **Server-to-server verification**: Browser callback parameters (`Status=OK`,
  `success=1`, `Authority`, `trackId`) never grant credits by themselves. The
  server binds callbacks via a per-order unguessable `callback_token`, verifies
  the payment directly with ZarinPal v4 (`/pg/v4/payment/verify.json`, codes
  `100`/`101`) or Zibal v1 (`/v1/verify` + `/v1/inquiry` amount reconciliation on
  `201`), validates the exact expected `amount_rial`, and transitions the order
  inside `BEGIN IMMEDIATE`.
- **Single-credit idempotency**: `settle_gateway_payment_verified` transitions
  `processing | verification_failed -> approved`, inserts the single `ledger`
  credit lot (`payment_id` unique), triggers `_credit_referral_for_payment` once,
  and writes an `audit` record (`gateway_payment_verified`) in one transaction.
  Duplicate callbacks or manual `POST /api/v1/me/payments/{id}/verify` inquiries
  return `already_paid` without issuing a second credit lot.
- **Transient failure recovery**: Network timeouts or HTTP `5xx` responses during
  verification move the order to `verification_failed` (never `failed`) so the
  user can safely recover settled bank payments via `POST /api/v1/me/payments/{id}/verify`.

## Referrals

`/start ref_<code>` attributes a first-ever invite once. The referrer earns 200
credits (1 200 s) on attribution and at most one 600-credit (3 600 s) reward for the invited user's first
approved payment. Both are ordinary ledger credits; the payment reward and its
first-payment decision commit inside the approval transaction. Receipt upload
alone pays nothing. If the referrer is banned when that first payment is
approved, the payment reward is permanently forfeited; a later purchase or
unban cannot reopen qualification. Existing reward rows are not reversed or
rewritten.

## Legacy v2 credit import

Run the one-shot importer with a separate fresh v3 target:

```bash
python scripts/import_v2.py --from data/gamas_v2.db --into data/imported_v3.db
```

This example writes a separate target, not the default live `DB_PATH`
(`data/gamas_v3.db`). Stop the bot and test with copies; configure the intended
`DB_PATH` separately only after verifying the import. The source is opened
read-only; the target refuses an existing user population,
and the data import commits or rolls back as one transaction. v2 and v3 both
store balances in integer seconds, so eligible balances convert at **1 second to
1 second** (the user-facing credit tariff is not applied during migration).
Each active, unexpired entitlement becomes a v3 credit for `granted_seconds`
and, if any seconds were consumed, an allocated debit for `granted_seconds -
remaining_seconds`; the credit expiry and start timestamp are preserved, so a
future-start entitlement is not available early. Malformed active entitlement
timestamps abort the transaction rather than becoming non-expiring credit. The
importer verifies every non-unlimited user's total and currently available
balance against eligible v2 entitlements, checks payment ownership/linkage,
SQLite foreign keys and database integrity, then commits.

Expired or revoked entitlements are not reactivated or imported into the v3
balance. The original v2 `usage_ledger`, `admin_audit_log`, and audio
submission/transcription rows remain untouched in the source database as the
historical archive; those event/content histories are not copied into v3 by this
credit importer. Imported payment rows retain their original v2 request ID as a cross-reference,
and active paid entitlement credit rows point at the corresponding v3 payment.
The v3 ledger still records migrated consumption as an allocated debit; this is
not a new charge. The importer command is not an in-place repair or merge tool.

Known limitation: v2 payment requests store their actual `amount_toman`, and
linked entitlements preserve seconds actually granted, but orders do not freeze
validity days (or seconds for orders with no entitlement). The importer preserves
the order amount and uses the entitlement grant when present; missing historical
plan terms fall back to the source catalogue's current values. The source v2
database remains the authority for any purchase terms not represented in those
rows.

## Balance cache

`user_balances` is a cache of the FIFO ledger, refreshed inside the same
transaction as every write and on read after the next expiry instant. The ledger
rows and allocations remain the source of truth; never "fix" the cache by hand.

Back up before updates. Migrations run at startup; never run older code against a
newer database.

### Deploying migration 049

1. Back up the database file (and its `-wal`/`-shm` siblings) while the bot and
   worker are stopped.
2. Deploy the code, then start the process once: `connect()` applies
   `migrations/v3/049_credit_integrity.sql` and records it in
   `schema_migrations`. The migration is additive (new columns with defaults,
   new tables/indexes/triggers/view); existing rows are untouched.
3. Start the worker(s). Startup runs the reservation reconciliation sweep once
   and logs a warning with the number of released orphans.
4. Rollback is not supported in place: restore the backup and redeploy the
   previous code, because older code does not maintain `billing_status`.
5. Verify: `SELECT billing_status, COUNT(*) FROM jobs GROUP BY 1;` should show
   no unexpected `reserved` rows older than the longest job, and
   `SELECT * FROM ledger_guard;` must show `writes_allowed = 0`.
