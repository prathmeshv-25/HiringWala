import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { evaluatePasswordStrength, isValidEmailAddress } from '../src/utils/passwordValidation.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const SRC_ROOT = path.resolve(__dirname, '../src');

function readSrc(relPath) {
  return fs.readFileSync(path.join(SRC_ROOT, relPath), 'utf8');
}

test('Feature 1: Password validation and email utilities align with backend rules', async (t) => {
  await t.test('evaluates password complexity requirements accurately', () => {
    const empty = evaluatePasswordStrength('');
    assert.equal(empty.isValid, false);
    assert.equal(empty.score, 0);

    const weak = evaluatePasswordStrength('abc');
    assert.equal(weak.isValid, false);
    assert.equal(weak.requirements.minLength, false);

    const missingSpecial = evaluatePasswordStrength('StrongPass123');
    assert.equal(missingSpecial.isValid, false);
    assert.equal(missingSpecial.requirements.hasUppercase, true);
    assert.equal(missingSpecial.requirements.hasDigit, true);
    assert.equal(missingSpecial.requirements.hasSpecial, false);

    const strong = evaluatePasswordStrength('Strong@1');
    assert.equal(strong.isValid, true);
    assert.equal(strong.label, 'Strong');

    const veryStrong = evaluatePasswordStrength('VeryStrong@Pass2026!');
    assert.equal(veryStrong.isValid, true);
    assert.equal(veryStrong.score, 5);
    assert.equal(veryStrong.label, 'Very Strong');
  });

  await t.test('validates email formatting cleanly', () => {
    assert.equal(isValidEmailAddress('candidate@example.com'), true);
    assert.equal(isValidEmailAddress('  hr.user@company.co.in '), true);
    assert.equal(isValidEmailAddress(''), false);
    assert.equal(isValidEmailAddress('not-an-email'), false);
    assert.equal(isValidEmailAddress('user@localhost'), false);
  });
});

test('Feature 1: Forgot & Reset password routes, login links, and recovery pages are wired securely', () => {
  const appSource = readSrc('App.jsx');
  const candidateLogin = readSrc('pages/CandidateLogin.jsx');
  const hrLogin = readSrc('pages/HRLogin.jsx');
  const forgotPage = readSrc('pages/auth/ForgotPassword.jsx');
  const resetPage = readSrc('pages/auth/ResetPassword.jsx');

  assert.match(appSource, /path="\/candidate\/forgot-password"/);
  assert.match(appSource, /path="\/hr\/forgot-password"/);
  assert.match(appSource, /path="\/candidate\/reset-password"/);
  assert.match(appSource, /path="\/hr\/reset-password"/);
  assert.match(appSource, /path="\/reset-password"/);

  assert.match(candidateLogin, /to="\/candidate\/forgot-password"/);
  assert.match(hrLogin, /to="\/hr\/forgot-password"/);

  assert.match(forgotPage, /\/api\/auth\/forgot-password/);
  assert.match(forgotPage, /Zero account enumeration protection/);

  assert.match(resetPage, /\/api\/auth\/reset-password\/validate/);
  assert.match(resetPage, /\/api\/auth\/reset-password/);
  assert.match(resetPage, /evaluatePasswordStrength/);
});

test('Feature 2 & 3 & 4: Account security, notification preferences, and AI consent modules are integrated across portals', () => {
  const appSource = readSrc('App.jsx');
  const candidateNav = readSrc('components/layout/CandidateNav.jsx');
  const candidateSettings = readSrc('pages/candidate/CandidateSettings.jsx');
  const hrSettings = readSrc('pages/hr/HRSettings.jsx');
  const accountSec = readSrc('components/settings/AccountSecuritySection.jsx');
  const notifPrefs = readSrc('components/settings/NotificationPreferencesSection.jsx');
  const aiConsent = readSrc('components/settings/CandidateAIConsentSection.jsx');
  const candidateProfile = readSrc('pages/candidate/CandidateProfile.jsx');

  assert.match(appSource, /<Route path="settings"\s+element=\{<CandidateSettings \/>\}/);
  assert.match(candidateNav, /href:\s*'\/candidate\/settings'/);
  assert.match(candidateNav, /to="\/candidate\/settings"/);
  assert.match(candidateProfile, /to="\/candidate\/settings"/);

  assert.match(candidateSettings, /AccountSecuritySection/);
  assert.match(candidateSettings, /NotificationPreferencesSection/);
  assert.match(candidateSettings, /CandidateAIConsentSection/);

  assert.match(hrSettings, /setActiveTab\('notifications'\)/);
  assert.match(hrSettings, /setActiveTab\('security'\)/);
  assert.match(hrSettings, /<NotificationPreferencesSection\s*\/>/);
  assert.match(hrSettings, /<AccountSecuritySection\s+portal="hr"\s*\/>/);

  assert.match(accountSec, /\/api\/auth\/change-password/);
  assert.match(accountSec, /\/api\/auth\/sessions/);
  assert.match(accountSec, /\/api\/auth\/sessions\/revoke-others/);
  assert.match(accountSec, /ConfirmDialog/);

  assert.match(notifPrefs, /role="switch"/);
  assert.match(notifPrefs, /\/api\/notifications\/preferences/);
  assert.match(notifPrefs, /\/api\/notifications\/preferences\/reset/);
  assert.match(notifPrefs, /channelsSupported\.email/);

  // Feature 4: Non-preselected explicit opt-in & withdrawal confirmation modal
  assert.match(aiConsent, /useState\(false\);\s*$/m);
  assert.match(aiConsent, /const \[explicitAgreed, setExplicitAgreed\] = useState\(false\)/);
  assert.match(aiConsent, /\/api\/candidate\/consent\/withdraw/);
  assert.match(aiConsent, /<ConfirmDialog/);
});

test('Feature 5: Draft job workflow UI, publish validation, unsaved-change warnings, and preview/delete modals', () => {
  const hrJobs = readSrc('pages/hr/HRJobs.jsx');
  const jobForm = readSrc('components/jobs/JobForm.jsx');
  const jobTable = readSrc('components/jobs/JobTable.jsx');
  const hrCreateJob = readSrc('pages/hr/HRCreateJob.jsx');

  assert.match(hrJobs, /Drafts/);
  assert.match(hrJobs, /\/api\/jobs\/\$\{[^}]+\}\/publish/);
  assert.match(hrJobs, /ConfirmDialog/);
  assert.match(hrJobs, /Modal/);

  assert.match(jobForm, /Save as Draft/);
  assert.match(jobForm, /beforeunload/);
  assert.match(jobForm, /ConfirmDialog/);
  assert.match(jobForm, /isDraftRecord/);
  assert.match(jobForm, /targetStatus === 'Draft'/);

  assert.match(jobTable, /Publish/);
  assert.match(jobTable, /Preview/);
  assert.match(hrCreateJob, /updatedAt/);
});

test('Feature 6 & 7: Shared accessible modals & confirmation dialogs replace window.confirm/alert and custom overlays', () => {
  const modalSource = readSrc('components/ui/Modal.jsx');
  const confirmSource = readSrc('components/ui/ConfirmDialog.jsx');
  const offersSource = readSrc('pages/candidate/CandidateOffers.jsx');
  const appsSource = readSrc('pages/candidate/CandidateApplications.jsx');
  const profileSource = readSrc('pages/candidate/CandidateProfile.jsx');
  const hrSettingsSource = readSrc('pages/hr/HRSettings.jsx');
  const hrOffersSource = readSrc('pages/hr/HROffers.jsx');
  const hrJobsSource = readSrc('pages/hr/HRJobs.jsx');

  assert.match(modalSource, /role="dialog"/);
  assert.match(modalSource, /aria-modal="true"/);
  assert.match(modalSource, /aria-labelledby/);
  assert.match(modalSource, /aria-describedby/);
  assert.match(modalSource, /aria-busy=\{loading/);

  assert.match(confirmSource, /import Modal from '\.\/Modal'/);
  assert.match(confirmSource, /role="alert"/);
  assert.match(confirmSource, /loading=\{loading\}/);

  for (const [name, src] of [
    ['CandidateOffers.jsx', offersSource],
    ['CandidateApplications.jsx', appsSource],
    ['HRSettings.jsx', hrSettingsSource],
    ['HROffers.jsx', hrOffersSource],
    ['HRJobs.jsx', hrJobsSource],
  ]) {
    assert.equal(src.includes('window.confirm('), false, `${name} still calls window.confirm`);
  }

  assert.match(offersSource, /ConfirmDialog/);
  assert.match(offersSource, /offer-decline-reason/);
  assert.match(appsSource, /ConfirmDialog/);

  // No raw fixed inset-0 dialog overlays remain in CandidateProfile.jsx or HRSettings.jsx
  assert.equal(profileSource.includes('fixed inset-0'), false, 'CandidateProfile.jsx still uses raw fixed inset-0 overlay');
  assert.equal(hrSettingsSource.includes('fixed inset-0'), false, 'HRSettings.jsx still uses raw fixed inset-0 overlay');
});
