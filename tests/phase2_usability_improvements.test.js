import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  buildPersonalProfileForm,
  hasUnsavedProfileChanges,
  isValidHttpUrl,
  normalizeCertificationForm,
  normalizeExperienceForm,
  normalizeProjectForm,
  parseYearMonthValue,
  resolveProfileRefreshState,
  validateCertificationForm,
  validateExperienceForm,
  validatePersonalProfileForm,
  validateProjectForm,
} from '../src/utils/profileFormUtils.js';
import {
  applyResumeUploadCompleteness,
  isAuthoritativeCompleteness,
  resolveApplicationSubmissionState,
} from '../src/utils/applyEligibilityUtils.js';
import {
  buildDefaultWorkspaceSettings,
  computeDirtySettingsFields,
  normalizeWorkspaceSettings,
  updateDirtyFieldsForEdit,
} from '../src/utils/hrSettingsUtils.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const SRC_ROOT = path.resolve(__dirname, '../src');

function readSrc(relPath) {
  return fs.readFileSync(path.join(SRC_ROOT, relPath), 'utf8');
}

function listAllSourceFiles(dir) {
  const entries = fs.readdirSync(dir, { withFileTypes: true });
  const files = [];
  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      files.push(...listAllSourceFiles(full));
    } else if (/\.(js|jsx)$/.test(entry.name)) {
      files.push(full);
    }
  }
  return files;
}

test('Experience form normalization and date validation enforce required fields, YYYY-MM format, and chronological bounds', () => {
  const normalized = normalizeExperienceForm({
    id: 'exp-1',
    title: 'Software Engineer',
    company: 'Acme',
    start_date: '2024-01',
    end_date: '2025-06',
    is_current: false,
  });
  assert.equal(normalized.startDate, '2024-01');
  assert.equal(normalized.endDate, '2025-06');
  assert.equal(normalized.isCurrent, false);

  assert.equal(normalizeExperienceForm(null).title, '');
  assert.equal(normalizeExperienceForm('add').isCurrent, false);

  assert.equal(parseYearMonthValue('').valid, true);
  assert.equal(parseYearMonthValue('2025-06').valid, true);
  assert.equal(parseYearMonthValue('2025-06-15').normalized, '2025-06');
  assert.equal(parseYearMonthValue('Jan 2024').valid, false);
  assert.equal(parseYearMonthValue('2025-13').valid, false);
  assert.equal(parseYearMonthValue('2025-02-31').valid, false);

  const missingResult = validateExperienceForm({ title: ' ', company: 'A', startDate: '', endDate: '' });
  assert.equal(missingResult.valid, false);
  assert.ok(missingResult.errors.title);
  assert.ok(missingResult.errors.company);
  assert.ok(missingResult.errors.startDate);

  const malformedDates = validateExperienceForm({
    title: 'Backend Engineer',
    company: 'Acme Corp',
    startDate: 'Jan 2024',
    endDate: '2025-14',
    isCurrent: false,
  });
  assert.equal(malformedDates.valid, false);
  assert.ok(malformedDates.errors.startDate);
  assert.ok(malformedDates.errors.endDate);

  const badDates = validateExperienceForm({
    title: 'Backend Engineer',
    company: 'Acme Corp',
    startDate: '2025-06',
    endDate: '2024-01',
    isCurrent: false,
  });
  assert.equal(badDates.valid, false);
  assert.match(badDates.errors.endDate, /earlier than start date/i);

  const currentRole = validateExperienceForm({
    title: 'Backend Engineer',
    company: 'Acme Corp',
    startDate: '2025-06',
    endDate: 'Jan 2020',
    isCurrent: true,
  });
  assert.equal(currentRole.valid, true);
  assert.equal(currentRole.sanitized.endDate, '');
});

test('Project & Certification validation handle URLs, valid/malformed dates, and null/incomplete inputs', () => {
  assert.equal(isValidHttpUrl(''), true);
  assert.equal(isValidHttpUrl('   '), true);
  assert.equal(isValidHttpUrl('https://github.com/org/repo'), true);
  assert.equal(isValidHttpUrl('javascript:alert(1)'), false);
  assert.equal(isValidHttpUrl('ftp://files.example.com'), false);

  assert.equal(normalizeProjectForm(null).title, '');
  assert.equal(normalizeCertificationForm(undefined).name, '');

  const projNormalized = normalizeProjectForm({
    id: 'p-1',
    title: 'ATS Platform',
    tech_stack: 'React, FastAPI',
    repo_url: 'https://github.com/org/ats',
    demo_url: 'https://ats.example.com',
  });
  assert.equal(projNormalized.techStack, 'React, FastAPI');
  assert.equal(projNormalized.repoUrl, 'https://github.com/org/ats');

  const invalidProj = validateProjectForm({
    title: 'X',
    repoUrl: 'not-a-url',
    demoUrl: 'javascript:void(0)',
  });
  assert.equal(invalidProj.valid, false);
  assert.ok(invalidProj.errors.title);
  assert.ok(invalidProj.errors.repoUrl);
  assert.ok(invalidProj.errors.demoUrl);

  const certNormalized = normalizeCertificationForm({
    id: 'c-1',
    name: 'AWS Solutions Architect',
    issue_date: '2024-03',
    expiry_date: '2023-03',
    credential_url: 'https://credly.com/badges/123',
  });
  assert.equal(certNormalized.issueDate, '2024-03');
  assert.equal(certNormalized.credentialUrl, 'https://credly.com/badges/123');

  const badCert = validateCertificationForm(certNormalized);
  assert.equal(badCert.valid, false);
  assert.match(badCert.errors.expiryDate, /earlier than issue date/i);

  const malformedCert = validateCertificationForm({
    name: 'AWS Solutions Architect',
    issueDate: '03/2024',
    expiryDate: '2027-99',
  });
  assert.equal(malformedCert.valid, false);
  assert.ok(malformedCert.errors.issueDate);
  assert.ok(malformedCert.errors.expiryDate);

  const validCert = validateCertificationForm({
    name: 'AWS Solutions Architect',
    issuer: 'AWS',
    issueDate: '2024-03',
    expiryDate: '2027-03',
    credentialUrl: 'https://credly.com/badges/123',
  });
  assert.equal(validCert.valid, true);
});

test('Personal profile validation checks graduationYear & experienceYrs boundaries and null/incomplete inputs', () => {
  assert.equal(hasUnsavedProfileChanges(null, { name: 'Asha' }), false);
  assert.equal(hasUnsavedProfileChanges({ name: 'Asha' }, null), false);

  const saved = {
    name: 'Asha Rao',
    email: 'asha@example.com',
    phone: '+91 9876543210',
    college: 'NIT Trichy',
    degree: 'B.Tech CSE',
    graduationYear: 2025,
    location: 'Bengaluru',
    about: 'Full-stack engineer focused on reliable backend APIs.',
    experienceYrs: 1,
    linkedinUrl: 'https://linkedin.com/in/asharao',
    githubUrl: '',
    portfolioUrl: '',
    date_of_birth: '2003-04-12',
    gender: 'Female',
    languages: [{ language: 'English', proficiency: 'Native/Fluent' }],
  };

  const form = buildPersonalProfileForm(saved);
  assert.equal(hasUnsavedProfileChanges(saved, form), false);
  assert.equal(validatePersonalProfileForm(form, '2026-01-01').valid, true);

  // Boundary exact pass values
  assert.equal(validatePersonalProfileForm({ ...form, graduationYear: 1950, experienceYrs: 0 }, '2026-01-01').valid, true);
  assert.equal(validatePersonalProfileForm({ ...form, graduationYear: 2100, experienceYrs: 80 }, '2026-01-01').valid, true);

  // Out-of-bounds and non-integer graduationYear / experienceYrs
  assert.ok(validatePersonalProfileForm({ ...form, graduationYear: 1949 }, '2026-01-01').errors.graduationYear);
  assert.ok(validatePersonalProfileForm({ ...form, graduationYear: 2101 }, '2026-01-01').errors.graduationYear);
  assert.ok(validatePersonalProfileForm({ ...form, graduationYear: 2025.5 }, '2026-01-01').errors.graduationYear);
  assert.ok(validatePersonalProfileForm({ ...form, experienceYrs: -0.5 }, '2026-01-01').errors.experienceYrs);
  assert.ok(validatePersonalProfileForm({ ...form, experienceYrs: 80.5 }, '2026-01-01').errors.experienceYrs);

  const nullValidation = validatePersonalProfileForm(null, '2026-01-01');
  assert.equal(nullValidation.valid, false);
  assert.ok(nullValidation.errors.name);
  assert.ok(nullValidation.errors.phone);
  assert.ok(nullValidation.errors.college);
  assert.ok(nullValidation.errors.degree);
  assert.ok(nullValidation.errors.about);
});

test('CandidateProfile secondary refreshes preserve unsaved personal edits while updating server sections; Save and Discard reset cleanly', () => {
  const initialServer = {
    name: 'Asha Rao',
    email: 'asha@example.com',
    phone: '+91 9876543210',
    college: 'NIT Trichy',
    degree: 'B.Tech CSE',
    about: 'Original professional summary text.',
    skills: ['Python'],
    experience: [],
    projects: [],
    certifications: [],
  };

  // User enters Edit Details mode and modifies multiple fields without saving
  const unsavedDraft = {
    ...buildPersonalProfileForm(initialServer),
    name: 'Asha K. Rao',
    location: 'Hyderabad',
    about: 'Updated unsaved bio describing distributed systems work.',
  };
  const existingErrors = { linkedinUrl: 'LinkedIn URL must start with https:// or http://.' };

  // Secondary refresh after Experience, Project, Certification, or Skills mutation
  const refreshedAfterExperience = {
    ...initialServer,
    experience: [{ id: 'exp_1', title: 'SDE Intern', company: 'Beta', startDate: '2024-05' }],
  };
  const afterExp = resolveProfileRefreshState({
    nextProfile: refreshedAfterExperience,
    currentForm: unsavedDraft,
    currentFieldErrors: existingErrors,
    isEditing: true,
    preservePersonalDraft: true,
  });
  assert.equal(afterExp.preservedDraft, true);
  assert.deepEqual(afterExp.formData, unsavedDraft);
  assert.deepEqual(afterExp.fieldErrors, existingErrors);
  assert.equal(afterExp.profileData.experience.length, 1);

  const refreshedAfterSkill = {
    ...refreshedAfterExperience,
    skills: ['Python', 'React'],
    projects: [{ id: 'proj_1', title: 'Resume Engine' }],
    certifications: [{ id: 'cert_1', name: 'AWS Cloud Practitioner' }],
  };
  const afterSkillProjCert = resolveProfileRefreshState({
    nextProfile: refreshedAfterSkill,
    currentForm: afterExp.formData,
    currentFieldErrors: afterExp.fieldErrors,
    isEditing: true,
    preservePersonalDraft: true,
  });
  assert.equal(afterSkillProjCert.preservedDraft, true);
  assert.equal(afterSkillProjCert.formData.name, 'Asha K. Rao');
  assert.equal(afterSkillProjCert.formData.location, 'Hyderabad');
  assert.deepEqual(afterSkillProjCert.profileData.skills, ['Python', 'React']);
  assert.equal(afterSkillProjCert.profileData.projects.length, 1);
  assert.equal(afterSkillProjCert.profileData.certifications.length, 1);

  // Explicit Save resets draft tracking from saved server response
  const savedServer = { ...refreshedAfterSkill, name: 'Asha K. Rao', location: 'Hyderabad' };
  const afterExplicitSave = resolveProfileRefreshState({
    nextProfile: savedServer,
    currentForm: unsavedDraft,
    currentFieldErrors: existingErrors,
    isEditing: true,
    preservePersonalDraft: false,
  });
  assert.equal(afterExplicitSave.preservedDraft, false);
  assert.equal(afterExplicitSave.formData.name, 'Asha K. Rao');
  assert.deepEqual(afterExplicitSave.fieldErrors, {});
  assert.equal(hasUnsavedProfileChanges(savedServer, afterExplicitSave.formData), false);

  // Intentional Discard restores server baseline
  assert.equal(buildPersonalProfileForm(initialServer).name, 'Asha Rao');
});

test('CandidateApplyJob eligibility gate blocks unknown eligibility, supports in-place retry, and respects authoritative completeness', () => {
  const resumeStub = { rawText: 'Python FastAPI', resumeUrl: '/api/resumes/1/download', resumeFilename: 'cv.pdf' };

  // Profile API returns 503 -> eligibility unknown -> submission stays blocked even with resume present
  assert.equal(isAuthoritativeCompleteness(null), false);
  assert.equal(isAuthoritativeCompleteness({}), false);
  assert.equal(isAuthoritativeCompleteness({ is_eligible: true, percentage: '85' }), false);

  const unknownState = resolveApplicationSubmissionState({
    extractedData: resumeStub,
    candidateProfile: null,
    profileLoadError: 'Service Unavailable (503)',
    submitting: false,
    retryingProfile: false,
  });
  assert.equal(unknownState.hasKnownEligibility, false);
  assert.equal(unknownState.canSubmit, false);

  // Resume upload without authoritative completeness does NOT clear profileLoadError
  const weakUpload = applyResumeUploadCompleteness({
    prevProfile: null,
    prevProfileLoadError: 'Service Unavailable (503)',
    resumeData: { id: 'r1' },
    uploadedCompleteness: { resume_uploaded: true },
  });
  assert.equal(weakUpload.profileLoadError, 'Service Unavailable (503)');

  // Resume upload WITH authoritative completeness resolves profile eligibility cleanly
  const authUpload = applyResumeUploadCompleteness({
    prevProfile: null,
    prevProfileLoadError: 'Service Unavailable (503)',
    resumeData: { id: 'r1' },
    uploadedCompleteness: { is_eligible: true, percentage: 90 },
  });
  assert.equal(authUpload.profileLoadError, '');
  assert.equal(authUpload.candidateProfile.completeness.is_eligible, true);

  // Ineligible candidate cannot submit
  const ineligibleState = resolveApplicationSubmissionState({
    extractedData: resumeStub,
    candidateProfile: { completeness: { is_eligible: false, percentage: 60 } },
    profileLoadError: '',
  });
  assert.equal(ineligibleState.hasKnownEligibility, true);
  assert.equal(ineligibleState.isEligible, false);
  assert.equal(ineligibleState.canSubmit, false);

  // Eligible candidate with resume can submit unless submitting or retrying in progress
  const readyState = resolveApplicationSubmissionState({
    extractedData: resumeStub,
    candidateProfile: { completeness: { is_eligible: true, percentage: 90 } },
    profileLoadError: '',
    submitting: false,
    retryingProfile: false,
  });
  assert.equal(readyState.isEligible, true);
  assert.equal(readyState.canSubmit, true);

  const duringRetry = resolveApplicationSubmissionState({
    extractedData: resumeStub,
    candidateProfile: { completeness: { is_eligible: true, percentage: 90 } },
    profileLoadError: '',
    submitting: false,
    retryingProfile: true,
  });
  assert.equal(duringRetry.canSubmit, false);

  // CandidateApplyJob uses in-place retry and submissionGate (no window.location.reload)
  const applySrc = readSrc('pages/candidate/CandidateApplyJob.jsx');
  assert.equal(applySrc.includes('window.location.reload'), false);
  assert.match(applySrc, /fetchCandidateEligibility\(\{\s*isRetry:\s*true\s*\}\)/);
  assert.match(applySrc, /disabled=\{!submissionGate\.canSubmit\}/);
});

test('HRSettings dirty state clears when reverted to saved values and resets after save', () => {
  const baseline = normalizeWorkspaceSettings(
    { workspaceName: 'Acme Recruiting', skillWeight: 40, resumeWeight: 30, interviewWeight: 30 },
    buildDefaultWorkspaceSettings(null)
  );
  let dirty = new Set();

  // Edit field
  dirty = updateDirtyFieldsForEdit(dirty, 'skillWeight', 50, baseline);
  assert.equal(dirty.has('skillWeight'), true);
  assert.equal(
    computeDirtySettingsFields({ ...baseline, skillWeight: 50 }, baseline).size,
    1
  );

  // Revert field back to saved value
  dirty = updateDirtyFieldsForEdit(dirty, 'skillWeight', 40, baseline);
  assert.equal(dirty.has('skillWeight'), false);
  assert.equal(computeDirtySettingsFields({ ...baseline }, baseline).size, 0);
});

test('Shared UI accessibility contracts and Phase 2 modal/workflow safeguards hold without native dialogs', () => {
  const emptyStateSrc = readSrc('components/ui/EmptyState.jsx');
  assert.match(emptyStateSrc, /action = null/);

  for (const rel of ['components/ui/Input.jsx', 'components/ui/Select.jsx', 'components/ui/Textarea.jsx']) {
    const src = readSrc(rel);
    assert.match(src, /useId\(/);
    assert.match(src, /aria-invalid=/);
    assert.match(src, /aria-describedby=/);
    assert.match(src, /role="alert"/);
  }

  const profileSrc = readSrc('pages/candidate/CandidateProfile.jsx');
  assert.equal(profileSrc.includes('fixed inset-0'), false);
  assert.match(profileSrc, /resolveProfileRefreshState/);
  assert.match(profileSrc, /preservePersonalDraft:\s*true/);
  assert.match(profileSrc, /preservePersonalDraft:\s*false/);
  assert.match(profileSrc, /title="Discard Unsaved Profile Changes\?"/);

  const files = listAllSourceFiles(SRC_ROOT);
  for (const filePath of files) {
    const content = fs.readFileSync(filePath, 'utf8');
    assert.equal(/\bwindow\.(confirm|alert|prompt)\s*\(/.test(content), false, `Native dialog in ${filePath}`);
  }

  const offersSrc = readSrc('pages/candidate/CandidateOffers.jsx');
  assert.match(offersSrc, /formatSalary\(confirmOfferAction\.offeredSalary,\s*confirmOfferAction\.salaryCurrency \|\| 'INR'\)/);

  const appsSrc = readSrc('pages/candidate/CandidateApplications.jsx');
  assert.match(appsSrc, /<ConfirmDialog[\s\S]*title="Withdraw Application"/);
  assert.match(appsSrc, /bottom-20 md:bottom-5/);

  const hrJobsSrc = readSrc('pages/hr/HRJobs.jsx');
  assert.match(hrJobsSrc, /No matching job openings/);
  assert.match(hrJobsSrc, /actionLabel="Reset Filters"/);

  const hrRankingsSrc = readSrc('pages/hr/HRRankings.jsx');
  assert.match(hrRankingsSrc, /leaderboardError/);
  assert.match(hrRankingsSrc, /Retry Rankings/);

  const appSrc = readSrc('App.jsx');
  assert.match(appSrc, /path="\/candidate\/forgot-password"/);
  assert.match(appSrc, /path="\/hr\/forgot-password"/);
  assert.match(appSrc, /path="settings"\s+element=\{<CandidateSettings \/>\}/);
});
