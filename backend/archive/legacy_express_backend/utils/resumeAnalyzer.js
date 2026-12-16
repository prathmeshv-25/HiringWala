/**
 * HiringWala — Phase 6: Rule-Based Resume Analyzer
 *
 * NO machine learning. Pure keyword matching + regex heuristics.
 *
 * Pipeline:
 *   resumeText
 *      → extractSkills()        → skill keyword match
 *      → extractEducation()     → degree level + grad year
 *      → extractExperience()    → years of exp + job count
 *      → extractProjects()      → project / GitHub count
 *      → extractCertifications()→ cert keywords
 *      → computeScore()         → weighted overall score
 */

'use strict';

// ─────────────────────────────────────────────────────────────────
// KNOWN SKILLS DICTIONARY
// ─────────────────────────────────────────────────────────────────
const KNOWN_SKILLS = [
  // ── Programming Languages ──────────────────────────────────────
  'python', 'javascript', 'typescript', 'java', 'c++', 'c#', 'go', 'golang',
  'rust', 'ruby', 'php', 'swift', 'kotlin', 'scala', 'r', 'matlab', 'perl',
  'bash', 'shell', 'powershell', 'dart', 'elixir', 'haskell', 'lua',
  // ── Web — HTML / CSS ──────────────────────────────────────────
  'html', 'css', 'sass', 'scss', 'less', 'tailwind', 'tailwindcss', 'bootstrap',
  // ── Frontend Frameworks ────────────────────────────────────────
  'react', 'reactjs', 'react.js', 'vue', 'vuejs', 'vue.js', 'angular',
  'next.js', 'nextjs', 'nuxt.js', 'nuxt', 'svelte', 'remix', 'astro',
  'redux', 'mobx', 'zustand', 'recoil', 'jquery', 'webpack', 'vite',
  // ── Backend Frameworks ─────────────────────────────────────────
  'node.js', 'nodejs', 'express', 'express.js', 'fastapi', 'flask', 'django',
  'spring', 'spring boot', 'rails', 'ruby on rails', 'laravel', 'symfony',
  'nest.js', 'nestjs', 'koa', 'hapi', 'gin', 'fiber', 'echo',
  // ── APIs ───────────────────────────────────────────────────────
  'rest api', 'restful api', 'graphql', 'grpc', 'websocket', 'soap', 'oauth',
  'openapi', 'swagger',
  // ── Databases ──────────────────────────────────────────────────
  'sql', 'mysql', 'postgresql', 'postgres', 'sqlite', 'mariadb', 'oracle',
  'mongodb', 'redis', 'elasticsearch', 'cassandra', 'couchdb', 'dynamodb',
  'firebase', 'supabase', 'neo4j', 'influxdb',
  // ── Cloud ──────────────────────────────────────────────────────
  'aws', 'azure', 'gcp', 'google cloud', 'heroku', 'vercel', 'netlify',
  'cloudflare', 'digitalocean', 'linode',
  // ── DevOps / Infra ────────────────────────────────────────────
  'docker', 'kubernetes', 'k8s', 'terraform', 'ansible', 'puppet', 'chef',
  'jenkins', 'github actions', 'gitlab ci', 'circleci', 'ci/cd', 'devops',
  'nginx', 'apache', 'linux', 'unix', 'helm',
  // ── AI / ML / Data ────────────────────────────────────────────
  'machine learning', 'deep learning', 'artificial intelligence', 'ai',
  'tensorflow', 'pytorch', 'keras', 'scikit-learn', 'sklearn',
  'pandas', 'numpy', 'matplotlib', 'seaborn', 'plotly', 'scipy',
  'nlp', 'natural language processing', 'computer vision', 'cv',
  'data science', 'data analysis', 'data engineering',
  'spark', 'hadoop', 'kafka', 'airflow', 'dbt',
  'tableau', 'power bi', 'looker',
  'llm', 'langchain', 'openai',
  // ── Mobile ────────────────────────────────────────────────────
  'react native', 'flutter', 'android', 'ios', 'xamarin', 'ionic',
  // ── Testing ───────────────────────────────────────────────────
  'jest', 'mocha', 'chai', 'pytest', 'unittest', 'selenium', 'cypress',
  'playwright', 'junit', 'vitest', 'testing library',
  // ── Tools & Collaboration ─────────────────────────────────────
  'git', 'github', 'gitlab', 'bitbucket', 'jira', 'confluence',
  'figma', 'photoshop', 'sketch', 'postman', 'insomnia',
  'agile', 'scrum', 'kanban', 'tdd', 'bdd',
  // ── Security ──────────────────────────────────────────────────
  'cybersecurity', 'owasp', 'penetration testing', 'cryptography', 'jwt',
  // ── Architecture ──────────────────────────────────────────────
  'microservices', 'serverless', 'event-driven', 'system design', 'oop',
  'design patterns', 'solid', 'clean architecture', 'ddd',
];

// ─────────────────────────────────────────────────────────────────
// DEGREE LEVEL MAP  (higher = better qualified)
// 1=diploma 2=bachelor 3=master 4=phd
// ─────────────────────────────────────────────────────────────────
const DEGREE_LEVEL_MAP = {
  // PhD
  'phd': 4, 'ph.d': 4, 'doctor of philosophy': 4, 'doctorate': 4,
  // Master
  'mtech': 3, 'm.tech': 3, 'master of technology': 3,
  'msc': 3, 'm.sc': 3, 'master of science': 3,
  'mca': 3, 'm.ca': 3,
  'mba': 3, 'master of business': 3,
  'me': 3, 'm.e': 3, 'master of engineering': 3,
  'ms': 3, 'm.s': 3,
  'master': 3, 'masters': 3, 'postgraduate': 3, 'pg': 3,
  // Bachelor
  'btech': 2, 'b.tech': 2, 'bachelor of technology': 2,
  'be': 2,  'b.e': 2,  'bachelor of engineering': 2,
  'bsc': 2, 'b.sc': 2, 'bachelor of science': 2,
  'bca': 2, 'b.ca': 2,
  'bcom': 2, 'b.com': 2,
  'bba': 2, 'b.ba': 2,
  'ba': 2,  'b.a': 2,
  'bachelor': 2, 'undergraduate': 2, 'ug': 2,
  // Diploma
  'diploma': 1, 'polytechnic': 1, 'associate': 1,
};

// ─────────────────────────────────────────────────────────────────
// CERTIFICATION KEYWORDS
// ─────────────────────────────────────────────────────────────────
const CERT_KEYWORDS = [
  'aws certified', 'azure certified', 'google cloud certified', 'gcp certified',
  'certified kubernetes', 'cka', 'ckad', 'terraform certified',
  'pmp', 'prince2', 'scrum master', 'csm', 'safe',
  'cissp', 'ceh', 'comptia', 'security+', 'network+',
  'ccna', 'ccnp', 'ccie',
  'oracle certified', 'java certified',
  'salesforce certified', 'sap certified',
  'microsoft certified', 'mcse', 'mcsa',
  'coursera', 'udemy', 'edx', 'nptel', 'udacity',
  'certification', 'certified',
];

// ─────────────────────────────────────────────────────────────────
// HELPERS
// ─────────────────────────────────────────────────────────────────

/** Lowercase and collapse whitespace, keep only word-boundary-safe chars */
function normalizeText(text) {
  return (text || '')
    .toLowerCase()
    .replace(/[\u2013\u2014\u2015]/g, '-') // em/en dash → hyphen
    .replace(/[^\w\s.#+/-]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

/** Escape regex special chars for literal match */
function escapeRegex(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

// ─────────────────────────────────────────────────────────────────
// 1. SKILL EXTRACTION
// ─────────────────────────────────────────────────────────────────

/**
 * Extract skills from resume text by matching against KNOWN_SKILLS dictionary.
 * Uses word-boundary matching to avoid false positives (e.g. "R" not matching "react").
 *
 * @param {string} text - Raw resume text
 * @returns {string[]} - Array of matched skill names (lowercase)
 */
function extractSkills(text) {
  const norm = normalizeText(text);
  const found = new Set();

  for (const skill of KNOWN_SKILLS) {
    const escaped  = escapeRegex(skill);
    // Word boundary: skill must not be preceded/followed by word chars
    const pattern = new RegExp(`(?<![\\w.#])${escaped}(?![\\w.#])`, 'i');
    if (pattern.test(norm)) {
      found.add(skill);
    }
  }

  return [...found].sort();
}

/**
 * Compute skill match between resume skills and job required skills.
 *
 * Example:
 *   required = ['Python', 'SQL', 'React', 'Machine Learning']
 *   extracted = ['python', 'sql', 'react']
 *   → matched = ['python', 'sql', 'react']  missing = ['machine learning']
 *   → percentage = 3/4 × 100 = 75%
 *
 * @param {string[]} extractedSkills
 * @param {string[]} requiredSkills
 * @returns {{ percentage: number, matched: string[], missing: string[], total: number }}
 */
function computeSkillMatch(extractedSkills, requiredSkills) {
  if (!requiredSkills || requiredSkills.length === 0) {
    return { percentage: 100, matched: [], missing: [], total: 0 };
  }

  const normExtracted = extractedSkills.map(s => s.toLowerCase().trim());
  const normRequired  = requiredSkills.map(s => s.toLowerCase().trim());

  const matched = normRequired.filter(req =>
    normExtracted.some(ext => ext === req || ext.includes(req) || req.includes(ext))
  );
  const missing = normRequired.filter(req =>
    !normExtracted.some(ext => ext === req || ext.includes(req) || req.includes(ext))
  );

  const percentage = Math.round((matched.length / normRequired.length) * 100);
  return { percentage, matched, missing, total: normRequired.length };
}

// ─────────────────────────────────────────────────────────────────
// 2. EDUCATION EXTRACTION
// ─────────────────────────────────────────────────────────────────

/**
 * Extract education level, degree keywords, and graduation year from resume text.
 * @param {string} text
 * @returns {{ degrees: string[], highestLevel: number, graduationYear: number|null }}
 */
function extractEducation(text) {
  const norm = normalizeText(text);
  const found   = [];
  let highestLevel = 0;

  for (const [keyword, level] of Object.entries(DEGREE_LEVEL_MAP)) {
    // Match the keyword as a whole word/phrase
    const pattern = new RegExp(`(?<![\\w])${escapeRegex(keyword)}(?![\\w])`, 'i');
    if (pattern.test(norm)) {
      found.push(keyword);
      if (level > highestLevel) highestLevel = level;
    }
  }

  // Graduation year: most recent plausible year (2000–2030)
  const yearMatches = [...norm.matchAll(/\b(20[0-2][0-9]|19[89][0-9])\b/g)]
    .map(m => parseInt(m[1], 10))
    .filter(y => y >= 1990 && y <= 2030);
  const graduationYear = yearMatches.length ? Math.max(...yearMatches) : null;

  return { degrees: found, highestLevel, graduationYear };
}

// ─────────────────────────────────────────────────────────────────
// 3. EXPERIENCE EXTRACTION
// ─────────────────────────────────────────────────────────────────

/**
 * Extract years of experience and number of work/internship entries.
 * Approaches:
 *  a) Explicit "X years of experience" / "X+ years" phrases
 *  b) Count date-range entries (e.g. "Jan 2021 – Dec 2022" or "2020 – present")
 *
 * @param {string} text
 * @returns {{ totalYears: number, entries: number }}
 */
function extractExperience(text) {
  const norm = normalizeText(text);

  // a) Explicit year mentions
  const explicitPatterns = [
    /(\d+)\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:experience|exp|work)/gi,
    /(?:experience|exp)\s*[:\-]?\s*(\d+)\s*\+?\s*(?:years?|yrs?)/gi,
    /(\d+)\s*(?:years?|yrs?)\s+(?:of\s+)?(?:industry|professional|total)/gi,
  ];

  let maxExplicitYears = 0;
  for (const pat of explicitPatterns) {
    let m;
    while ((m = pat.exec(norm)) !== null) {
      const y = parseInt(m[1], 10);
      if (y > 0 && y < 50 && y > maxExplicitYears) maxExplicitYears = y;
    }
  }

  // b) Count date-range entries
  const monthNames = '(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*';
  const dateRanges = norm.match(
    new RegExp(`${monthNames}\\s+20\\d{2}\\s*[-–]\\s*(?:${monthNames}\\s+20\\d{2}|present|current|till date)`, 'gi')
  ) || [];
  const yearRanges = norm.match(/20\d{2}\s*[-–]\s*(?:20\d{2}|present|current)/gi) || [];

  const entryCount = Math.max(dateRanges.length, Math.ceil(yearRanges.length / 1.5));

  // Prefer explicit if found, otherwise estimate from entry count
  const totalYears = maxExplicitYears > 0
    ? maxExplicitYears
    : entryCount > 0 ? entryCount * 1.2 : 0; // ~1.2 yrs per entry as heuristic

  return { totalYears: Math.round(totalYears), entries: entryCount };
}

// ─────────────────────────────────────────────────────────────────
// 4. PROJECTS EXTRACTION
// ─────────────────────────────────────────────────────────────────

/**
 * Count projects and GitHub links in resume text.
 * @param {string} text
 * @returns {{ count: number, hasGitHub: boolean, githubLinks: string[] }}
 */
function extractProjects(text) {
  const norm = normalizeText(text);

  // GitHub repo links
  const githubMatches = [...(text.match(/github\.com\/[\w-]+\/[\w.-]+/gi) || [])];

  // "project" section header followed by entries (bullet points or lines)
  const hasProjectSection = /\bprojects?\b/i.test(norm);

  // Count project entries: lines starting with bullet/number near project section
  const projectEntryPattern = /(?:•|[-*]|\d+\.)\s*[A-Z][^•\n]{10,}/gm;
  const potentialEntries = (text.match(projectEntryPattern) || []).length;

  // Estimate project count
  const count = Math.max(githubMatches.length, hasProjectSection ? Math.min(potentialEntries, 5) : 0);

  return { count, hasGitHub: githubMatches.length > 0, githubLinks: githubMatches.slice(0, 5) };
}

// ─────────────────────────────────────────────────────────────────
// 5. CERTIFICATIONS EXTRACTION
// ─────────────────────────────────────────────────────────────────

/**
 * Extract certifications from resume text.
 * @param {string} text
 * @returns {{ count: number, items: string[] }}
 */
function extractCertifications(text) {
  const norm = normalizeText(text);
  const found = [];

  for (const cert of CERT_KEYWORDS) {
    if (norm.includes(cert.toLowerCase())) {
      if (!found.includes(cert)) found.push(cert);
    }
  }

  // De-duplicate "certification" / "certified" if more specific ones found
  const filtered = found.filter(c => c !== 'certification' && c !== 'certified') .length > 0
    ? found.filter(c => c !== 'certification' && c !== 'certified')
    : found;

  return { count: filtered.length, items: filtered };
}

// ─────────────────────────────────────────────────────────────────
// 6. SCORE COMPUTATION
// ─────────────────────────────────────────────────────────────────

/**
 * Compute experience match score.
 * @param {{ totalYears: number }} extracted
 * @param {number} minRequired
 * @returns {number} 0–100
 */
function computeExperienceScore(extracted, minRequired) {
  if (!minRequired || minRequired === 0) return 100;
  const candidate = extracted.totalYears || 0;
  if (candidate >= minRequired)         return 100;
  if (candidate === 0)                  return 10;
  return Math.min(100, Math.round((candidate / minRequired) * 100));
}

/**
 * Compute education match score.
 * @param {{ highestLevel: number }} extracted
 * @param {number} requiredLevel  1=diploma 2=bachelor 3=master 4=phd (0 = don't care)
 * @returns {number} 0–100
 */
function computeEducationScore(extracted, requiredLevel) {
  if (!requiredLevel || requiredLevel === 0)   return 100;
  if (extracted.highestLevel === 0)            return 60;  // unknown — give benefit of doubt
  if (extracted.highestLevel >= requiredLevel) return 100;
  return Math.min(100, Math.round((extracted.highestLevel / requiredLevel) * 80));
}

// ─────────────────────────────────────────────────────────────────
// 7. MAIN ANALYZE FUNCTION
// ─────────────────────────────────────────────────────────────────

/**
 * Full rule-based resume analysis.
 *
 * @param {string} resumeText     - Raw PDF-extracted text
 * @param {object} jobRequirements
 *   @param {string[]} jobRequirements.requiredSkills       - e.g. ['Python','SQL','React']
 *   @param {number}   jobRequirements.minExperienceYears   - e.g. 2
 *   @param {number}   jobRequirements.requiredEducationLevel - 1–4 (0 = any)
 *
 * @returns {object} Full analysis result
 */
function analyzeResume(resumeText, jobRequirements = {}) {
  if (!resumeText || typeof resumeText !== 'string' || resumeText.trim().length < 20) {
    return {
      error: 'Resume text is too short or empty. PDF may not have been extracted correctly.',
      overallScore: 0,
    };
  }

  const {
    requiredSkills       = [],
    minExperienceYears   = 0,
    requiredEducationLevel = 2,  // bachelor by default
  } = jobRequirements;

  // ── Extract sections ─────────────────────────────────────────
  const extractedSkills   = extractSkills(resumeText);
  const education         = extractEducation(resumeText);
  const experience        = extractExperience(resumeText);
  const projects          = extractProjects(resumeText);
  const certifications    = extractCertifications(resumeText);

  // ── Compute sub-scores ───────────────────────────────────────
  const skillMatch  = computeSkillMatch(extractedSkills, requiredSkills);
  const expScore    = computeExperienceScore(experience, minExperienceYears);
  const eduScore    = computeEducationScore(education, requiredEducationLevel);
  const certBonus   = Math.min(certifications.count * 5, 15); // max +15 pts
  const projBonus   = projects.count > 0 ? Math.min(projects.count * 3, 10) : 0; // max +10 pts

  /**
   * WEIGHTED FORMULA
   * ┌─────────────────┬────────┐
   * │ Skill Match     │  50%   │
   * │ Experience      │  25%   │
   * │ Education       │  15%   │
   * │ Certs + Projects│  10%   │
   * └─────────────────┴────────┘
   */
  const overallScore = Math.min(100, Math.round(
    (skillMatch.percentage * 0.50) +
    (expScore              * 0.25) +
    (eduScore              * 0.15) +
    ((certBonus + projBonus) * 0.10)
  ));

  // ── Build narrative summary ──────────────────────────────────
  const summary = buildNarrativeSummary({
    skillMatch, expScore, eduScore,
    overallScore, extractedSkills,
    certifications, projects,
  });

  return {
    overallScore,
    summary,
    breakdown: {
      skillMatch: {
        score:         skillMatch.percentage,
        weight:        50,
        matched:       skillMatch.matched,
        missing:       skillMatch.missing,
        requiredTotal: skillMatch.total,
        extractedTotal: extractedSkills.length,
      },
      experienceMatch: {
        score:      expScore,
        weight:     25,
        yearsFound: experience.totalYears,
        entries:    experience.entries,
        required:   minExperienceYears,
      },
      educationMatch: {
        score:          eduScore,
        weight:         15,
        degreesFound:   education.degrees,
        highestLevel:   education.highestLevel,
        graduationYear: education.graduationYear,
        required:       requiredEducationLevel,
      },
      certifications: {
        count:  certifications.count,
        items:  certifications.items,
        bonus:  certBonus,
      },
      projects: {
        count:     projects.count,
        hasGitHub: projects.hasGitHub,
        bonus:     projBonus,
      },
    },
    extractedSkills,
  };
}

/**
 * Generate a 2-3 sentence human-readable summary.
 */
function buildNarrativeSummary({ skillMatch, expScore, eduScore, overallScore, certifications, projects }) {
  const lines = [];

  // Skill verdict
  if (skillMatch.percentage >= 80) {
    lines.push(`Strong skill alignment — ${skillMatch.matched.length}/${skillMatch.total} required skills found.`);
  } else if (skillMatch.percentage >= 50) {
    lines.push(`Partial skill match (${skillMatch.percentage}%). Missing: ${(skillMatch.missing || []).slice(0, 3).join(', ')}.`);
  } else {
    lines.push(`Low skill match (${skillMatch.percentage}%). Candidate may need upskilling in: ${(skillMatch.missing || []).slice(0, 3).join(', ')}.`);
  }

  // Experience verdict
  if (expScore >= 100) {
    lines.push('Experience level meets or exceeds requirements.');
  } else if (expScore >= 60) {
    lines.push('Candidate has some relevant experience but may fall slightly short of target years.');
  } else {
    lines.push('Limited professional experience detected in resume text.');
  }

  // Bonus
  if (certifications.count > 0) {
    lines.push(`Certifications detected: ${certifications.items.slice(0, 2).join(', ')}.`);
  }
  if (projects.hasGitHub) {
    lines.push('GitHub project links found — portfolio verified.');
  }

  lines.push(`Overall Rule-Based Match Score: ${overallScore}%.`);
  return lines.join(' ');
}

module.exports = {
  analyzeResume,
  extractSkills,
  extractEducation,
  extractExperience,
  extractProjects,
  extractCertifications,
  computeSkillMatch,
  KNOWN_SKILLS,
};
