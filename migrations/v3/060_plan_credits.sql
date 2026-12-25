-- Plans are credit packs.
--
-- The user-facing unit is the credit («اعتبار»): one credit = 6 ledger seconds
-- (gamas/credits.py). The ledger, holds and payment snapshots keep storing
-- integer seconds; nothing historical is rewritten.
--
-- ``plans.credits`` is the pack size that new orders snapshot (as
-- credits * 6 seconds). Existing rows are backfilled from ``hours`` at the
-- same fixed rate (1 hour = 600 credits), so a plan already on sale keeps
-- granting exactly what it granted before. ``hours`` stays for compatibility
-- with older readers and is kept equal to credits * 6 / 3600 by the plan sync.

ALTER TABLE plans ADD COLUMN credits INTEGER;

UPDATE plans
SET credits = CAST(ROUND(hours * 600) AS INTEGER)
WHERE credits IS NULL;
