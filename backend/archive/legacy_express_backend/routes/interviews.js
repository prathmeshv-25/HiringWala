const express = require('express');
const { pool } = require('../config/db');
const { verifyToken, requireRole } = require('../middleware/auth');
const { createNotification } = require('./notifications');
const { calculateFinalScore } = require('../utils/rankingEngine');

const router = express.Router();

async function getHRUser(uid) {
  const [rows] = await pool.query(
    `SELECT id, full_name FROM users WHERE firebase_uid = ? AND role = 'hr'`,
    [uid]
  );
  return rows[0] || null;
}

// ─────────────────────────────────────────────────────────────────
// POST /api/interviews/schedule — HR schedules a new interview round
// ─────────────────────────────────────────────────────────────────
router.post('/schedule', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const hrUser = await getHRUser(req.firebaseUser.uid);
    if (!hrUser) return res.status(404).json({ success: false, error: 'HR profile not found.' });

    const {
      applicationId, roundType = 'technical', roundName, scheduledAt,
      meetingLink, interviewerName, notes,
    } = req.body;

    if (!applicationId || !scheduledAt) {
      return res.status(400).json({ success: false, error: 'applicationId and scheduledAt are required.' });
    }

    // Fetch application to get candidate info
    const [appRows] = await pool.query(
      `SELECT a.candidate_id, a.job_id, u.full_name AS candidateName, j.title AS jobTitle
         FROM applications a
         JOIN users u ON u.id = a.candidate_id
         JOIN jobs j ON j.id = a.job_id
        WHERE a.id = ?`,
      [applicationId]
    );
    if (!appRows.length) {
      return res.status(404).json({ success: false, error: 'Application not found.' });
    }
    const app = appRows[0];

    // Insert interview row (upsert strategy: replace if same appId exists for same round_type)
    const [result] = await pool.query(
      `INSERT INTO interviews
         (application_id, round_type, round_name, interviewer_id, interviewer_name,
          scheduled_at, meeting_link, status)
       VALUES (?, ?, ?, ?, ?, ?, ?, 'scheduled')`,
      [
        applicationId,
        roundType,
        roundName || (roundType === 'hr_managerial' ? 'HR Culture & Salary Round' : 'Technical System & Coding Round'),
        hrUser.id,
        interviewerName || hrUser.full_name,
        scheduledAt,
        meetingLink || null,
      ]
    );

    // Update application status to interview_scheduled
    await pool.query(
      'UPDATE applications SET status = "interview_scheduled" WHERE id = ?',
      [applicationId]
    );

    // Send notification to candidate
    await createNotification({
      userId: app.candidate_id,
      title: `Interview Scheduled — ${app.jobTitle}`,
      message: `Your ${roundType === 'hr_managerial' ? 'HR & Managerial' : 'Technical'} interview has been scheduled for ${new Date(scheduledAt).toLocaleString('en-IN')}.${meetingLink ? ` Meeting link: ${meetingLink}` : ''}`,
      type: 'interview',
      link: '/candidate/interviews',
    });

    res.status(201).json({
      success: true,
      message: `Interview round scheduled for ${app.candidateName}.`,
      interviewId: result.insertId,
    });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// GET /api/interviews/job/:jobId — HR: all interviews for a job
// ─────────────────────────────────────────────────────────────────
router.get('/job/:jobId', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const [rows] = await pool.query(
      `SELECT
         i.id AS interview_id, i.application_id, i.round_type, i.round_name,
         i.scheduled_at, i.meeting_link, i.status AS interview_status,
         i.interviewer_name, i.technical_rating, i.communication_rating,
         i.problem_solving_rating, i.overall_interview_score, i.evaluator_notes,
         i.evaluated_at,
         u.full_name AS candidate_name, u.email AS candidate_email,
         cp.college AS candidate_college,
         a.status AS application_status, a.composite_score, a.final_score
       FROM interviews i
       JOIN applications a ON a.id = i.application_id
       JOIN users u ON u.id = a.candidate_id
       LEFT JOIN candidate_profiles cp ON cp.user_id = a.candidate_id
       WHERE a.job_id = ?
       ORDER BY i.scheduled_at DESC`,
      [req.params.jobId]
    );
    res.json({ success: true, data: rows });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// GET /api/interviews/candidate — Candidate: their interview schedule
// ─────────────────────────────────────────────────────────────────
router.get('/candidate', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      'SELECT id FROM users WHERE firebase_uid = ? AND role = "candidate"',
      [req.firebaseUser.uid]
    );
    if (!userRows.length) return res.status(404).json({ success: false, error: 'Candidate not found.' });

    const [rows] = await pool.query(
      `SELECT
         i.id AS interview_id, i.application_id, i.round_type, i.round_name,
         i.scheduled_at, i.meeting_link, i.status AS interview_status,
         i.interviewer_name, i.overall_interview_score, i.evaluator_notes,
         j.title AS job_title, j.location,
         c.name AS company_name, c.logo_url AS company_logo,
         a.status AS application_status
       FROM interviews i
       JOIN applications a ON a.id = i.application_id
       JOIN jobs j ON j.id = a.job_id
       JOIN companies c ON c.id = j.company_id
       WHERE a.candidate_id = ?
       ORDER BY i.scheduled_at DESC`,
      [userRows[0].id]
    );
    res.json({ success: true, data: rows });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// POST /api/interviews/:interviewId/evaluate — HR evaluates a round
// Updates scores, computes final_score, notifies candidate
// ─────────────────────────────────────────────────────────────────
router.post('/:interviewId/evaluate', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const hrUser = await getHRUser(req.firebaseUser.uid);
    if (!hrUser) return res.status(404).json({ success: false, error: 'HR profile not found.' });

    const { technicalRating, communicationRating, problemSolvingRating, notes, candidateStatus } = req.body;
    const interviewId = req.params.interviewId;

    const tech = Math.max(0, Math.min(100, Number(technicalRating) || 0));
    const comm = Math.max(0, Math.min(100, Number(communicationRating) || 0));
    const prob = Math.max(0, Math.min(100, Number(problemSolvingRating) || 0));
    const overallInterviewScore = Number(((tech + comm + prob) / 3).toFixed(1));

    // Update interview record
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
      [tech, comm, prob, overallInterviewScore, notes || null, interviewId]
    );

    // Fetch application context
    const [intRows] = await pool.query(
      `SELECT i.application_id, a.candidate_id, a.skill_match_score, a.resume_score,
              a.ai_score, a.semantic_score, a.composite_score, j.title AS jobTitle
         FROM interviews i
         JOIN applications a ON a.id = i.application_id
         JOIN jobs j ON j.id = a.job_id
        WHERE i.id = ?`,
      [interviewId]
    );

    if (intRows.length) {
      const row = intRows[0];
      const appId = row.application_id;
      const skillScore  = Number(row.skill_match_score ?? row.ai_score ?? 70);
      const resumeScore = Number(row.resume_score ?? row.semantic_score ?? row.composite_score ?? row.ai_score ?? 70);
      const finalScore  = calculateFinalScore(skillScore, resumeScore, overallInterviewScore);

      // Determine new application status based on candidateStatus from HR
      const statusMap = {
        interview_done: 'interview_done',
        offered: 'offered',
        hired:   'hired',
        rejected: 'rejected',
      };
      const newStatus = statusMap[candidateStatus] || 'interview_done';

      await pool.query(
        `UPDATE applications
           SET skill_match_score = ?,
               resume_score = ?,
               interview_score = ?,
               final_score = ?,
               ranking_stage = 'post_interview',
               status = ?
         WHERE id = ?`,
        [skillScore, resumeScore, overallInterviewScore, finalScore, newStatus, appId]
      );

      // Notify candidate of interview result
      const notifMsg = newStatus === 'offered'
        ? `Congratulations! You have received a job offer for ${row.jobTitle}. Check Offers tab.`
        : newStatus === 'rejected'
          ? `We regret to inform you that you were not selected for ${row.jobTitle}.`
          : `Your interview evaluation has been completed for ${row.jobTitle}. Score: ${overallInterviewScore}%`;

      await createNotification({
        userId: row.candidate_id,
        title: `Interview Result — ${row.jobTitle}`,
        message: notifMsg,
        type: newStatus === 'offered' ? 'offer' : newStatus === 'rejected' ? 'rejection' : 'interview',
        link: '/candidate/interviews',
      });

      return res.json({
        success: true,
        message: 'Interview evaluation saved.',
        interviewScore: overallInterviewScore,
        finalScore,
        applicationStatus: newStatus,
        breakdown: { technical: tech, communication: comm, problemSolving: prob },
      });
    }

    res.json({
      success: true,
      message: 'Interview evaluation saved.',
      interviewScore: overallInterviewScore,
    });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// GET /api/interviews/:interviewId — Single interview detail
// ─────────────────────────────────────────────────────────────────
router.get('/:interviewId', verifyToken, async (req, res, next) => {
  try {
    const [rows] = await pool.query(
      `SELECT i.*,
              u.full_name AS candidate_name, u.email AS candidate_email,
              j.title AS job_title, c.name AS company_name
         FROM interviews i
         JOIN applications a ON a.id = i.application_id
         JOIN users u ON u.id = a.candidate_id
         JOIN jobs j ON j.id = a.job_id
         JOIN companies c ON c.id = j.company_id
        WHERE i.id = ?`,
      [req.params.interviewId]
    );
    if (!rows.length) return res.status(404).json({ success: false, error: 'Interview not found.' });
    res.json({ success: true, data: rows[0] });
  } catch (err) {
    next(err);
  }
});

module.exports = router;
