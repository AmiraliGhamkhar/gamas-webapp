-- Server-side media transcription is disabled: audio and video are transcribed
-- in the browser and only approved text enters the durable queue. Supersedes the
-- two-type guards from 054 so the database agrees with
-- ``gamas.db_jobs.SUPPORTED_JOB_TYPES``. Existing rows, tables and columns are
-- left intact; the worker retires any still-queued unsupported job through the
-- billing service so its credit reservation is released.
DROP TRIGGER IF EXISTS trg_jobs_supported_type_insert;
DROP TRIGGER IF EXISTS trg_jobs_supported_type_update;

CREATE TRIGGER IF NOT EXISTS trg_jobs_supported_type_insert
BEFORE INSERT ON jobs
WHEN NEW.job_type NOT IN ('text_booklet')
BEGIN
    SELECT RAISE(ABORT, 'unsupported durable job type');
END;

CREATE TRIGGER IF NOT EXISTS trg_jobs_supported_type_update
BEFORE UPDATE OF job_type ON jobs
WHEN NEW.job_type NOT IN ('text_booklet')
BEGIN
    SELECT RAISE(ABORT, 'unsupported durable job type');
END;
