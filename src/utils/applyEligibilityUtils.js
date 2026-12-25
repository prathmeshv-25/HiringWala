/**
 * Eligibility, retry, and submission-gate helpers for CandidateApplyJob.jsx.
 */

export function isAuthoritativeCompleteness(completeness) {
  if (!completeness || typeof completeness !== 'object') return false;
  if (typeof completeness.is_eligible !== 'boolean') return false;
  const pct = completeness.percentage;
  if (typeof pct !== 'number' || !Number.isFinite(pct) || pct < 0 || pct > 100) {
    return false;
  }
  return true;
}

export function resolveApplicationSubmissionState({
  extractedData,
  candidateProfile,
  profileLoadError,
  submitting = false,
  retryingProfile = false,
}) {
  const completeness = candidateProfile?.completeness;
  const hasKnownEligibility = !profileLoadError && isAuthoritativeCompleteness(completeness);
  const completionPct = hasKnownEligibility ? completeness.percentage : 0;
  const isEligible = Boolean(hasKnownEligibility && completeness.is_eligible && completionPct >= 85);

  if (profileLoadError || !hasKnownEligibility) {
    return {
      hasKnownEligibility: false,
      completionPct,
      isEligible: false,
      canSubmit: false,
      blockedReason: profileLoadError || 'Profile eligibility has not been verified yet.',
    };
  }

  if (!isEligible) {
    return {
      hasKnownEligibility: true,
      completionPct,
      isEligible: false,
      canSubmit: false,
      blockedReason: 'Your profile must reach at least 85% completion with all mandatory requirements.',
    };
  }

  if (!extractedData) {
    return {
      hasKnownEligibility: true,
      completionPct,
      isEligible: true,
      canSubmit: false,
      blockedReason: 'A valid uploaded resume is mandatory before applying.',
    };
  }

  return {
    hasKnownEligibility: true,
    completionPct,
    isEligible: true,
    canSubmit: !submitting && !retryingProfile,
    blockedReason: '',
  };
}

export function applyResumeUploadCompleteness({
  prevProfile,
  prevProfileLoadError,
  resumeData,
  uploadedCompleteness,
}) {
  if (isAuthoritativeCompleteness(uploadedCompleteness)) {
    return {
      candidateProfile: {
        ...(prevProfile || {}),
        completeness: uploadedCompleteness,
        resume: resumeData || prevProfile?.resume || null,
      },
      profileLoadError: '',
    };
  }

  // Never assume resume extraction alone proves full profile eligibility.
  return {
    candidateProfile: prevProfile
      ? { ...prevProfile, resume: resumeData || prevProfile.resume || null }
      : prevProfile,
    profileLoadError: prevProfileLoadError,
  };
}
