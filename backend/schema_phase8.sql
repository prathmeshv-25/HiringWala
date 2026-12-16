-- ================================================================
-- HiringWala — MySQL Schema
-- Phase 8: Candidate Ranking & Human Recruiter Decision Policy
-- ================================================================
-- Run AFTER schema_phase7.sql

ALTER TABLE applications
  ADD COLUMN skill_match_score FLOAT DEFAULT NULL AFTER composite_score,
  ADD COLUMN resume_score FLOAT DEFAULT NULL AFTER skill_match_score,
  ADD COLUMN interview_score FLOAT DEFAULT NULL AFTER resume_score,
  ADD COLUMN final_score FLOAT DEFAULT NULL AFTER interview_score,
  ADD COLUMN ranking_stage ENUM('pre_interview', 'post_interview') DEFAULT 'pre_interview' AFTER final_score,
  ADD COLUMN hr_decision ENUM('pending', 'shortlisted', 'interview_scheduled', 'hired', 'rejected') DEFAULT 'pending' AFTER ranking_stage,
  ADD COLUMN hr_decision_by INT NULL AFTER hr_decision,
  ADD COLUMN hr_decision_notes TEXT NULL AFTER hr_decision_by,
  ADD COLUMN hr_decision_at DATETIME NULL AFTER hr_decision_notes;

-- Create interviews table for structured evaluation
CREATE TABLE IF NOT EXISTS interviews (
  id INT AUTO_INCREMENT PRIMARY KEY,
  application_id INT NOT NULL,
  interviewer_id INT NOT NULL,
  scheduled_at DATETIME NOT NULL,
  status ENUM('scheduled', 'completed', 'cancelled') DEFAULT 'scheduled',
  technical_rating FLOAT DEFAULT NULL, -- 0-100
  communication_rating FLOAT DEFAULT NULL, -- 0-100
  problem_solving_rating FLOAT DEFAULT NULL, -- 0-100
  overall_interview_score FLOAT DEFAULT NULL, -- 0-100
  evaluator_notes TEXT,
  evaluated_at DATETIME NULL,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE,
  FOREIGN KEY (interviewer_id) REFERENCES users(id) ON DELETE CASCADE
);

DESCRIBE applications;
DESCRIBE interviews;
