-- Server-side media transcription is enabled again: admit it alongside text
-- booklets. Supersedes the single-type guards from 055 so the database agrees
-- with ``gamas.db_jobs.SUPPORTED_JOB_TYPES``.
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
