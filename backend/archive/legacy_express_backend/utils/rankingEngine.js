/**
 * HiringWala — Phase 8: Candidate Ranking Engine & Human HR Decision Controller
 *
 * Weight Distribution:
 *   - Skill Match     → 40%
 *   - Resume Score    → 30%
 *   - Interview Score → 30%
 *
 * Stages:
 *   1. Pre-Interview  : (40% Skill Match + 30% Resume Score) / 0.70  -> Initial Leaderboard for Shortlisting
 *   2. Post-Interview : (40% Skill Match + 30% Resume Score + 30% Interview Score) -> Final Leaderboard
 *
 * CRITICAL VIVA REQUIREMENT:
 *   The system DOES NOT automatically hire anyone.
 *   AI performs Analysis & Ranking -> Recruiter Reviews -> Recruiter Makes Final Decision.
 */

/**
 * Calculate Pre-Interview Leaderboard Score (0–100)
 */
function calculatePreInterviewScore(skillMatchScore, resumeScore) {
  const skill = Math.max(0, Math.min(100, Number(skillMatchScore) || 0));
  const resume = Math.max(0, Math.min(100, Number(resumeScore) || 0));

  // Weighted sum normalized to 100% (40/70 skill + 30/70 resume)
  const score = (0.40 * skill + 0.30 * resume) / 0.70;
  return Number(score.toFixed(1));
}

/**
 * Calculate Post-Interview Final Composite Score (0–100)
 */
function calculateFinalScore(skillMatchScore, resumeScore, interviewScore) {
  const skill = Math.max(0, Math.min(100, Number(skillMatchScore) || 0));
  const resume = Math.max(0, Math.min(100, Number(resumeScore) || 0));
  const interview = Math.max(0, Math.min(100, Number(interviewScore) || 0));

  // Full weighted sum: 40% Skill + 30% Resume + 30% Interview
  const score = (0.40 * skill) + (0.30 * resume) + (0.30 * interview);
  return Number(score.toFixed(1));
}

/**
 * Rank a list of candidate applications and generate AI assistance recommendation
 *
 * @param {Array} applications - List of application records
 * @returns {Array} Ranked applications with ordinal position, tier, and HR decision metadata
 */
function rankCandidates(applications) {
  if (!Array.isArray(applications) || applications.length === 0) {
    return [];
  }

  // 1. Compute scores for each application based on current stage
  const scoredApps = applications.map((app) => {
    const skillScore = Number(app.skill_match_score ?? app.ai_score ?? 70);
    const resumeScore = Number(app.resume_score ?? app.semantic_score ?? app.composite_score ?? app.ai_score ?? 70);
    const interviewScore = app.interview_score !== null && app.interview_score !== undefined
      ? Number(app.interview_score)
      : null;

    const hasInterview = interviewScore !== null;
    const stage = hasInterview ? 'post_interview' : 'pre_interview';

    const calculatedScore = hasInterview
      ? calculateFinalScore(skillScore, resumeScore, interviewScore)
      : calculatePreInterviewScore(skillScore, resumeScore);

    return {
      ...app,
      skill_match_score: skillScore,
      resume_score: resumeScore,
      interview_score: interviewScore,
      calculated_score: calculatedScore,
      ranking_stage: stage,
    };
  });

  // 2. Sort by calculated score descending (highest score = Rank #1)
  scoredApps.sort((a, b) => b.calculated_score - a.calculated_score);

  // 3. Assign rankings, tiers, and AI assistance recommendations
  return scoredApps.map((app, index) => {
    const rank = index + 1;
    let aiRecommendation = 'Under Review';
    let recommendationBadge = 'neutral';

    if (app.calculated_score >= 85) {
      aiRecommendation = app.ranking_stage === 'post_interview'
        ? 'Strongly Recommended for Hire'
        : 'Top Candidate — Priority Shortlist for Interview';
      recommendationBadge = 'success';
    } else if (app.calculated_score >= 70) {
      aiRecommendation = app.ranking_stage === 'post_interview'
        ? 'Recommended for Hire'
        : 'Good Fit — Recommended for Interview';
      recommendationBadge = 'teal';
    } else if (app.calculated_score >= 50) {
      aiRecommendation = 'Moderate Fit — Consider for Secondary Round';
      recommendationBadge = 'warning';
    } else {
      aiRecommendation = 'Low Match Score — Optional Review';
      recommendationBadge = 'danger';
    }

    return {
      ...app,
      rank,
      ranking_stage: app.ranking_stage,
      ai_recommendation: aiRecommendation,
      recommendation_badge: recommendationBadge,
      requires_hr_approval: true, // MANDATORY: System does not auto-hire
      decision_authority: 'Human Recruiter / HR Manager',
      score_breakdown: {
        skillMatch: { weight: '40%', score: app.skill_match_score, weightedValue: (0.40 * app.skill_match_score).toFixed(1) },
        resumeScore: { weight: '30%', score: app.resume_score, weightedValue: (0.30 * app.resume_score).toFixed(1) },
        interviewScore: {
          weight: '30%',
          score: app.interview_score,
          weightedValue: app.interview_score !== null ? (0.30 * app.interview_score).toFixed(1) : 'Pending',
        },
      },
    };
  });
}

module.exports = {
  calculatePreInterviewScore,
  calculateFinalScore,
  rankCandidates,
};
