-- Uploaded documents and decks get their own durable job type.
--
-- Before 063 every upload from ``/api/v1/media`` (recording, video, document
-- or deck) was admitted as ``media_transcription``. Documents and decks are
-- now admitted as ``document_ingestion``; recordings and videos keep
-- ``media_transcription``. Existing rows are NOT rewritten: queued or retrying
-- ``media_transcription`` jobs for documents keep running on the same worker
-- processor, which reads the stored upload's kind, so history, ownership and
-- billing references stay exactly as they were.
--
-- Supersedes the guards from 059 so the database agrees with
-- ``gamas.db_jobs.SUPPORTED_JOB_TYPES``.
DROP TRIGGER IF EXISTS trg_jobs_supported_type_insert;
DROP TRIGGER IF EXISTS trg_jobs_supported_type_update;

CREATE TRIGGER IF NOT EXISTS trg_jobs_supported_type_insert
BEFORE INSERT ON jobs
WHEN NEW.job_type NOT IN (
    'text_booklet', 'media_transcription', 'document_ingestion',
    'question_generation', 'booklet_export'
)
BEGIN
    SELECT RAISE(ABORT, 'unsupported durable job type');
END;

CREATE TRIGGER IF NOT EXISTS trg_jobs_supported_type_update
BEFORE UPDATE OF job_type ON jobs
WHEN NEW.job_type NOT IN (
    'text_booklet', 'media_transcription', 'document_ingestion',
    'question_generation', 'booklet_export'
)
BEGIN
    SELECT RAISE(ABORT, 'unsupported durable job type');
END;
