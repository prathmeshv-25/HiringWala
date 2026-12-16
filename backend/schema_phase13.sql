-- ================================================================
-- HiringWala — MySQL Schema
-- Phase 13: Final Integration & End-to-End Pipeline
-- ================================================================
-- Patches and additions to complete the full hiring pipeline:
-- Application → Resume Parser → NLP → Score → Rank → Interview
-- → Final Score → HR Decision → Offer → Candidate Response → Notification
-- ================================================================

USE hiringwala;

-- ── Applications: add composite_score + semantic_score (Phase 6/7) ──
ALTER TABLE applications
  ADD COLUMN IF NOT EXISTS semantic_score    FLOAT        DEFAULT NULL AFTER ai_score,
  ADD COLUMN IF NOT EXISTS composite_score   FLOAT        DEFAULT NULL AFTER semantic_score;

-- ── Offers: add hr_notes column for recruiter commentary ────────────
ALTER TABLE offers
  ADD COLUMN IF NOT EXISTS hr_notes TEXT DEFAULT NULL AFTER offer_letter_text;

-- ── Interviews: ensure score and feedback columns exist ─────────────
ALTER TABLE interviews
  ADD COLUMN IF NOT EXISTS score    FLOAT  DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS feedback TEXT   DEFAULT NULL;

-- ── Notifications: add index for faster per-user lookups ────────────
CREATE INDEX IF NOT EXISTS idx_notifications_user_read
  ON notifications (user_id, is_read, created_at);

-- ── Applications: add index for ranked listing ──────────────────────
CREATE INDEX IF NOT EXISTS idx_applications_job_score
  ON applications (job_id, composite_score DESC);

-- ── Verify final state ───────────────────────────────────────────────
SELECT 'Phase 13 schema migration complete!' AS status;
DESCRIBE applications;
DESCRIBE interviews;
DESCRIBE offers;
DESCRIBE notifications;
