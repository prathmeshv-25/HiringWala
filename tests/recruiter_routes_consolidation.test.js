import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const rootDir = path.resolve(__dirname, '..');

test('HR Recruiter Routes Consolidation — Architecture & Route Verification', async (t) => {
  const appFile = fs.readFileSync(path.join(rootDir, 'src', 'App.jsx'), 'utf-8');
  const sidebarFile = fs.readFileSync(path.join(rootDir, 'src', 'components', 'layout', 'Sidebar.jsx'), 'utf-8');
  const candidateDetailFile = fs.existsSync(path.join(rootDir, 'src', 'pages', 'hr', 'HRCandidateDetail.jsx'));
  const candidatesFile = fs.readFileSync(path.join(rootDir, 'src', 'pages', 'hr', 'HRCandidates.jsx'), 'utf-8');

  await t.test('1. Sidebar navigation follows clean consolidated HR architecture', () => {
    // Current navigation items:
    // - Dashboard (/hr/dashboard)
    // - Job Management (/hr/jobs)
    // - Applications & Candidates (/hr/candidates)
    // - AI Screening Rankings (/hr/rankings) strictly retained!
    // - Interviews & Evaluations (/hr/interviews)
    // - Final Decision & Offers (/hr/offers)
    // - Recruiter & Company Profile (/hr/profile)
    // - Settings (/hr/settings)
    assert.match(sidebarFile, /name:\s*['"]Dashboard['"].*?href:\s*['"]\/hr\/dashboard['"]/);
    assert.match(sidebarFile, /name:\s*['"]Job Management['"].*?href:\s*['"]\/hr\/jobs['"]/);
    assert.match(sidebarFile, /name:\s*['"]Applications & Candidates['"].*?href:\s*['"]\/hr\/candidates['"]/);
    assert.match(sidebarFile, /name:\s*['"]AI Screening Rankings['"].*?href:\s*['"]\/hr\/rankings['"]/);
    assert.match(sidebarFile, /name:\s*['"]Interviews & Evaluations['"].*?href:\s*['"]\/hr\/interviews['"]/);
    assert.match(sidebarFile, /name:\s*['"]Final Decision & Offers['"].*?href:\s*['"]\/hr\/offers['"]/);
    assert.match(sidebarFile, /name:\s*['"]Recruiter & Company Profile['"].*?href:\s*['"]\/hr\/profile['"]/);
    assert.match(sidebarFile, /name:\s*['"]Settings['"].*?href:\s*['"]\/hr\/settings['"]/);

    // Old standalone placeholder links are not in sidebar navigation
    assert.doesNotMatch(sidebarFile, /href:\s*['"]\/hr\/analytics['"]/);
    assert.doesNotMatch(sidebarFile, /href:\s*['"]\/hr\/resume-processing['"]/);
    assert.doesNotMatch(sidebarFile, /href:\s*['"]\/hr\/ai-matching['"]/);
  });

  await t.test('2. Strictly retains [AI Screening Rankings] tab with AI badge', () => {
    assert.match(sidebarFile, /badge:\s*['"]AI['"]/);
    assert.match(sidebarFile, /AI Screening Rankings/);
  });

  await t.test('3. Obsolete standalone routes provide appropriate redirects in App.jsx', () => {
    // /hr/analytics -> /hr/dashboard
    assert.match(appFile, /path="analytics"\s+element={<Navigate to="\/hr\/dashboard" replace \/>}/);
    // /hr/resume-processing -> /hr/candidates
    assert.match(appFile, /path="resume-processing"\s+element={<Navigate to="\/hr\/candidates" replace \/>}/);
    // /hr/ai-matching -> /hr/rankings
    assert.match(appFile, /path="ai-matching"\s+element={<Navigate to="\/hr\/rankings" replace \/>}/);
  });

  await t.test('4. Dedicated /hr/candidates/:id route is implemented and backed by HRCandidateDetail component', () => {
    assert.equal(candidateDetailFile, true, 'HRCandidateDetail.jsx must exist');
    assert.match(appFile, /import HRCandidateDetail from '\.\/pages\/hr\/HRCandidateDetail';/);
    assert.match(appFile, /path="candidates\/:id"\s+element={<HRCandidateDetail \/>}/);
  });

  await t.test('5. HRCandidates integrates Resume extraction and AI Evaluation tabs', () => {
    // Confirms multi-tab architecture on master-detail
    assert.match(candidatesFile, /id:\s*['"]overview['']/);
    assert.match(candidatesFile, /id:\s*['"]resume['']/);
    assert.match(candidatesFile, /id:\s*['"]ai['']/);
    assert.match(candidatesFile, /id:\s*['"]activity['']/);

    // Confirms 4 KPI cards matching reference image
    assert.match(candidatesFile, /Total Applications/);
    assert.match(candidatesFile, /Shortlisted/);
    assert.match(candidatesFile, /Interviews/);
    assert.match(candidatesFile, /Offers/);
  });

  await t.test('6. SEC-03: HRCandidateDetail uses secure authenticated resume download and contains no JWT query params', () => {
    const detailContent = fs.readFileSync(path.join(rootDir, 'src', 'pages', 'hr', 'HRCandidateDetail.jsx'), 'utf-8');
    assert.doesNotMatch(detailContent, /[?&]token=/, 'Must not pass token in query parameters');
    assert.match(detailContent, /handleDownloadResume/, 'Must implement handleDownloadResume');
    assert.match(detailContent, /Authorization:\s*`Bearer \${token}`/, 'Must attach token in Authorization header');
    assert.match(detailContent, /window\.URL\.revokeObjectURL/, 'Must revoke temporary object URLs');
  });
});
