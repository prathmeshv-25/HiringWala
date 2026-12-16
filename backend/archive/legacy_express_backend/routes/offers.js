const express = require('express');
const { pool } = require('../config/db');
const { verifyToken, requireRole } = require('../middleware/auth');
const { createNotification } = require('./notifications');

const router = express.Router();

async function getHRUser(uid) {
  const [rows] = await pool.query(
    `SELECT id, full_name FROM users WHERE firebase_uid = ? AND role = 'hr'`,
    [uid]
  );
  return rows[0] || null;
}

// ─────────────────────────────────────────────────────────────────
// POST /api/offers — HR drafts an offer letter
// ─────────────────────────────────────────────────────────────────
router.post('/', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const hrUser = await getHRUser(req.firebaseUser.uid);
    if (!hrUser) return res.status(404).json({ success: false, error: 'HR profile not found.' });

    const { applicationId, offeredSalary, joiningDate, designation, offerLetterText } = req.body;
    if (!applicationId || !offeredSalary || !joiningDate || !offerLetterText) {
      return res.status(400).json({
        success: false,
        error: 'applicationId, offeredSalary, joiningDate, and offerLetterText are required.',
      });
    }

    // Fetch application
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

    // Insert offer
    const [result] = await pool.query(
      `INSERT INTO offers
         (application_id, candidate_id, job_id, offered_salary, joining_date, designation, offer_letter_text, status)
       VALUES (?, ?, ?, ?, ?, ?, ?, 'draft')`,
      [applicationId, app.candidate_id, app.job_id, offeredSalary, joiningDate, designation || null, offerLetterText]
    );

    res.status(201).json({
      success: true,
      message: 'Offer letter drafted successfully.',
      offerId: result.insertId,
    });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// POST /api/offers/:id/release — HR releases/publishes the offer
// ─────────────────────────────────────────────────────────────────
router.post('/:id/release', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const hrUser = await getHRUser(req.firebaseUser.uid);
    if (!hrUser) return res.status(404).json({ success: false, error: 'HR profile not found.' });

    const [offerRows] = await pool.query(
      `SELECT o.*, u.full_name AS candidateName, j.title AS jobTitle
         FROM offers o
         JOIN users u ON u.id = o.candidate_id
         JOIN jobs j ON j.id = o.job_id
        WHERE o.id = ?`,
      [req.params.id]
    );
    if (!offerRows.length) return res.status(404).json({ success: false, error: 'Offer not found.' });
    const offer = offerRows[0];

    if (offer.status === 'released' || offer.status === 'accepted') {
      return res.status(400).json({ success: false, error: `Offer is already "${offer.status}".` });
    }

    await pool.query(
      'UPDATE offers SET status = "released", released_at = NOW() WHERE id = ?',
      [req.params.id]
    );

    // Update application status to offered
    await pool.query(
      'UPDATE applications SET status = "offered" WHERE id = ?',
      [offer.application_id]
    );

    // Notify candidate
    await createNotification({
      userId: offer.candidate_id,
      title: `🎉 Offer Letter Released — ${offer.jobTitle}`,
      message: `Congratulations, ${offer.candidateName}! Your official offer letter for ${offer.jobTitle} has been released. Offered salary: ${offer.offered_salary}. Joining date: ${offer.joining_date}. Please review and respond in the Offers tab.`,
      type: 'offer',
      link: '/candidate/offers',
    });

    res.json({
      success: true,
      message: `Offer letter released to ${offer.candidateName}.`,
    });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// GET /api/offers/job/:jobId — HR: all offers for a job
// ─────────────────────────────────────────────────────────────────
router.get('/job/:jobId', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const [rows] = await pool.query(
      `SELECT
         o.id AS offer_id, o.application_id, o.offered_salary, o.joining_date,
         o.designation, o.offer_letter_text, o.status AS offer_status,
         o.released_at, o.responded_at, o.created_at,
         u.full_name AS candidate_name, u.email AS candidate_email,
         j.title AS job_title
       FROM offers o
       JOIN users u ON u.id = o.candidate_id
       JOIN jobs j ON j.id = o.job_id
       WHERE o.job_id = ?
       ORDER BY o.created_at DESC`,
      [req.params.jobId]
    );
    res.json({ success: true, data: rows });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// GET /api/offers/candidate — Candidate: their received offers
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
         o.id AS offer_id, o.application_id, o.offered_salary, o.joining_date,
         o.designation, o.offer_letter_text, o.status AS offer_status,
         o.released_at, o.responded_at, o.created_at,
         j.title AS job_title, j.location,
         c.name AS company_name, c.logo_url AS company_logo
       FROM offers o
       JOIN jobs j ON j.id = o.job_id
       JOIN companies c ON c.id = j.company_id
       WHERE o.candidate_id = ? AND o.status IN ('released','accepted','declined')
       ORDER BY o.released_at DESC`,
      [userRows[0].id]
    );
    res.json({ success: true, data: rows });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// POST /api/offers/:id/respond — Candidate accepts or declines offer
// ─────────────────────────────────────────────────────────────────
router.post('/:id/respond', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      'SELECT id FROM users WHERE firebase_uid = ? AND role = "candidate"',
      [req.firebaseUser.uid]
    );
    if (!userRows.length) return res.status(403).json({ success: false, error: 'Candidates only.' });
    const candidateId = userRows[0].id;

    const { response } = req.body; // 'accepted' | 'declined'
    if (!['accepted', 'declined'].includes(response)) {
      return res.status(400).json({ success: false, error: 'response must be "accepted" or "declined".' });
    }

    const [offerRows] = await pool.query(
      'SELECT * FROM offers WHERE id = ? AND candidate_id = ?',
      [req.params.id, candidateId]
    );
    if (!offerRows.length) return res.status(404).json({ success: false, error: 'Offer not found.' });
    const offer = offerRows[0];

    if (offer.status !== 'released') {
      return res.status(400).json({
        success: false,
        error: `Cannot respond to an offer in "${offer.status}" status. Only released offers can be responded to.`,
      });
    }

    await pool.query(
      'UPDATE offers SET status = ?, responded_at = NOW() WHERE id = ?',
      [response, req.params.id]
    );

    // Update application status
    const newAppStatus = response === 'accepted' ? 'hired' : 'rejected';
    await pool.query(
      'UPDATE applications SET status = ? WHERE id = ?',
      [newAppStatus, offer.application_id]
    );

    const [jobRows] = await pool.query('SELECT title FROM jobs WHERE id = ?', [offer.job_id]);
    const jobTitle = jobRows[0]?.title || 'the position';

    // Notify HR (find job recruiter)
    const [recruiterRows] = await pool.query(
      'SELECT recruiter_id FROM jobs WHERE id = ?',
      [offer.job_id]
    );
    if (recruiterRows.length) {
      await createNotification({
        userId: recruiterRows[0].recruiter_id,
        title: `Offer ${response === 'accepted' ? 'Accepted ✅' : 'Declined ❌'}`,
        message: `The candidate has ${response} the offer for ${jobTitle}.`,
        type: response === 'accepted' ? 'success' : 'info',
        link: '/hr/offers',
      });
    }

    res.json({
      success: true,
      message: `Offer ${response} successfully.`,
      applicationStatus: newAppStatus,
    });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// GET /api/offers/:id — Get single offer (full letter text)
// ─────────────────────────────────────────────────────────────────
router.get('/:id', verifyToken, async (req, res, next) => {
  try {
    const [rows] = await pool.query(
      `SELECT o.*,
              u.full_name AS candidate_name, u.email AS candidate_email,
              j.title AS job_title, j.location,
              c.name AS company_name, c.logo_url AS company_logo
         FROM offers o
         JOIN users u ON u.id = o.candidate_id
         JOIN jobs j ON j.id = o.job_id
         JOIN companies c ON c.id = j.company_id
        WHERE o.id = ?`,
      [req.params.id]
    );
    if (!rows.length) return res.status(404).json({ success: false, error: 'Offer not found.' });
    res.json({ success: true, data: rows[0] });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// PATCH /api/offers/:id — HR edits a draft offer
// ─────────────────────────────────────────────────────────────────
router.patch('/:id', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const [offerRows] = await pool.query('SELECT status FROM offers WHERE id = ?', [req.params.id]);
    if (!offerRows.length) return res.status(404).json({ success: false, error: 'Offer not found.' });
    if (offerRows[0].status !== 'draft') {
      return res.status(400).json({ success: false, error: 'Only draft offers can be edited.' });
    }

    const { offeredSalary, joiningDate, designation, offerLetterText } = req.body;
    const updates = {};
    if (offeredSalary   !== undefined) updates.offered_salary    = offeredSalary;
    if (joiningDate     !== undefined) updates.joining_date      = joiningDate;
    if (designation     !== undefined) updates.designation       = designation;
    if (offerLetterText !== undefined) updates.offer_letter_text = offerLetterText;

    if (Object.keys(updates).length) {
      const clauses = Object.keys(updates).map(k => `${k} = ?`).join(', ');
      await pool.query(`UPDATE offers SET ${clauses} WHERE id = ?`, [...Object.values(updates), req.params.id]);
    }

    res.json({ success: true, message: 'Offer updated.' });
  } catch (err) {
    next(err);
  }
});

module.exports = router;
