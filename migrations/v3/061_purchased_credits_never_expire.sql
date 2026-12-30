-- Purchased credit packs have no time limit: purchased credits never expire.
--
-- Owner decision. Standard (non-custom) plans carry ``validity_days = NULL``
-- (the baseline's "NULL = never expires"), so every new order snapshots no
-- validity and its approval (gateway or card-to-card) writes a credit lot with
-- ``expires_at = NULL``. Administrator-managed custom plans (``is_custom = 1``)
-- keep the validity an administrator gave them.
--
-- Existing purchases are brought in line with the same promise:
--
--   * A purchase lot that is still live (unexpired, with credit not yet
--     debited) loses its expiry. ``expires_at`` is the one ledger column the
--     append-only guard (049) leaves mutable; no amount, allocation or hold is
--     touched. Each lifted expiry is audited first (``credit_expiry_removed``)
--     with its previous instant, so the history stays reconstructable.
--   * Lots that already expired or were fully consumed are history and stay
--     exactly as they are.
--   * Open orders (not yet paid/approved) and the approved purchases whose lot
--     was just lifted drop their ``purchased_validity_days`` snapshot so the
--     wallet does not promise a window that no longer exists. Every other
--     payment snapshot is unchanged.
--
-- The lifetime free grant never had an expiry and is not touched. Balance
-- caches are marked dirty by the existing ledger UPDATE trigger (024).

BEGIN IMMEDIATE;

UPDATE plans SET validity_days = NULL WHERE is_custom = 0;

CREATE TEMP TABLE IF NOT EXISTS _m061_lifted (
    ledger_id   INTEGER PRIMARY KEY,
    payment_id  INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    plan_code   TEXT    NOT NULL,
    expires_at  TEXT    NOT NULL,
    validity    INTEGER
);
DELETE FROM _m061_lifted;

INSERT INTO _m061_lifted(ledger_id, payment_id, user_id, plan_code, expires_at, validity)
SELECT l.id, l.payment_id, l.user_id, p.plan_code, l.expires_at, p.purchased_validity_days
FROM ledger l
JOIN payments p ON p.payment_id = l.payment_id
JOIN plans pl ON pl.code = p.plan_code
WHERE l.kind = 'credit'
  AND l.payment_id IS NOT NULL
  AND l.refund_of_debit_id IS NULL
  AND pl.is_custom = 0
  AND l.expires_at IS NOT NULL
  AND julianday(l.expires_at) > julianday('now')
  AND l.seconds > COALESCE(
      (SELECT SUM(d.seconds) FROM debit_allocations d WHERE d.credit_id = l.id), 0
  );

INSERT INTO audit(admin_id, action, detail, subject_user, created_at)
SELECT 0,
       'credit_expiry_removed',
       'ledger:' || ledger_id || ' payment:' || payment_id || ' plan:' || plan_code
           || ' previous_expires_at:' || expires_at
           || ' previous_validity_days:' || COALESCE(validity, 'null')
           || ' reason:purchased packs never expire',
       user_id,
       strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')
FROM _m061_lifted
ORDER BY ledger_id;

UPDATE ledger SET expires_at = NULL
WHERE id IN (SELECT ledger_id FROM _m061_lifted);

UPDATE payments SET purchased_validity_days = NULL
WHERE purchased_validity_days IS NOT NULL
  AND (
      payment_id IN (SELECT payment_id FROM _m061_lifted)
      OR (
          status IN ('pending', 'awaiting_payment', 'pending_review', 'processing')
          AND plan_code IN (SELECT code FROM plans WHERE is_custom = 0)
      )
  );

DROP TABLE _m061_lifted;

COMMIT;
