import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import {
  assignDenseRanks,
  calculatePreInterviewScore,
  calculateFinalScore,
  formatScore,
  areScoresEqual,
  compareCandidates,
  getRankBadgeStyle,
} from '../src/utils/ranking.js';

describe('Centralized Dense Ranking Utility Tests', () => {
  // ── 1. TIED SCORES GET SAME DENSE RANK ─────────────────────
  test('Two candidates with equal scores receive the same dense rank #1', () => {
    const candidates = [
      { id: '1', name: 'Divyansh Bharbat', raw_score: 82.5857142857143 },
      { id: '2', name: 'Anshu Bongade', raw_score: 82.5857142857143 },
    ];

    const ranked = assignDenseRanks(candidates);
    assert.equal(ranked.length, 2);
    assert.equal(ranked[0].rank, 1);
    assert.equal(ranked[1].rank, 1);
    assert.equal(ranked[0].display_score, '82.6%');
    assert.equal(ranked[1].display_score, '82.6%');
  });

  // ── 2. NEXT DISTINCT SCORE GETS NEXT CONSECUTIVE RANK ──────
  test('Next distinct score receives consecutive rank #2 without gaps', () => {
    const candidates = [
      { id: '1', name: 'Divyansh Bharbat', raw_score: 82.6 },
      { id: '2', name: 'Anshu Bongade', raw_score: 82.6 },
      { id: '3', name: 'Shantanu Mangalkar', raw_score: 80.7 },
    ];

    const ranked = assignDenseRanks(candidates);
    assert.equal(ranked[0].rank, 1);
    assert.equal(ranked[1].rank, 1);
    assert.equal(ranked[2].rank, 2); // Dense rank: #2, NOT #3
    assert.equal(ranked[2].display_score, '80.7%');
  });

  // ── 3. MULTIPLE CONSECUTIVE TIES: 1, 1, 2, 3, 3, 4 ─────────
  test('Prompt example: dense ranking 1, 1, 2, 3, 3, 4 with multiple tied groups', () => {
    const candidates = [
      { id: 'a', name: 'Divyansh Bharbat', raw_score: 82.6 },
      { id: 'b', name: 'Anshu Bongade', raw_score: 82.6 },
      { id: 'c', name: 'Shantanu Mangalkar', raw_score: 80.7 },
      { id: 'd', name: 'Candidate D', raw_score: 76.4 },
      { id: 'e', name: 'Candidate E', raw_score: 76.4 },
      { id: 'f', name: 'Candidate F', raw_score: 72.0 },
    ];

    const ranked = assignDenseRanks(candidates);
    const ranks = ranked.map((c) => c.rank);
    assert.deepEqual(ranks, [1, 1, 2, 3, 3, 4]);

    assert.equal(ranked[0].display_score, '82.6%');
    assert.equal(ranked[1].display_score, '82.6%');
    assert.equal(ranked[2].display_score, '80.7%');
    assert.equal(ranked[3].display_score, '76.4%');
    assert.equal(ranked[4].display_score, '76.4%');
    assert.equal(ranked[5].display_score, '72.0%');
  });

  // ── 4. FULL-PRECISION VS ROUNDED DISPLAY SEPARATION ────────
  test('Scores that round to the same display value (82.59 vs 82.57) but differ internally are ranked separately', () => {
    const candidates = [
      { id: '1', name: 'Candidate High', raw_score: 82.59 },
      { id: '2', name: 'Candidate Low', raw_score: 82.57 },
      { id: '3', name: 'Candidate Third', raw_score: 80.0 },
    ];

    const ranked = assignDenseRanks(candidates);
    // Both round to 82.6%
    assert.equal(ranked[0].display_score, '82.6%');
    assert.equal(ranked[1].display_score, '82.6%');
    assert.equal(ranked[2].display_score, '80.0%');

    // But because 82.59 > 82.57, they receive consecutive ranks #1 and #2
    assert.equal(ranked[0].rank, 1);
    assert.equal(ranked[1].rank, 2);
    assert.equal(ranked[2].rank, 3);
  });

  // ── 5. DETERMINISTIC SECONDARY SORT FOR TIED CANDIDATES ────
  test('Tied candidates are ordered deterministically by name without altering rank equality', () => {
    const candidates = [
      { id: 'z1', name: 'Zara Worker', raw_score: 90.0 },
      { id: 'a1', name: 'Alice Engineer', raw_score: 90.0 },
      { id: 'b1', name: 'Bob Developer', raw_score: 90.0 },
    ];

    const ranked = assignDenseRanks(candidates);
    // Deterministic alphabetical secondary sort: Alice, Bob, Zara
    assert.equal(ranked[0].name, 'Alice Engineer');
    assert.equal(ranked[1].name, 'Bob Developer');
    assert.equal(ranked[2].name, 'Zara Worker');

    // All three share rank 1!
    assert.equal(ranked[0].rank, 1);
    assert.equal(ranked[1].rank, 1);
    assert.equal(ranked[2].rank, 1);
  });

  // ── 6. PENDING OR UNAVAILABLE SCORES RECEIVE NO MISLEADING RANK ──
  test('Pending/unavailable scores receive rank: null and isPendingRank: true', () => {
    const candidates = [
      { id: '1', name: 'Alice Scored', raw_score: 88.0 },
      { id: '2', name: 'Bob Pending', raw_score: null, calculated_score: null },
      { id: '3', name: 'Charlie Scored', raw_score: 75.0 },
    ];

    const ranked = assignDenseRanks(candidates);
    assert.equal(ranked[0].name, 'Alice Scored');
    assert.equal(ranked[0].rank, 1);
    assert.equal(ranked[1].name, 'Charlie Scored');
    assert.equal(ranked[1].rank, 2);
    assert.equal(ranked[2].name, 'Bob Pending');
    assert.equal(ranked[2].rank, null);
    assert.equal(ranked[2].isPendingRank, true);
    assert.equal(ranked[2].display_score, 'Pending');
  });

  // ── 7. SCOPE FILTERING (ALL, PRE_INTERVIEW, POST_INTERVIEW) ──
  test('Filters datasets according to stage scope and ranks within scope', () => {
    const candidates = [
      { id: '1', name: 'Pre 1', ranking_stage: 'pre_interview', skill_match_score: 90, resume_score: 80, interview_score: null },
      { id: '2', name: 'Pre 2', ranking_stage: 'pre_interview', skill_match_score: 70, resume_score: 70, interview_score: null },
      { id: '3', name: 'Post 1', ranking_stage: 'post_interview', skill_match_score: 90, resume_score: 90, interview_score: 95 },
    ];

    // Pre-interview scope
    const preRanked = assignDenseRanks(candidates, { stage: 'pre_interview' });
    assert.equal(preRanked.length, 2);
    assert.equal(preRanked[0].name, 'Pre 1');
    assert.equal(preRanked[0].rank, 1);
    assert.equal(preRanked[1].name, 'Pre 2');
    assert.equal(preRanked[1].rank, 2);

    // Post-interview scope
    const postRanked = assignDenseRanks(candidates, { stage: 'post_interview' });
    assert.equal(postRanked.length, 1);
    assert.equal(postRanked[0].name, 'Post 1');
    assert.equal(postRanked[0].rank, 1);
  });

  // ── 8. FORMULA AND PRECISION CALCULATIONS ──────────────────
  test('calculatePreInterviewScore applies (0.40*skill + 0.30*resume)/0.70 correctly', () => {
    const res = calculatePreInterviewScore(96, 64.7);
    // (0.40 * 96 + 0.30 * 64.7) / 0.70 = (38.4 + 19.41) / 0.70 = 57.81 / 0.70 = 82.585714...
    assert.equal(res.numericScore, 82.6);
    assert.equal(res.displayScore, '82.6%');
    assert.ok(Math.abs(res.rawScore - 82.5857142857143) < 1e-9);
  });

  test('calculateFinalScore applies 0.40*skill + 0.30*resume + 0.30*interview correctly', () => {
    const res = calculateFinalScore(85, 75, 90);
    // 0.40*85 + 0.30*75 + 0.30*90 = 34 + 22.5 + 27 = 83.5
    assert.equal(res.numericScore, 83.5);
    assert.equal(res.displayScore, '83.5%');
  });

  test('formatScore handles valid, null, undefined, and NaN values', () => {
    assert.equal(formatScore(82.585), '82.6%');
    assert.equal(formatScore(80), '80.0%');
    assert.equal(formatScore(null), 'Pending');
    assert.equal(formatScore(undefined), 'Pending');
    assert.equal(formatScore(NaN), 'Pending');
  });

  test('getRankBadgeStyle returns appropriate styles for top ranks and pending', () => {
    assert.ok(getRankBadgeStyle(1).includes('amber-400'));
    assert.ok(getRankBadgeStyle(2).includes('slate-300'));
    assert.ok(getRankBadgeStyle(3).includes('amber-700'));
    assert.ok(getRankBadgeStyle(4).includes('slate-800'));
    assert.ok(getRankBadgeStyle(null).includes('slate-100'));
  });
});
