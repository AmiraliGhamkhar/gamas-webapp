-- Transaction integrity for the credit ledger: priced admission, exactly-once
-- settlement and refunds, and a tamper-evident (append-only) history.
--
-- Everything here is additive. No historical row is rewritten, no balance is
-- redefined, and the existing single source of truth (``ledger`` lots +
-- ``debit_allocations`` + active ``hold_allocations``) is preserved. The new
-- objects are:
--
--   * ``jobs.reserved_seconds`` / ``jobs.billing_status`` — the auditable link
--     between one durable job and its reservation lifecycle. ``reserved`` is
--     written in the same transaction (``BEGIN IMMEDIATE``) that inserts the
--     job and its hold, so a job can never exist without its reservation.
--   * ``ledger.refund_of_debit_id`` + ``ledger_refunds`` — one refund per
--     original debit, enforced by a unique index. A retried refund re-reads the
--     original refund instead of minting a second credit.
--   * ``ledger_guard`` and BEFORE UPDATE/DELETE triggers — the ledger (and the
--     allocation tables that drive balances) is append-only at the database
--     level, not only by convention. Maintenance/import scripts must opt in
--     explicitly (``writes_allowed = 1``) and every toggle is audited.
--   * ``financial_events`` — a read-only audit projection that gives every
--     reservation, consumption, release, refund, purchase and adjustment a
--     stable reference.

-- ---------------------------------------------------------------- job billing
ALTER TABLE jobs ADD COLUMN reserved_seconds INTEGER NOT NULL DEFAULT 0;
ALTER TABLE jobs ADD COLUMN billing_status TEXT NOT NULL DEFAULT 'none'
    CHECK (billing_status IN ('none', 'reserved', 'settled', 'released'));

CREATE INDEX IF NOT EXISTS idx_jobs_billing_status
    ON jobs(billing_status) WHERE billing_status IN ('reserved', 'released');

-- ------------------------------------------------------------ refund linkage
ALTER TABLE ledger ADD COLUMN refund_of_debit_id INTEGER REFERENCES ledger(id);

-- At most one refund row may reference one original debit. This is the
-- database-level guarantee behind idempotent refunds.
CREATE UNIQUE INDEX IF NOT EXISTS idx_ledger_refund_of_debit
    ON ledger(refund_of_debit_id) WHERE refund_of_debit_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS ledger_refunds (
    debit_id         INTEGER PRIMARY KEY REFERENCES ledger(id),
    refund_ledger_id INTEGER NOT NULL UNIQUE REFERENCES ledger(id),
    user_id          INTEGER NOT NULL REFERENCES users(telegram_id),
    seconds          INTEGER NOT NULL CHECK (seconds > 0),
    note             TEXT,
    created_at       TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ledger_refunds_user
    ON ledger_refunds(user_id, created_at);

-- A refund may never exceed the debit it reverses, and both rows must belong
-- to the same user. Enforced in SQL so a maintenance script cannot create an
-- unbacked credit.
CREATE TRIGGER IF NOT EXISTS trg_ledger_refunds_bounds
BEFORE INSERT ON ledger_refunds
BEGIN
    SELECT CASE
        WHEN (SELECT seconds FROM ledger WHERE id = NEW.debit_id) IS NULL
            THEN RAISE(ABORT, 'refund references an unknown debit')
        WHEN NEW.seconds > (SELECT seconds FROM ledger WHERE id = NEW.debit_id)
            THEN RAISE(ABORT, 'refund exceeds the original debit')
        WHEN (SELECT user_id FROM ledger WHERE id = NEW.debit_id) != NEW.user_id
            THEN RAISE(ABORT, 'refund user does not own the original debit')
        WHEN (SELECT kind FROM ledger WHERE id = NEW.debit_id) != 'debit'
            THEN RAISE(ABORT, 'refund must reference a debit row')
    END;
END;

-- ------------------------------------------------------- append-only ledger
-- ``writes_allowed = 0`` is the production state. Only an explicit,
-- audited maintenance toggle (BillingRepositoryMixin.set_ledger_maintenance)
-- flips it, which is what keeps imports/retention from silently editing
-- financial history while still allowing an operator to repair a bad import.
CREATE TABLE IF NOT EXISTS ledger_guard (
    id             INTEGER PRIMARY KEY CHECK (id = 1),
    writes_allowed INTEGER NOT NULL DEFAULT 0 CHECK (writes_allowed IN (0, 1)),
    reason         TEXT,
    updated_at     TEXT
);
INSERT INTO ledger_guard(id, writes_allowed, reason, updated_at)
VALUES (1, 0, 'initial append-only guard', '1970-01-01T00:00:00+00:00')
ON CONFLICT(id) DO NOTHING;

-- ``expires_at`` is the one mutable, non-financial field. It is the instant a
-- lot starts to expire, and repair tools may correct it without changing an
-- amount; every *financial* column stays frozen.
CREATE TRIGGER IF NOT EXISTS trg_ledger_append_only_update
BEFORE UPDATE ON ledger
WHEN (SELECT writes_allowed FROM ledger_guard WHERE id = 1) = 0
  AND (
      NEW.user_id           IS NOT OLD.user_id
      OR NEW.seconds        IS NOT OLD.seconds
      OR NEW.kind           IS NOT OLD.kind
      OR NEW.payment_id     IS NOT OLD.payment_id
      OR NEW.submission_id  IS NOT OLD.submission_id
      OR NEW.refund_of_debit_id IS NOT OLD.refund_of_debit_id
      OR NEW.created_at     IS NOT OLD.created_at
  )
BEGIN
    SELECT RAISE(ABORT, 'ledger is append-only: financial columns are frozen');
END;

CREATE TRIGGER IF NOT EXISTS trg_ledger_append_only_delete
BEFORE DELETE ON ledger
WHEN (SELECT writes_allowed FROM ledger_guard WHERE id = 1) = 0
BEGIN
    SELECT RAISE(ABORT, 'ledger is append-only: delete requires maintenance mode');
END;

-- Allocations are what actually move a balance, so they are guarded too. A
-- settlement only INSERTs; a released hold's allocations may be pruned by
-- retention, hence the ``released_at`` exception below.
CREATE TRIGGER IF NOT EXISTS trg_debit_allocations_append_only_update
BEFORE UPDATE ON debit_allocations
WHEN (SELECT writes_allowed FROM ledger_guard WHERE id = 1) = 0
BEGIN
    SELECT RAISE(ABORT, 'debit allocations are append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_debit_allocations_append_only_delete
BEFORE DELETE ON debit_allocations
WHEN (SELECT writes_allowed FROM ledger_guard WHERE id = 1) = 0
BEGIN
    SELECT RAISE(ABORT, 'debit allocations are append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_hold_allocations_active_delete
BEFORE DELETE ON hold_allocations
WHEN (SELECT writes_allowed FROM ledger_guard WHERE id = 1) = 0
  AND EXISTS (
      SELECT 1 FROM holds h
      WHERE h.submission_id = OLD.submission_id AND h.released_at IS NULL
  )
BEGIN
    SELECT RAISE(ABORT, 'an active reservation cannot lose its allocation');
END;

-- Allocations of a *live* reservation may grow (the worker measured a longer
-- recording than the admission estimate), so the update guard only protects
-- history: once a hold is released or settled its allocations are frozen.
CREATE TRIGGER IF NOT EXISTS trg_hold_allocations_append_only_update
BEFORE UPDATE ON hold_allocations
WHEN (SELECT writes_allowed FROM ledger_guard WHERE id = 1) = 0
  AND NOT EXISTS (
      SELECT 1 FROM holds h
      WHERE h.submission_id = OLD.submission_id AND h.released_at IS NULL
  )
BEGIN
    SELECT RAISE(ABORT, 'hold allocations of a closed reservation are frozen');
END;

-- A live reservation can never be allocated more than its credit lot holds.
CREATE TRIGGER IF NOT EXISTS trg_hold_allocations_bounds
BEFORE UPDATE OF seconds ON hold_allocations
WHEN NEW.seconds > (
    SELECT l.seconds
    - COALESCE((SELECT SUM(d.seconds) FROM debit_allocations d
                WHERE d.credit_id = NEW.credit_id), 0)
    FROM ledger l WHERE l.id = NEW.credit_id
)
BEGIN
    SELECT RAISE(ABORT, 'reservation exceeds its credit lot');
END;

-- Billing state may only move forward: none -> reserved -> settled|released.
-- This keeps a replayed release/settle from rewriting a finalised job and
-- makes ``jobs.billing_status`` trustworthy for crash recovery.
CREATE TRIGGER IF NOT EXISTS trg_jobs_billing_status_monotonic
BEFORE UPDATE OF billing_status ON jobs
WHEN NEW.billing_status IS NOT OLD.billing_status
  AND NOT (
      OLD.billing_status = 'none' AND NEW.billing_status IN ('reserved', 'settled', 'released')
      OR OLD.billing_status = 'reserved' AND NEW.billing_status IN ('settled', 'released')
  )
BEGIN
    SELECT RAISE(ABORT, 'invalid job billing status transition');
END;


-- ------------------------------------------------------------ audit surface
-- One row per financial event. Amounts are only additive within ``source``
-- ('ledger'); hold rows describe reservation state and are never summed with
-- ledger amounts (a settled hold also produced a debit row, by design).
CREATE VIEW IF NOT EXISTS financial_events AS
SELECT
    'ledger:' || l.id                       AS event_id,
    'ledger'                                AS source,
    l.user_id                               AS user_id,
    l.seconds                               AS amount_seconds,
    CASE
        WHEN l.kind = 'debit' THEN 'consumption'
        WHEN l.payment_id IS NOT NULL THEN 'purchase'
        WHEN l.refund_of_debit_id IS NOT NULL THEN 'refund'
        ELSE 'adjustment'
    END                                     AS transaction_type,
    CASE
        WHEN l.kind = 'debit' AND l.submission_id IS NOT NULL THEN 'submission'
        WHEN l.kind = 'debit' THEN 'debit'
        WHEN l.payment_id IS NOT NULL THEN 'payment'
        WHEN l.refund_of_debit_id IS NOT NULL THEN 'debit'
        ELSE 'credit'
    END                                     AS reference_kind,
    CAST(COALESCE(l.submission_id, l.payment_id, l.refund_of_debit_id, l.id) AS TEXT)
                                            AS reference_id,
    'completed'                             AS status,
    l.note                                  AS description,
    l.created_at                            AS created_at
FROM ledger l
UNION ALL
SELECT
    'hold:' || h.id,
    'hold',
    h.user_id,
    h.seconds,
    'reservation',
    'submission',
    CAST(h.submission_id AS TEXT),
    CASE
        WHEN h.released_at IS NULL THEN 'reserved'
        WHEN h.settled = 1 THEN 'settled'
        ELSE 'released'
    END,
    COALESCE(h.release_reason, 'job reservation'),
    h.created_at
FROM holds h;
