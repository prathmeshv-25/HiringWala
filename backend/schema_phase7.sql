-- ================================================================
-- HiringWala — MySQL Schema
-- Phase 7: AI Semantic Matching (all-MiniLM-L6-v2)
-- ================================================================
-- Run AFTER schema_phase6.sql

ALTER TABLE applications
  ADD COLUMN semantic_score FLOAT DEFAULT NULL AFTER ai_score,
  ADD COLUMN composite_score FLOAT DEFAULT NULL AFTER semantic_score;

-- Verify updated table schema
DESCRIBE applications;
