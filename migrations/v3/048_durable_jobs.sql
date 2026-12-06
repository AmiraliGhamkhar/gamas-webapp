-- Production durable job queue backed by SQLite WAL.
--
-- Purely additive and replay-safe: introduces the transport-neutral ``jobs``
-- table for both Web and Telegram workloads. Historical tables, balances,
-- submissions and Study Packs are untouched. ``user_id`` references
-- ``users.telegram_id`` (positive for Telegram users, synthetic negative for
-- independent web accounts from migration 047).

CREATE TABLE IF NOT EXISTS jobs (
    job_id             TEXT    PRIMARY KEY CHECK (length(trim(job_id)) > 0),
    user_id            INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
    submission_id      INTEGER REFERENCES submissions(submission_id) ON DELETE SET NULL,
    job_type           TEXT    NOT NULL CHECK (length(trim(job_type)) > 0),
    source             TEXT    NOT NULL DEFAULT 'web'
                               CHECK (source IN ('web', 'telegram', 'system')),
    status             TEXT    NOT NULL DEFAULT 'queued'
                               CHECK (status IN (
                                   'queued',
                                   'running',
                                   'retry_wait',
                                   'completed',
                                   'failed',
                                   'cancelled'
                               )),
    stage              TEXT    NOT NULL DEFAULT 'queued'
                               CHECK (length(trim(stage)) > 0),
    payload            TEXT    NOT NULL DEFAULT '{}'
                               CHECK (json_valid(payload)),
    priority           INTEGER NOT NULL DEFAULT 50
                               CHECK (priority BETWEEN -1000 AND 1000),
    attempts           INTEGER NOT NULL DEFAULT 0
                               CHECK (attempts >= 0),
    max_attempts       INTEGER NOT NULL DEFAULT 3
                               CHECK (max_attempts BETWEEN 1 AND 20),
    available_at       TEXT    NOT NULL,
    locked_until       TEXT,
    worker_id          TEXT,
    lease_token        TEXT,
    heartbeat_at       TEXT,
    progress           INTEGER NOT NULL DEFAULT 0
                               CHECK (progress BETWEEN 0 AND 100),
    progress_message   TEXT    NOT NULL DEFAULT '',
    error_code         TEXT,
    safe_error_message TEXT,
    result_reference   TEXT,
    idempotency_key    TEXT,
    created_at         TEXT    NOT NULL,
    updated_at         TEXT    NOT NULL,
    started_at         TEXT,
    finished_at        TEXT,

    -- Every running job owns a non-empty worker id, fencing token, and lease deadline.
    CHECK (
        status != 'running'
        OR (
            worker_id IS NOT NULL AND length(trim(worker_id)) > 0
            AND lease_token IS NOT NULL AND length(trim(lease_token)) > 0
            AND locked_until IS NOT NULL
        )
    ),
    -- Non-running jobs never hold an active lease or fencing token.
    CHECK (status = 'running' OR (locked_until IS NULL AND lease_token IS NULL)),
    -- Terminal jobs carry a finish timestamp; active jobs do not.
    CHECK (status NOT IN ('completed', 'failed', 'cancelled') OR finished_at IS NOT NULL),
    CHECK (status IN ('completed', 'failed', 'cancelled') OR finished_at IS NULL),
    -- Retry bounds are enforced structurally.
    CHECK (attempts <= max_attempts),
    CHECK (status != 'retry_wait' OR attempts < max_attempts)
);

-- Fast atomic claim scans across only queued / retry_wait rows.
CREATE INDEX IF NOT EXISTS idx_jobs_claimable
    ON jobs(status, priority DESC, available_at ASC, created_at ASC)
    WHERE status IN ('queued', 'retry_wait');

-- Fast expired-lease recovery sweeps across only running rows.
CREATE INDEX IF NOT EXISTS idx_jobs_running_lease
    ON jobs(locked_until ASC)
    WHERE status = 'running';

-- Atomic per-user active/running quota checks and fair user dispatch.
CREATE INDEX IF NOT EXISTS idx_jobs_user_active
    ON jobs(user_id, status)
    WHERE status IN ('queued', 'running', 'retry_wait');

-- Owner-scoped listing ordered newest first.
CREATE INDEX IF NOT EXISTS idx_jobs_user_created
    ON jobs(user_id, created_at DESC, job_id DESC);

-- Duplicate submission prevention per user when an idempotency key is provided.
CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_user_idempotency
    ON jobs(user_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

-- Fast lookup from legacy submissions / crash recovery coordination.
CREATE INDEX IF NOT EXISTS idx_jobs_submission
    ON jobs(submission_id)
    WHERE submission_id IS NOT NULL;

-- Defense-in-depth state-machine triggers matching gamas_bot.db_jobs.
CREATE TRIGGER IF NOT EXISTS trg_jobs_insert_status
BEFORE INSERT ON jobs
WHEN NEW.status != 'queued'
BEGIN
    SELECT RAISE(ABORT, 'new jobs must start in queued status');
END;

CREATE TRIGGER IF NOT EXISTS trg_jobs_update_status
BEFORE UPDATE OF status ON jobs
WHEN NEW.status != OLD.status
BEGIN
    SELECT CASE
        WHEN OLD.status IN ('completed', 'failed', 'cancelled')
            THEN RAISE(ABORT, 'job status is terminal')

        WHEN OLD.status = 'queued' AND NEW.status NOT IN ('running', 'cancelled')
            THEN RAISE(ABORT, 'invalid job transition from queued')

        WHEN OLD.status = 'retry_wait' AND NEW.status NOT IN ('running', 'cancelled')
            THEN RAISE(ABORT, 'invalid job transition from retry_wait')

        WHEN OLD.status = 'running' AND NEW.status NOT IN (
            'completed', 'failed', 'retry_wait', 'queued', 'cancelled'
        )
            THEN RAISE(ABORT, 'invalid job transition from running')

        WHEN NEW.status = 'running' AND (
            NEW.attempts < OLD.attempts + 1
            OR NEW.attempts > NEW.max_attempts
            OR NEW.started_at IS NULL
        )
            THEN RAISE(ABORT, 'claiming a job must increment attempts within max_attempts')

        WHEN NEW.status = 'retry_wait' AND NEW.attempts >= NEW.max_attempts
            THEN RAISE(ABORT, 'cannot retry job at max attempts')

        WHEN NEW.status = 'completed' AND NEW.progress != 100
            THEN RAISE(ABORT, 'completed job must report progress=100')
    END;
END;
