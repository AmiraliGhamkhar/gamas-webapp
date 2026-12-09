-- The durable queue is exclusively for booklet generation. Media is decoded,
-- transcribed and document text is extracted in the browser before text_booklet
-- admission. Keep existing rows/data intact; the application claim query only
-- dispatches the supported type and this trigger blocks future unsupported rows.
CREATE TRIGGER IF NOT EXISTS trg_jobs_supported_type_insert
BEFORE INSERT ON jobs
WHEN NEW.job_type != 'text_booklet'
BEGIN
    SELECT RAISE(ABORT, 'unsupported durable job type');
END;

CREATE TRIGGER IF NOT EXISTS trg_jobs_supported_type_update
BEFORE UPDATE OF job_type ON jobs
WHEN NEW.job_type != 'text_booklet'
BEGIN
    SELECT RAISE(ABORT, 'unsupported durable job type');
END;
