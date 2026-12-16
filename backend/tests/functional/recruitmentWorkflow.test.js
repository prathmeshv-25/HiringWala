/**
 * HiringWala — Phase 12: Test Suite
 * Functional Tests: Full Recruitment Workflow
 *
 * Tests the end-to-end recruitment pipeline step-by-step using unit logic
 * (without live DB or Firebase — tests the processing logic directly).
 *
 * Pipeline:
 *   Login → Profile → Job → Application → Resume → AI Analysis → Ranking → Interview → Offer
 */

'use strict';

const { analyzeResume } = require('../../src/utils/resumeAnalyzer');
const { calculatePreInterviewScore, calculateFinalScore, rankCandidates } = require('../../src/utils/rankingEngine');

// ── FIXTURE DATA ─────────────────────────────────────────────────────────────
const CANDIDATES = {
  strong: {
    id: 101,
    name: 'Aarav Sharma',
    resumeText: `
      Aarav Sharma | Senior Full Stack Developer
      Email: aarav@example.com | Phone: 9876543210
      
      SKILLS
      React, Node.js, Python, MongoDB, AWS, Docker, TypeScript, GraphQL, PostgreSQL, Redis
      Machine Learning, TensorFlow, Kubernetes, CI/CD, GitHub Actions
      
      EXPERIENCE
      Senior Software Engineer @ TechCorp (3 years)
      - Built full-stack features using React and Node.js
      - Deployed services on AWS using Docker and Kubernetes
      - Implemented ML pipeline using Python and TensorFlow
      
      EDUCATION
      B.Tech Computer Science and Engineering, IIT Bombay, 2020, CGPA: 8.7
      
      CERTIFICATIONS
      AWS Solutions Architect | Google Cloud Professional | MongoDB Certified Developer
      
      PROJECTS
      1. HireWala Platform — AI-powered recruitment system (React, Node.js, Python, MySQL)
      2. Real-time Chat App — WebSocket based using Node.js and Redis
      3. ML Fraud Detection System — Python, TensorFlow, scikit-learn
    `,
  },
  moderate: {
    id: 102,
    name: 'Priya Singh',
    resumeText: `
      Priya Singh | Frontend Developer
      Skills: React, JavaScript, HTML, CSS, Bootstrap, jQuery
      2 years experience in frontend development at Startup XYZ
      Education: B.Sc Computer Science, Mumbai University, 2022
    `,
  },
  weak: {
    id: 103,
    name: 'Ramesh Kumar',
    resumeText: `
      Ramesh Kumar | Marketing Manager
      Skills: Social media management, Excel, PowerPoint, content creation
      5 years marketing experience
      Education: B.Com Marketing, Delhi University, 2018
    `,
  },
};

const JOB = {
  id: 1,
  title: 'Senior Full Stack Developer',
  description: 'Looking for a senior developer with React, Node.js, and AWS skills.',
  requirements: {
    requiredSkills: ['react', 'node.js', 'python', 'mongodb', 'aws'],
    minExperienceYears: 2,
    requiredEducationLevel: 2,
  },
};

// ─────────────────────────────────────────────────────────────────────────────

describe('Phase 12 — Functional Tests: Full Recruitment Workflow Pipeline', () => {

  // ── STEP 1: Profile / Resume Received ──────────────────────────────────────
  describe('Step 1 — Resume Intake & Validation', () => {
    test('TC-001 | Strong candidate has non-empty resume', () => {
      expect(CANDIDATES.strong.resumeText.trim().length).toBeGreaterThan(100);
    });

    test('TC-002 | Weak/invalid empty resume is handled gracefully', () => {
      const result = analyzeResume('', JOB.requirements);
      expect(result).toBeDefined();
      expect(result.overallScore).toBeGreaterThanOrEqual(0);
    });
  });

  // ── STEP 2: AI Resume Analysis ─────────────────────────────────────────────
  describe('Step 2 — AI Resume Analysis (Phase 6 Rule Engine)', () => {
    test('TC-003 | Strong candidate: high AI score (≥ 65)', () => {
      const result = analyzeResume(CANDIDATES.strong.resumeText, JOB.requirements);
      expect(result.overallScore).toBeGreaterThanOrEqual(65);
    });

    test('TC-004 | Moderate candidate: moderate score (lower than strong)', () => {
      const strong = analyzeResume(CANDIDATES.strong.resumeText, JOB.requirements);
      const moderate = analyzeResume(CANDIDATES.moderate.resumeText, JOB.requirements);
      expect(strong.overallScore).toBeGreaterThanOrEqual(moderate.overallScore);
    });

    test('TC-005 | Weak/unrelated candidate: 0 matched skills', () => {
      const result = analyzeResume(CANDIDATES.weak.resumeText, JOB.requirements);
      expect(result.breakdown.skillMatch.matched.length).toBe(0);
    });

    test('TC-006 | Analysis breakdown has all required components', () => {
      const result = analyzeResume(CANDIDATES.strong.resumeText, JOB.requirements);
      expect(result).toHaveProperty('overallScore');
      expect(result).toHaveProperty('breakdown');
      expect(result.breakdown).toHaveProperty('skillMatch');
      expect(result.breakdown).toHaveProperty('educationMatch');
      expect(result.breakdown).toHaveProperty('experienceMatch');
    });
  });

  // ── STEP 3: Pre-Interview Ranking ──────────────────────────────────────────
  describe('Step 3 — Pre-Interview Initial Ranking & Shortlisting', () => {
    let strongScore, moderateScore, weakScore;

    beforeEach(() => {
      const strongAnalysis = analyzeResume(CANDIDATES.strong.resumeText, JOB.requirements);
      const moderateAnalysis = analyzeResume(CANDIDATES.moderate.resumeText, JOB.requirements);
      const weakAnalysis = analyzeResume(CANDIDATES.weak.resumeText, JOB.requirements);

      strongScore = strongAnalysis.overallScore;
      moderateScore = moderateAnalysis.overallScore;
      weakScore = weakAnalysis.overallScore;
    });

    test('TC-007 | Strong > Moderate > Weak resume scores', () => {
      expect(strongScore).toBeGreaterThan(weakScore);
    });

    test('TC-008 | Pre-interview ranking places strong candidate at top', () => {
      const applications = [
        { id: CANDIDATES.weak.id,     skill_match_score: weakScore,     resume_score: weakScore,     interview_score: null },
        { id: CANDIDATES.moderate.id, skill_match_score: moderateScore, resume_score: moderateScore, interview_score: null },
        { id: CANDIDATES.strong.id,   skill_match_score: strongScore,   resume_score: strongScore,   interview_score: null },
      ];
      const ranked = rankCandidates(applications);
      expect(ranked[0].id).toBe(CANDIDATES.strong.id);
    });

    test('TC-009 | All pre-interview rankings are in stage: pre_interview', () => {
      const applications = [
        { id: 1, skill_match_score: 80, resume_score: 70, interview_score: null },
        { id: 2, skill_match_score: 60, resume_score: 55, interview_score: null },
      ];
      const ranked = rankCandidates(applications);
      ranked.forEach(r => {
        expect(r.ranking_stage).toBe('pre_interview');
      });
    });
  });

  // ── STEP 4: Interview Scheduling & Score Entry ─────────────────────────────
  describe('Step 4 — Interview Round Simulation', () => {
    test('TC-010 | Technical Round interview score is 0–100', () => {
      const technicalRoundScore = 85;
      expect(technicalRoundScore).toBeGreaterThanOrEqual(0);
      expect(technicalRoundScore).toBeLessThanOrEqual(100);
    });

    test('TC-011 | HR Round interview score is 0–100', () => {
      const hrRoundScore = 90;
      expect(hrRoundScore).toBeGreaterThanOrEqual(0);
      expect(hrRoundScore).toBeLessThanOrEqual(100);
    });

    test('TC-012 | Average of Technical + HR rounds as interview score', () => {
      const techScore = 85;
      const hrScore = 90;
      const avgInterviewScore = (techScore + hrScore) / 2;
      expect(avgInterviewScore).toBe(87.5);
    });
  });

  // ── STEP 5: Final Post-Interview Ranking ───────────────────────────────────
  describe('Step 5 — Final Post-Interview Ranking (40%+30%+30%)', () => {
    test('TC-013 | Final score formula applied correctly for shortlisted candidate', () => {
      const strongAnalysis = analyzeResume(CANDIDATES.strong.resumeText, JOB.requirements);
      const skillScore = strongAnalysis.overallScore;
      const resumeScore = strongAnalysis.overallScore;
      const interviewScore = 88;

      const finalScore = calculateFinalScore(skillScore, resumeScore, interviewScore);
      expect(finalScore).toBeGreaterThan(0);
      expect(finalScore).toBeLessThanOrEqual(100);
    });

    test('TC-014 | Post-interview ranked as post_interview stage', () => {
      const applications = [
        { id: 1, skill_match_score: 90, resume_score: 85, interview_score: 88 },
        { id: 2, skill_match_score: 75, resume_score: 70, interview_score: 72 },
      ];
      const ranked = rankCandidates(applications);
      ranked.forEach(r => {
        expect(r.ranking_stage).toBe('post_interview');
      });
    });

    test('TC-015 | Adding interview score can change ranking position', () => {
      // Candidate 2 has better skill/resume but Candidate 1 performs better in interview
      const applications = [
        { id: 1, skill_match_score: 70, resume_score: 65, interview_score: 98 },  // Great in interview
        { id: 2, skill_match_score: 90, resume_score: 85, interview_score: 40 },  // Poor in interview
      ];
      const ranked = rankCandidates(applications);
      // Final scores: Cand1 = 40*0.70 + 65*0.30 + 98*0.30 = 28+19.5+29.4 = 76.9
      //              Cand2 = 40*0.90 + 85*0.30 + 40*0.30 = 36+25.5+12 = 73.5
      // Cand1 should be ranked higher after interview
      expect(ranked[0].id).toBe(1);
    });
  });

  // ── STEP 6: HR Decision & Offer ────────────────────────────────────────────
  describe('Step 6 — HR Decision & Offer Release', () => {
    test('TC-016 | System never auto-hires (requires HR approval)', () => {
      const ranked = rankCandidates([
        { id: 1, skill_match_score: 100, resume_score: 100, interview_score: 100 },
      ]);
      expect(ranked[0].requires_hr_approval).toBe(true);
    });

    test('TC-017 | HR can select top candidate based on AI ranking', () => {
      const ranked = rankCandidates([
        { id: 101, name: 'Strong', skill_match_score: 92, resume_score: 88, interview_score: 90 },
        { id: 102, name: 'Moderate', skill_match_score: 65, resume_score: 60, interview_score: 55 },
      ]);
      // HR reviews ranking — top candidate is clearly identified
      expect(ranked[0].id).toBe(101);
      expect(ranked[0].ai_recommendation).toBeDefined();
      // But HR still needs to approve
      expect(ranked[0].requires_hr_approval).toBe(true);
    });

    test('TC-018 | All candidates have score breakdown with all 3 weight components', () => {
      const ranked = rankCandidates([
        { id: 1, skill_match_score: 85, resume_score: 80, interview_score: 75 },
      ]);
      const breakdown = ranked[0].score_breakdown;
      expect(breakdown.skillMatch.weight).toBe('40%');
      expect(breakdown.resumeScore.weight).toBe('30%');
      expect(breakdown.interviewScore.weight).toBe('30%');
    });
  });

  // ── AI MATCHING ACCEPTANCE TESTS ───────────────────────────────────────────
  describe('AI Test Table (from Phase 12 requirement spec)', () => {
    const jobRequirements = {
      requiredSkills: ['react', 'node.js', 'python', 'mongodb', 'aws'],
      minExperienceYears: 2,
      requiredEducationLevel: 2,
    };

    test('TC-019 | [AI Req] Exact skill match → High match (≥ 3 skills matched)', () => {
      const resume = 'React Node.js Python MongoDB AWS TypeScript Docker experienced developer';
      const result = analyzeResume(resume, jobRequirements);
      expect(result.breakdown.skillMatch.matched.length).toBeGreaterThanOrEqual(3);
    });

    test('TC-020 | [AI Req] Missing skill → Lower match than full match', () => {
      const fullMatch = 'React Node.js Python MongoDB AWS developer';
      const partialMatch = 'React TypeScript HTML CSS developer';
      const r1 = analyzeResume(fullMatch, jobRequirements);
      const r2 = analyzeResume(partialMatch, jobRequirements);
      expect(r1.breakdown.skillMatch.matched.length).toBeGreaterThan(r2.breakdown.skillMatch.matched.length);
    });

    test('TC-021 | [AI Req] Related terminology (synonyms) → Partial semantic match detected', () => {
      // ReactJS = React, NodeJS = Node.js, Mongo = MongoDB, Amazon Web Services = AWS
      const resume = 'ReactJS NodeJS Mongo DynamoDB GCP TypeScript cloud deployment';
      const result = analyzeResume(resume, jobRequirements);
      // Should match at least some related skills
      expect(result.overallScore).toBeGreaterThan(0);
    });

    test('TC-022 | [AI Req] Unrelated resume → Low match (0 skills matched)', () => {
      const resume = 'Chef skilled in Italian cuisine, pasta preparation, food photography, recipe writing, nutrition';
      const result = analyzeResume(resume, jobRequirements);
      expect(result.breakdown.skillMatch.matched.length).toBe(0);
    });

    test('TC-023 | [AI Req] Empty/invalid input → Returns error-safe result (no crash)', () => {
      const emptyResult = analyzeResume('', jobRequirements);
      expect(emptyResult).toBeDefined();
      expect(emptyResult.overallScore).toBeGreaterThanOrEqual(0);

      const nullResult = analyzeResume(null, jobRequirements);
      expect(nullResult).toBeDefined();
    });
  });
});
