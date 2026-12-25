-- Any-input booklet uploads: the resumable upload table now also holds
-- documents (PDF/DOCX/TXT/MD/ODT/RTF/HTML/EPUB) and PowerPoint decks, which
-- the durable `media_transcription` job turns into a booklet exactly like a
-- recording. SQLite cannot alter a CHECK constraint in place, so rebuild the
-- table with the same columns, rows and indexes (same pattern as 017). No
-- table references media_uploads with a foreign key.
PRAGMA foreign_keys=OFF;
BEGIN IMMEDIATE;
DROP TABLE IF EXISTS media_uploads_rebuild;
CREATE TABLE media_uploads_rebuild (
    upload_id      TEXT    NOT NULL PRIMARY KEY,
    user_id        INTEGER NOT NULL,
    filename       TEXT,
    mime_type      TEXT,
    media_type     TEXT    NOT NULL,                -- audio | video | document | presentation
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
    CONSTRAINT chk_media_type
        CHECK (media_type IN ('audio', 'video', 'document', 'presentation'))
);
INSERT INTO media_uploads_rebuild
    (upload_id, user_id, filename, mime_type, media_type, total_bytes, chunk_size,
     received_bytes, chunk_count, storage_path, status, content_sha256, created_at,
     expires_at, committed_at, error)
    SELECT upload_id, user_id, filename, mime_type, media_type, total_bytes, chunk_size,
           received_bytes, chunk_count, storage_path, status, content_sha256, created_at,
           expires_at, committed_at, error FROM media_uploads;
DROP TABLE media_uploads;
ALTER TABLE media_uploads_rebuild RENAME TO media_uploads;
CREATE INDEX IF NOT EXISTS idx_media_uploads_user_status
    ON media_uploads(user_id, status);
CREATE INDEX IF NOT EXISTS idx_media_uploads_expires
    ON media_uploads(expires_at) WHERE status = 'initiated';
COMMIT;
PRAGMA foreign_keys=ON;
