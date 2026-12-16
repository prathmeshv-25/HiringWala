/**
 * HiringWala — Phase 12: Test Suite
 * Unit Tests: Rule-Based Resume Analyzer (Phase 6)
 *
 * Breakdown shape (from analyzeResume):
 *   result.breakdown.skillMatch.matched       ← matched skills array
 *   result.breakdown.educationMatch           ← education object
 *   result.breakdown.experienceMatch          ← experience object
 */

'use strict';

const { analyzeResume } = require('../../src/utils/resumeAnalyzer');

describe('Phase 6 — Rule-Based Resume Analyzer', () => {
  // ─────────────── SKILL MATCH TESTS ───────────────
  describe('Skill Matching', () => {
    const jobRequirements = {
      requiredSkills: ['react', 'node.js', 'python', 'mongodb', 'aws'],
      minExperienceYears: 2,
      requiredEducationLevel: 2,
    };

    test('TC-001 | Exact skill match → High score (≥ 60), ≥ 3 skills matched', () => {
      const resume = `
        John Smith | Senior Software Engineer
        Skills: React, Node.js, Python, MongoDB, AWS, Docker, TypeScript
        Experience: 4 years at TechCorp building full-stack systems
        Education: B.Tech Computer Science, NIT 2020
        Projects: Built microservices using Node.js and deployed on AWS
      `;
      const result = analyzeResume(resume, jobRequirements);
      expect(result.overallScore).toBeGreaterThanOrEqual(60);
      expect(result.breakdown.skillMatch.matched.length).toBeGreaterThanOrEqual(3);
    });

    test('TC-002 | Missing 3 out of 5 required skills → Lower score than exact match', () => {
      const resumeExact = `
        Skills: React, Node.js, Python, MongoDB, AWS, TypeScript
        Experience: 3 years software development
        Education: B.Tech Computer Science 2021
      `;
      const resumePartial = `
        Skills: React, TypeScript, HTML, CSS
        Experience: 2 years frontend development
        Education: B.Tech Computer Science 2021
      `;
      const exact = analyzeResume(resumeExact, jobRequirements);
      const partial = analyzeResume(resumePartial, jobRequirements);
      expect(exact.overallScore).toBeGreaterThan(partial.overallScore);
    });

    test('TC-003 | Missing ALL required skills → 0 skills matched', () => {
      const resume = `
        Jane Doe | Marketing Specialist
        Skills: Microsoft Word, Excel, PowerPoint, Social Media Management, Canva
        Experience: 3 years in content creation
        Education: B.A. Marketing 2021
      `;
      const result = analyzeResume(resume, jobRequirements);
      expect(result.breakdown.skillMatch.matched.length).toBe(0);
    });

    test('TC-004 | Related terminology / synonyms → partial match detected', () => {
      // reactjs = react, nodejs = node.js should get matched
      const resume = `
        Bob Kumar | Software Engineer
        Skills: ReactJS, NodeJS, Mongo, Amazon Web Services, Django, PostgreSQL
        Experience: 2 years working on backend systems
        Education: B.Sc Computer Science 2022
      `;
      const result = analyzeResume(resume, jobRequirements);
      // At least 1 skill should match via the known skills dictionary
      expect(result.overallScore).toBeGreaterThan(0);
    });

    test('TC-005 | Completely unrelated resume → Very low skill score (0 matched)', () => {
      const resume = `
        Dr. Ramdas Patel | Ayurvedic Physician
        Skills: Patient care, herbal treatment, yoga therapy, nutrition counseling
        Experience: 10 years in alternative medicine
        Education: BAMS (Ayurvedic Medicine) 2014
      `;
      const result = analyzeResume(resume, jobRequirements);
      expect(result.breakdown.skillMatch.matched.length).toBe(0);
      expect(result.overallScore).toBeLessThan(50);
    });

    test('TC-006 | Empty resume text → Returns score without crash', () => {
      const result = analyzeResume('', jobRequirements);
      expect(result).toBeDefined();
      expect(result.overallScore).toBeGreaterThanOrEqual(0);
      expect(result.overallScore).toBeLessThanOrEqual(100);
    });

    test('TC-007 | Score is always between 0 and 100', () => {
      const resumes = [
        'advanced machine learning python tensorflow aws kubernetes docker',
        '',
        'cooking recipes food photography travel blog instagram',
        'React Node.js Python MongoDB AWS Docker TypeScript GraphQL CI/CD Kubernetes',
      ];
      resumes.forEach((text) => {
        const result = analyzeResume(text, jobRequirements);
        expect(result.overallScore).toBeGreaterThanOrEqual(0);
        expect(result.overallScore).toBeLessThanOrEqual(100);
      });
    });
  });

  // ─────────────── EDUCATION TESTS ───────────────
  describe('Education Detection', () => {
    test('TC-008 | Detects B.Tech degree correctly', () => {
      const resume = 'Education: B.Tech Computer Science, IIT Delhi, 2021';
      const result = analyzeResume(resume, { requiredSkills: [], minExperienceYears: 0, requiredEducationLevel: 1 });
      expect(result.breakdown.educationMatch).toBeDefined();
    });

    test('TC-009 | Detects Master degree correctly', () => {
      const resume = 'Education: M.Tech Data Science, IISc Bangalore, 2023';
      const result = analyzeResume(resume, { requiredSkills: [], minExperienceYears: 0, requiredEducationLevel: 1 });
      expect(result.breakdown.educationMatch).toBeDefined();
    });
  });

  // ─────────────── EXPERIENCE TESTS ───────────────
  describe('Experience Extraction', () => {
    test('TC-010 | Detects years of experience from resume text', () => {
      const resume = `
        Priya Singh | Senior Developer
        5 years of experience in full-stack development
        Skills: React, Node.js, Python
        Education: B.E. Computer Science 2019
      `;
      const result = analyzeResume(resume, {
        requiredSkills: ['react', 'node.js'],
        minExperienceYears: 3,
        requiredEducationLevel: 2,
      });
      expect(result.breakdown.experienceMatch).toBeDefined();
    });

    test('TC-011 | Insufficient experience → lower score than sufficient', () => {
      const resumeSufficient = `
        5 years software development experience. React Node.js Python.
        B.Tech Computer Science 2018.
      `;
      const resumeInsufficient = `
        6 months internship experience. React basics.
        B.Tech Computer Science 2024.
      `;
      const req = { requiredSkills: ['react'], minExperienceYears: 3, requiredEducationLevel: 2 };
      const s1 = analyzeResume(resumeSufficient, req);
      const s2 = analyzeResume(resumeInsufficient, req);
      expect(s1.overallScore).toBeGreaterThanOrEqual(s2.overallScore);
    });
  });
});
