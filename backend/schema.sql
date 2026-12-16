-- ================================================================
-- HiringWala — MySQL Schema
-- Phase 1 + Phase 2: Foundation + Auth & Roles
-- ================================================================
-- Run this file ONCE to create the database and all base tables.
-- Usage:
--   mysql -u root -p < schema.sql
--   OR paste into MySQL Workbench / DBeaver / phpMyAdmin
-- ================================================================

CREATE DATABASE IF NOT EXISTS hiringwala
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE hiringwala;

-- ────────────────────────────────────────────────────────────────
-- COMPANIES
-- Hiring organisations. HR users are linked to a company.
-- ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS companies (
  id             INT UNSIGNED    NOT NULL AUTO_INCREMENT,
  name           VARCHAR(255)    NOT NULL,
  industry       VARCHAR(100)    DEFAULT NULL,
  website        VARCHAR(255)    DEFAULT NULL,
  logo_url       VARCHAR(500)    DEFAULT NULL,
  contact_email  VARCHAR(255)    DEFAULT NULL    COMMENT 'Company HR contact email',
  created_at     TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at     TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

  PRIMARY KEY (id),
  UNIQUE KEY uq_companies_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ────────────────────────────────────────────────────────────────
-- USERS
-- Stores both Candidates and HR users.
--   role: 'candidate' | 'hr'
--   firebase_uid: set during Phase 2 registration
-- ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS users (
  id              INT UNSIGNED    NOT NULL AUTO_INCREMENT,
  firebase_uid    VARCHAR(128)    DEFAULT NULL  COMMENT 'Firebase Auth UID',
  email           VARCHAR(255)    NOT NULL,
  full_name       VARCHAR(255)    NOT NULL,
  role            ENUM('candidate', 'hr') NOT NULL,
  avatar_url      VARCHAR(500)    DEFAULT NULL,

  -- ── HR-specific fields ───────────────────────────────
  company_id      INT UNSIGNED    DEFAULT NULL,
  company_email   VARCHAR(255)    DEFAULT NULL  COMMENT 'Company contact email for this HR user',
  job_title       VARCHAR(150)    DEFAULT NULL,

  -- ── Candidate-specific fields ────────────────────────
  college         VARCHAR(255)    DEFAULT NULL,
  degree          VARCHAR(255)    DEFAULT NULL,
  graduation_year YEAR            DEFAULT NULL,
  phone           VARCHAR(20)     DEFAULT NULL,

  is_active       TINYINT(1)      NOT NULL DEFAULT 1,
  created_at      TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at      TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

  PRIMARY KEY (id),
  UNIQUE KEY uq_users_email         (email),
  UNIQUE KEY uq_users_firebase_uid  (firebase_uid),

  CONSTRAINT fk_users_company
    FOREIGN KEY (company_id) REFERENCES companies (id)
    ON DELETE SET NULL
    ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ────────────────────────────────────────────────────────────────
-- SEED: Sample companies (mirror frontend mock data)
-- ────────────────────────────────────────────────────────────────
INSERT IGNORE INTO companies (name, industry, website) VALUES
  ('TechNova',       'Software & Technology',   'https://technova.example.com'),
  ('InnovateLabs',   'Product & AI',             'https://innovatelabs.example.com'),
  ('CloudWave',      'Cloud Infrastructure',     'https://cloudwave.example.com'),
  ('DataPeak',       'Data & Analytics',         'https://datapeak.example.com'),
  ('FinEdge',        'Fintech',                  'https://finedge.example.com');
