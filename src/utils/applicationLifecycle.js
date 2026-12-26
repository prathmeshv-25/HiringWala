/**
 * Shared Stage 1 application lifecycle helpers for candidate withdrawal preservation
 * and recruiter forward/reversal state validation compatibility.
 */

export const LEGACY_STATUS_ALIASES = Object.freeze({
  screening: 'under_review',
  interview_completed: 'interview_done',
});

export const RECRUITER_PIPELINE_STAGES = Object.freeze([
  { key: 'applied', label: 'Applied' },
  { key: 'under_review', label: 'Under Review' },
  { key: 'shortlisted', label: 'Shortlisted' },
  { key: 'interview_scheduled', label: 'Interview Scheduled' },
  { key: 'interview_done', label: 'Interview Done' },
  { key: 'offered', label: 'Offer Extended' },
  { key: 'hired', label: 'Hired' },
  { key: 'rejected', label: 'Rejected' },
]);

const FORWARD_TRANSITIONS = Object.freeze({
  applied: new Set(['under_review', 'shortlisted', 'interview_scheduled', 'offered', 'rejected']),
  under_review: new Set(['shortlisted', 'interview_scheduled', 'offered', 'rejected']),
  shortlisted: new Set(['interview_scheduled', 'interview_done', 'offered', 'rejected']),
  interview_scheduled: new Set(['interview_done', 'shortlisted', 'offered', 'rejected']),
  interview_done: new Set(['interview_scheduled', 'shortlisted', 'offered', 'hired', 'rejected']),
  offered: new Set(['hired', 'rejected']),
  hired: new Set(),
  rejected: new Set(),
  withdrawn: new Set(),
});

const REVERSAL_TARGETS = Object.freeze({
  hired: new Set(['offered', 'interview_done', 'interview_scheduled', 'shortlisted', 'under_review']),
  rejected: new Set(['under_review', 'shortlisted', 'interview_scheduled', 'interview_done']),
  offered: new Set(['interview_done', 'interview_scheduled', 'shortlisted', 'under_review']),
  interview_done: new Set(['under_review']),
  interview_scheduled: new Set(['under_review']),
  shortlisted: new Set(['under_review']),
});

export const REVERSAL_MIN_REASON_LENGTH = 10;

export function normalizeApplicationStatus(rawStatus) {
  const cleaned = String(rawStatus || '')
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, '_');
  if (!cleaned) return 'applied';
  return LEGACY_STATUS_ALIASES[cleaned] || cleaned;
}

export function isTerminalApplicationStatus(rawStatus) {
  const normalized = normalizeApplicationStatus(rawStatus);
  return normalized === 'withdrawn' || normalized === 'hired' || normalized === 'rejected';
}

export function isDecisionReversalTransition(currentStatus, targetStatus) {
  const current = normalizeApplicationStatus(currentStatus);
  const target = normalizeApplicationStatus(targetStatus);
  if (!current || !target || current === target || current === 'withdrawn') {
    return false;
  }
  const reversals = REVERSAL_TARGETS[current];
  return Boolean(reversals && reversals.has(target));
}

export function canTransitionStage(currentStatus, targetStatus) {
  const current = normalizeApplicationStatus(currentStatus);
  const target = normalizeApplicationStatus(targetStatus);
  if (!current || !target || current === target || current === 'withdrawn') {
    return false;
  }
  const forward = FORWARD_TRANSITIONS[current];
  if (forward && forward.has(target)) return true;
  const reversals = REVERSAL_TARGETS[current];
  return Boolean(reversals && reversals.has(target));
}

export function requiresConfirmationForTransition(currentStatus, targetStatus) {
  const target = normalizeApplicationStatus(targetStatus);
  return ['rejected', 'hired', 'offered'].includes(target) || isDecisionReversalTransition(currentStatus, target);
}

/**
 * Updates an application to withdrawn in local state while preserving its record and history.
 */
export function applyWithdrawnApplicationUpdate(applications, withdrawnAppId, withdrawnAt = new Date().toISOString()) {
  if (!Array.isArray(applications)) return [];
  return applications.map((app) =>
    app && String(app.id) === String(withdrawnAppId)
      ? {
          ...app,
          status: 'withdrawn',
          updated_at: withdrawnAt,
          updatedAt: withdrawnAt,
        }
      : app
  );
}
