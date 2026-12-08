# Security

## Operational rules

- Keep `.env`, SQLite databases, uploaded inputs, receipts and private artifacts outside public document roots. Restrict filesystem permissions and back up private files together with the database.
- Never commit provider credentials or user content. Keep LLM, payment and OTP credentials in the private environment/secret manager.
- Private API requests authenticate through opaque HttpOnly web-session cookies. Mutations require the CSRF pair; role/ownership checks are enforced server-side.
- Do not put account identity in request bodies or process-global mutable state. Every repository/service call receives explicit owner identity.
- The TinyASR transcription path runs in the browser. Do not add a backend STT queue or upload raw audio/video for transcription.
- Preserve legacy account identifiers, ownership relationships and financial history. Do not mass-convert historical IDs or delete identity rows as part of transport removal.

## Data handling

| Data | Current handling |
| --- | --- |
| Passwords and session credentials | Password digests use salted scrypt; only session-token digests are stored. Raw session cookies are HttpOnly and never stored in browser localStorage. |
| Study inputs and artifacts | Text/document jobs and generated artifacts are stored under private, owner-scoped paths or database records. Downloads re-check pack and asset ownership and reject path traversal. |
| Payment receipts | Stored in a private receipt directory, validated/re-encoded, size bounded and excluded from client responses except a receipt-present flag. |
| Ledger and payment history | Transactional, idempotent repository operations; preserve append-only history. |
| Legacy identifiers | Historical `users.telegram_id` primary keys/provider metadata may remain in the schema for ownership continuity; there is no active Telegram authentication or transport runtime. |

See [Permissions](PERMISSIONS.md), [Identity preservation](IDENTITY_TRANSITION.md) and [Operations](OPERATIONS.md).
