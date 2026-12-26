import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

import {
  RECRUITER_PIPELINE_STAGES,
  REVERSAL_MIN_REASON_LENGTH,
  applyWithdrawnApplicationUpdate,
  canTransitionStage,
  isDecisionReversalTransition,
  isTerminalApplicationStatus,
  normalizeApplicationStatus,
  requiresConfirmationForTransition,
} from '../src/utils/applicationLifecycle.js';

const ROOT = path.resolve('.');

test('Stage 1 lifecycle helpers enforce canonical transitions and reversals', () => {
  assert.equal(normalizeApplicationStatus('screening'), 'under_review');
  assert.equal(normalizeApplicationStatus('interview_completed'), 'interview_done');

  // Valid forward progression
  assert.equal(canTransitionStage('applied', 'shortlisted'), true);
  assert.equal(canTransitionStage('interview_scheduled', 'interview_done'), true);
  assert.equal(canTransitionStage('interview_done', 'interview_scheduled'), true);
  assert.equal(canTransitionStage('interview_done', 'hired'), true);

  // Blocked invalid skips and withdrawn immutability
  assert.equal(canTransitionStage('applied', 'hired'), false);
  assert.equal(canTransitionStage('withdrawn', 'shortlisted'), false);
  assert.equal(canTransitionStage('withdrawn', 'rejected'), false);

  // Reversal detection & confirmation requirement
  assert.equal(isDecisionReversalTransition('rejected', 'shortlisted'), true);
  assert.equal(isDecisionReversalTransition('hired', 'offered'), true);
  assert.equal(isDecisionReversalTransition('applied', 'shortlisted'), false);
  assert.equal(isDecisionReversalTransition('interview_done', 'interview_scheduled'), false);
  assert.equal(requiresConfirmationForTransition('rejected', 'shortlisted'), true);
  assert.equal(requiresConfirmationForTransition('applied', 'rejected'), true);
  assert.equal(requiresConfirmationForTransition('applied', 'shortlisted'), false);

  assert.equal(isTerminalApplicationStatus('withdrawn'), true);
  assert.equal(isTerminalApplicationStatus('hired'), true);
  assert.equal(isTerminalApplicationStatus('rejected'), true);
  assert.equal(isTerminalApplicationStatus('shortlisted'), false);
  assert.ok(REVERSAL_MIN_REASON_LENGTH >= 10);
  assert.ok(RECRUITER_PIPELINE_STAGES.some((st) => st.key === 'interview_done'));
});

test('applyWithdrawnApplicationUpdate preserves application row instead of deleting it', () => {
  const initial = [
    { id: 'app-1', status: 'shortlisted', job_title: 'Backend Engineer' },
    { id: 'app-2', status: 'applied', job_title: 'Frontend Engineer' },
  ];
  const updated = applyWithdrawnApplicationUpdate(initial, 'app-1', '2026-12-26T05:00:00Z');
  assert.equal(updated.length, 2);
  assert.equal(updated[0].id, 'app-1');
  assert.equal(updated[0].status, 'withdrawn');
  assert.equal(updated[0].updated_at, '2026-12-26T05:00:00Z');
  assert.equal(updated[1].status, 'applied');
});

test('Stage 1 UI pages integrate withdrawn preservation and decision reversal guardrails', () => {
  const candAppsSrc = fs.readFileSync(path.join(ROOT, 'src/pages/candidate/CandidateApplications.jsx'), 'utf8');
  assert.ok(candAppsSrc.includes('applyWithdrawnApplicationUpdate'));
  assert.ok(!candAppsSrc.includes('setApplications(prev => prev.filter(a => a.id !== appId))'));
  assert.ok(candAppsSrc.includes('isTerminalApplicationStatus'));

  const hrCandidatesSrc = fs.readFileSync(path.join(ROOT, 'src/pages/hr/HRCandidates.jsx'), 'utf8');
  assert.ok(hrCandidatesSrc.includes('RECRUITER_PIPELINE_STAGES'));
  assert.ok(hrCandidatesSrc.includes('hr-candidates-reversal-reason'));
  assert.ok(hrCandidatesSrc.includes('confirmReversal'));

  const hrDetailSrc = fs.readFileSync(path.join(ROOT, 'src/pages/hr/HRCandidateDetail.jsx'), 'utf8');
  assert.ok(hrDetailSrc.includes('RECRUITER_PIPELINE_STAGES'));
  assert.ok(hrDetailSrc.includes('hr-candidate-detail-reversal-reason'));
  assert.ok(hrDetailSrc.includes('confirmReversal'));
});
