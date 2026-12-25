# Database Design

SQLite (WAL, one writer, append-only money) is the only datastore. Numbered
files in `migrations/v3/` create and evolve the schema. `APPLICATION_TABLES` in
`gamas/db_core.py` is the exact inventory of application tables; CI checks
that a fresh database has exactly this set after applying every migration. The
separate `schema_migrations` table is migration bookkeeping and is not in that
inventory.

### Migration ordering and the duplicate 016

Migrations apply in ascending filename order (`sorted(glob("*.sql"))`), so the
order is deterministic and the same on every run. Two files share the `016`
prefix — `016_office_library_kind.sql` and `016_subscription_enforcement.sql` —
which already shipped with identical meaning when they were added; both are
kept under their original names, never renamed, because ledger history and
downstream workflows refer to those exact file names. The prefix sequence runs
001–055 with exactly one duplicate (016) and no gaps. Duplicate-ness is also
locked by `tests/test_migration_ordering.py`, which asserts the deterministic
order, prefix uniqueness (with the documented 016 pair), gap-less numbering,
and idempotent re-apply.

## 1. Application table inventory

The table groups below cover `APPLICATION_TABLES` (historical compatibility
tables are marked):

- **Identity and credit:** `users`, `internal_users`, `user_identities`, `user_balances`, `balance_dirty`,
  `balance_backfill_state`, `ledger`, `ledger_refunds`, `ledger_guard`, `holds`, `retired_holds`,
  `debit_allocations`, `hold_allocations`, `billing_migrations`, `free_uses`
  (quiz gift only).
- **Web accounts:** `web_accounts`, `web_sessions`, `web_otp_codes`
  (migration `047`; password, session and code digests only).
- **Dormant server ASR (migration 054):** `media_uploads`,
  `transcription_attempts`, `audio_assets`, `asr_provider_health`.
- **Orders and referrals:** `plans`, `payments`, `referrals`,
  `referral_rewards`.
- **Submissions and library:** `submissions`, `jobs` (durable transport-neutral
  job queue with leases, heartbeats, retries, and idempotency keys — migration
  `048`), `transcriptions`, `documents`,
  `library_items`, `library_file_blobs`, `submission_artifacts`,
  `submission_binary_artifacts`, `study_packs`, `study_assets`.
- **Learning and public Explore:** `quiz_sessions`, `quiz_questions`,
  `quiz_answers`, `explore_questions`, `explore_impressions`,
  `user_topic_preferences`, `reward_points_ledger`, `reward_redemptions`.
- **Public content:** `blog_articles` (article metadata; Markdown or plain
  body with `body_format`; public queries return published rows only).
- **Administration:** `internal_users.role` (RBAC); `audit` (where the
  application writes audit rows, see `docs/PERMISSIONS.md`);
  `internal_users_audit_events` and `admin_financial_events` (created by `051`,
  not currently written).
- **Support and operations:** `support_tickets`, `support_messages`,
  `support_ticket_seq`, `pending_gate_actions`, `learning_charges`, `audit`,
  `broadcast_runs`, `runtime_metric_totals`, `speaker_names`,
  `diarization_reference_turns`.
- **Historical, inert compatibility tables:** `flashcard_decks` and `flashcards`.
  The user-facing flashcard feature is retired; existing rows are preserved and
  counted under the library's other/legacy content rather than offered as a
  current workflow.

## Queue, transcripts and media (migrations 048, 053–056, 063)

- `jobs` (048) admits only `text_booklet`. `053` installed the guard triggers
  `trg_jobs_supported_type_insert`/`_update`; `054` widened them to include
  `media_transcription`; `055` narrowed them to `text_booklet`; `056` admits
  both `text_booklet` and `media_transcription` again; `059` adds
  `question_generation` and `booklet_export`; `063` adds
  `document_ingestion` (uploaded documents and decks; recordings stay
  `media_transcription`). `063` rewrites no row: document jobs admitted as
  `media_transcription` before it keep that type and run on the same
  processor. Existing rows are kept;
  the worker cancels still-queued unsupported jobs and releases their
  reservations.
- `booklet_sections` (059) is the owner's editable copy of a pack's booklet
  sections (heading, safe Markdown body, preserved `extra_json`, `version` for
  optimistic concurrency), seeded once from `transcriptions.notes_json`.
  `booklet_questions` (059) holds generated and manual questions linked to a
  section (`ON DELETE SET NULL`) and the pack (`ON DELETE CASCADE`). Section
  order is `booklet_sections.position` (unique per pack, renumbered `0..n-1` on
  add/delete/reorder); deleting a section detaches its questions explicitly.
- `booklet_exports` (062) stores versioned editor exports: one row per
  `(pack_id, export_no, format)` with the bytes as a private BLOB, `job_id`
  (a retried job reuses its number), `sha256` and `byte_size`. The worker keeps
  the newest `BOOKLET_EXPORT_KEEP` export numbers per pack and deletes older
  ones in the same transaction that stores a new export. Pack and user
  deletion cascade.
- `transcriptions` holds the **text** of a submission (`engine = direct_text`
  for web jobs) and the notes, not audio. It is subject to
  `TRANSCRIPT_RETENTION_DAYS`.
- `054` also created the tables below and added to `submissions`:
  `media_upload_id`, `stt_provider`, `stt_language`, `audio_storage_path`,
  `audio_duration_seconds`, `consent_external_transfer`, `consent_providers`,
  `consent_at`. No route or worker handler uses them now; rows written by
  earlier builds remain and nothing expires them.

| Table | Key columns |
| --- | --- |
| `media_uploads` | `upload_id` (PK), `user_id`, `filename`, `media_type` (`audio`/`video`), byte/chunk counters, `storage_path`, `status` (`initiated`/`committing`/`committed`/`abandoned`/`failed`), `content_sha256`, `expires_at` |
| `transcription_attempts` | `attempt_id`, `submission_id`, `user_id`, `upload_id`, `provider`, `model`, `status`, `external_job_id`, cost and error fields, `attempt_index` |
| `audio_assets` | `asset_id`, `user_id`, `submission_id`, `storage_path`, `byte_size`, `sha256`, `retention_policy` (`indefinite`/`temporary`), `expires_at`, deletion fields |
| `asr_provider_health` | `provider` (PK), `healthy`, `consecutive_failures`, last success/error fields |

## Identity transition (migration 045)

`internal_users.id` is an independently allocated internal identity key.
`internal_users.legacy_user_id` is a nullable, unique bridge to the existing
`users.telegram_id`, and `user_identities` maps a unique `(provider, subject)`
to an internal user. Migration 045 backfills historical Telegram identities;
web registration creates a separate `web` identity while retaining the existing
ownership key through a synthetic negative `users.telegram_id`. Migration 052
adds canonical owner references and synchronization triggers without rewriting
legacy ownership, balances, or historical records.

This remains an **incomplete canonical cutover**: active application repositories
and foreign keys still use `users.telegram_id` for ownership. Web accounts,
registration, sessions, and authenticated access are implemented independently
of Telegram. Legacy identity mappings are retained as historical data; they do
not authenticate a Telegram user. See [Identity transition](docs/IDENTITY_TRANSITION.md)
and [Identity cutover](docs/IDENTITY_CUTOVER.md) for constraints.
Back up the database before migration; rolling back migration 045 requires
restoring a matching database backup, not merely rolling back application code.

## Blog articles (migrations 046 + 051)

`blog_articles` stores unique slugs, text, category, JSON tags, cover URL,
reading time, SEO metadata, author, status and publication timestamps. Public
queries only return published articles with a valid non-future publication
instant. No route exposes a non-published article outside `/api/v1/admin/`.

Migration 051 rebuilt the table for the CMS: `body_format` (`markdown` |
`plain`), `author_user_id` (FK to `internal_users`, `ON DELETE SET NULL`),
`archived` folded into `status`, `published_at` (restamped on every publish and
retained on unpublish/archive), and a `UNIQUE` slug (the partial index was
replaced by a full constraint inside the rebuilt table).
Slug validation is one canonical grammar (`[a-z0-9\u0600-\u06ff]+(-[a-z0-9\u0600-\u06ff]+)*`)
so a generated slug and a user-supplied slug can never diverge.

The same migration added `internal_users.role` (RBAC, see
`docs/PERMISSIONS.md`), and the `internal_users_audit_events` and
`admin_financial_events` tables (the application currently writes its audit
rows to `audit`, not to these). No financial or user-owned rows are modified by
the migration itself.

## 2. Study Packs (migration 037)

- **`study_packs`** — one row per accepted submission or document, `pack_id`
  primary key (never a title), `user_id`, `title`, `source_type`, and the
  `processing`/`ready`/`partial`/`failed` terminal state (`processing` while a
  job is active; direct repository-created rows default to `ready`). It also
  records `submission_id` or `document_id`, `source_item_id`, the source
  filename, error metadata, timestamps and soft deletion. Partial unique indexes
  on `(user_id, submission_id)` and `(user_id, document_id)` make job retries
  idempotent.
- **`study_assets`** — `pack_id`, `user_id`, `kind` (including `transcript`,
  `pdf`, `docx`, `review_html` and `quiz_html`), `storage_path`, `mime_type`,
  `byte_size`, and `source_kind`/`source_ref` identifying the existing byte/text
  owner. Reference-backed assets do not duplicate artifact, transcript,
  document-text or library-blob bytes; `original_source` is descriptive metadata
  rather than a second upload copy.
- **`reward_points_ledger`** — `entry_id`, `user_id`, `delta`, `reason`, `ref_id`,
  `created_at`.

## 3. Review and Explore (migrations 038, 042, 044, and later)

### `explore_questions` (public curated bank)
- `question_id INTEGER PRIMARY KEY AUTOINCREMENT`
- `topic TEXT NOT NULL`
- `difficulty TEXT NOT NULL DEFAULT 'easy'`
- `question_text TEXT NOT NULL`
- `options_json TEXT NOT NULL` (JSON array of four strings)
- `correct_index INTEGER NOT NULL` (`0..3`)
- `explanation TEXT NOT NULL DEFAULT ''`
- `status TEXT NOT NULL DEFAULT 'approved'` (`pending`, `approved`, `rejected`)
- `created_by INTEGER` (legacy ownership key for the admin; `NULL` for seeded questions)
- `seed_key TEXT` (`NULL` for user-published questions; unique when present, so
  re-seeding is idempotent — migration 042)
- `created_at TEXT NOT NULL`
- Index: `idx_explore_questions_status_topic(status, topic, question_id)`

### Academic source metadata (migration 044, purely additive and nullable)

Every curated question carries the real source its fact comes from, so the feed
can show «منبع علمی» instead of unsourced trivia. All ten columns are nullable:
rows seeded before 044 and questions a user shared from Review keep working, and
the feed labels them *awaiting verification* rather than pretending otherwise.

- `source_type TEXT` — `textbook`, `fact_sheet`, `topic_page`, `reference`,
  `encyclopedia`
- `source_title TEXT`, `source_author TEXT`, `source_institution TEXT`
- `source_url TEXT` — must be `https` with no embedded credentials; the client
  additionally re-validates it before opening
- `source_year TEXT`, `source_page_or_section TEXT`
- `evidence_level TEXT` — `textbook` (Tier 1: textbooks/peer-reviewed/open
  courseware), `institutional` (Tier 2: WHO, CDC, CIA, NASA, UNESCO,
  Encyclopaedia Iranica, NCBI), `educational` (Tier 3: reputable educational
  references such as MDN and Britannica)
- `verified_at TEXT` — when the seeder last confirmed the citation
- `updated_at TEXT`

The seeder backfills **only NULL/empty** columns of `seed_key` rows
(`COALESCE(NULLIF(col, ''), ?)`), so a curator's correction is never overwritten
and no question is ever deleted, re-created or re-numbered. The catalog itself
lives in code (`gamas/explore_sources.py`), not in the UI: adding a question
needs one bank entry plus one catalog entry, no React change and no migration.

### `explore_impressions` (engagement signal)
- `impression_id`, `user_id`, `question_id`, `shown_at`, `dwell_ms`,
  `signal` (`3` answered, `2` dwell > 8 s, `1` skip < 3 s, `0` neutral),
  `is_correct` (`NULL` unless answered)
- Foreign keys cascade from `users` and `explore_questions`

### `user_topic_preferences` (explicit preferences)
- `(user_id, topic)` primary key, `weight REAL NOT NULL DEFAULT 1.0`,
  `updated_at`; `user_id` cascades from `users`

### `reward_points_ledger` unique guard
`CREATE UNIQUE INDEX idx_reward_points_unique_ref ON reward_points_ledger(user_id, ref_id) WHERE ref_id IS NOT NULL`
guarantees at-most-once credit per `(user_id, "explore_q:" || question_id)`.

### `free_uses` (migration 043)
The free-first-try gift is quiz-only: `user_id`, `free_quiz_used` (`0`/`1`
CHECK), `quiz_claim` (in-flight claim token), `updated_at`. The retired
flashcard columns (`free_deck_used`, `deck_claim`) were dropped by migration 043.

### Online web payments (`payments`, migration 050)
Migration `050_web_payments.sql` extends `payments` additively so the existing
manual receipt workflow (`payment_channel = 'manual'`) and online web IPG orders
(`payment_channel = 'gateway'`) share one immutable order table and one atomic
credit ledger:
- Columns: `payment_channel` (`'manual'` default | `'gateway'`),
  `gateway_provider`, `gateway_authority`, `gateway_ref_id`, `gateway_card_pan`,
  `gateway_card_hash`, `gateway_fee_rial`, `amount_rial` (`purchased_price * 10`),
  `currency` (`'IRR'`), `idempotency_key`, `callback_token`, `expires_at`,
  `verified_at`, `gateway_status_code`.
- Partial unique indexes: `idx_payments_gateway_authority(gateway_provider, gateway_authority)`,
  `idx_payments_gateway_ref(gateway_provider, gateway_ref_id)`,
  `idx_payments_user_idempotency(user_id, idempotency_key)`,
  `idx_payments_callback_token(callback_token)`, and
  `idx_payments_one_open(user_id) WHERE status IN ('pending', 'awaiting_payment', 'pending_review', 'processing')`.
- Channel-aware SQL triggers (`trg_payments_insert_status`,
  `trg_payments_update_status`) preserve manual receipt invariants verbatim while
  enforcing gateway transitions (`pending -> processing | failed | cancelled | expired`,
  `processing -> approved | failed | cancelled | expired | verification_failed`,
  `verification_failed -> approved | failed | expired`), requiring non-empty
  `gateway_ref_id` + `verified_at` on gateway `approved`, and forbidding mutation
  of financial snapshot columns (`purchased_seconds`, `purchased_price`,
  `amount_rial`, `currency`, `payment_channel`).

## 4. Backfill, rollback and backups

- Existing `library_items` and `quiz_sessions` stay intact and readable; Study
  Packs were added alongside them, so no historical row had to be rewritten.
  Creating `study_packs` rows for historical `booklet`/`document` items remains
  an optional, non-destructive backfill.
- The new tables (`037` onward) are additive except for migration 043, which
  rebuilds `free_uses` to drop a removed feature's columns. There are no
  downgrade scripts: roll back code and data together.
- Take a consistent SQLite online backup before applying migrations in
  production (`sqlite3 data/gamas_v3.db ".backup gamas_v3.bak.<date>"`), and
  include it with the rest of `data/` in routine backups.

## 5. Transaction boundaries and compatibility

- Every reward grant, redemption and credit write runs inside
  `BEGIN IMMEDIATE`; reporting uses the query-only connection and never mutates.
- Foreign keys are on, ids are exact int64, and user-owned rows cascade.
- Migrations are additive where possible and never rewritten after they have been
  applied. Nothing here drops user data; migration 043 rebuilds `free_uses` only
  to drop columns of a removed feature, preserving every quiz row.
