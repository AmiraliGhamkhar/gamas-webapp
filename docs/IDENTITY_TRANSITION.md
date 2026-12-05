# Identity transition: additive foundation, not web login

Migration 045 creates internal identities without changing the legacy business
key. `internal_users.id` is independently allocated; `legacy_user_id` is a
nullable bridge to the existing `users.telegram_id`. `user_identities` holds
unique provider/subject mappings. Existing users are backfilled; a database
trigger adds the mapping when the bot subsequently inserts a user. Lookup
helpers in `db_users.py` do not verify ownership or authenticate callers. No
web account or session endpoint consumes these records.

This is **not** the requested completed migration. The legacy key remains the
owner of all operational data; a standalone internal identity cannot use the
existing API. There is no password hashing, registration, login, logout,
session persistence, recovery, verification, linking or independent admin role
implementation. No email/OTP delivery provider was found in the application.
There is no new environment configuration and no verification can be delivered.
Do not enable or represent these features as available. Existing Telegram auth
and `ADMIN_IDS` behavior remain unchanged. No account can be linked by entering
a Telegram ID through this change.

## Ownership inventory to cut over

A fresh database's declared foreign keys referencing `users.telegram_id` are:

- `submissions`, `ledger`, `holds`, `payments`, `documents`, `library_items`,
  `library_file_blobs`, `submission_artifacts`, `submission_binary_artifacts`,
  `study_packs`, `study_assets`;
- `quiz_sessions`, `flashcard_decks`, `free_uses`, `learning_charges`,
  `explore_impressions`, `user_topic_preferences`, `reward_points_ledger`,
  `reward_redemptions`, `support_tickets`, `user_balances`,
  `pending_gate_actions`;
- `referrals` and `referral_rewards` on both referred and referrer IDs;
- the new temporary bridge `internal_users.legacy_user_id`.

Tables such as `transcriptions`, `quiz_questions`, `quiz_answers`,
`study_assets` and allocations also rely on ownership through submission,
pack, session, debit, hold or credit relationships. Logical or historical
references not enforced by a user foreign key include `audit.admin_id` and
`subject_user`, `payments.reviewed_by`, `explore_questions.created_by`,
`users.unlimited_granted_by`, `broadcast_runs.admin_id` and
`last_telegram_id`, `balance_backfill_state.last_user_id`, and
`balance_dirty.user_id`. Some values are operational cursors or external
Telegram delivery identifiers rather than a user foreign key; each must be
classified instead of blindly rewritten. Storage also contains Telegram
chat/message references in library and support workflows. Historical admin and
migration data must remain interpretable.

Direct `users.telegram_id` queries are concentrated in `db_users.py`,
`db_billing.py`, `db_referrals.py` and `db_reporting.py`; many other repository
methods and bot handlers pass the same integer through their `user_id`
arguments. `webapp_api.py` derives it from verified Telegram initData;
`bot.py` and its job, payment, learning, support, referral and admin mixins
consume Telegram event IDs. `db_reporting.user_reference_integrity()`
explicitly asserts the existing PK and FK layout. Billing and referral code,
SQLite triggers, bot admin IDs, recovery, import scripts, stored asset ownership
and tests must all be audited at the eventual cutover. The list above is not
permission to mass-update IDs or to merge distinct users.

## Required remaining work

1. Design and test a canonical-ID cutover and explicit bot boundary mapping,
   including all direct and indirect ownership, operational cursors and legacy
   external message IDs. Determine safe account linking when both identities
   already own data: do not silently merge payment, credit or histories.
2. Add credentials using a maintained Argon2id implementation, opaque hashed
   session tokens, expiry/revocation, secure HttpOnly cookies and CSRF, plus
   independent role checks. Add persistent rate limiting and
   enumeration-resistant login, verification and recovery behavior.
3. Choose and configure a real email/OTP delivery service. Reject or safely
   defer verification-dependent flows when it is unavailable; never log or
   return verification secrets. No provider or configuration is implemented yet.
4. Implement verified, expiring, one-use linking with proof of both account
   identities, collision handling and atomicity. A lookup of a numeric Telegram
   ID is never proof of ownership.
5. Add registration, login, logout, recovery, OTP expiry/replay, rate limit,
   CSRF, session, linking, authorization and cross-account preservation tests,
   including fresh/populated/replay migrations and failures/races. Test live
   delivery only with a configured test provider. Reconcile all ledger and
   artifact records before and after cutover, and rehearse restoring backups.

Migration 045 is additive but applied migrations have no downgrade script.
Back up the SQLite database and associated private assets before deployment and
roll back code and data together. Do not run destructive migration experiments
against production data.
