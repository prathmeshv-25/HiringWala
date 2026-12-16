-- ================================================================
-- HiringWala — MySQL Schema
-- Phase 6: Resume Analysis & Rule-Based Scoring
-- ================================================================
-- Run AFTER schema_phase5.sql
-- ================================================================

USE hiringwala;

-- Store full rule-based analysis breakdown as JSON
ALTER TABLE applications
  ADD COLUMN IF NOT EXISTS analysis_data JSON DEFAULT NULL
    COMMENT 'JSON: rule-based skill/exp/edu breakdown + scores';
