/**
 * HiringWala — Candidate Details Extraction & Validation Utility
 *
 * Prepares and structures data for the simplified HR Candidate "More" Section.
 *
 * Enforces strict section ordering:
 *  1. Key Match Strengths
 *  2. Identified Skill Gaps / Missing
 *  3. Additional Skills (Extracted skills tags + Candidate reference links)
 *  4. Application Details (Expected CTC, Notice Period, Cover Letter — only when available)
 *
 * Explicitly excludes:
 *  - Professional Summary
 *  - Job-Match Insights requirement cards
 */

export function extractCandidateMoreDetails(app = {}) {
  if (!app) return null;

  // 1. Key Match Strengths
  const strengths = Array.isArray(app.strengths) ? app.strengths : [];

  // 2. Identified Skill Gaps / Missing
  const skillResults = Array.isArray(app.skillResults) ? app.skillResults : [];
  const missingSkills = skillResults.filter((s) => s.matchType === 'missing');
  const gaps = Array.isArray(app.gaps) ? app.gaps : [];
  const totalGapsCount = missingSkills.length + gaps.length;

  // 3. Additional Skills (deduplicated against required skills in skillResults)
  const displayedSkillNames = new Set(
    skillResults.map((s) => (s.skill || '').toLowerCase().trim())
  );
  const candidateSkills = Array.isArray(app.skills) ? app.skills : [];
  const additionalSkills = candidateSkills.filter(
    (skill) => skill && !displayedSkillNames.has(skill.toLowerCase().trim())
  );
  const links = app.links || {};

  // 4. Application Details (from specific job application record)
  const rawCoverLetter = app.coverLetter || app.cover_letter || '';
  const coverLetter = typeof rawCoverLetter === 'string' ? rawCoverLetter.trim() : '';

  const rawExpectedCtc = app.expectedCtc || app.expected_ctc || '';
  const expectedCtc = typeof rawExpectedCtc === 'string'
    ? rawExpectedCtc.trim()
    : (rawExpectedCtc ? String(rawExpectedCtc).trim() : '');

  const rawNoticePeriod = app.noticePeriod || app.notice_period || '';
  const noticePeriod = typeof rawNoticePeriod === 'string'
    ? rawNoticePeriod.trim()
    : (rawNoticePeriod ? String(rawNoticePeriod).trim() : '');

  const hasCoverLetter = Boolean(coverLetter);
  const hasExpectedCtc = Boolean(expectedCtc);
  const hasNoticePeriod = Boolean(noticePeriod);
  const hasApplicationDetails = hasCoverLetter || hasExpectedCtc || hasNoticePeriod;

  return {
    candidateName: app.candidate_name || app.candidateName || 'Candidate',
    candidateEmail: app.candidateEmail || app.candidate_email || '',
    skillMatchScore: app.skill_match_score || app.skillMatchScore || 0,
    strengths,
    missingSkills,
    gaps,
    totalGapsCount,
    additionalSkills,
    candidateSkills,
    links,
    applicationDetails: {
      hasApplicationDetails,
      hasExpectedCtc,
      expectedCtc,
      hasNoticePeriod,
      noticePeriod,
      hasCoverLetter,
      coverLetter,
    },
    // Confirmation that removed sections are excluded
    hasProfessionalSummary: false,
    hasJobMatchRequirementCards: false,
  };
}
