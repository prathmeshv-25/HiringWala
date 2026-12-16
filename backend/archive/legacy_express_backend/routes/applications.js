const express = require('express');
const { pool } = require('../config/db');
const { verifyToken, requireRole } = require('../middleware/auth');
const { analyzeResume } = require('../utils/resumeAnalyzer');
const { computeSemanticMatch } = require('../utils/semanticAnalyzer');

const router = express.Router();

async function getUser(uid) {
  const [rows] = await pool.query(
    'SELECT id, role, full_name, email FROM users WHERE firebase_uid = ?',
    [uid]
  );
  return rows[0] || null;
}

function parseSkills(str) {
  if (!str) return [];
  return str.split(',').map((s) => s.trim()).filter(Boolean);
}

// ── Background NLP analysis pipeline ─────────────────────────────
async function runAnalysis(appId, resumeText, job) {
  try {
    if (!resumeText || resumeText.trim().length < 20) return;
    const levelMap = { Entry: 0, Mid: 2, Senior: 5, Lead: 8, Executive: 12 };
    const jobRequirements = {
      title: job.title,
      requiredSkills: parseSkills(job.skills_required),
      minExperienceYears: job.experience_min || levelMap[job.experience_level] || 0,
      requiredEducationLevel: 2,
    };
    const jobText = `${job.title} ${job.description || ''} ${job.skills_required || ''}`;
    const ruleResult = analyzeResume(resumeText, jobRequirements);
    const semResult  = await computeSemanticMatch(resumeText, jobText);
    const composite  = Math.round(0.5 * ruleResult.overallScore + 0.5 * semResult.semanticScore);
    const summary    = `Rule: ${ruleResult.overallScore}% | Semantic: ${semResult.semanticScore}% | Composite: ${composite}%`;
    await pool.query(
      `UPDATE applications
         SET ai_score = ?, semantic_score = ?, composite_score = ?,
             skill_match_score = ?, resume_score = ?, ai_notes = ?, analysis_data = ?
       WHERE id = ?`,
      [ruleResult.overallScore, semResult.semanticScore, composite,
       ruleResult.overallScore, semResult.semanticScore, summary,
       JSON.stringify(ruleResult.breakdown || {}), appId]
    );
  } catch (err) {
    console.warn(`⚠️  Background analysis failed appId=${appId}:`, err.message);
  }
}

// ─────────────────────────────────────────────────────────────────
// POST /api/applications — Candidate submits application
// ─────────────────────────────────────────────────────────────────
router.post('/', verifyToken, async (req, res, next) => {
  try {
    const user = await getUser(req.firebaseUser.uid);
    if (!user || user.role !== 'candidate') {
      return res.status(403).json({ success: false, error: 'Only candidates can submit applications.' });
    }
    const { jobId, coverLetter, resumeUrl, resumeFilename, resumeText } = req.body;
    if (!jobId) return res.status(400).json({ success: false, error: 'jobId is required.' });

    const [jobRows] = await pool.query(
      'SELECT id, title, description, skills_required, experience_min, experience_level FROM jobs WHERE id = ? AND status = "Active"',
      [jobId]
    );
    if (!jobRows.length) {
      return res.status(404).json({ success: false, error: 'Job not found or no longer active.' });
    }

    const [existing] = await pool.query(
      'SELECT id FROM applications WHERE candidate_id = ? AND job_id = ?',
      [user.id, jobId]
    );
    if (existing.length) {
      return res.status(409).json({ success: false, error: 'You have already applied for this position.' });
    }

    const [result] = await pool.query(
      `INSERT INTO applications (candidate_id, job_id, cover_letter, resume_url, resume_filename, resume_raw_text, status)
       VALUES (?, ?, ?, ?, ?, ?, 'applied')`,
      [user.id, jobId, coverLetter || null, resumeUrl || null, resumeFilename || null, resumeText || null]
    );
    const appId = result.insertId;

    if (resumeText && resumeText.trim().length > 20) {
      runAnalysis(appId, resumeText, jobRows[0]);
    }

    const [appRows] = await pool.query(
      `SELECT a.*, j.title AS job_title, c.name AS company_name
         FROM applications a
         JOIN jobs j ON j.id = a.job_id
         JOIN companies c ON c.id = j.company_id
        WHERE a.id = ?`,
      [appId]
    );

    res.status(201).json({
      success: true,
      message: 'Application submitted! AI analysis running in the background.',
      data: appRows[0],
    });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// GET /api/applications — Candidate: list own applications
// ─────────────────────────────────────────────────────────────────
router.get('/', verifyToken, async (req, res, next) => {
  try {
    const user = await getUser(req.firebaseUser.uid);
    if (!user) return res.status(404).json({ success: false, error: 'User not found.' });
    if (user.role !== 'candidate') {
      return res.status(403).json({ success: false, error: 'Candidates only.' });
    }

    const [rows] = await pool.query(
      `SELECT
         a.id, a.job_id AS jobId, a.status,
         a.applied_at AS appliedAt, a.updated_at AS updatedAt,
         a.cover_letter AS coverLetter,
         a.resume_url AS resumeUrl, a.resume_filename AS resumeFilename,
         a.ai_score AS aiScore, a.semantic_score AS semanticScore,
         a.composite_score AS compositeScore, a.skill_match_score AS skillMatchScore,
         a.resume_score AS resumeScore, a.final_score AS finalScore,
         a.ai_notes AS aiNotes, a.analysis_data AS analysisData,
         a.hr_decision AS hrDecision, a.hr_decision_notes AS hrDecisionNotes,
         j.title AS jobTitle, j.location, j.job_type AS jobType, j.work_mode AS workMode,
         c.name AS company, c.logo_url AS companyLogo,
         i.overall_interview_score AS interviewScore, i.status AS interviewStatus,
         i.scheduled_at AS interviewScheduledAt, i.meeting_link AS meetingLink,
         i.round_type AS roundType, i.round_name AS roundName, i.interviewer_name AS interviewerName
       FROM applications a
       JOIN jobs j ON j.id = a.job_id
       JOIN companies c ON c.id = j.company_id
       LEFT JOIN interviews i ON i.application_id = a.id
       WHERE a.candidate_id = ?
       ORDER BY a.applied_at DESC`,
      [user.id]
    );

    res.json({ success: true, data: rows });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// GET /api/applications/:id — Single application detail
// ─────────────────────────────────────────────────────────────────
router.get('/:id', verifyToken, async (req, res, next) => {
  try {
    const user = await getUser(req.firebaseUser.uid);
    if (!user) return res.status(404).json({ success: false, error: 'User not found.' });

    const [rows] = await pool.query(
      `SELECT a.*,
              j.title AS job_title, j.skills_required, j.description AS job_description,
              c.name AS company_name, c.logo_url AS company_logo,
              u.full_name AS candidate_name, u.email AS candidate_email,
              cp.college AS candidate_college, cp.degree AS candidate_degree,
              cp.experience_yrs AS candidate_exp,
              i.overall_interview_score AS interview_eval_score,
              i.technical_rating, i.communication_rating, i.problem_solving_rating,
              i.evaluator_notes AS interview_notes, i.status AS interview_status,
              i.scheduled_at AS interview_scheduled_at, i.meeting_link
         FROM applications a
         JOIN jobs j ON j.id = a.job_id
         JOIN companies c ON c.id = j.company_id
         JOIN users u ON u.id = a.candidate_id
         LEFT JOIN candidate_profiles cp ON cp.user_id = a.candidate_id
         LEFT JOIN interviews i ON i.application_id = a.id
        WHERE a.id = ?`,
      [req.params.id]
    );
    if (!rows.length) return res.status(404).json({ success: false, error: 'Application not found.' });

    const app = rows[0];
    if (user.role === 'candidate' && app.candidate_id !== user.id) {
      return res.status(403).json({ success: false, error: 'Access denied.' });
    }

    res.json({ success: true, data: app });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// PATCH /api/applications/:id/withdraw — Candidate withdraws
// ─────────────────────────────────────────────────────────────────
router.patch('/:id/withdraw', verifyToken, async (req, res, next) => {
  try {
    const user = await getUser(req.firebaseUser.uid);
    if (!user || user.role !== 'candidate') {
      return res.status(403).json({ success: false, error: 'Candidates only.' });
    }
    const [rows] = await pool.query(
      'SELECT id, candidate_id, status FROM applications WHERE id = ?',
      [req.params.id]
    );
    if (!rows.length) return res.status(404).json({ success: false, error: 'Application not found.' });
    if (rows[0].candidate_id !== user.id) {
      return res.status(403).json({ success: false, error: 'You can only withdraw your own applications.' });
    }
    if (['hired', 'offered', 'rejected', 'withdrawn'].includes(rows[0].status)) {
      return res.status(400).json({
        success: false,
        error: `Cannot withdraw — application is "${rows[0].status}".`,
      });
    }
    await pool.query('UPDATE applications SET status = "withdrawn" WHERE id = ?', [req.params.id]);
    res.json({ success: true, message: 'Application withdrawn.' });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// GET /api/applications/job/:jobId — HR: applicants for a job
// ─────────────────────────────────────────────────────────────────
router.get('/job/:jobId', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const [rows] = await pool.query(
      `SELECT
         a.id, a.candidate_id AS candidateId, a.status,
         a.applied_at AS appliedAt, a.updated_at AS updatedAt,
         a.ai_score AS aiScore, a.semantic_score AS semanticScore,
         a.composite_score AS compositeScore, a.skill_match_score AS skillMatchScore,
         a.resume_score AS resumeScore, a.final_score AS finalScore,
         a.hr_decision AS hrDecision, a.hr_decision_notes AS hrDecisionNotes,
         a.resume_url AS resumeUrl, a.resume_filename AS resumeFilename,
         u.full_name AS candidateName, u.email AS candidateEmail, u.phone AS candidatePhone,
         cp.location AS candidateLocation, cp.experience_yrs AS candidateExp,
         cp.college AS candidateCollege, cp.degree AS candidateDegree,
         i.overall_interview_score AS interviewScore, i.status AS interviewStatus,
         i.scheduled_at AS interviewScheduledAt
       FROM applications a
       JOIN users u ON u.id = a.candidate_id
       LEFT JOIN candidate_profiles cp ON cp.user_id = a.candidate_id
       LEFT JOIN interviews i ON i.application_id = a.id AND i.status = 'completed'
       WHERE a.job_id = ?
       ORDER BY COALESCE(a.composite_score, a.ai_score, 0) DESC`,
      [req.params.jobId]
    );
    res.json({ success: true, data: rows });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// PATCH /api/applications/:id/status — HR updates status
// ─────────────────────────────────────────────────────────────────
router.patch('/:id/status', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const { status, feedback } = req.body;
    const valid = ['applied','under_review','shortlisted','interview_scheduled','interview_done','offered','hired','rejected','withdrawn'];
    if (!valid.includes(status)) {
      return res.status(400).json({ success: false, error: `Invalid status. Allowed: ${valid.join(', ')}` });
    }
    await pool.query(
      'UPDATE applications SET status = ?, feedback = COALESCE(?, feedback) WHERE id = ?',
      [status, feedback || null, req.params.id]
    );
    res.json({ success: true, message: `Application status updated to "${status}".` });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// POST /api/applications/:id/analyze — HR manually triggers AI
// ─────────────────────────────────────────────────────────────────
router.post('/:id/analyze', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const [rows] = await pool.query(
      `SELECT a.id, a.resume_raw_text AS app_resume, cp.resume_raw_text AS profile_resume,
              j.title, j.description, j.skills_required, j.experience_min, j.experience_level
         FROM applications a
         JOIN jobs j ON j.id = a.job_id
         LEFT JOIN candidate_profiles cp ON cp.user_id = a.candidate_id
        WHERE a.id = ?`,
      [req.params.id]
    );
    if (!rows.length) return res.status(404).json({ success: false, error: 'Application not found.' });
    const row = rows[0];
    const resumeText = row.app_resume || row.profile_resume || '';
    if (!resumeText) {
      return res.status(400).json({ success: false, error: 'No resume text found for this application.' });
    }
    await runAnalysis(req.params.id, resumeText, row);
    const [updated] = await pool.query(
      'SELECT ai_score, semantic_score, composite_score, ai_notes FROM applications WHERE id = ?',
      [req.params.id]
    );
    res.json({ success: true, message: 'AI analysis complete.', data: updated[0] });
  } catch (err) {
    next(err);
  }
});

module.exports = router;
