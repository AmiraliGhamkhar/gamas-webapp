-- Web card-to-card (کارت به کارت) receipts on the canonical ``payments`` table.
--
-- Manual orders keep every state-machine trigger from migrations 008 and 050:
-- awaiting_payment -> pending_review (receipt) -> approved | rejected, and
-- cancellation only before a receipt exists. A rejected order stays terminal;
-- a resubmission is a *new* manual order that points at the rejected one so
-- history is never rewritten.
--
-- The new columns are optional payer-supplied metadata. They are display aids
-- for the reviewer only and never authorize credit: approval still requires a
-- receipt-backed review with the frozen price snapshot.

ALTER TABLE payments ADD COLUMN receipt_reference TEXT;
ALTER TABLE payments ADD COLUMN receipt_card_last4 TEXT;
ALTER TABLE payments ADD COLUMN receipt_paid_at TEXT;
ALTER TABLE payments ADD COLUMN receipt_submitted_at TEXT;
ALTER TABLE payments ADD COLUMN resubmission_of INTEGER REFERENCES payments(payment_id);

CREATE INDEX IF NOT EXISTS idx_payments_resubmission_of
    ON payments(resubmission_of) WHERE resubmission_of IS NOT NULL;
