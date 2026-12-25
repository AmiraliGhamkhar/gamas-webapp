-- Versioned booklet editor exports.
--
-- Before 062 an editor export re-rendered the pack's own PDF/DOCX in
-- ``submission_binary_artifacts`` and so replaced the previous files. Each
-- export now writes new rows here instead: ``export_no`` increases per pack
-- (one number per export job, shared by its formats) and the pack's original
-- booklet files are never touched. Bytes stay in this private SQLite store,
-- like every other generated deliverable; nothing is written under a web root.
-- The worker keeps the newest ``BOOKLET_EXPORT_KEEP`` exports of a pack and
-- deletes older ones in the same transaction that adds a new export.
--
-- Section order already lives in ``booklet_sections.position`` (059), so the
-- editor's add/delete/reorder needs no new column.

CREATE TABLE IF NOT EXISTS booklet_exports (
    export_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    pack_id       INTEGER NOT NULL,
    user_id       INTEGER NOT NULL,
    export_no     INTEGER NOT NULL CHECK (export_no >= 1),
    format        TEXT    NOT NULL CHECK (format IN ('pdf', 'docx')),
    job_id        TEXT    NOT NULL,
    filename      TEXT    NOT NULL,
    content_type  TEXT    NOT NULL,
    byte_size     INTEGER NOT NULL CHECK (byte_size >= 0),
    sha256        TEXT    NOT NULL,
    content       BLOB    NOT NULL,
    created_at    TEXT    NOT NULL,
    FOREIGN KEY (pack_id) REFERENCES study_packs(pack_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(telegram_id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_booklet_exports_pack_no_format
    ON booklet_exports(pack_id, export_no, format);

CREATE INDEX IF NOT EXISTS idx_booklet_exports_job
    ON booklet_exports(pack_id, job_id);
