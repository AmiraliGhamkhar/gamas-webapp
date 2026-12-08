-- Canonical ownership bridge (phase 1 of the reviewed identity cutover).
-- internal_users.id is the canonical principal. Existing owner columns and
-- all business rows remain untouched; nullable canonical references are
-- additive, populated only by exact legacy-key mapping, and maintained
-- for subsequent inserts/owner changes. Never infer identity from email.
-- App cutover must use canonical_user_id before legacy columns can be retired.
-- This migration is intentionally non-destructive.
BEGIN IMMEDIATE;
ALTER TABLE documents ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE documents SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = documents.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = documents.user_id);
CREATE INDEX IF NOT EXISTS idx_documents_canonical_user ON documents(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS documents_canonical_owner_insert AFTER INSERT ON documents
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE documents SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS documents_canonical_owner_update AFTER UPDATE OF user_id ON documents
BEGIN UPDATE documents SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE explore_impressions ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE explore_impressions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = explore_impressions.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = explore_impressions.user_id);
CREATE INDEX IF NOT EXISTS idx_explore_impressions_canonical_user ON explore_impressions(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS explore_impressions_canonical_owner_insert AFTER INSERT ON explore_impressions
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE explore_impressions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS explore_impressions_canonical_owner_update AFTER UPDATE OF user_id ON explore_impressions
BEGIN UPDATE explore_impressions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE flashcard_decks ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE flashcard_decks SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = flashcard_decks.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = flashcard_decks.user_id);
CREATE INDEX IF NOT EXISTS idx_flashcard_decks_canonical_user ON flashcard_decks(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS flashcard_decks_canonical_owner_insert AFTER INSERT ON flashcard_decks
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE flashcard_decks SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS flashcard_decks_canonical_owner_update AFTER UPDATE OF user_id ON flashcard_decks
BEGIN UPDATE flashcard_decks SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE free_uses ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE free_uses SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = free_uses.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = free_uses.user_id);
CREATE INDEX IF NOT EXISTS idx_free_uses_canonical_user ON free_uses(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS free_uses_canonical_owner_insert AFTER INSERT ON free_uses
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE free_uses SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS free_uses_canonical_owner_update AFTER UPDATE OF user_id ON free_uses
BEGIN UPDATE free_uses SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE holds ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE holds SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = holds.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = holds.user_id);
CREATE INDEX IF NOT EXISTS idx_holds_canonical_user ON holds(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS holds_canonical_owner_insert AFTER INSERT ON holds
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE holds SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS holds_canonical_owner_update AFTER UPDATE OF user_id ON holds
BEGIN UPDATE holds SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE jobs ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE jobs SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = jobs.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = jobs.user_id);
CREATE INDEX IF NOT EXISTS idx_jobs_canonical_user ON jobs(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS jobs_canonical_owner_insert AFTER INSERT ON jobs
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE jobs SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS jobs_canonical_owner_update AFTER UPDATE OF user_id ON jobs
BEGIN UPDATE jobs SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE learning_charges ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE learning_charges SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = learning_charges.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = learning_charges.user_id);
CREATE INDEX IF NOT EXISTS idx_learning_charges_canonical_user ON learning_charges(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS learning_charges_canonical_owner_insert AFTER INSERT ON learning_charges
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE learning_charges SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS learning_charges_canonical_owner_update AFTER UPDATE OF user_id ON learning_charges
BEGIN UPDATE learning_charges SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE ledger ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE ledger SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = ledger.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = ledger.user_id);
CREATE INDEX IF NOT EXISTS idx_ledger_canonical_user ON ledger(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS ledger_canonical_owner_insert AFTER INSERT ON ledger
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE ledger SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS ledger_canonical_owner_update AFTER UPDATE OF user_id ON ledger
BEGIN UPDATE ledger SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE ledger_refunds ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE ledger_refunds SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = ledger_refunds.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = ledger_refunds.user_id);
CREATE INDEX IF NOT EXISTS idx_ledger_refunds_canonical_user ON ledger_refunds(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS ledger_refunds_canonical_owner_insert AFTER INSERT ON ledger_refunds
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE ledger_refunds SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS ledger_refunds_canonical_owner_update AFTER UPDATE OF user_id ON ledger_refunds
BEGIN UPDATE ledger_refunds SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE library_file_blobs ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE library_file_blobs SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = library_file_blobs.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = library_file_blobs.user_id);
CREATE INDEX IF NOT EXISTS idx_library_file_blobs_canonical_user ON library_file_blobs(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS library_file_blobs_canonical_owner_insert AFTER INSERT ON library_file_blobs
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE library_file_blobs SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS library_file_blobs_canonical_owner_update AFTER UPDATE OF user_id ON library_file_blobs
BEGIN UPDATE library_file_blobs SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE library_items ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE library_items SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = library_items.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = library_items.user_id);
CREATE INDEX IF NOT EXISTS idx_library_items_canonical_user ON library_items(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS library_items_canonical_owner_insert AFTER INSERT ON library_items
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE library_items SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS library_items_canonical_owner_update AFTER UPDATE OF user_id ON library_items
BEGIN UPDATE library_items SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE payments ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE payments SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = payments.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = payments.user_id);
CREATE INDEX IF NOT EXISTS idx_payments_canonical_user ON payments(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS payments_canonical_owner_insert AFTER INSERT ON payments
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE payments SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS payments_canonical_owner_update AFTER UPDATE OF user_id ON payments
BEGIN UPDATE payments SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE pending_gate_actions ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE pending_gate_actions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = pending_gate_actions.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = pending_gate_actions.user_id);
CREATE INDEX IF NOT EXISTS idx_pending_gate_actions_canonical_user ON pending_gate_actions(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS pending_gate_actions_canonical_owner_insert AFTER INSERT ON pending_gate_actions
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE pending_gate_actions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS pending_gate_actions_canonical_owner_update AFTER UPDATE OF user_id ON pending_gate_actions
BEGIN UPDATE pending_gate_actions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE quiz_sessions ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE quiz_sessions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = quiz_sessions.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = quiz_sessions.user_id);
CREATE INDEX IF NOT EXISTS idx_quiz_sessions_canonical_user ON quiz_sessions(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS quiz_sessions_canonical_owner_insert AFTER INSERT ON quiz_sessions
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE quiz_sessions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS quiz_sessions_canonical_owner_update AFTER UPDATE OF user_id ON quiz_sessions
BEGIN UPDATE quiz_sessions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE referrals ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE referrals SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = referrals.referred_user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = referrals.referred_user_id);
CREATE INDEX IF NOT EXISTS idx_referrals_canonical_user ON referrals(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS referrals_canonical_owner_insert AFTER INSERT ON referrals
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE referrals SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.referred_user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS referrals_canonical_owner_update AFTER UPDATE OF referred_user_id ON referrals
BEGIN UPDATE referrals SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.referred_user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE referral_rewards ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE referral_rewards SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = referral_rewards.referred_user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = referral_rewards.referred_user_id);
CREATE INDEX IF NOT EXISTS idx_referral_rewards_canonical_user ON referral_rewards(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS referral_rewards_canonical_owner_insert AFTER INSERT ON referral_rewards
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE referral_rewards SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.referred_user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS referral_rewards_canonical_owner_update AFTER UPDATE OF referred_user_id ON referral_rewards
BEGIN UPDATE referral_rewards SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.referred_user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE reward_points_ledger ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE reward_points_ledger SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = reward_points_ledger.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = reward_points_ledger.user_id);
CREATE INDEX IF NOT EXISTS idx_reward_points_ledger_canonical_user ON reward_points_ledger(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS reward_points_ledger_canonical_owner_insert AFTER INSERT ON reward_points_ledger
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE reward_points_ledger SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS reward_points_ledger_canonical_owner_update AFTER UPDATE OF user_id ON reward_points_ledger
BEGIN UPDATE reward_points_ledger SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE reward_redemptions ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE reward_redemptions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = reward_redemptions.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = reward_redemptions.user_id);
CREATE INDEX IF NOT EXISTS idx_reward_redemptions_canonical_user ON reward_redemptions(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS reward_redemptions_canonical_owner_insert AFTER INSERT ON reward_redemptions
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE reward_redemptions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS reward_redemptions_canonical_owner_update AFTER UPDATE OF user_id ON reward_redemptions
BEGIN UPDATE reward_redemptions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE study_assets ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE study_assets SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = study_assets.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = study_assets.user_id);
CREATE INDEX IF NOT EXISTS idx_study_assets_canonical_user ON study_assets(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS study_assets_canonical_owner_insert AFTER INSERT ON study_assets
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE study_assets SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS study_assets_canonical_owner_update AFTER UPDATE OF user_id ON study_assets
BEGIN UPDATE study_assets SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE study_packs ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE study_packs SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = study_packs.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = study_packs.user_id);
CREATE INDEX IF NOT EXISTS idx_study_packs_canonical_user ON study_packs(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS study_packs_canonical_owner_insert AFTER INSERT ON study_packs
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE study_packs SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS study_packs_canonical_owner_update AFTER UPDATE OF user_id ON study_packs
BEGIN UPDATE study_packs SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE submission_artifacts ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE submission_artifacts SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = submission_artifacts.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = submission_artifacts.user_id);
CREATE INDEX IF NOT EXISTS idx_submission_artifacts_canonical_user ON submission_artifacts(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS submission_artifacts_canonical_owner_insert AFTER INSERT ON submission_artifacts
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE submission_artifacts SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS submission_artifacts_canonical_owner_update AFTER UPDATE OF user_id ON submission_artifacts
BEGIN UPDATE submission_artifacts SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE submission_binary_artifacts ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE submission_binary_artifacts SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = submission_binary_artifacts.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = submission_binary_artifacts.user_id);
CREATE INDEX IF NOT EXISTS idx_submission_binary_artifacts_canonical_user ON submission_binary_artifacts(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS submission_binary_artifacts_canonical_owner_insert AFTER INSERT ON submission_binary_artifacts
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE submission_binary_artifacts SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS submission_binary_artifacts_canonical_owner_update AFTER UPDATE OF user_id ON submission_binary_artifacts
BEGIN UPDATE submission_binary_artifacts SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE submissions ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE submissions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = submissions.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = submissions.user_id);
CREATE INDEX IF NOT EXISTS idx_submissions_canonical_user ON submissions(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS submissions_canonical_owner_insert AFTER INSERT ON submissions
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE submissions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS submissions_canonical_owner_update AFTER UPDATE OF user_id ON submissions
BEGIN UPDATE submissions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE support_tickets ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE support_tickets SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = support_tickets.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = support_tickets.user_id);
CREATE INDEX IF NOT EXISTS idx_support_tickets_canonical_user ON support_tickets(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS support_tickets_canonical_owner_insert AFTER INSERT ON support_tickets
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE support_tickets SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS support_tickets_canonical_owner_update AFTER UPDATE OF user_id ON support_tickets
BEGIN UPDATE support_tickets SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE user_balances ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE user_balances SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = user_balances.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = user_balances.user_id);
CREATE INDEX IF NOT EXISTS idx_user_balances_canonical_user ON user_balances(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS user_balances_canonical_owner_insert AFTER INSERT ON user_balances
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE user_balances SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS user_balances_canonical_owner_update AFTER UPDATE OF user_id ON user_balances
BEGIN UPDATE user_balances SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE user_topic_preferences ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE user_topic_preferences SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = user_topic_preferences.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = user_topic_preferences.user_id);
CREATE INDEX IF NOT EXISTS idx_user_topic_preferences_canonical_user ON user_topic_preferences(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS user_topic_preferences_canonical_owner_insert AFTER INSERT ON user_topic_preferences
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE user_topic_preferences SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS user_topic_preferences_canonical_owner_update AFTER UPDATE OF user_id ON user_topic_preferences
BEGIN UPDATE user_topic_preferences SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE web_accounts ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE web_accounts SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = web_accounts.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = web_accounts.user_id);
CREATE INDEX IF NOT EXISTS idx_web_accounts_canonical_user ON web_accounts(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS web_accounts_canonical_owner_insert AFTER INSERT ON web_accounts
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE web_accounts SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS web_accounts_canonical_owner_update AFTER UPDATE OF user_id ON web_accounts
BEGIN UPDATE web_accounts SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE web_sessions ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE web_sessions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = web_sessions.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = web_sessions.user_id);
CREATE INDEX IF NOT EXISTS idx_web_sessions_canonical_user ON web_sessions(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS web_sessions_canonical_owner_insert AFTER INSERT ON web_sessions
WHEN NEW.canonical_user_id IS NULL
BEGIN UPDATE web_sessions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS web_sessions_canonical_owner_update AFTER UPDATE OF user_id ON web_sessions
BEGIN UPDATE web_sessions SET canonical_user_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE referrals ADD COLUMN canonical_referrer_id INTEGER REFERENCES internal_users(id);
UPDATE referrals SET canonical_referrer_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = referrals.referrer_id)
WHERE canonical_referrer_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = referrals.referrer_id);
CREATE INDEX IF NOT EXISTS idx_referrals_canonical_referrer ON referrals(canonical_referrer_id);
CREATE TRIGGER IF NOT EXISTS referrals_canonical_referrer_insert AFTER INSERT ON referrals
BEGIN UPDATE referrals SET canonical_referrer_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.referrer_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS referrals_canonical_referrer_update AFTER UPDATE OF referrer_id ON referrals
BEGIN UPDATE referrals SET canonical_referrer_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.referrer_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE referral_rewards ADD COLUMN canonical_referrer_id INTEGER REFERENCES internal_users(id);
UPDATE referral_rewards SET canonical_referrer_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = referral_rewards.referrer_id)
WHERE canonical_referrer_id IS NULL AND EXISTS (SELECT 1 FROM internal_users i WHERE i.legacy_user_id = referral_rewards.referrer_id);
CREATE INDEX IF NOT EXISTS idx_referral_rewards_canonical_referrer ON referral_rewards(canonical_referrer_id);
CREATE TRIGGER IF NOT EXISTS referral_rewards_canonical_referrer_insert AFTER INSERT ON referral_rewards
BEGIN UPDATE referral_rewards SET canonical_referrer_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.referrer_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS referral_rewards_canonical_referrer_update AFTER UPDATE OF referrer_id ON referral_rewards
BEGIN UPDATE referral_rewards SET canonical_referrer_id = (SELECT i.id FROM internal_users i WHERE i.legacy_user_id = NEW.referrer_id) WHERE rowid = NEW.rowid; END;
ALTER TABLE balance_dirty ADD COLUMN canonical_user_id INTEGER REFERENCES internal_users(id);
UPDATE balance_dirty SET canonical_user_id = (SELECT id FROM internal_users WHERE legacy_user_id = balance_dirty.user_id)
WHERE canonical_user_id IS NULL AND EXISTS (SELECT 1 FROM internal_users WHERE legacy_user_id = balance_dirty.user_id);
CREATE INDEX IF NOT EXISTS idx_balance_dirty_canonical_user ON balance_dirty(canonical_user_id);
CREATE TRIGGER IF NOT EXISTS balance_dirty_canonical_owner_insert AFTER INSERT ON balance_dirty
BEGIN UPDATE balance_dirty SET canonical_user_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;
CREATE TRIGGER IF NOT EXISTS balance_dirty_canonical_owner_update AFTER UPDATE OF user_id ON balance_dirty
BEGIN UPDATE balance_dirty SET canonical_user_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.user_id) WHERE rowid = NEW.rowid; END;

ALTER TABLE blog_articles ADD COLUMN canonical_author_id INTEGER REFERENCES internal_users(id);
UPDATE blog_articles SET canonical_author_id = (SELECT id FROM internal_users WHERE legacy_user_id = blog_articles.author_user_id)
WHERE canonical_author_id IS NULL AND author_user_id IS NOT NULL
  AND EXISTS (SELECT 1 FROM internal_users WHERE legacy_user_id = blog_articles.author_user_id);
CREATE INDEX IF NOT EXISTS idx_blog_canonical_author ON blog_articles(canonical_author_id);
CREATE TRIGGER IF NOT EXISTS blog_canonical_author_insert AFTER INSERT ON blog_articles
WHEN NEW.author_user_id IS NOT NULL
BEGIN UPDATE blog_articles SET canonical_author_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.author_user_id) WHERE article_id = NEW.article_id; END;
CREATE TRIGGER IF NOT EXISTS blog_canonical_author_update AFTER UPDATE OF author_user_id ON blog_articles
BEGIN UPDATE blog_articles SET canonical_author_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.author_user_id) WHERE article_id = NEW.article_id; END;

ALTER TABLE broadcast_runs ADD COLUMN canonical_actor_id INTEGER REFERENCES internal_users(id);
ALTER TABLE broadcast_runs ADD COLUMN canonical_recipient_id INTEGER REFERENCES internal_users(id);
UPDATE broadcast_runs SET canonical_actor_id = (SELECT id FROM internal_users WHERE legacy_user_id = broadcast_runs.admin_id)
WHERE canonical_actor_id IS NULL AND EXISTS (SELECT 1 FROM internal_users WHERE legacy_user_id = broadcast_runs.admin_id);
UPDATE broadcast_runs SET canonical_recipient_id = (SELECT id FROM internal_users WHERE legacy_user_id = broadcast_runs.last_telegram_id)
WHERE canonical_recipient_id IS NULL AND last_telegram_id != 0
  AND EXISTS (SELECT 1 FROM internal_users WHERE legacy_user_id = broadcast_runs.last_telegram_id);
CREATE INDEX IF NOT EXISTS idx_broadcast_canonical_actor ON broadcast_runs(canonical_actor_id);
CREATE INDEX IF NOT EXISTS idx_broadcast_canonical_recipient ON broadcast_runs(canonical_recipient_id);
CREATE TRIGGER IF NOT EXISTS broadcast_canonical_actor_insert AFTER INSERT ON broadcast_runs
BEGIN UPDATE broadcast_runs SET canonical_actor_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.admin_id) WHERE id = NEW.id; END;
CREATE TRIGGER IF NOT EXISTS broadcast_canonical_actor_update AFTER UPDATE OF admin_id ON broadcast_runs
BEGIN UPDATE broadcast_runs SET canonical_actor_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.admin_id) WHERE id = NEW.id; END;
CREATE TRIGGER IF NOT EXISTS broadcast_canonical_recipient_insert AFTER INSERT ON broadcast_runs
WHEN NEW.last_telegram_id != 0
BEGIN UPDATE broadcast_runs SET canonical_recipient_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.last_telegram_id) WHERE id = NEW.id; END;
CREATE TRIGGER IF NOT EXISTS broadcast_canonical_recipient_update AFTER UPDATE OF last_telegram_id ON broadcast_runs
BEGIN UPDATE broadcast_runs SET canonical_recipient_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.last_telegram_id) WHERE id = NEW.id; END;

ALTER TABLE audit ADD COLUMN canonical_actor_id INTEGER REFERENCES internal_users(id);
ALTER TABLE audit ADD COLUMN canonical_subject_id INTEGER REFERENCES internal_users(id);
UPDATE audit SET canonical_actor_id = (SELECT id FROM internal_users WHERE legacy_user_id = audit.admin_id)
WHERE canonical_actor_id IS NULL AND EXISTS (SELECT 1 FROM internal_users WHERE legacy_user_id = audit.admin_id);
UPDATE audit SET canonical_subject_id = (SELECT id FROM internal_users WHERE legacy_user_id = audit.subject_user)
WHERE canonical_subject_id IS NULL AND subject_user IS NOT NULL AND EXISTS (SELECT 1 FROM internal_users WHERE legacy_user_id = audit.subject_user);
CREATE INDEX IF NOT EXISTS idx_audit_canonical_actor ON audit(canonical_actor_id);
CREATE INDEX IF NOT EXISTS idx_audit_canonical_subject ON audit(canonical_subject_id);
CREATE TRIGGER IF NOT EXISTS audit_canonical_actor_insert AFTER INSERT ON audit WHEN NEW.canonical_actor_id IS NULL
BEGIN UPDATE audit SET canonical_actor_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.admin_id) WHERE id = NEW.id; END;
CREATE TRIGGER IF NOT EXISTS audit_canonical_subject_insert AFTER INSERT ON audit WHEN NEW.canonical_subject_id IS NULL AND NEW.subject_user IS NOT NULL
BEGIN UPDATE audit SET canonical_subject_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.subject_user) WHERE id = NEW.id; END;
CREATE TRIGGER IF NOT EXISTS audit_canonical_actor_update AFTER UPDATE OF admin_id ON audit
BEGIN UPDATE audit SET canonical_actor_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.admin_id) WHERE id = NEW.id; END;
CREATE TRIGGER IF NOT EXISTS audit_canonical_subject_update AFTER UPDATE OF subject_user ON audit
BEGIN UPDATE audit SET canonical_subject_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.subject_user) WHERE id = NEW.id; END;
ALTER TABLE payments ADD COLUMN canonical_reviewer_id INTEGER REFERENCES internal_users(id);
UPDATE payments SET canonical_reviewer_id = (SELECT id FROM internal_users WHERE legacy_user_id = payments.reviewed_by)
WHERE canonical_reviewer_id IS NULL AND reviewed_by IS NOT NULL AND EXISTS (SELECT 1 FROM internal_users WHERE legacy_user_id = payments.reviewed_by);
CREATE INDEX IF NOT EXISTS idx_payments_canonical_reviewer ON payments(canonical_reviewer_id);
CREATE TRIGGER IF NOT EXISTS payments_canonical_reviewer_insert AFTER INSERT ON payments WHEN NEW.reviewed_by IS NOT NULL
BEGIN UPDATE payments SET canonical_reviewer_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.reviewed_by) WHERE payment_id = NEW.payment_id; END;
CREATE TRIGGER IF NOT EXISTS payments_canonical_reviewer_update AFTER UPDATE OF reviewed_by ON payments
BEGIN UPDATE payments SET canonical_reviewer_id = (SELECT id FROM internal_users WHERE legacy_user_id = NEW.reviewed_by) WHERE payment_id = NEW.payment_id; END;
COMMIT;
