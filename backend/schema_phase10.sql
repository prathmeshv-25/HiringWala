-- ================================================================
-- HiringWala — MySQL Schema
-- Phase 10: HR Decision & Digital Offer Release Workflow
-- ================================================================
-- Run AFTER schema_phase9.sql

CREATE TABLE IF NOT EXISTS offers (
  id INT AUTO_INCREMENT PRIMARY KEY,
  application_id INT NOT NULL,
  candidate_id INT NOT NULL,
  job_id INT NOT NULL,
  offered_salary VARCHAR(100) NOT NULL,
  joining_date DATE NOT NULL,
  designation VARCHAR(150) NULL,
  offer_letter_text TEXT NOT NULL,
  status ENUM('draft', 'released', 'accepted', 'declined') DEFAULT 'draft',
  released_at DATETIME NULL,
  responded_at DATETIME NULL,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE,
  FOREIGN KEY (candidate_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
);

DESCRIBE offers;
