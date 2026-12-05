-- Additive identity groundwork only. Existing business ownership continues to
-- reference users.telegram_id until a separately tested cutover is implemented.
CREATE TABLE IF NOT EXISTS internal_users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    legacy_user_id INTEGER UNIQUE REFERENCES users(telegram_id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_identities (
    identity_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES internal_users(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    subject TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(provider, subject),
    UNIQUE(user_id, provider)
);

-- Keep existing ownership IDs untouched; canonical IDs are independently
-- allocated and are never inferred from a client-supplied Telegram ID.
INSERT OR IGNORE INTO internal_users (legacy_user_id, created_at)
SELECT telegram_id, joined_at FROM users ORDER BY telegram_id;

INSERT OR IGNORE INTO user_identities (user_id, provider, subject, created_at)
SELECT i.id, 'telegram', CAST(u.telegram_id AS TEXT), u.joined_at
FROM users u JOIN internal_users i ON i.legacy_user_id = u.telegram_id;

-- Users can still be created by the bot after this migration. Map them in the
-- same SQLite transaction as the original INSERT, without rewriting ownership.
CREATE TRIGGER IF NOT EXISTS users_internal_identity_insert
AFTER INSERT ON users
BEGIN
    INSERT INTO internal_users (legacy_user_id, created_at)
    VALUES (NEW.telegram_id, NEW.joined_at);
    INSERT INTO user_identities (user_id, provider, subject, created_at)
    SELECT id, 'telegram', CAST(NEW.telegram_id AS TEXT), NEW.joined_at
    FROM internal_users WHERE legacy_user_id = NEW.telegram_id;
END;
