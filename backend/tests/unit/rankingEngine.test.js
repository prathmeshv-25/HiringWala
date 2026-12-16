/**
 * HiringWala — Phase 12: Test Suite
 * Unit Tests: Ranking Engine (Phase 8)
 *
 * Tests:
 *   1. Pre-interview ranking formula (40% skill + 30% resume / 0.70)
 *   2. Post-interview final score formula (40% skill + 30% resume + 30% interview)
 *   3. Top candidate ranked #1
 *   4. Tie-breaking logic
 *   5. AI recommendation thresholds
 *   6. HR decision requirement enforcement
 *   7. Score boundary validation
 */

'use strict';

const {
  calculatePreInterviewScore,
  calculateFinalScore,
  rankCandidates,
} = require('../../src/utils/rankingEngine');

describe('Phase 8 — Candidate Ranking Engine', () => {
  // ─────────────── FORMULA TESTS ───────────────
  describe('Score Calculation Formulas', () => {
    test('TC-001 | Pre-interview formula: (0.40*skill + 0.30*resume) / 0.70', () => {
      const score = calculatePreInterviewScore(90, 80);
      // = (0.40*90 + 0.30*80) / 0.70 = (36 + 24) / 0.70 = 60/0.70 ≈ 85.7
      expect(score).toBeCloseTo(85.7, 1);
    });

    test('TC-002 | Pre-interview with zeroes → 0', () => {
      expect(calculatePreInterviewScore(0, 0)).toBe(0);
    });

    test('TC-003 | Pre-interview with maximums → 100', () => {
      const score = calculatePreInterviewScore(100, 100);
      expect(score).toBeCloseTo(100, 0);
    });

    test('TC-004 | Final score formula: 0.40*skill + 0.30*resume + 0.30*interview', () => {
      const score = calculateFinalScore(80, 70, 90);
      // = 0.40*80 + 0.30*70 + 0.30*90 = 32 + 21 + 27 = 80
      expect(score).toBeCloseTo(80.0, 1);
    });

    test('TC-005 | Final score with perfect components → 100', () => {
      expect(calculateFinalScore(100, 100, 100)).toBe(100);
    });

    test('TC-006 | Final score with all zeros → 0', () => {
      expect(calculateFinalScore(0, 0, 0)).toBe(0);
    });

    test('TC-007 | Scores are capped at 0–100 even with out-of-range input', () => {
      const score = calculateFinalScore(150, 200, -10);
      expect(score).toBeGreaterThanOrEqual(0);
      expect(score).toBeLessThanOrEqual(100);
    });
  });

  // ─────────────── RANKING ORDER TESTS ───────────────
  describe('Candidate Ranking Order', () => {
    const applications = [
      { id: 1, name: 'Aarav Sharma',  skill_match_score: 90, resume_score: 85, interview_score: null },
      { id: 2, name: 'Priya Singh',   skill_match_score: 70, resume_score: 65, interview_score: null },
      { id: 3, name: 'Rohit Mehta',   skill_match_score: 95, resume_score: 90, interview_score: null },
      { id: 4, name: 'Sneha Patel',   skill_match_score: 60, resume_score: 55, interview_score: null },
    ];

    test('TC-008 | Highest scoring candidate is ranked #1', () => {
      const ranked = rankCandidates(applications);
      expect(ranked[0].rank).toBe(1);
      expect(ranked[0].id).toBe(3); // Rohit has highest scores
    });

    test('TC-009 | All candidates receive unique rank positions', () => {
      const ranked = rankCandidates(applications);
      const ranks = ranked.map(r => r.rank);
      const uniqueRanks = new Set(ranks);
      expect(uniqueRanks.size).toBe(applications.length);
    });

    test('TC-010 | Rankings are sorted in descending score order', () => {
      const ranked = rankCandidates(applications);
      for (let i = 0; i < ranked.length - 1; i++) {
        expect(ranked[i].calculated_score).toBeGreaterThanOrEqual(ranked[i + 1].calculated_score);
      }
    });

    test('TC-011 | Post-interview rankings include interview score', () => {
      const withInterviews = [
        { id: 1, skill_match_score: 80, resume_score: 75, interview_score: 90 },
        { id: 2, skill_match_score: 90, resume_score: 85, interview_score: 50 },
      ];
      const ranked = rankCandidates(withInterviews);
      expect(ranked[0].ranking_stage).toBe('post_interview');
    });

    test('TC-012 | Empty applications list returns empty array', () => {
      expect(rankCandidates([])).toEqual([]);
    });

    test('TC-013 | Null/undefined applications returns empty array', () => {
      expect(rankCandidates(null)).toEqual([]);
      expect(rankCandidates(undefined)).toEqual([]);
    });
  });

  // ─────────────── AI RECOMMENDATION TESTS ───────────────
  describe('AI Recommendation Thresholds', () => {
    test('TC-014 | Score ≥ 85 → Top Candidate / Strongly Recommended', () => {
      const ranked = rankCandidates([
        { id: 1, skill_match_score: 95, resume_score: 90, interview_score: null },
      ]);
      expect(ranked[0].ai_recommendation).toContain('Top Candidate');
    });

    test('TC-015 | Score 70–84 → Recommended for Interview', () => {
      const ranked = rankCandidates([
        { id: 1, skill_match_score: 75, resume_score: 70, interview_score: null },
      ]);
      expect(ranked[0].ai_recommendation).toContain('Recommended');
    });

    test('TC-016 | Score 50–69 → Moderate Fit', () => {
      const ranked = rankCandidates([
        { id: 1, skill_match_score: 60, resume_score: 50, interview_score: null },
      ]);
      expect(ranked[0].ai_recommendation).toContain('Moderate Fit');
    });

    test('TC-017 | Score < 50 → Low Match Score', () => {
      const ranked = rankCandidates([
        { id: 1, skill_match_score: 30, resume_score: 20, interview_score: null },
      ]);
      expect(ranked[0].ai_recommendation).toContain('Low Match');
    });
  });

  // ─────────────── HR DECISION ENFORCEMENT TESTS ───────────────
  describe('HR Decision Authority (Viva Critical Requirement)', () => {
    test('TC-018 | requires_hr_approval is ALWAYS true — system never auto-hires', () => {
      const ranked = rankCandidates([
        { id: 1, skill_match_score: 100, resume_score: 100, interview_score: 100 },
      ]);
      expect(ranked[0].requires_hr_approval).toBe(true);
    });

    test('TC-019 | decision_authority is always Human Recruiter', () => {
      const ranked = rankCandidates([
        { id: 1, skill_match_score: 95, resume_score: 90, interview_score: 95 },
      ]);
      expect(ranked[0].decision_authority).toBe('Human Recruiter / HR Manager');
    });

    test('TC-020 | Score breakdown includes all three components', () => {
      const ranked = rankCandidates([
        { id: 1, skill_match_score: 80, resume_score: 70, interview_score: 75 },
      ]);
      expect(ranked[0].score_breakdown.skillMatch.weight).toBe('40%');
      expect(ranked[0].score_breakdown.resumeScore.weight).toBe('30%');
      expect(ranked[0].score_breakdown.interviewScore.weight).toBe('30%');
    });
  });
});
