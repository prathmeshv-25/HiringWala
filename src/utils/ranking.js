/**
 * HiringWala — Dense Ranking Utility
 *
 * Implements centralized dense ranking algorithm (1, 1, 2, 3, 3, 4)
 * and scoring calculation helpers for HR candidate leaderboards.
 *
 * Ranking Rules:
 *  1. Calculate ranks using full-precision underlying scores (rawScore).
 *  2. Candidates with equal underlying scores receive the exact same rank.
 *  3. The next distinct score receives the next consecutive rank without gaps.
 *  4. Scores that display identically after rounding (e.g. 82.59 vs 82.57) but
 *     differ internally receive separate consecutive ranks.
 *  5. Sort candidates descending by score with a deterministic secondary sort
 *     (candidate name, then id) for tied scores.
 *  6. Secondary sort never assigns different ranks to tied candidates.
 *  7. Candidates with pending or unavailable scores receive rank: null.
 *  8. Display weighted scores consistently to one decimal place (e.g. 82.6%).
 */

export const EPSILON = 1e-9;

/**
 * Check if two numeric scores are equal within floating-point epsilon precision.
 * @param {number} a
 * @param {number} b
 * @returns {boolean}
 */
export function areScoresEqual(a, b) {
  if (a === null || a === undefined || b === null || b === undefined) return false;
  if (isNaN(a) || isNaN(b)) return false;
  return Math.abs(a - b) < EPSILON;
}

/**
 * Format score to exactly 1 decimal place with '%'
 * @param {number|null|undefined} score
 * @returns {string} e.g. "82.6%" or "Pending"
 */
export function formatScore(score) {
  if (score === null || score === undefined || isNaN(score) || !isFinite(score)) {
    return 'Pending';
  }
  return `${Number(score).toFixed(1)}%`;
}

/**
 * Calculate Pre-Interview Leaderboard Score (0–100)
 * Normalized formula: (40% Skill Match + 30% Resume Score) / 0.70
 * @param {number} skillMatchScore
 * @param {number} resumeScore
 * @returns {{ rawScore: number, displayScore: string, numericScore: number }}
 */
export function calculatePreInterviewScore(skillMatchScore, resumeScore) {
  const skill = Math.max(0, Math.min(100, Number(skillMatchScore) || 0));
  const resume = Math.max(0, Math.min(100, Number(resumeScore) || 0));

  const rawScore = (0.40 * skill + 0.30 * resume) / 0.70;
  return {
    rawScore,
    numericScore: Number(rawScore.toFixed(1)),
    displayScore: `${rawScore.toFixed(1)}%`,
  };
}

/**
 * Calculate Post-Interview Final Composite Score (0–100)
 * Weighted formula: 40% Skill + 30% Resume + 30% Interview
 * @param {number} skillMatchScore
 * @param {number} resumeScore
 * @param {number} interviewScore
 * @returns {{ rawScore: number, displayScore: string, numericScore: number }}
 */
export function calculateFinalScore(skillMatchScore, resumeScore, interviewScore) {
  const skill = Math.max(0, Math.min(100, Number(skillMatchScore) || 0));
  const resume = Math.max(0, Math.min(100, Number(resumeScore) || 0));
  const interview = Math.max(0, Math.min(100, Number(interviewScore) || 0));

  const rawScore = 0.40 * skill + 0.30 * resume + 0.30 * interview;
  return {
    rawScore,
    numericScore: Number(rawScore.toFixed(1)),
    displayScore: `${rawScore.toFixed(1)}%`,
  };
}

/**
 * Extract underlying full-precision score from candidate object.
 * @param {Object} candidate
 * @param {string} stage - 'all' | 'pre_interview' | 'post_interview'
 * @returns {number|null}
 */
export function extractCandidateScore(candidate, stage = 'all') {
  if (!candidate) return null;

  // Recruiter override is sovereign
  if (candidate.recruiterOverride && candidate.recruiterOverrideScore !== null && candidate.recruiterOverrideScore !== undefined) {
    return Number(candidate.recruiterOverrideScore);
  }
  if (candidate.recruiter_override && candidate.recruiter_override_score !== null && candidate.recruiter_override_score !== undefined) {
    return Number(candidate.recruiter_override_score);
  }

  // If in post_interview scope, interview score is mandatory
  const interview = candidate.interview_score !== null && candidate.interview_score !== undefined
    ? Number(candidate.interview_score)
    : (candidate.interviewScore !== null && candidate.interviewScore !== undefined ? Number(candidate.interviewScore) : null);

  if (stage === 'post_interview' && (interview === null || isNaN(interview))) {
    return null;
  }

  // If candidate already has rawScore / raw_score explicitly provided
  if (candidate.rawScore !== undefined && candidate.rawScore !== null && !isNaN(candidate.rawScore)) {
    return Number(candidate.rawScore);
  }
  if (candidate.raw_score !== undefined && candidate.raw_score !== null && !isNaN(candidate.raw_score)) {
    return Number(candidate.raw_score);
  }

  // Calculate from components if present
  const skill = candidate.skill_match_score !== null && candidate.skill_match_score !== undefined
    ? Number(candidate.skill_match_score)
    : (candidate.skillMatchScore !== null && candidate.skillMatchScore !== undefined ? Number(candidate.skillMatchScore) : null);

  const resume = candidate.resume_score !== null && candidate.resume_score !== undefined
    ? Number(candidate.resume_score)
    : (candidate.resumeScore !== null && candidate.resumeScore !== undefined ? Number(candidate.resumeScore) : null);

  if (skill !== null && resume !== null && !isNaN(skill) && !isNaN(resume)) {
    const hasInterview = interview !== null && !isNaN(interview);
    const candidateStage = (candidate.ranking_stage || candidate.rankingStage);

    if (stage === 'post_interview' || (stage === 'all' && hasInterview && candidateStage === 'post_interview')) {
      if (!hasInterview) return null;
      return 0.40 * skill + 0.30 * resume + 0.30 * interview;
    }

    // Pre-interview normalized score
    return (0.40 * skill + 0.30 * resume) / 0.70;
  }

  // Fallback to calculated_score / calculatedScore
  if (candidate.calculated_score !== undefined && candidate.calculated_score !== null && !isNaN(candidate.calculated_score)) {
    return Number(candidate.calculated_score);
  }
  if (candidate.calculatedScore !== undefined && candidate.calculatedScore !== null && !isNaN(candidate.calculatedScore)) {
    return Number(candidate.calculatedScore);
  }

  return null;
}

/**
 * Deterministic candidate comparator for sorting.
 * 1. Valid scores before null/pending scores
 * 2. Descending full-precision score
 * 3. Secondary tie-breaker: candidate name (A-Z)
 * 4. Tertiary tie-breaker: candidate id
 */
export function compareCandidates(a, b, stage = 'all') {
  const scoreA = extractCandidateScore(a, stage);
  const scoreB = extractCandidateScore(b, stage);

  const isValidA = scoreA !== null && !isNaN(scoreA) && isFinite(scoreA);
  const isValidB = scoreB !== null && !isNaN(scoreB) && isFinite(scoreB);

  if (isValidA && !isValidB) return -1;
  if (!isValidA && isValidB) return 1;
  if (!isValidA && !isValidB) {
    const nameA = String(a.candidate_name || a.candidateName || a.name || '').toLowerCase();
    const nameB = String(b.candidate_name || b.candidateName || b.name || '').toLowerCase();
    const cmp = nameA.localeCompare(nameB);
    if (cmp !== 0) return cmp;
    return String(a.id || a.applicationId || '').localeCompare(String(b.id || b.applicationId || ''));
  }

  // Both are valid: compare scores
  if (Math.abs(scoreA - scoreB) >= EPSILON) {
    return scoreB - scoreA; // descending
  }

  // Tied scores: secondary sort by candidate name, then id
  const nameA = String(a.candidate_name || a.candidateName || a.name || '').toLowerCase();
  const nameB = String(b.candidate_name || b.candidateName || b.name || '').toLowerCase();
  const cmp = nameA.localeCompare(nameB);
  if (cmp !== 0) return cmp;

  return String(a.id || a.applicationId || '').localeCompare(String(b.id || b.applicationId || ''));
}

/**
 * Assign dense ranking (1, 1, 2, 3, 3, 4) to candidate applications.
 *
 * @param {Array<Object>} candidates - List of candidate application objects
 * @param {Object} [options]
 * @param {'all'|'pre_interview'|'post_interview'} [options.stage='all'] - Scope of ranking
 * @returns {Array<Object>} Candidates with dense ranks, display scores, and deterministic ordering
 */
export function assignDenseRanks(candidates, options = {}) {
  if (!Array.isArray(candidates) || candidates.length === 0) {
    return [];
  }

  const { stage = 'all' } = options;

  // Filter candidates according to stage if specified
  let filtered = [...candidates];
  if (stage === 'pre_interview') {
    filtered = filtered.filter((c) => (c.ranking_stage || c.rankingStage) === 'pre_interview');
  } else if (stage === 'post_interview') {
    filtered = filtered.filter((c) => (c.ranking_stage || c.rankingStage) === 'post_interview');
  }

  // Sort candidates deterministically
  const sorted = [...filtered].sort((a, b) => compareCandidates(a, b, stage));

  let currentRank = 1;
  let previousValidScore = null;

  return sorted.map((cand, idx) => {
    const rawScore = extractCandidateScore(cand, stage);
    const isValid = rawScore !== null && !isNaN(rawScore) && isFinite(rawScore);

    let assignedRank = null;
    let isPendingRank = false;

    if (!isValid) {
      assignedRank = null;
      isPendingRank = true;
    } else {
      if (previousValidScore === null) {
        assignedRank = 1;
        currentRank = 1;
      } else if (areScoresEqual(rawScore, previousValidScore)) {
        // Tied score -> exact same rank
        assignedRank = currentRank;
      } else {
        // Next distinct score -> consecutive rank without gaps
        currentRank += 1;
        assignedRank = currentRank;
      }
      previousValidScore = rawScore;
    }

    const displayScore = isValid ? `${rawScore.toFixed(1)}%` : 'Pending';

    return {
      ...cand,
      raw_score: rawScore,
      rawScore: rawScore,
      rank: assignedRank,
      rankPosition: assignedRank,
      isPendingRank,
      display_score: displayScore,
      displayScore,
      calculated_score: isValid ? Number(rawScore.toFixed(1)) : (cand.calculated_score ?? null),
      calculatedScore: isValid ? Number(rawScore.toFixed(1)) : (cand.calculatedScore ?? null),
    };
  });
}

/**
 * Styling helper for rank badges
 * @param {number|null} rank
 * @returns {string} Tailwind classes
 */
export function getRankBadgeStyle(rank) {
  if (!rank) {
    return 'bg-slate-100 text-slate-500 font-semibold border border-slate-200';
  }
  if (rank === 1) {
    return 'bg-amber-400 text-slate-950 font-black shadow-md border border-amber-300 ring-2 ring-amber-400/40';
  }
  if (rank === 2) {
    return 'bg-slate-300 text-slate-900 font-bold border border-slate-200 shadow-xs';
  }
  if (rank === 3) {
    return 'bg-amber-700 text-amber-100 font-bold border border-amber-600 shadow-xs';
  }
  return 'bg-slate-800 text-slate-200 font-semibold border border-slate-700';
}
