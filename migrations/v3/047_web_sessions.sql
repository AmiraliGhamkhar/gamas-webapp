-- Independent web authentication: credentials, opaque sessions and OTP codes.
--
-- Additive. Historical Telegram identity records (users rows and
-- user_identities rows with provider 'telegram') are never rewritten. Web
-- accounts join the existing ownership key users.telegram_id through a
-- synthetic negative id (real Telegram ids are positive), so every existing
-- owner column keeps its meaning and no business row is migrated.

CREATE TABLE IF NOT EXISTS web_accounts (
    user_id INTEGER PRIMARY KEY REFERENCES users(telegram_id) ON DELETE CASCADE,
    -- Stored lowercased; matched case-insensitively.
    email TEXT NOT NULL COLLATE NOCASE,
    email_verified_at TEXT,
    -- scrypt digest in web_auth.hash_password format. Never a plaintext secret.
    password_hash TEXT NOT NULL,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_web_accounts_email
    ON web_accounts(email COLLATE NOCASE);

-- Sessions store only the sha256 digest of the opaque cookie secret; a stolen
-- database never yields a usable cookie. csrf_hash binds the double-submit
-- CSRF token to the session.
CREATE TABLE IF NOT EXISTS web_sessions (
    token_hash TEXT PRIMARY KEY,
    csrf_hash TEXT NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_web_sessions_user
    ON web_sessions(user_id, expires_at);

-- One-use, expiring, attempt-capped verification / recovery codes. code_hash
-- is a scrypt digest of the code (or of a verified reset grant token); the raw
-- value is delivered to the account owner and never stored or logged.
CREATE TABLE IF NOT EXISTS web_otp_codes (
    otp_id INTEGER PRIMARY KEY AUTOINCREMENT,
    purpose TEXT NOT NULL,
    identifier TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    consumed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_web_otp_active
    ON web_otp_codes(purpose, identifier, consumed_at);

-- The migration 045 trigger maps *Telegram* sign-ups to internal identities.
-- A web account's synthetic (non-positive) legacy key is not a Telegram
-- subject, so the automatic 'telegram' mapping now fires only for real
-- Telegram ids. Web registration writes its own ('web', email) identity row in
-- the same transaction that creates the account.
DROP TRIGGER IF EXISTS users_internal_identity_insert;
CREATE TRIGGER users_internal_identity_insert
AFTER INSERT ON users
WHEN NEW.telegram_id > 0
BEGIN
    INSERT INTO internal_users (legacy_user_id, created_at)
    VALUES (NEW.telegram_id, NEW.joined_at);
    INSERT INTO user_identities (user_id, provider, subject, created_at)
    SELECT id, 'telegram', CAST(NEW.telegram_id AS TEXT), NEW.joined_at
    FROM internal_users WHERE legacy_user_id = NEW.telegram_id;
END;
