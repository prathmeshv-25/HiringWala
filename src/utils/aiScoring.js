/**
 * Simulated AI Scoring Logic
 * No real AI — deterministic scoring for demo purposes
 */

/**
 * Calculate keyword match between candidate skills and job required skills
 */
export function calculateKeywordMatch(candidateSkills, jobRequiredSkills) {
  if (!jobRequiredSkills || jobRequiredSkills.length === 0) return 0;
  const normalizedCandidate = candidateSkills.map((s) => s.toLowerCase());
  const matched = jobRequiredSkills.filter((s) =>
    normalizedCandidate.includes(s.toLowerCase())
  );
  const base = (matched.length / jobRequiredSkills.length) * 100;
  return Math.min(100, Math.round(base + seededRandom(candidateSkills.join(''), 0, 8)));
}

/**
 * Calculate semantic match (simulated — slightly below keyword match)
 */
export function calculateSemanticMatch(candidateSkills, jobRequiredSkills) {
  const keywordMatch = calculateKeywordMatch(candidateSkills, jobRequiredSkills);
  const offset = seededRandom(candidateSkills.join('') + 'semantic', -8, 3);
  return Math.max(50, Math.min(100, Math.round(keywordMatch + offset)));
}

/**
 * Calculate skill match percentage
 */
export function calculateSkillMatch(candidateSkills, jobRequiredSkills, jobPreferredSkills = []) {
  if (!jobRequiredSkills || jobRequiredSkills.length === 0) return 0;
  const normalizedCandidate = candidateSkills.map((s) => s.toLowerCase());
  const requiredMatch = jobRequiredSkills.filter((s) =>
    normalizedCandidate.includes(s.toLowerCase())
  );
  const preferredMatch = (jobPreferredSkills || []).filter((s) =>
    normalizedCandidate.includes(s.toLowerCase())
  );
  const requiredScore = (requiredMatch.length / jobRequiredSkills.length) * 80;
  const preferredScore = jobPreferredSkills.length > 0
    ? (preferredMatch.length / jobPreferredSkills.length) * 20
    : 20;
  return Math.min(100, Math.round(requiredScore + preferredScore));
}

/**
 * Calculate experience match
 */
export function calculateExperienceMatch(candidateExp, jobMinExp, jobMaxExp) {
  if (candidateExp >= jobMinExp && candidateExp <= jobMaxExp) {
    return Math.round(85 + seededRandom(String(candidateExp + jobMinExp), 0, 15));
  }
  if (candidateExp >= jobMinExp) {
    const overExp = candidateExp - jobMaxExp;
    return Math.max(60, Math.round(90 - overExp * 5));
  }
  const underExp = jobMinExp - candidateExp;
  return Math.max(40, Math.round(80 - underExp * 15));
}

/**
 * Calculate education match
 */
export function calculateEducationMatch(candidateDegree, jobEducation) {
  const degreeWeight = {
    'phd': 100,
    'mtech': 95,
    'msc': 90,
    'mdes': 90,
    'btech': 85,
    'bsc': 80,
    'bdes': 80,
    'diploma': 65,
  };

  const normalized = candidateDegree.toLowerCase();
  let score = 75;
  for (const [key, value] of Object.entries(degreeWeight)) {
    if (normalized.includes(key) || normalized.includes(key.replace('.', ''))) {
      score = value;
      break;
    }
  }
  return Math.min(100, Math.round(score + seededRandom(candidateDegree, -5, 10)));
}

/**
 * Calculate overall resume score
 */
export function calculateResumeScore(candidate) {
  let score = 60;
  if (candidate.skills && candidate.skills.length >= 5) score += 10;
  if (candidate.experienceHistory && candidate.experienceHistory.length >= 1) score += 8;
  if (candidate.projects && candidate.projects.length >= 1) score += 7;
  if (candidate.certifications && candidate.certifications.length >= 1) score += 5;
  if (candidate.about && candidate.about.length > 50) score += 5;
  if (candidate.profileCompletion >= 80) score += 5;
  return Math.min(100, Math.round(score + seededRandom(candidate.id, -3, 5)));
}

/**
 * Calculate overall match score
 */
export function calculateOverallMatch(scores) {
  const { keywordMatch, semanticMatch, skillMatch, experienceMatch, educationMatch } = scores;
  return Math.round(
    keywordMatch * 0.2 +
    semanticMatch * 0.15 +
    skillMatch * 0.3 +
    experienceMatch * 0.2 +
    educationMatch * 0.15
  );
}

/**
 * Calculate complete candidate-job match score object
 */
export function calculateCandidateScore(candidate, job) {
  const candidateSkills = candidate.skills || [];
  const requiredSkills = job.requiredSkills || [];

  const matchedSkills = requiredSkills.filter((s) =>
    candidateSkills.some((cs) => cs.toLowerCase() === s.toLowerCase())
  );

  const missingSkills = requiredSkills.filter(
    (s) => !candidateSkills.some((cs) => cs.toLowerCase() === s.toLowerCase())
  );

  const keywordScore = calculateKeywordMatch(candidateSkills, requiredSkills);
  const semanticScore = calculateSemanticMatch(candidateSkills, requiredSkills);
  const skillMatchScore = calculateSkillMatch(candidateSkills, requiredSkills);
  const experienceScore = calculateExperienceMatch(candidate.totalExperienceYears || 3, 2, 5);
  const educationScore = calculateEducationMatch(candidate.education?.[0]?.degree || 'B.Tech', 'B.Tech');
  const resumeScore = calculateResumeScore(candidate);

  const finalScore = calculateOverallMatch({
    keywordMatch: keywordScore,
    semanticMatch: semanticScore,
    skillMatch: skillMatchScore,
    experienceMatch: experienceScore,
    educationMatch: educationScore
  });

  return {
    finalScore,
    keywordScore,
    semanticScore,
    skillMatchScore,
    experienceScore,
    educationScore,
    resumeScore,
    matchedSkills,
    missingSkills
  };
}

/**
 * Calculate final candidate score (including interview)
 */
export function calculateFinalScore(resumeScore, skillMatch, experienceMatch, educationMatch, interviewScore) {
  const interview = interviewScore || 0;
  const interviewWeight = interviewScore ? 0.2 : 0;
  const remaining = 1 - interviewWeight;

  return Math.round(
    resumeScore * (0.25 * remaining / 0.8) +
    skillMatch * (0.3 * remaining / 0.8) +
    experienceMatch * (0.15 * remaining / 0.8) +
    educationMatch * (0.1 * remaining / 0.8) +
    interview * interviewWeight
  );
}

/**
 * Generate AI insight text
 */
export function generateAIInsight(matchScore, skillMatch, experienceMatch) {
  if (matchScore >= 90) {
    return 'Exceptional candidate with outstanding alignment to job requirements. Strong recommendation for immediate consideration.';
  }
  if (matchScore >= 80) {
    return `Candidate matches ${skillMatch}% of required skills and has strong experience alignment. Recommended for shortlisting.`;
  }
  if (matchScore >= 70) {
    return 'Good potential fit with room for growth. Consider for initial screening round.';
  }
  return 'Moderate match. May need additional evaluation to assess suitability.';
}

/**
 * Generate AI recommendation
 */
export function generateRecommendation(finalScore) {
  if (finalScore >= 88) return { label: 'Strong Hire', color: 'success' };
  if (finalScore >= 78) return { label: 'Hire', color: 'success' };
  if (finalScore >= 68) return { label: 'Consider', color: 'warning' };
  return { label: 'Not Recommended', color: 'danger' };
}

/**
 * Simple seeded random number generator for consistent demo values
 */
function seededRandom(seed, min = 0, max = 100) {
  let hash = 0;
  for (let i = 0; i < seed.length; i++) {
    const char = seed.charCodeAt(i);
    hash = ((hash << 5) - hash) + char;
    hash = hash & hash;
  }
  const normalized = Math.abs(Math.sin(hash)) ;
  return Math.floor(normalized * (max - min) + min);
}

/**
 * Extract mock keywords from a candidate profile
 */
export function extractKeywords(candidate) {
  const keywords = new Set();
  if (candidate.skills) candidate.skills.forEach((s) => keywords.add(s));
  if (candidate.experienceHistory) {
    candidate.experienceHistory.forEach((exp) => {
      keywords.add(exp.title);
      keywords.add(exp.company);
    });
  }
  if (candidate.certifications) {
    candidate.certifications.forEach((c) => keywords.add(c.name.split(' ').slice(0, 3).join(' ')));
  }
  return Array.from(keywords);
}
