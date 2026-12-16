-- ================================================================
-- HiringWala — MySQL Schema
-- Phase 3: Candidate & Recruiter Profiles
-- ================================================================
-- Run AFTER schema.sql (Phase 1+2 tables must already exist).
-- Usage:
--   mysql -u root -p hiringwala < schema_phase3.sql
--   OR paste into MySQL Workbench / DBeaver / phpMyAdmin
-- ================================================================

USE hiringwala;

-- ────────────────────────────────────────────────────────────────
-- CANDIDATE_PROFILES
-- Extended profile data for candidate users.
-- One-to-one with users (role = 'candidate').
-- ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS candidate_profiles (
  id              INT UNSIGNED    NOT NULL AUTO_INCREMENT,
  user_id         INT UNSIGNED    NOT NULL,
  location        VARCHAR(255)    DEFAULT NULL,
  about           TEXT            DEFAULT NULL          COMMENT 'Professional summary / bio',
  graduation_year YEAR            DEFAULT NULL,
  degree          VARCHAR(255)    DEFAULT NULL,
  experience_yrs  TINYINT UNSIGNED DEFAULT 0            COMMENT 'Total years of experience',
  resume_url      VARCHAR(1000)   DEFAULT NULL          COMMENT 'Path/URL to uploaded resume file',
  resume_filename VARCHAR(500)    DEFAULT NULL,
  linkedin_url    VARCHAR(500)    DEFAULT NULL,
  github_url      VARCHAR(500)    DEFAULT NULL,
  portfolio_url   VARCHAR(500)    DEFAULT NULL,
  created_at      TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at      TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

  PRIMARY KEY (id),
  UNIQUE KEY uq_candidate_profiles_user (user_id),
  CONSTRAINT fk_cp_user
    FOREIGN KEY (user_id) REFERENCES users (id)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ────────────────────────────────────────────────────────────────
-- CANDIDATE_SKILLS
-- Tag-style skills linked to a candidate profile.
-- ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS candidate_skills (
  id          INT UNSIGNED  NOT NULL AUTO_INCREMENT,
  user_id     INT UNSIGNED  NOT NULL,
  skill       VARCHAR(100)  NOT NULL,
  created_at  TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,

  PRIMARY KEY (id),
  UNIQUE KEY uq_candidate_skill (user_id, skill),
  CONSTRAINT fk_cs_user
    FOREIGN KEY (user_id) REFERENCES users (id)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ────────────────────────────────────────────────────────────────
-- CANDIDATE_EXPERIENCE
-- Work / internship history for a candidate.
-- ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS candidate_experience (
  id          INT UNSIGNED  NOT NULL AUTO_INCREMENT,
  user_id     INT UNSIGNED  NOT NULL,
  title       VARCHAR(255)  NOT NULL    COMMENT 'Job / Internship title',
  company     VARCHAR(255)  NOT NULL,
  location    VARCHAR(255)  DEFAULT NULL,
  start_date  DATE          NOT NULL,
  end_date    DATE          DEFAULT NULL  COMMENT 'NULL = current / present',
  is_current  TINYINT(1)    NOT NULL DEFAULT 0,
  description TEXT          DEFAULT NULL,
  created_at  TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,

  PRIMARY KEY (id),
  CONSTRAINT fk_ce_user
    FOREIGN KEY (user_id) REFERENCES users (id)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ────────────────────────────────────────────────────────────────
-- CANDIDATE_PROJECTS
-- Portfolio / academic projects for a candidate.
-- ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS candidate_projects (
  id          INT UNSIGNED  NOT NULL AUTO_INCREMENT,
  user_id     INT UNSIGNED  NOT NULL,
  title       VARCHAR(255)  NOT NULL,
  description TEXT          DEFAULT NULL,
  tech_stack  VARCHAR(500)  DEFAULT NULL  COMMENT 'Comma-separated list, e.g. React,Node.js,MySQL',
  repo_url    VARCHAR(500)  DEFAULT NULL,
  demo_url    VARCHAR(500)  DEFAULT NULL,
  created_at  TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,

  PRIMARY KEY (id),
  CONSTRAINT fk_cpr_user
    FOREIGN KEY (user_id) REFERENCES users (id)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ────────────────────────────────────────────────────────────────
-- RECRUITER_PROFILES
-- Extended profile data for HR / recruiter users.
-- One-to-one with users (role = 'hr').
-- ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS recruiter_profiles (
  id              INT UNSIGNED    NOT NULL AUTO_INCREMENT,
  user_id         INT UNSIGNED    NOT NULL,
  department      VARCHAR(150)    DEFAULT NULL,
  bio             TEXT            DEFAULT NULL,
  phone           VARCHAR(20)     DEFAULT NULL,
  linkedin_url    VARCHAR(500)    DEFAULT NULL,
  avatar_url      VARCHAR(1000)   DEFAULT NULL,
  created_at      TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at      TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

  PRIMARY KEY (id),
  UNIQUE KEY uq_recruiter_profiles_user (user_id),
  CONSTRAINT fk_rp_user
    FOREIGN KEY (user_id) REFERENCES users (id)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ────────────────────────────────────────────────────────────────
-- COMPANIES  — extend with extra columns if not yet present
-- ────────────────────────────────────────────────────────────────
ALTER TABLE companies
  ADD COLUMN IF NOT EXISTS description  TEXT          DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS headquarters VARCHAR(255)  DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS founded_year YEAR          DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS size_range   VARCHAR(50)   DEFAULT NULL
    COMMENT '1-10 | 11-50 | 51-200 | 201-500 | 500+';

-- ────────────────────────────────────────────────────────────────
-- USERS — add degree / graduation_year columns if not yet present
-- ────────────────────────────────────────────────────────────────
ALTER TABLE users
  ADD COLUMN IF NOT EXISTS degree          VARCHAR(255) DEFAULT NULL,
  ADD COLUMN IF NOT EXISTS graduation_year YEAR         DEFAULT NULL;
