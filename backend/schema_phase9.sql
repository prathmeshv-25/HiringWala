-- ================================================================
-- HiringWala — MySQL Schema
-- Phase 9: Interview Management (Technical & HR/Managerial Rounds)
-- ================================================================
-- Run AFTER schema_phase8.sql

ALTER TABLE interviews
  ADD COLUMN round_type ENUM('technical', 'hr_managerial') NOT NULL DEFAULT 'technical' AFTER application_id,
  ADD COLUMN round_name VARCHAR(100) DEFAULT 'Technical Evaluation' AFTER round_type,
  ADD COLUMN meeting_link VARCHAR(255) NULL AFTER scheduled_at,
  ADD COLUMN interviewer_name VARCHAR(100) NULL AFTER interviewer_id;

-- Verify updated interviews table schema
DESCRIBE interviews;
