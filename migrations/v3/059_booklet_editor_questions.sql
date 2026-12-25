-- Booklet editor and question generator.
--
-- ``booklet_sections`` is the owner's editable copy of one Study Pack's
-- booklet sections, seeded once from the stored StructuredNotes JSON
-- (``transcriptions.notes_json``). Only heading and body (paragraphs/bullets as
-- a small Markdown subset) are editable; every other validated section field
-- is preserved verbatim in ``extra_json`` so exports render from the same
-- domain model. ``version`` is the optimistic-concurrency token.
--
-- ``booklet_questions`` holds generated and manual review questions linked to
-- a section. Multiple choice and true/false keep their options and the single
-- ``correct_index``; the other types keep a text ``answer``.
--
-- Two durable job types are admitted: ``question_generation`` (priced on the
-- server, settled per accepted question) and ``booklet_export`` (free; renders
-- the edited booklet through the existing PDF/DOCX pipeline). The guards
-- supersede 056 so the database agrees with ``gamas.db_jobs.SUPPORTED_JOB_TYPES``.

CREATE TABLE IF NOT EXISTS booklet_sections (
    section_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    pack_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    position    INTEGER NOT NULL CHECK (position >= 0),
    heading     TEXT    NOT NULL,
    body_md     TEXT    NOT NULL DEFAULT '',
    extra_json  TEXT    NOT NULL DEFAULT '{}',
    version     INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at  TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL,
    FOREIGN KEY (pack_id) REFERENCES study_packs(pack_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(telegram_id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_booklet_sections_pack_position
    ON booklet_sections(pack_id, position);

CREATE TABLE IF NOT EXISTS booklet_questions (
    question_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    pack_id       INTEGER NOT NULL,
    user_id       INTEGER NOT NULL,
    section_id    INTEGER,
    position      INTEGER NOT NULL CHECK (position >= 0),
    qtype         TEXT    NOT NULL,
    difficulty    TEXT    NOT NULL DEFAULT 'medium',
    stem          TEXT    NOT NULL,
    options_json  TEXT    NOT NULL DEFAULT '[]',
    correct_index INTEGER,
    answer        TEXT    NOT NULL DEFAULT '',
    explanation   TEXT    NOT NULL DEFAULT '',
    origin        TEXT    NOT NULL DEFAULT 'manual',
    job_id        TEXT,
    version       INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL,
    FOREIGN KEY (pack_id) REFERENCES study_packs(pack_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(telegram_id) ON DELETE CASCADE,
    FOREIGN KEY (section_id) REFERENCES booklet_sections(section_id) ON DELETE SET NULL,
    CONSTRAINT chk_booklet_question_type
        CHECK (qtype IN ('mcq', 'true_false', 'short_answer', 'essay', 'fill_blank')),
    CONSTRAINT chk_booklet_question_difficulty
        CHECK (difficulty IN ('easy', 'medium', 'hard')),
    CONSTRAINT chk_booklet_question_origin
        CHECK (origin IN ('generated', 'manual'))
);

CREATE INDEX IF NOT EXISTS idx_booklet_questions_pack_position
    ON booklet_questions(pack_id, position, question_id);

DROP TRIGGER IF EXISTS trg_jobs_supported_type_insert;
DROP TRIGGER IF EXISTS trg_jobs_supported_type_update;

CREATE TRIGGER IF NOT EXISTS trg_jobs_supported_type_insert
BEFORE INSERT ON jobs
WHEN NEW.job_type NOT IN (
    'text_booklet', 'media_transcription', 'question_generation', 'booklet_export'
)
BEGIN
    SELECT RAISE(ABORT, 'unsupported durable job type');
END;

CREATE TRIGGER IF NOT EXISTS trg_jobs_supported_type_update
BEFORE UPDATE OF job_type ON jobs
WHEN NEW.job_type NOT IN (
    'text_booklet', 'media_transcription', 'question_generation', 'booklet_export'
)
BEGIN
    SELECT RAISE(ABORT, 'unsupported durable job type');
END;
