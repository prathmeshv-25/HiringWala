-- ================================================================
-- HiringWala — MySQL Schema
-- Phase 4: Job Postings & Applications
-- ================================================================
-- Run AFTER schema.sql AND schema_phase3.sql.
-- Usage:
--   mysql -u root -p hiringwala < schema_phase4.sql
--   OR paste into MySQL Workbench / DBeaver / phpMyAdmin
-- ================================================================

USE hiringwala;

-- ────────────────────────────────────────────────────────────────
-- JOBS
-- ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS jobs (
  id               INT UNSIGNED    NOT NULL AUTO_INCREMENT,
  recruiter_id     INT UNSIGNED    NOT NULL,
  company_id       INT UNSIGNED    NOT NULL,
  title            VARCHAR(255)    NOT NULL,
  department       VARCHAR(150)    DEFAULT NULL,
  description      TEXT            DEFAULT NULL,
  requirements     TEXT            DEFAULT NULL,
  responsibilities TEXT            DEFAULT NULL,
  skills_required  VARCHAR(1000)   DEFAULT NULL,
  location         VARCHAR(255)    DEFAULT NULL,
  work_mode        ENUM('On-site', 'Remote', 'Hybrid') DEFAULT 'On-site',
  job_type         ENUM('Full-time', 'Part-time', 'Internship', 'Contract', 'Freelance') DEFAULT 'Full-time',
  experience_level ENUM('Entry', 'Mid', 'Senior', 'Lead', 'Executive') DEFAULT 'Entry',
  experience_min   TINYINT UNSIGNED DEFAULT 0,
  experience_max   TINYINT UNSIGNED DEFAULT 0,
  salary_min       INT UNSIGNED    DEFAULT NULL,
  salary_max       INT UNSIGNED    DEFAULT NULL,
  openings         TINYINT UNSIGNED NOT NULL DEFAULT 1,
  deadline         DATE            DEFAULT NULL,
  status           ENUM('Active', 'Closed', 'Draft') NOT NULL DEFAULT 'Active',
  applicants_count INT UNSIGNED    NOT NULL DEFAULT 0,
  created_at       TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

  PRIMARY KEY (id),
  CONSTRAINT fk_jobs_recruiter FOREIGN KEY (recruiter_id) REFERENCES users (id) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT fk_jobs_company   FOREIGN KEY (company_id)   REFERENCES companies (id) ON DELETE CASCADE ON UPDATE CASCADE,
  KEY idx_jobs_status   (status),
  KEY idx_jobs_recruiter (recruiter_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ────────────────────────────────────────────────────────────────
-- APPLICATIONS
-- ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS applications (
  id               INT UNSIGNED    NOT NULL AUTO_INCREMENT,
  candidate_id     INT UNSIGNED    NOT NULL,
  job_id           INT UNSIGNED    NOT NULL,
  cover_letter     TEXT            DEFAULT NULL,
  resume_url       VARCHAR(1000)   DEFAULT NULL,
  resume_filename  VARCHAR(500)    DEFAULT NULL,
  status           ENUM('applied','under_review','shortlisted','interview_scheduled','interview_done','offered','hired','rejected','withdrawn') NOT NULL DEFAULT 'applied',
  ai_score         DECIMAL(5,2)    DEFAULT NULL,
  ai_notes         TEXT            DEFAULT NULL,
  feedback         TEXT            DEFAULT NULL,
  applied_at       TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

  PRIMARY KEY (id),
  UNIQUE KEY uq_application (candidate_id, job_id),
  CONSTRAINT fk_app_candidate FOREIGN KEY (candidate_id) REFERENCES users (id) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT fk_app_job       FOREIGN KEY (job_id)       REFERENCES jobs (id) ON DELETE CASCADE ON UPDATE CASCADE,
  KEY idx_app_job       (job_id),
  KEY idx_app_candidate (candidate_id),
  KEY idx_app_status    (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ── Triggers: keep applicants_count up to date ─────────────────
DROP TRIGGER IF EXISTS trg_app_insert;
CREATE TRIGGER trg_app_insert
  AFTER INSERT ON applications
  FOR EACH ROW
  UPDATE jobs SET applicants_count = applicants_count + 1 WHERE id = NEW.job_id;

DROP TRIGGER IF EXISTS trg_app_delete;
CREATE TRIGGER trg_app_delete
  AFTER DELETE ON applications
  FOR EACH ROW
  UPDATE jobs SET applicants_count = GREATEST(applicants_count - 1, 0) WHERE id = OLD.job_id;
