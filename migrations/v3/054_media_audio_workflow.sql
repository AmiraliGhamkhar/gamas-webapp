-- Server-side audio/video -> transcript -> booklet workflow.
--
-- Tables:
--   * media_uploads          - resumable upload lifecycle (owner-scoped, private).
--   * transcription_attempts - provider selection, external IDs, retries, ambiguous outcomes.
--   * audio_assets          - durable, owner-scoped retained audio (private storage).
--   * asr_provider_health   - shared (WSGI + worker) provider health/cooldown view.
-- Plus forward-compatible columns on `submissions` (the runner skips ADD COLUMN
-- statements whose column already exists in the live schema).

CREATE TABLE IF NOT EXISTS media_uploads (
    upload_id      TEXT    NOT NULL PRIMARY KEY,
    user_id        INTEGER NOT NULL,
    filename       TEXT,
    mime_type      TEXT,
    media_type     TEXT    NOT NULL,                -- audio | video
    total_bytes    INTEGER NOT NULL,
    chunk_size     INTEGER NOT NULL,
    received_bytes INTEGER NOT NULL DEFAULT 0,
    chunk_count    INTEGER,
    storage_path   TEXT,                            -- relative private path once committed
    status         TEXT    NOT NULL DEFAULT 'initiated',
    content_sha256 TEXT,
    created_at     TEXT    NOT NULL,
    expires_at     TEXT,                            -- initiated uploads past this are sweepable
    committed_at   TEXT,
    error          TEXT,
    FOREIGN KEY (user_id) REFERENCES users(telegram_id),
    CONSTRAINT chk_media_upload_status
        CHECK (status IN ('initiated', 'committing', 'committed', 'abandoned', 'failed')),
    CONSTRAINT chk_media_type CHECK (media_type IN ('audio', 'video'))
);
CREATE INDEX IF NOT EXISTS idx_media_uploads_user_status
    ON media_uploads(user_id, status);
CREATE INDEX IF NOT EXISTS idx_media_uploads_expires
    ON media_uploads(expires_at) WHERE status = 'initiated';

CREATE TABLE IF NOT EXISTS transcription_attempts (
    attempt_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id    INTEGER,
    user_id          INTEGER NOT NULL,
    upload_id        TEXT,
    provider         TEXT    NOT NULL,              -- tinyasr | deepgram | speechmatics
    model            TEXT,
    language         TEXT,
    status           TEXT    NOT NULL DEFAULT 'selected',
    external_job_id  TEXT,                          -- provider-side job/request id
    request_id       TEXT,                          -- server idempotency key
    estimated_cost_cents INTEGER,
    final_cost_cents INTEGER,
    error_code       TEXT,
    safe_error       TEXT,
    started_at       TEXT,
    finished_at      TEXT,
    created_at       TEXT    NOT NULL,
    attempt_index    INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (submission_id) REFERENCES submissions(submission_id),
    FOREIGN KEY (user_id) REFERENCES users(telegram_id)
);
CREATE INDEX IF NOT EXISTS idx_transcription_attempts_submission
    ON transcription_attempts(submission_id, attempt_index);
CREATE INDEX IF NOT EXISTS idx_transcription_attempts_provider
    ON transcription_attempts(provider, status);

CREATE TABLE IF NOT EXISTS audio_assets (
    asset_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           INTEGER NOT NULL,
    submission_id     INTEGER,
    storage_path      TEXT    NOT NULL,
    byte_size         INTEGER NOT NULL,
    sha256            TEXT    NOT NULL,
    media_type        TEXT,
    duration_seconds  REAL,
    retention_policy  TEXT    NOT NULL DEFAULT 'indefinite',  -- indefinite | temporary
    created_at        TEXT    NOT NULL,
    expires_at        TEXT,                            -- NULL = indefinite (kept by default)
    deleted_at        TEXT,
    deleted_by        INTEGER,
    delete_reason     TEXT,
    FOREIGN KEY (user_id) REFERENCES users(telegram_id),
    FOREIGN KEY (submission_id) REFERENCES submissions(submission_id),
    CONSTRAINT chk_audio_retention CHECK (retention_policy IN ('indefinite', 'temporary'))
);
CREATE INDEX IF NOT EXISTS idx_audio_assets_user
    ON audio_assets(user_id, deleted_at);
CREATE INDEX IF NOT EXISTS idx_audio_assets_submission
    ON audio_assets(submission_id);

CREATE TABLE IF NOT EXISTS asr_provider_health (
    provider               TEXT    NOT NULL PRIMARY KEY,
    healthy                INTEGER NOT NULL DEFAULT 1,
    consecutive_failures   INTEGER NOT NULL DEFAULT 0,
    last_success_at        TEXT,
    last_error_at          TEXT,
    last_error_code        TEXT,
    updated_at             TEXT    NOT NULL
);

-- Forward-compatible columns on submissions (skipped if already present).
ALTER TABLE submissions ADD COLUMN media_upload_id TEXT;
ALTER TABLE submissions ADD COLUMN stt_provider     TEXT;
ALTER TABLE submissions ADD COLUMN stt_language     TEXT;
ALTER TABLE submissions ADD COLUMN audio_storage_path TEXT;
ALTER TABLE submissions ADD COLUMN audio_duration_seconds REAL;
ALTER TABLE submissions ADD COLUMN consent_external_transfer INTEGER NOT NULL DEFAULT 0;
ALTER TABLE submissions ADD COLUMN consent_providers TEXT;
ALTER TABLE submissions ADD COLUMN consent_at       TEXT;

-- The durable queue now also admits server-side media transcription. The
-- booklet-only guards from 053 must allow both supported types. SQLite cannot
-- ALTER a trigger, so drop and recreate (replay-safe: DROP ... IF EXISTS).
DROP TRIGGER IF EXISTS trg_jobs_supported_type_insert;
DROP TRIGGER IF EXISTS trg_jobs_supported_type_update;

CREATE TRIGGER IF NOT EXISTS trg_jobs_supported_type_insert
BEFORE INSERT ON jobs
WHEN NEW.job_type NOT IN ('text_booklet', 'media_transcription')
BEGIN
    SELECT RAISE(ABORT, 'unsupported durable job type');
END;

CREATE TRIGGER IF NOT EXISTS trg_jobs_supported_type_update
BEFORE UPDATE OF job_type ON jobs
WHEN NEW.job_type NOT IN ('text_booklet', 'media_transcription')
BEGIN
    SELECT RAISE(ABORT, 'unsupported durable job type');
END;
