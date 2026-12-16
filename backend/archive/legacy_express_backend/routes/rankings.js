const express = require('express');
const { pool } = require('../config/db');
const { verifyToken, requireRole } = require('../middleware/auth');
const { rankCandidates, calculateFinalScore } = require('../utils/rankingEngine');

const router = express.Router();

// ─────────────────────────────────────────────────────────────────
// Helper: get HR user DB id from firebase_uid
// ─────────────────────────────────────────────────────────────────
async function getHRUser(uid) {
  const [rows] = await pool.query(
    `SELECT id, full_name FROM users WHERE firebase_uid = ? AND role = 'hr'`,
    [uid]
  );
  return rows[0] || null;
}

// ─────────────────────────────────────────────────────────────────
// GET /api/rankings/job/:jobId
//
// Recruiter / Candidate: Get ranked leaderboard for a given job.
// Query params: stage = 'all' | 'pre_interview' | 'post_interview'
// ─────────────────────────────────────────────────────────────────
router.get('/job/:jobId', verifyToken, async (req, res, next) => {
  try {
    const jobId = req.params.jobId;
    const { stage = 'all' } = req.query;

    // Fetch job detail
    const [jobRows] = await pool.query('SELECT id, title, skills_required FROM jobs WHERE id = ?', [jobId]);
    if (!jobRows.length) {
      return res.status(404).json({ success: false, error: 'Job not found.' });
    }

    // Fetch all applications for this job with candidate details and interview ratings
    const [apps] = await pool.query(
      `SELECT
         a.id, a.candidate_id, a.job_id, a.status, a.applied_at,
         a.ai_score, a.semantic_score, a.composite_score,
         a.skill_match_score, a.resume_score, a.interview_score, a.final_score,
         a.ranking_stage, a.hr_decision, a.hr_decision_notes, a.hr_decision_at,
         a.resume_url, a.resume_filename,
         u.full_name AS candidate_name, u.email AS candidate_email,
         cp.college AS candidate_college, cp.degree AS candidate_degree,
         cp.experience_years AS candidate_exp,
         i.overall_interview_score AS evaluation_score,
         i.evaluator_notes AS interview_notes,
         i.evaluated_at AS interview_evaluated_at
       FROM applications a
       JOIN users u ON u.id = a.candidate_id
       LEFT JOIN candidate_profiles cp ON cp.user_id = a.candidate_id
       LEFT JOIN interviews i ON i.application_id = a.id AND i.status = 'completed'
       WHERE a.job_id = ?`,
      [jobId]
    );

    if (!apps.length) {
      return res.json({
        success: true,
        jobTitle: jobRows[0].title,
        count: 0,
        leaderboard: [],
      });
    }

    // Map DB fields to ranking engine format
    const formattedApps = apps.map((app) => ({
      ...app,
      skill_match_score: app.skill_match_score ?? app.ai_score ?? 70,
      resume_score: app.resume_score ?? app.semantic_score ?? app.composite_score ?? app.ai_score ?? 70,
      interview_score: app.interview_score ?? app.evaluation_score ?? null,
    }));

    // Rank candidates using 40% Skill + 30% Resume + 30% Interview formula
    const ranked = rankCandidates(formattedApps);

    // Filter by stage if requested
    let filteredLeaderboard = ranked;
    if (stage === 'pre_interview') {
      filteredLeaderboard = ranked.filter((r) => r.ranking_stage === 'pre_interview');
    } else if (stage === 'post_interview') {
      filteredLeaderboard = ranked.filter((r) => r.ranking_stage === 'post_interview');
    }

    res.json({
      success: true,
      jobId,
      jobTitle: jobRows[0].title,
      count: filteredLeaderboard.length,
      leaderboard: filteredLeaderboard,
      policyNotice: 'AI assists HR ranking. Human Recruiter review & approval is required for all hiring decisions.',
    });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// PATCH /api/rankings/decision/:id
//
// HR makes explicit decision: 'shortlisted' | 'interview_scheduled' | 'hired' | 'rejected'
// Strictly enforces human recruiter authority policy (System does not auto-hire).
// ─────────────────────────────────────────────────────────────────
router.patch('/decision/:id', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const hrUser = await getHRUser(req.firebaseUser.uid);
    if (!hrUser) return res.status(404).json({ success: false, error: 'HR profile not found.' });

    const appId = req.params.id;
    const { decision, notes } = req.body;

    const validDecisions = ['pending', 'shortlisted', 'interview_scheduled', 'hired', 'rejected'];
    if (!validDecisions.includes(decision)) {
      return res.status(400).json({
        success: false,
        error: `Invalid decision. Allowed values: ${validDecisions.join(', ')}`,
      });
    }

    // Map decision to application status
    const statusMap = {
      pending: 'applied',
      shortlisted: 'shortlisted',
      interview_scheduled: 'interview_scheduled',
      hired: 'hired',
      rejected: 'rejected',
    };
    const appStatus = statusMap[decision] || 'under_review';

    await pool.query(
      `UPDATE applications
       SET hr_decision = ?,
           hr_decision_by = ?,
           hr_decision_notes = ?,
           hr_decision_at = NOW(),
           status = ?
       WHERE id = ?`,
      [decision, hrUser.id, notes || null, appStatus, appId]
    );

    res.json({
      success: true,
      message: `HR decision recorded: Candidate set to '${decision.toUpperCase()}'.`,
      decision,
      hrUser: hrUser.full_name,
      timestamp: new Date().toISOString(),
    });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// POST /api/interviews/evaluate
//
// HR submits interview ratings (0-100), auto-computes 30% interview weight,
// and updates the application's final composite score and post-interview rank!
// ─────────────────────────────────────────────────────────────────
router.post('/evaluate', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const hrUser = await getHRUser(req.firebaseUser.uid);
    if (!hrUser) return res.status(404).json({ success: false, error: 'HR profile not found.' });

    const { applicationId, technicalRating, communicationRating, problemSolvingRating, notes } = req.body;

    if (!applicationId) {
      return res.status(400).json({ success: false, error: 'applicationId is required.' });
    }

    const tech = Math.max(0, Math.min(100, Number(technicalRating) || 0));
    const comm = Math.max(0, Math.min(100, Number(communicationRating) || 0));
    const prob = Math.max(0, Math.min(100, Number(problemSolvingRating) || 0));

    // Overall interview score (average of technical, communication, and problem solving)
    const overallInterviewScore = Number(((tech + comm + prob) / 3).toFixed(1));

    // Save or update interview record in DB
    const [existing] = await pool.query('SELECT id FROM interviews WHERE application_id = ?', [applicationId]);
    if (existing.length) {
      await pool.query(
        `UPDATE interviews
         SET status = 'completed',
             technical_rating = ?,
             communication_rating = ?,
             problem_solving_rating = ?,
             overall_interview_score = ?,
             evaluator_notes = ?,
             evaluated_at = NOW()
         WHERE id = ?`,
        [tech, comm, prob, overallInterviewScore, notes || null, existing[0].id]
      );
    } else {
      await pool.query(
        `INSERT INTO interviews
           (application_id, interviewer_id, scheduled_at, status, technical_rating, communication_rating, problem_solving_rating, overall_interview_score, evaluator_notes, evaluated_at)
         VALUES (?, ?, NOW(), 'completed', ?, ?, ?, ?, ?, NOW())`,
        [applicationId, hrUser.id, tech, comm, prob, overallInterviewScore, notes || null]
      );
    }

    // Fetch existing application scores
    const [appRows] = await pool.query(
      'SELECT skill_match_score, resume_score, ai_score, semantic_score, composite_score FROM applications WHERE id = ?',
      [applicationId]
    );

    if (appRows.length) {
      const app = appRows[0];
      const skillScore = Number(app.skill_match_score ?? app.ai_score ?? 70);
      const resumeScore = Number(app.resume_score ?? app.semantic_score ?? app.composite_score ?? app.ai_score ?? 70);

      // Compute 40% Skill + 30% Resume + 30% Interview Final Score
      const finalScore = calculateFinalScore(skillScore, resumeScore, overallInterviewScore);

      await pool.query(
        `UPDATE applications
         SET skill_match_score = ?,
             resume_score = ?,
             interview_score = ?,
             final_score = ?,
             ranking_stage = 'post_interview'
         WHERE id = ?`,
        [skillScore, resumeScore, overallInterviewScore, finalScore, applicationId]
      );
    }

    res.json({
      success: true,
      message: 'Interview evaluation recorded successfully.',
      interviewScore: overallInterviewScore,
      breakdown: {
        technical: tech,
        communication: comm,
        problemSolving: prob,
        overall: overallInterviewScore,
      },
    });
  } catch (err) {
    next(err);
  }
});

module.exports = router;
