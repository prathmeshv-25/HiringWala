import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import {
  MANDATORY_WEIGHTS,
  OPTIONAL_WEIGHTS,
  MANDATORY_ALLOCATION,
  OPTIONAL_ALLOCATION,
  MAX_COMPLETION,
  ELIGIBILITY_THRESHOLD,
  evaluateProfileCompleteness,
} from '../src/utils/profileCompleteness.js';

describe('Profile Completion 85% Scoring & Application Eligibility Tests', () => {
  // ── 1. Mandatory & Optional Weight Allocations ──────────────
  test('Mandatory weights sum exactly to 85.0 points', () => {
    const mandatorySum = Object.values(MANDATORY_WEIGHTS).reduce((a, b) => a + b, 0);
    assert.equal(mandatorySum, 85.0);
  });

  test('Optional weights sum exactly to 15.0 points', () => {
    const optionalSum = Object.values(OPTIONAL_WEIGHTS).reduce((a, b) => a + b, 0);
    assert.equal(optionalSum, 15.0);
  });

  test('Total possible score equals 100.0 points', () => {
    assert.equal(MANDATORY_ALLOCATION + OPTIONAL_ALLOCATION, 100.0);
    assert.equal(MAX_COMPLETION, 100.0);
    assert.equal(ELIGIBILITY_THRESHOLD, 85.0);
  });

  // ── 2. Proportional normalization verification ──────────────
  test('Mandatory weights preserve relative proportions from 100-point scale', () => {
    // 25 * 0.85 = 21.25
    assert.equal(MANDATORY_WEIGHTS.resume, 21.25);
    // 15 * 0.85 = 12.75
    assert.equal(MANDATORY_WEIGHTS.summary, 12.75);
    assert.equal(MANDATORY_WEIGHTS.education, 12.75);
    assert.equal(MANDATORY_WEIGHTS.skills, 12.75);
    // 10 * 0.85 = 8.50
    assert.equal(MANDATORY_WEIGHTS.name, 8.50);
    assert.equal(MANDATORY_WEIGHTS.email, 8.50);
    assert.equal(MANDATORY_WEIGHTS.phone, 8.50);
  });

  // ── 3. Freshers with Mandatory fields only ──────────────────
  test('Candidate with only mandatory fields achieves exactly 85% and is eligible', () => {
    const fresherProfile = {
      name: 'Aditi Sharma',
      email: 'aditi.sharma@example.com',
      phone: '+91 98765 43210',
      college: 'IIT Madras',
      degree: 'B.Tech Electrical Engineering',
      about: 'Passionate aspiring backend engineer specializing in cloud services and Python.',
      skills: ['Python', 'SQL', 'FastAPI'],
      resume: { filename: 'resume.pdf', extraction_status: 'completed' },
      experience: [],
      experienceYrs: 0,
      projects: [],
      certifications: [],
      linkedinUrl: '',
    };

    const res = evaluateProfileCompleteness(fresherProfile);
    assert.equal(res.percentage, 85.0);
    assert.equal(res.mandatoryScore, 85.0);
    assert.equal(res.optionalScore, 0.0);
    assert.equal(res.isEligible, true);
    assert.equal(res.missingMandatory.length, 0);
  });

  // ── 4. Optional cannot compensate for missing mandatory ─────
  test('Optional information never compensates for missing mandatory fields', () => {
    const profileWithMissingSkills = {
      name: 'John Doe',
      email: 'john@example.com',
      phone: '+91 98765 43210',
      college: 'State University',
      degree: 'B.Sc Computer Science',
      about: 'Senior engineer with decades of industry experience.',
      skills: [], // MISSING SKILLS (-12.75%)
      resume: { filename: 'resume.pdf', extraction_status: 'completed' },
      experience: [{ title: 'Principal Engineer', company: 'Google' }], // +5%
      projects: [{ title: 'Microservices Framework' }], // +4%
      certifications: [{ name: 'AWS Cloud Architect' }], // +3%
      linkedinUrl: 'https://linkedin.com/in/johndoe', // +3%
    };

    const res = evaluateProfileCompleteness(profileWithMissingSkills);
    // 85 - 12.75 + 15 = 87.25%
    assert.equal(res.percentage, 87.25);
    // Even though 87.25% >= 85%, candidate MUST NOT be eligible because mandatory skills is missing!
    assert.equal(res.isEligible, false);
    assert.equal(res.missingMandatory.some((m) => m.key === 'skills'), true);
  });

  // ── 5. Full profile achieves 100% ───────────────────────────
  test('Full profile with mandatory and optional items reaches 100%', () => {
    const completeProfile = {
      name: 'Rohan Verma',
      email: 'rohan.verma@example.com',
      phone: '+91 98765 43210',
      college: 'BITS Pilani',
      degree: 'M.Tech Software Systems',
      about: 'Full-stack software craftsman experienced with React and distributed cloud backends.',
      skills: ['React', 'Node.js', 'FastAPI', 'PostgreSQL'],
      resume: { filename: 'rohan_cv.pdf', extraction_status: 'completed' },
      experience: [{ title: 'Senior Developer', company: 'Tech Corp' }],
      projects: [{ title: 'Hiring Portal', description: 'AI candidate screening system' }],
      certifications: [{ name: 'Kubernetes Administrator (CKA)' }],
      linkedinUrl: 'https://linkedin.com/in/rohanverma',
    };

    const res = evaluateProfileCompleteness(completeProfile);
    assert.equal(res.percentage, 100.0);
    assert.equal(res.mandatoryScore, 85.0);
    assert.equal(res.optionalScore, 15.0);
    assert.equal(res.isEligible, true);
    assert.equal(res.missingMandatory.length, 0);
  });
});
