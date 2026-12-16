/**
 * Centralized profile completeness & application eligibility configuration and utilities.
 *
 * Scoring model:
 * - Mandatory profile fields: 85 percentage points total
 * - Optional profile sections: 15 percentage points total
 * - Eligibility threshold: Exactly 85.0%
 * - All mandatory conditions must pass independently.
 */

export const MANDATORY_WEIGHTS = {
  resume: 21.25,
  summary: 12.75,
  education: 12.75,
  skills: 12.75,
  name: 8.50,
  email: 8.50,
  phone: 8.50,
};

export const OPTIONAL_WEIGHTS = {
  experience: 5.0,
  projects: 4.0,
  certifications: 3.0,
  links: 3.0,
};

export const MANDATORY_ALLOCATION = 85.0;
export const OPTIONAL_ALLOCATION = 15.0;
export const MAX_COMPLETION = 100.0;
export const ELIGIBILITY_THRESHOLD = 85.0;

/**
 * Evaluates candidate profile completeness on the frontend.
 *
 * @param {Object} profile - Candidate profile data object
 * @returns {Object} Evaluation summary
 */
export function evaluateProfileCompleteness(profile = {}) {
  const hasResume = Boolean(
    profile.resume &&
    profile.resume.extraction_status !== 'failed' &&
    (profile.resume.filename || profile.resume.storage_path || profile.resume.url)
  );

  const nameStr = (profile.name || '').trim();
  const hasName = Boolean(nameStr.length >= 2 && nameStr.toLowerCase() !== 'candidate');

  const emailStr = (profile.email || '').trim().toLowerCase();
  const hasEmail = Boolean(emailStr.includes('@') && emailStr.includes('.') && emailStr.length >= 5);

  const phoneStr = (profile.phone || '').trim();
  const hasPhone = Boolean(phoneStr.length >= 7);

  const summaryStr = (profile.about || profile.summary || '').trim();
  const hasSummary = Boolean(summaryStr.length >= 10);

  const hasEducation = Boolean(
    (profile.college || '').trim() ||
    (profile.degree || '').trim() ||
    (profile.education_summary || '').trim()
  );

  const skillsList = Array.isArray(profile.skills) ? profile.skills : [];
  const hasSkills = skillsList.length > 0;

  // Optional checks
  const expList = Array.isArray(profile.experience) ? profile.experience : [];
  const hasExperience = expList.length > 0 || (Number(profile.experienceYrs || profile.total_experience_years || 0) > 0);

  const projList = Array.isArray(profile.projects) ? profile.projects : [];
  const hasProjects = projList.length > 0;

  const certList = Array.isArray(profile.certifications) ? profile.certifications : [];
  const hasCertifications = certList.length > 0;

  const hasLinks = Boolean(
    (profile.linkedinUrl || profile.linkedin_url || '').trim() ||
    (profile.githubUrl || profile.github_url || '').trim() ||
    (profile.portfolioUrl || profile.portfolio_url || '').trim()
  );

  let mandatoryScore = 0;
  if (hasResume) mandatoryScore += MANDATORY_WEIGHTS.resume;
  if (hasSummary) mandatoryScore += MANDATORY_WEIGHTS.summary;
  if (hasEducation) mandatoryScore += MANDATORY_WEIGHTS.education;
  if (hasSkills) mandatoryScore += MANDATORY_WEIGHTS.skills;
  if (hasName) mandatoryScore += MANDATORY_WEIGHTS.name;
  if (hasEmail) mandatoryScore += MANDATORY_WEIGHTS.email;
  if (hasPhone) mandatoryScore += MANDATORY_WEIGHTS.phone;

  let optionalScore = 0;
  if (hasExperience) optionalScore += OPTIONAL_WEIGHTS.experience;
  if (hasProjects) optionalScore += OPTIONAL_WEIGHTS.projects;
  if (hasCertifications) optionalScore += OPTIONAL_WEIGHTS.certifications;
  if (hasLinks) optionalScore += OPTIONAL_WEIGHTS.links;

  const totalScore = Math.min(MAX_COMPLETION, Number((mandatoryScore + optionalScore).toFixed(2)));

  const missingMandatory = [];
  if (!hasResume) missingMandatory.push({ key: 'resume', label: 'Uploaded Resume (PDF/DOCX)', section: 'Resume Onboarding', weight: 21.25 });
  if (!hasName) missingMandatory.push({ key: 'name', label: 'Candidate Name', section: 'Personal & Academic Information', weight: 8.5 });
  if (!hasEmail) missingMandatory.push({ key: 'email', label: 'Verified Contact Email', section: 'Personal & Academic Information', weight: 8.5 });
  if (!hasPhone) missingMandatory.push({ key: 'phone', label: 'Contact Phone Number', section: 'Personal & Academic Information', weight: 8.5 });
  if (!hasSummary) missingMandatory.push({ key: 'summary', label: 'Professional Summary', section: 'Personal & Academic Information', weight: 12.75 });
  if (!hasEducation) missingMandatory.push({ key: 'education', label: 'Education Entry', section: 'Personal & Academic Information', weight: 12.75 });
  if (!hasSkills) missingMandatory.push({ key: 'skills', label: 'Technical Skills (At least 1)', section: 'Technical Skills', weight: 12.75 });

  const isEligible = missingMandatory.length === 0 && totalScore >= ELIGIBILITY_THRESHOLD;

  const optionalSuggestions = [];
  if (!hasExperience) optionalSuggestions.push({ key: 'experience', label: 'Work & Internship Experience', weight: 5.0, suggestion: 'Add work or internship history (+5%)' });
  if (!hasProjects) optionalSuggestions.push({ key: 'projects', label: 'Projects Portfolio', weight: 4.0, suggestion: 'Add projects showcasing your applications (+4%)' });
  if (!hasCertifications) optionalSuggestions.push({ key: 'certifications', label: 'Certifications & Credentials', weight: 3.0, suggestion: 'Add verified certifications (+3%)' });
  if (!hasLinks) optionalSuggestions.push({ key: 'links', label: 'Professional Links', weight: 3.0, suggestion: 'Add LinkedIn or GitHub links (+3%)' });

  return {
    percentage: totalScore,
    mandatoryScore: Number(mandatoryScore.toFixed(2)),
    optionalScore: Number(optionalScore.toFixed(2)),
    isEligible,
    eligibilityThreshold: ELIGIBILITY_THRESHOLD,
    missingMandatory,
    optionalSuggestions,
    hasResume,
    hasName,
    hasEmail,
    hasPhone,
    hasSummary,
    hasEducation,
    hasSkills,
    hasExperience,
    hasProjects,
    hasCertifications,
    hasLinks,
  };
}
