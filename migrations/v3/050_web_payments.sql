-- Secure web payment gateway support on the canonical ``payments`` table.
--
-- Reuses Gamas's single wallet, plan catalog, payment history, referral reward
-- hook, and append-only ``ledger`` (``idx_ledger_one_credit_per_payment``)
-- without introducing a second billing implementation.
--
-- Manual Telegram card-to-card orders keep ``payment_channel = 'manual'`` and
-- preserve every SQL trigger invariant from migrations 007 and 008 verbatim
-- (including permissive INSERT for historical v2 imports, receipt retention
-- cleanup, reviewer/reason requirements on UPDATE).
-- Online web gateway orders set ``payment_channel = 'gateway'`` and enforce
-- explicit gateway state transitions and immutable financial terms:
--   pending -> processing | cancelled | expired | failed
--   processing -> approved | failed | cancelled | expired | verification_failed
--   verification_failed -> approved | failed | expired
--   approved, failed, cancelled, expired -> terminal (no further transitions).

ALTER TABLE payments ADD COLUMN payment_channel TEXT NOT NULL DEFAULT 'manual';
ALTER TABLE payments ADD COLUMN gateway_provider TEXT;
ALTER TABLE payments ADD COLUMN gateway_authority TEXT;
ALTER TABLE payments ADD COLUMN gateway_ref_id TEXT;
ALTER TABLE payments ADD COLUMN gateway_card_pan TEXT;
ALTER TABLE payments ADD COLUMN gateway_card_hash TEXT;
ALTER TABLE payments ADD COLUMN gateway_fee_rial INTEGER;
ALTER TABLE payments ADD COLUMN amount_rial INTEGER;
ALTER TABLE payments ADD COLUMN currency TEXT;
ALTER TABLE payments ADD COLUMN idempotency_key TEXT;
ALTER TABLE payments ADD COLUMN callback_token TEXT;
ALTER TABLE payments ADD COLUMN expires_at TEXT;
ALTER TABLE payments ADD COLUMN verified_at TEXT;
ALTER TABLE payments ADD COLUMN gateway_status_code TEXT;

-- Unique gateway references prevent replay/cross-order confusion across orders.
CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_gateway_authority
    ON payments(gateway_provider, gateway_authority)
    WHERE gateway_provider IS NOT NULL AND gateway_authority IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_gateway_ref
    ON payments(gateway_provider, gateway_ref_id)
    WHERE gateway_provider IS NOT NULL AND gateway_ref_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_user_idempotency
    ON payments(user_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_callback_token
    ON payments(callback_token)
    WHERE callback_token IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_payments_channel_status
    ON payments(payment_channel, status, created_at);

-- Extend the open-order guard so a user can have at most one open payment
-- across manual ('pending', 'awaiting_payment', 'pending_review') and gateway
-- ('processing') states.
DROP INDEX IF EXISTS idx_payments_one_open;
CREATE UNIQUE INDEX idx_payments_one_open
    ON payments(user_id)
    WHERE status IN ('pending', 'awaiting_payment', 'pending_review', 'processing');

-- Rebuild the status-machine triggers to govern both manual and gateway orders.
DROP TRIGGER IF EXISTS trg_payments_insert_status;
DROP TRIGGER IF EXISTS trg_payments_update_status;

CREATE TRIGGER IF NOT EXISTS trg_payments_insert_status
BEFORE INSERT ON payments
BEGIN
    SELECT CASE
        WHEN NEW.payment_channel NOT IN ('manual', 'gateway')
            THEN RAISE(ABORT, 'invalid payment channel')

        -- Manual card-to-card channel (verbatim from migration 007 so historical
        -- v2 importers and tests remain 100% compatible):
        WHEN NEW.payment_channel = 'manual'
             AND NEW.status NOT IN (
                 'awaiting_payment', 'pending_review', 'approved', 'rejected', 'cancelled', 'pending'
             )
            THEN RAISE(ABORT, 'invalid payment status')

        -- Online payment gateway channel:
        WHEN NEW.payment_channel = 'gateway'
             AND NEW.status NOT IN (
                 'pending', 'processing', 'approved', 'failed', 'cancelled', 'expired', 'verification_failed'
             )
            THEN RAISE(ABORT, 'invalid gateway payment status')
        WHEN NEW.payment_channel = 'gateway'
             AND (
                 NEW.purchased_price IS NULL OR NEW.purchased_price <= 0
                 OR NEW.amount_rial IS NULL OR NEW.amount_rial != NEW.purchased_price * 10
                 OR NEW.currency IS NULL OR NEW.currency != 'IRR'
                 OR NEW.purchased_seconds IS NULL OR NEW.purchased_seconds <= 0
             )
            THEN RAISE(ABORT, 'gateway payment requires authoritative price and amount_rial')
        WHEN NEW.payment_channel = 'gateway'
             AND NEW.status = 'processing'
             AND (NEW.gateway_provider IS NULL OR NEW.gateway_authority IS NULL)
            THEN RAISE(ABORT, 'processing gateway payment requires provider and authority')
        WHEN NEW.payment_channel = 'gateway'
             AND NEW.status = 'approved'
             AND (
                 NEW.gateway_provider IS NULL OR NEW.gateway_authority IS NULL
                 OR NEW.gateway_ref_id IS NULL OR NEW.verified_at IS NULL
             )
            THEN RAISE(ABORT, 'approved gateway payment requires verified gateway reference')
    END;
END;

CREATE TRIGGER IF NOT EXISTS trg_payments_update_status
BEFORE UPDATE ON payments
BEGIN
    SELECT CASE
        WHEN NEW.payment_channel IS NOT OLD.payment_channel
            THEN RAISE(ABORT, 'payment channel is immutable')

        -- Manual card-to-card channel (exact rules from migration 008):
        WHEN OLD.payment_channel = 'manual'
             AND NEW.status NOT IN (
                 'awaiting_payment', 'pending_review', 'approved', 'rejected', 'cancelled', 'pending'
             )
            THEN RAISE(ABORT, 'invalid payment status')
        WHEN OLD.payment_channel = 'manual'
             AND OLD.status IN ('approved', 'rejected', 'cancelled')
             AND NEW.status != OLD.status
            THEN RAISE(ABORT, 'payment status is terminal')
        WHEN OLD.payment_channel = 'manual'
             AND OLD.status != 'approved' AND NEW.status = 'approved'
             AND (
                 OLD.status NOT IN ('pending_review', 'pending')
                 OR OLD.receipt_path IS NULL OR NEW.receipt_path IS NULL
                 OR NEW.purchased_seconds IS NULL OR NEW.purchased_seconds <= 0
                 OR NEW.purchased_price IS NULL OR NEW.purchased_price <= 0
                 OR NEW.reviewed_at IS NULL OR NEW.reviewed_by IS NULL
             )
            THEN RAISE(ABORT, 'invalid payment approval transition')
        WHEN OLD.payment_channel = 'manual'
             AND OLD.status != 'rejected' AND NEW.status = 'rejected'
             AND (
                 OLD.status NOT IN ('pending_review', 'pending')
                 OR OLD.receipt_path IS NULL OR NEW.receipt_path IS NULL
                 OR NEW.reviewed_at IS NULL OR NEW.reviewed_by IS NULL
                 OR NEW.review_reason IS NULL OR length(trim(NEW.review_reason)) = 0
             )
            THEN RAISE(ABORT, 'invalid payment rejection transition')
        WHEN OLD.payment_channel = 'manual'
             AND OLD.status != 'cancelled' AND NEW.status = 'cancelled'
             AND (
                 OLD.status NOT IN ('awaiting_payment', 'pending')
                 OR OLD.receipt_path IS NOT NULL OR NEW.receipt_path IS NOT NULL
             )
            THEN RAISE(ABORT, 'cannot cancel submitted or reviewed payment')
        WHEN OLD.payment_channel = 'manual'
             AND OLD.status != 'pending_review' AND NEW.status = 'pending_review'
             AND (
                 OLD.status NOT IN ('awaiting_payment', 'pending')
                 OR NEW.receipt_path IS NULL
             )
            THEN RAISE(ABORT, 'invalid receipt review transition')
        WHEN OLD.payment_channel = 'manual'
             AND OLD.status != 'awaiting_payment' AND NEW.status = 'awaiting_payment'
             AND (OLD.status != 'pending' OR NEW.receipt_path IS NOT NULL)
            THEN RAISE(ABORT, 'invalid awaiting payment transition')
        WHEN OLD.payment_channel = 'manual'
             AND OLD.status != 'pending' AND NEW.status = 'pending'
            THEN RAISE(ABORT, 'cannot restore legacy payment status')

        -- Online payment gateway channel transitions & immutability:
        WHEN OLD.payment_channel = 'gateway'
             AND NEW.status NOT IN (
                 'pending', 'processing', 'approved', 'failed', 'cancelled', 'expired', 'verification_failed'
             )
            THEN RAISE(ABORT, 'invalid gateway payment status')
        WHEN OLD.payment_channel = 'gateway'
             AND (
                 NEW.user_id IS NOT OLD.user_id
                 OR NEW.plan_code IS NOT OLD.plan_code
                 OR NEW.purchased_price IS NOT OLD.purchased_price
                 OR NEW.purchased_seconds IS NOT OLD.purchased_seconds
                 OR NEW.amount_rial IS NOT OLD.amount_rial
                 OR NEW.currency IS NOT OLD.currency
             )
            THEN RAISE(ABORT, 'gateway payment financial terms are immutable')
        WHEN OLD.payment_channel = 'gateway'
             AND OLD.gateway_provider IS NOT NULL
             AND NEW.gateway_provider IS NOT OLD.gateway_provider
            THEN RAISE(ABORT, 'gateway provider is immutable once assigned')
        WHEN OLD.payment_channel = 'gateway'
             AND OLD.gateway_authority IS NOT NULL
             AND NEW.gateway_authority IS NOT OLD.gateway_authority
            THEN RAISE(ABORT, 'gateway authority is immutable once assigned')
        WHEN OLD.payment_channel = 'gateway'
             AND OLD.gateway_ref_id IS NOT NULL
             AND NEW.gateway_ref_id IS NOT OLD.gateway_ref_id
            THEN RAISE(ABORT, 'gateway ref_id is immutable once assigned')
        WHEN OLD.payment_channel = 'gateway'
             AND OLD.status IN ('approved', 'failed', 'cancelled', 'expired')
             AND NEW.status != OLD.status
            THEN RAISE(ABORT, 'payment status is terminal')
        WHEN OLD.payment_channel = 'gateway'
             AND OLD.status = 'pending'
             AND NEW.status NOT IN ('pending', 'processing', 'failed', 'cancelled', 'expired')
            THEN RAISE(ABORT, 'invalid transition from gateway pending')
        WHEN OLD.payment_channel = 'gateway'
             AND OLD.status = 'processing'
             AND NEW.status NOT IN ('processing', 'approved', 'failed', 'cancelled', 'expired', 'verification_failed')
            THEN RAISE(ABORT, 'invalid transition from gateway processing')
        WHEN OLD.payment_channel = 'gateway'
             AND OLD.status = 'verification_failed'
             AND NEW.status NOT IN ('verification_failed', 'approved', 'failed', 'expired')
            THEN RAISE(ABORT, 'invalid transition from verification_failed')
        WHEN OLD.payment_channel = 'gateway'
             AND NEW.status = 'processing'
             AND (NEW.gateway_provider IS NULL OR NEW.gateway_authority IS NULL)
            THEN RAISE(ABORT, 'processing gateway payment requires provider and authority')
        WHEN OLD.payment_channel = 'gateway'
             AND OLD.status != 'approved' AND NEW.status = 'approved'
             AND (
                 NEW.gateway_provider IS NULL OR NEW.gateway_authority IS NULL
                 OR NEW.gateway_ref_id IS NULL OR NEW.verified_at IS NULL
             )
            THEN RAISE(ABORT, 'approved gateway payment requires verified gateway reference')
    END;
END;
