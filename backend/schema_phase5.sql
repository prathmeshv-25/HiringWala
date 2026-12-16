-- ================================================================
-- HiringWala — MySQL Schema
-- Phase 5: Resume Upload & PDF Text Extraction
-- ================================================================
-- Run AFTER schema.sql, schema_phase3.sql, and schema_phase4.sql.
-- Usage:
--   mysql -u root -p hiringwala < schema_phase5.sql
-- ================================================================

USE hiringwala;

-- Add raw text column to candidate_profiles if not already present
ALTER TABLE candidate_profiles
  ADD COLUMN IF NOT EXISTS resume_raw_text LONGTEXT DEFAULT NULL COMMENT 'Extracted text content from uploaded PDF resume';

-- Add raw text column to applications if not already present
ALTER TABLE applications
  ADD COLUMN IF NOT EXISTS resume_raw_text LONGTEXT DEFAULT NULL COMMENT 'Snapshot of extracted resume text at time of application';
