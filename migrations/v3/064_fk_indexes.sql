-- Add covering indexes for foreign-key columns lacking a leading index.
-- Prevents full table scans on parent DELETE/UPDATE (especially ON DELETE CASCADE / SET NULL).

CREATE INDEX IF NOT EXISTS idx_booklet_exports_user_id ON booklet_exports(user_id);
CREATE INDEX IF NOT EXISTS idx_booklet_questions_user_id ON booklet_questions(user_id);
CREATE INDEX IF NOT EXISTS idx_booklet_questions_section_id ON booklet_questions(section_id);
CREATE INDEX IF NOT EXISTS idx_booklet_sections_user_id ON booklet_sections(user_id);
CREATE INDEX IF NOT EXISTS idx_explore_impressions_question_id ON explore_impressions(question_id);
CREATE INDEX IF NOT EXISTS idx_flashcard_decks_item_id ON flashcard_decks(item_id);
CREATE INDEX IF NOT EXISTS idx_learning_charges_user_id ON learning_charges(user_id);
CREATE INDEX IF NOT EXISTS idx_payments_plan_code ON payments(plan_code);
CREATE INDEX IF NOT EXISTS idx_quiz_sessions_item_id ON quiz_sessions(item_id);
CREATE INDEX IF NOT EXISTS idx_referrals_first_approved_payment_id ON referrals(first_approved_payment_id);
CREATE INDEX IF NOT EXISTS idx_reward_redemptions_ledger_id ON reward_redemptions(ledger_id);
CREATE INDEX IF NOT EXISTS idx_study_assets_user_id ON study_assets(user_id);
CREATE INDEX IF NOT EXISTS idx_transcription_attempts_user_id ON transcription_attempts(user_id);
