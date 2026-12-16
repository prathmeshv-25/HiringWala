import test, { describe } from 'node:test';
import assert from 'node:assert/strict';
import { extractCandidateMoreDetails } from '../src/utils/candidateDetails.js';

describe('Candidate "More" Section — Redesign & Acceptance Tests', () => {

  const baseCandidate = {
    id: 'app-candidate-1',
    applicationId: 'app-candidate-1',
    candidate_name: 'Avery Candidate',
    candidateEmail: 'avery.candidate@example.com',
    skill_match_score: 96.0,
    skills: ['React', 'Node.js', 'JavaScript', 'Html', 'Css', 'Express', 'Git', 'GitHub', 'Java', 'MongoDB', 'MySQL', 'Python', 'Tailwind CSS'],
    skillResults: [
      { skill: 'React', matchType: 'matched', matchScore: 100, evidence: 'Explicitly verified skill React!' },
      { skill: 'Node.js', matchType: 'matched', matchScore: 100, evidence: 'Explicitly verified skill Node.js!' },
      { skill: 'JavaScript', matchType: 'matched', matchScore: 100, evidence: 'Explicitly verified skill JavaScript!' },
      { skill: 'Html', matchType: 'matched', matchScore: 90, evidence: 'Found Html mentioned in resume body.' },
      { skill: 'Css', matchType: 'matched', matchScore: 90, evidence: 'Found Css mentioned in resume body.' },
    ],
    strengths: [
      'Strong verified alignment on core skills: React, Node.js, JavaScript, Html, Css.',
      'Candidate has 4.0 years experience, exceeding the required 2.0 years by +2.0 yrs.',
      'Candidate education (Bachelor’s Degree) meets or exceeds role requirement.',
    ],
    gaps: ['Candidate satisfies all primary criteria without material gaps.'],
    links: {
      linkedin: 'https://linkedin.com/in/avery-candidate-example',
      github: 'https://github.com/avery-candidate-example',
      portfolio: 'https://avery-candidate.example.com',
    },
    // Application details submitted by candidate
    expectedCtc: '₹14,00,000 PA',
    noticePeriod: '15 Days / Immediate',
    coverLetter: 'I am excited to apply for this engineering position. With my extensive hands-on experience in full-stack JavaScript architectures, I look forward to contributing immediately to your engineering roadmap.',
  };

  // ── 1. PROFESSIONAL SUMMARY IS REMOVED ────────────────────────
  test('1. Professional Summary is excluded from candidate more details', () => {
    const details = extractCandidateMoreDetails(baseCandidate);
    assert.equal(details.hasProfessionalSummary, false);
    assert.equal(details.summary, undefined);
  });

  // ── 2. JOB-MATCH INSIGHTS & REQUIREMENT CARDS ARE REMOVED ────
  test('2. Job-Match Insights requirement cards are excluded from more details', () => {
    const details = extractCandidateMoreDetails(baseCandidate);
    assert.equal(details.hasJobMatchRequirementCards, false);
    assert.equal(details.jobMatchInsights, undefined);
  });

  // ── 3. KEY MATCH STRENGTHS ARE PRESERVED ──────────────────────
  test('3. Key Match Strengths are preserved with evidence-based items', () => {
    const details = extractCandidateMoreDetails(baseCandidate);
    assert.equal(details.strengths.length, 3);
    assert.ok(details.strengths[0].includes('Strong verified alignment on core skills'));
    assert.ok(details.strengths[1].includes('Candidate has 4.0 years experience'));
    assert.ok(details.strengths[2].includes('Candidate education (Bachelor’s Degree)'));
  });

  // ── 4. IDENTIFIED SKILL GAPS / MISSING ARE PRESERVED ─────────
  test('4. Identified Skill Gaps / Missing are preserved with accurate gap analysis', () => {
    const candidateWithGaps = {
      ...baseCandidate,
      skillResults: [
        { skill: 'React', matchType: 'matched', matchScore: 100 },
        { skill: 'Docker', matchType: 'missing', explanation: 'Candidate lacks hands-on containerization experience.' },
      ],
      gaps: ['Candidate has 1.0 years experience, below the required 3.0 years.'],
    };

    const details = extractCandidateMoreDetails(candidateWithGaps);
    assert.equal(details.missingSkills.length, 1);
    assert.equal(details.missingSkills[0].skill, 'Docker');
    assert.equal(details.missingSkills[0].explanation, 'Candidate lacks hands-on containerization experience.');
    assert.equal(details.gaps.length, 1);
    assert.equal(details.gaps[0], 'Candidate has 1.0 years experience, below the required 3.0 years.');
    assert.equal(details.totalGapsCount, 2);
  });

  // ── 5. ADDITIONAL SKILLS SECTION IS INTACT ────────────────────
  test('5. Entire Additional Skills section is intact with deduplicated tags and reference links', () => {
    const details = extractCandidateMoreDetails(baseCandidate);

    // Primary skills: React, Node.js, JavaScript, Html, Css (5)
    // Total candidate skills: 13
    // Deduplicated additional skills should have 8 skills
    assert.equal(details.additionalSkills.length, 8);
    assert.ok(details.additionalSkills.includes('Express'));
    assert.ok(details.additionalSkills.includes('MongoDB'));
    assert.ok(details.additionalSkills.includes('Python'));
    assert.ok(!details.additionalSkills.includes('React'), 'React was primary and should be deduplicated');

    // Reference links
    assert.equal(details.links.linkedin, 'https://linkedin.com/in/avery-candidate-example');
    assert.equal(details.links.github, 'https://github.com/avery-candidate-example');
    assert.equal(details.links.portfolio, 'https://avery-candidate.example.com');
    assert.equal(details.candidateEmail, 'avery.candidate@example.com');
  });

  // ── 6. APPLICATION DETAILS RENDER WHEN AVAILABLE ──────────────
  test('6. Application Details are active when supported fields are filled', () => {
    const details = extractCandidateMoreDetails(baseCandidate);
    const appDetails = details.applicationDetails;

    assert.equal(appDetails.hasApplicationDetails, true);
    assert.equal(appDetails.hasExpectedCtc, true);
    assert.equal(appDetails.expectedCtc, '₹14,00,000 PA');
    assert.equal(appDetails.hasNoticePeriod, true);
    assert.equal(appDetails.noticePeriod, '15 Days / Immediate');
    assert.equal(appDetails.hasCoverLetter, true);
    assert.ok(appDetails.coverLetter.includes('full-stack JavaScript architectures'));
  });

  // ── 7. EMPTY APPLICATION FIELDS ARE HIDDEN INDIVIDUALLY ──────
  test('7. Empty application fields are hidden individually without placeholder text', () => {
    const candidateOnlyCtc = {
      ...baseCandidate,
      expectedCtc: '₹12,00,000 PA',
      noticePeriod: '',       // empty
      coverLetter: null,      // null
    };

    const details = extractCandidateMoreDetails(candidateOnlyCtc);
    const appDetails = details.applicationDetails;

    assert.equal(appDetails.hasApplicationDetails, true);
    assert.equal(appDetails.hasExpectedCtc, true);
    assert.equal(appDetails.expectedCtc, '₹12,00,000 PA');
    assert.equal(appDetails.hasNoticePeriod, false);
    assert.equal(appDetails.noticePeriod, '');
    assert.equal(appDetails.hasCoverLetter, false);
    assert.equal(appDetails.coverLetter, '');
  });

  test('7b. Candidate with only Cover Letter displays only Cover Letter in Application Details', () => {
    const candidateOnlyCoverLetter = {
      ...baseCandidate,
      expectedCtc: '',
      noticePeriod: '   ',
      coverLetter: 'I have 5 years experience with Node.js and distributed databases.',
    };

    const details = extractCandidateMoreDetails(candidateOnlyCoverLetter);
    const appDetails = details.applicationDetails;

    assert.equal(appDetails.hasApplicationDetails, true);
    assert.equal(appDetails.hasExpectedCtc, false);
    assert.equal(appDetails.hasNoticePeriod, false);
    assert.equal(appDetails.hasCoverLetter, true);
    assert.equal(appDetails.coverLetter, 'I have 5 years experience with Node.js and distributed databases.');
  });

  // ── 8. APPLICATION DETAILS HIDDEN WHEN ALL FIELDS EMPTY ───────
  test('8. Application Details section is completely hidden when all supported fields are empty', () => {
    const candidateNoAppDetails = {
      ...baseCandidate,
      expectedCtc: '',
      expected_ctc: null,
      noticePeriod: null,
      notice_period: '   ',
      coverLetter: '',
      cover_letter: null,
    };

    const details = extractCandidateMoreDetails(candidateNoAppDetails);
    assert.equal(details.applicationDetails.hasApplicationDetails, false);
    assert.equal(details.applicationDetails.hasExpectedCtc, false);
    assert.equal(details.applicationDetails.hasNoticePeriod, false);
    assert.equal(details.applicationDetails.hasCoverLetter, false);
  });

  // ── 9. NO DATA LEAKAGE ACROSS APPLICATION RECORDS ───────────
  test('9. Details from one job application never appear under another application', () => {
    const appA = {
      ...baseCandidate,
      id: 'app-job-1',
      candidate_name: 'Avery Candidate',
      expectedCtc: '₹14,00,000 PA',
      coverLetter: 'Cover letter for Job 1.',
    };

    const appB = {
      ...baseCandidate,
      id: 'app-job-2',
      candidate_name: 'Avery Candidate',
      expectedCtc: '₹22,00,000 PA',
      coverLetter: 'Cover letter for Job 2.',
    };

    const detailsA = extractCandidateMoreDetails(appA);
    const detailsB = extractCandidateMoreDetails(appB);

    assert.equal(detailsA.applicationDetails.expectedCtc, '₹14,00,000 PA');
    assert.equal(detailsA.applicationDetails.coverLetter, 'Cover letter for Job 1.');

    assert.equal(detailsB.applicationDetails.expectedCtc, '₹22,00,000 PA');
    assert.equal(detailsB.applicationDetails.coverLetter, 'Cover letter for Job 2.');
  });

  // ── 10. SUPPORTS BOTH CAMELCASE AND SNAKE_CASE BACKEND ATTRIBUTES ──
  test('10. Correctly extracts application details from snake_case backend keys', () => {
    const snakeCaseApp = {
      candidate_name: 'Rahul Sharma',
      expected_ctc: 'INR 18,00,000 PA',
      notice_period: '30 Days',
      cover_letter: 'Backend engineering focus with Python and PostgreSQL.',
    };

    const details = extractCandidateMoreDetails(snakeCaseApp);
    assert.equal(details.applicationDetails.hasApplicationDetails, true);
    assert.equal(details.applicationDetails.expectedCtc, 'INR 18,00,000 PA');
    assert.equal(details.applicationDetails.noticePeriod, '30 Days');
    assert.equal(details.applicationDetails.coverLetter, 'Backend engineering focus with Python and PostgreSQL.');
  });

});
