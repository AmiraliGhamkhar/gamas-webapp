# Identity and ownership preservation

The web application authenticates users through `web_accounts`, `user_identities` and `web_sessions`. Existing business repositories and migrations still use `users.telegram_id` as the historical ownership key. New web accounts receive distinct synthetic negative keys; existing positive legacy IDs and their associated submissions, jobs, credits, payments, referrals and artifacts remain unchanged.

This is a storage bridge, not an active Telegram integration. The backend has no Telegram auth, bot client or transport runtime, and it does not resolve Telegram credentials. Legacy provider labels/columns and Telegram-origin metadata may remain in old rows for audit and ownership continuity.

## Migration rules

- Do not convert, renumber or overwrite legacy owner IDs without a separately reviewed mapping and a full inventory of dependent foreign keys and non-FK references.
- Preserve synthetic web account IDs; do not derive identity from a mutable email or request parameter after account creation.
- Any future migration to a provider-neutral primary key must be additive, transactional, idempotent and reversible. Verify row counts, ledger/history integrity, referral relationships, job ownership and private artifact access before switching reads.
- Keep per-request identity explicit and owner-scoped. Never introduce process-global mutable user identity.

The original audit and rollout notes in `docs/archive/` are historical; this document describes the current ownership-preservation constraint.
