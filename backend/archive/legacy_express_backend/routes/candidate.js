const fs = require('fs');
const path = require('path');
const express = require('express');
const { pool } = require('../config/db');
const { verifyToken } = require('../middleware/auth');
const { uploadResume } = require('../middleware/upload');
const { extractTextFromPDF } = require('../utils/pdfExtractor');

const router = express.Router();

// ─────────────────────────────────────────────────────────────────
// Helper: fetch or create candidate_profiles row for a user
// ─────────────────────────────────────────────────────────────────
async function ensureCandidateProfile(userId) {
  const [rows] = await pool.query(
    'SELECT * FROM candidate_profiles WHERE user_id = ?', [userId]
  );
  if (rows.length) return rows[0];

  await pool.query(
    'INSERT INTO candidate_profiles (user_id) VALUES (?)', [userId]
  );
  const [newRows] = await pool.query(
    'SELECT * FROM candidate_profiles WHERE user_id = ?', [userId]
  );
  return newRows[0];
}

// ─────────────────────────────────────────────────────────────────
// GET /api/candidate/profile
// Full candidate profile: user + extended profile + skills + experience + projects
// ─────────────────────────────────────────────────────────────────
router.get('/profile', verifyToken, async (req, res, next) => {
  try {
    // 1. Fetch core user row
    const [userRows] = await pool.query(
      `SELECT id, firebase_uid, email, full_name, role, phone, college, degree, graduation_year, avatar_url
       FROM users WHERE firebase_uid = ? AND role = 'candidate'`,
      [req.firebaseUser.uid]
    );
    if (!userRows.length) {
      return res.status(404).json({ success: false, error: 'Candidate not found.' });
    }
    const user = userRows[0];

    // 2. Fetch or create extended profile
    const profile = await ensureCandidateProfile(user.id);

    // 3. Skills
    const [skillRows] = await pool.query(
      'SELECT id, skill FROM candidate_skills WHERE user_id = ? ORDER BY created_at ASC',
      [user.id]
    );

    // 4. Experience
    const [expRows] = await pool.query(
      `SELECT id, title, company, location, start_date, end_date, is_current, description
       FROM candidate_experience WHERE user_id = ? ORDER BY start_date DESC`,
      [user.id]
    );

    // 5. Projects
    const [projRows] = await pool.query(
      `SELECT id, title, description, tech_stack, repo_url, demo_url
       FROM candidate_projects WHERE user_id = ? ORDER BY created_at DESC`,
      [user.id]
    );

    res.json({
      success: true,
      data: {
        // Core identity
        id:              user.id,
        name:            user.full_name,
        email:           user.email,
        phone:           user.phone,
        college:         user.college,
        degree:          user.degree || profile.degree,
        graduationYear:  user.graduation_year || profile.graduation_year,
        avatarUrl:       user.avatar_url || profile.avatar_url,
        // Extended profile
        location:        profile.location,
        about:           profile.about,
        experienceYrs:   profile.experience_yrs,
        resumeUrl:       profile.resume_url,
        resumeFilename:  profile.resume_filename,
        resumeRawText:   profile.resume_raw_text,
        linkedinUrl:     profile.linkedin_url,
        githubUrl:       profile.github_url,
        portfolioUrl:    profile.portfolio_url,
        // Lists
        skills:          skillRows,
        experience:      expRows,
        projects:        projRows,
      },
    });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// PATCH /api/candidate/profile
// Update core fields (name, phone, college, degree, graduation_year)
// and extended profile fields (location, about, experience_yrs, links)
// ─────────────────────────────────────────────────────────────────
router.patch('/profile', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      `SELECT id FROM users WHERE firebase_uid = ? AND role = 'candidate'`,
      [req.firebaseUser.uid]
    );
    if (!userRows.length) return res.status(404).json({ success: false, error: 'Candidate not found.' });
    const userId = userRows[0].id;

    const {
      name, phone, college, degree, graduationYear,
      location, about, experienceYrs, linkedinUrl, githubUrl, portfolioUrl,
    } = req.body;

    // Update users table
    const userUpdates = {};
    if (name  !== undefined) userUpdates.full_name       = name;
    if (phone !== undefined) userUpdates.phone           = phone;
    if (college !== undefined) userUpdates.college       = college;
    if (degree  !== undefined) userUpdates.degree        = degree;
    if (graduationYear !== undefined) userUpdates.graduation_year = graduationYear || null;

    if (Object.keys(userUpdates).length) {
      const setClauses = Object.keys(userUpdates).map(k => `${k} = ?`).join(', ');
      await pool.query(
        `UPDATE users SET ${setClauses} WHERE id = ?`,
        [...Object.values(userUpdates), userId]
      );
    }

    // Upsert candidate_profiles
    await pool.query(
      `INSERT INTO candidate_profiles (user_id, location, about, experience_yrs, linkedin_url, github_url, portfolio_url)
       VALUES (?, ?, ?, ?, ?, ?, ?)
       ON DUPLICATE KEY UPDATE
         location       = COALESCE(VALUES(location), location),
         about          = COALESCE(VALUES(about), about),
         experience_yrs = COALESCE(VALUES(experience_yrs), experience_yrs),
         linkedin_url   = COALESCE(VALUES(linkedin_url), linkedin_url),
         github_url     = COALESCE(VALUES(github_url), github_url),
         portfolio_url  = COALESCE(VALUES(portfolio_url), portfolio_url)`,
      [
        userId,
        location    !== undefined ? location    : null,
        about       !== undefined ? about       : null,
        experienceYrs !== undefined ? experienceYrs : null,
        linkedinUrl !== undefined ? linkedinUrl : null,
        githubUrl   !== undefined ? githubUrl   : null,
        portfolioUrl !== undefined ? portfolioUrl : null,
      ]
    );

    res.json({ success: true, message: 'Profile updated.' });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// POST /api/candidate/skills  — add a skill
// ─────────────────────────────────────────────────────────────────
router.post('/skills', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      `SELECT id FROM users WHERE firebase_uid = ? AND role = 'candidate'`, [req.firebaseUser.uid]
    );
    if (!userRows.length) return res.status(404).json({ success: false, error: 'Candidate not found.' });
    const userId = userRows[0].id;

    const { skill } = req.body;
    if (!skill || !skill.trim()) {
      return res.status(400).json({ success: false, error: 'skill is required.' });
    }

    const [result] = await pool.query(
      'INSERT IGNORE INTO candidate_skills (user_id, skill) VALUES (?, ?)',
      [userId, skill.trim()]
    );

    const [rows] = await pool.query(
      'SELECT id, skill FROM candidate_skills WHERE user_id = ? ORDER BY created_at ASC', [userId]
    );
    res.status(201).json({ success: true, skills: rows });
  } catch (err) {
    next(err);
  }
});

// DELETE /api/candidate/skills/:skillId
router.delete('/skills/:skillId', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      `SELECT id FROM users WHERE firebase_uid = ? AND role = 'candidate'`, [req.firebaseUser.uid]
    );
    if (!userRows.length) return res.status(404).json({ success: false, error: 'Candidate not found.' });
    const userId = userRows[0].id;

    await pool.query(
      'DELETE FROM candidate_skills WHERE id = ? AND user_id = ?',
      [req.params.skillId, userId]
    );

    const [rows] = await pool.query(
      'SELECT id, skill FROM candidate_skills WHERE user_id = ? ORDER BY created_at ASC', [userId]
    );
    res.json({ success: true, skills: rows });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// Experience CRUD
// ─────────────────────────────────────────────────────────────────
router.post('/experience', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      `SELECT id FROM users WHERE firebase_uid = ? AND role = 'candidate'`, [req.firebaseUser.uid]
    );
    if (!userRows.length) return res.status(404).json({ success: false, error: 'Candidate not found.' });
    const userId = userRows[0].id;

    const { title, company, location, startDate, endDate, isCurrent, description } = req.body;
    if (!title || !company || !startDate) {
      return res.status(400).json({ success: false, error: 'title, company, startDate are required.' });
    }

    const [result] = await pool.query(
      `INSERT INTO candidate_experience (user_id, title, company, location, start_date, end_date, is_current, description)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
      [userId, title, company, location || null, startDate, endDate || null, isCurrent ? 1 : 0, description || null]
    );

    const [rows] = await pool.query(
      `SELECT id, title, company, location, start_date, end_date, is_current, description
       FROM candidate_experience WHERE user_id = ? ORDER BY start_date DESC`, [userId]
    );
    res.status(201).json({ success: true, experience: rows });
  } catch (err) {
    next(err);
  }
});

router.patch('/experience/:expId', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      `SELECT id FROM users WHERE firebase_uid = ? AND role = 'candidate'`, [req.firebaseUser.uid]
    );
    if (!userRows.length) return res.status(404).json({ success: false, error: 'Candidate not found.' });
    const userId = userRows[0].id;

    const { title, company, location, startDate, endDate, isCurrent, description } = req.body;
    await pool.query(
      `UPDATE candidate_experience SET
         title = COALESCE(?, title), company = COALESCE(?, company),
         location = ?, start_date = COALESCE(?, start_date),
         end_date = ?, is_current = ?, description = ?
       WHERE id = ? AND user_id = ?`,
      [title, company, location || null, startDate, endDate || null, isCurrent ? 1 : 0, description || null,
       req.params.expId, userId]
    );

    const [rows] = await pool.query(
      `SELECT id, title, company, location, start_date, end_date, is_current, description
       FROM candidate_experience WHERE user_id = ? ORDER BY start_date DESC`, [userId]
    );
    res.json({ success: true, experience: rows });
  } catch (err) {
    next(err);
  }
});

router.delete('/experience/:expId', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      `SELECT id FROM users WHERE firebase_uid = ? AND role = 'candidate'`, [req.firebaseUser.uid]
    );
    if (!userRows.length) return res.status(404).json({ success: false, error: 'Candidate not found.' });
    await pool.query(
      'DELETE FROM candidate_experience WHERE id = ? AND user_id = ?',
      [req.params.expId, userRows[0].id]
    );
    res.json({ success: true, message: 'Experience entry deleted.' });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// Projects CRUD
// ─────────────────────────────────────────────────────────────────
router.post('/projects', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      `SELECT id FROM users WHERE firebase_uid = ? AND role = 'candidate'`, [req.firebaseUser.uid]
    );
    if (!userRows.length) return res.status(404).json({ success: false, error: 'Candidate not found.' });
    const userId = userRows[0].id;

    const { title, description, techStack, repoUrl, demoUrl } = req.body;
    if (!title) return res.status(400).json({ success: false, error: 'title is required.' });

    await pool.query(
      `INSERT INTO candidate_projects (user_id, title, description, tech_stack, repo_url, demo_url)
       VALUES (?, ?, ?, ?, ?, ?)`,
      [userId, title, description || null, techStack || null, repoUrl || null, demoUrl || null]
    );

    const [rows] = await pool.query(
      `SELECT id, title, description, tech_stack, repo_url, demo_url
       FROM candidate_projects WHERE user_id = ? ORDER BY created_at DESC`, [userId]
    );
    res.status(201).json({ success: true, projects: rows });
  } catch (err) {
    next(err);
  }
});

router.patch('/projects/:projId', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      `SELECT id FROM users WHERE firebase_uid = ? AND role = 'candidate'`, [req.firebaseUser.uid]
    );
    if (!userRows.length) return res.status(404).json({ success: false, error: 'Candidate not found.' });
    const userId = userRows[0].id;

    const { title, description, techStack, repoUrl, demoUrl } = req.body;
    await pool.query(
      `UPDATE candidate_projects SET
         title = COALESCE(?, title), description = ?, tech_stack = ?, repo_url = ?, demo_url = ?
       WHERE id = ? AND user_id = ?`,
      [title, description || null, techStack || null, repoUrl || null, demoUrl || null,
       req.params.projId, userId]
    );

    const [rows] = await pool.query(
      `SELECT id, title, description, tech_stack, repo_url, demo_url
       FROM candidate_projects WHERE user_id = ? ORDER BY created_at DESC`, [userId]
    );
    res.json({ success: true, projects: rows });
  } catch (err) {
    next(err);
  }
});

router.delete('/projects/:projId', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      `SELECT id FROM users WHERE firebase_uid = ? AND role = 'candidate'`, [req.firebaseUser.uid]
    );
    if (!userRows.length) return res.status(404).json({ success: false, error: 'Candidate not found.' });
    await pool.query(
      'DELETE FROM candidate_projects WHERE id = ? AND user_id = ?',
      [req.params.projId, userRows[0].id]
    );
    res.json({ success: true, message: 'Project deleted.' });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// Phase 5: Resume PDF Upload & Text Extraction
// POST /api/candidate/upload-resume
// ─────────────────────────────────────────────────────────────────
router.post('/upload-resume', verifyToken, uploadResume.single('resume'), async (req, res, next) => {
  try {
    if (!req.file) {
      return res.status(400).json({ success: false, error: 'No PDF file uploaded. Please upload a .pdf file.' });
    }

    const [userRows] = await pool.query(
      `SELECT id FROM users WHERE firebase_uid = ? AND role = 'candidate'`,
      [req.firebaseUser.uid]
    );
    if (!userRows.length) {
      // Clean up uploaded file if candidate user record not found
      if (req.file.path && fs.existsSync(req.file.path)) {
        fs.unlinkSync(req.file.path);
      }
      return res.status(404).json({ success: false, error: 'Candidate profile not found.' });
    }
    const userId = userRows[0].id;

    // Read PDF file buffer and extract text
    const fileBuffer = fs.readFileSync(req.file.path);
    const extractionResult = await extractTextFromPDF(fileBuffer);

    const relativeUrl = `/uploads/resumes/${req.file.filename}`;
    const originalFilename = req.file.originalname;
    const rawText = extractionResult.text;

    // Save to DB
    await pool.query(
      `INSERT INTO candidate_profiles (user_id, resume_url, resume_filename, resume_raw_text)
       VALUES (?, ?, ?, ?)
       ON DUPLICATE KEY UPDATE
         resume_url      = VALUES(resume_url),
         resume_filename = VALUES(resume_filename),
         resume_raw_text = VALUES(resume_raw_text)`,
      [userId, relativeUrl, originalFilename, rawText]
    );

    const wordCount = rawText ? rawText.split(/\s+/).filter(Boolean).length : 0;

    res.json({
      success: true,
      message: 'Resume uploaded and PDF text extracted successfully.',
      data: {
        resumeUrl: relativeUrl,
        resumeFilename: originalFilename,
        rawText: rawText,
        textLength: rawText ? rawText.length : 0,
        wordCount: wordCount,
        numPages: extractionResult.numPages,
      },
    });
  } catch (err) {
    // Cleanup on error
    if (req.file && req.file.path && fs.existsSync(req.file.path)) {
      fs.unlinkSync(req.file.path);
    }
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// Phase 5: Standalone PDF Text Extraction (for Application Preview / Pre-screening)
// POST /api/candidate/extract-text
// ─────────────────────────────────────────────────────────────────
router.post('/extract-text', verifyToken, uploadResume.single('resume'), async (req, res, next) => {
  try {
    if (!req.file) {
      return res.status(400).json({ success: false, error: 'No PDF file uploaded. Please upload a .pdf file.' });
    }

    const fileBuffer = fs.readFileSync(req.file.path);
    const extractionResult = await extractTextFromPDF(fileBuffer);
    const rawText = extractionResult.text;
    const wordCount = rawText ? rawText.split(/\s+/).filter(Boolean).length : 0;
    const relativeUrl = `/uploads/resumes/${req.file.filename}`;

    res.json({
      success: true,
      message: 'PDF text extracted successfully.',
      data: {
        resumeUrl: relativeUrl,
        resumeFilename: req.file.originalname,
        rawText: rawText,
        textLength: rawText ? rawText.length : 0,
        wordCount: wordCount,
        numPages: extractionResult.numPages,
      },
    });
  } catch (err) {
    if (req.file && req.file.path && fs.existsSync(req.file.path)) {
      fs.unlinkSync(req.file.path);
    }
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// Phase 11: Candidate Dashboard Data Aggregator
// GET /api/candidate/dashboard
// ─────────────────────────────────────────────────────────────────
router.get('/dashboard', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      'SELECT id, full_name, email FROM users WHERE firebase_uid = ?',
      [req.firebaseUser.uid]
    );
    if (!userRows.length) {
      return res.status(404).json({ success: false, error: 'Candidate user not found.' });
    }
    const user = userRows[0];

    // 1. Applications
    const [apps] = await pool.query(
      `SELECT a.id, a.job_id AS jobId, a.status, a.ai_score AS aiScore, a.applied_at AS appliedAt,
              j.title AS jobTitle, j.company_name AS company, j.location, j.job_type AS jobType
       FROM applications a
       JOIN jobs j ON j.id = a.job_id
       WHERE a.candidate_id = ?
       ORDER BY a.applied_at DESC`,
      [user.id]
    );

    // 2. Interviews
    const [interviews] = await pool.query(
      `SELECT i.id, i.application_id AS applicationId, i.round_type AS roundType,
              i.scheduled_at AS scheduledAt, i.status, i.interviewer_name AS interviewerName,
              i.meeting_link AS meetingLink, i.score, i.feedback,
              j.title AS jobTitle, j.company_name AS company
       FROM interviews i
       JOIN applications a ON a.id = i.application_id
       JOIN jobs j ON j.id = a.job_id
       WHERE a.candidate_id = ?
       ORDER BY i.scheduled_at ASC`,
      [user.id]
    );

    // 3. Offers
    const [offers] = await pool.query(
      `SELECT o.id, o.offered_salary AS offeredSalary, o.joining_date AS joiningDate,
              o.designation, o.status, o.released_at AS releasedAt,
              j.title AS jobTitle, j.company_name AS company
       FROM offers o
       WHERE o.candidate_id = ?
       ORDER BY o.created_at DESC`,
      [user.id]
    );

    // Breakdown counts
    const shortlistedCount = apps.filter(a => ['shortlisted', 'interviewing', 'selected', 'offered'].includes(a.status.toLowerCase())).length;
    const rejectedCount = apps.filter(a => a.status.toLowerCase() === 'rejected').length;

    res.json({
      success: true,
      data: {
        candidate: user,
        appliedJobs: {
          total: apps.length,
          list: apps,
        },
        applicationStatus: {
          shortlisted: shortlistedCount,
          rejected: rejectedCount,
          pending: apps.length - shortlistedCount - rejectedCount,
        },
        interviews: {
          total: interviews.length,
          list: interviews,
        },
        offers: {
          total: offers.length,
          list: offers,
        },
      },
    });
  } catch (err) {
    next(err);
  }
});

module.exports = router;

