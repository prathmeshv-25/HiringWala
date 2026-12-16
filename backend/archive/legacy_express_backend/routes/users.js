const express = require('express');
const { pool } = require('../config/db');
const { verifyToken } = require('../middleware/auth');

const router = express.Router();

/**
 * GET /api/users/me
 *
 * Returns the current user's MySQL profile.
 * Called by AuthContext on every page load to restore session data.
 */
router.get('/me', verifyToken, async (req, res, next) => {
  try {
    const [rows] = await pool.query(
      `SELECT u.*, c.name AS company_name, c.contact_email AS company_contact_email
       FROM users u
       LEFT JOIN companies c ON c.id = u.company_id
       WHERE u.firebase_uid = ?`,
      [req.firebaseUser.uid]
    );

    if (!rows.length) {
      return res.status(404).json({
        success: false,
        error: 'User profile not found. Please complete registration.',
      });
    }

    // Strip the password hash if ever stored (not the case here, but good practice)
    const user = { ...rows[0] };
    delete user.password_hash;

    res.json({ success: true, user });
  } catch (err) {
    // If DB is offline/unreachable, gracefully return fallback info from Firebase token
    if (err.name === 'AggregateError' || err.code === 'ECONNREFUSED' || err.message?.includes('ECONNREFUSED')) {
      const fbUser = req.firebaseUser;
      const isHr = fbUser.email?.includes('hr') || fbUser.email?.includes('recruiter');
      return res.json({
        success: true,
        offline: true,
        user: {
          firebase_uid: fbUser.uid,
          email: fbUser.email,
          full_name: fbUser.displayName || fbUser.email?.split('@')[0] || 'User',
          role: isHr ? 'hr' : 'candidate',
        },
      });
    }
    next(err);
  }
});

/**
 * PATCH /api/users/me
 *
 * Updates the current user's profile fields.
 * Candidates can update: full_name, phone, college, degree, graduation_year
 * HR can update: full_name, job_title, company_id
 */
router.patch('/me', verifyToken, async (req, res, next) => {
  const allowed = ['full_name', 'phone', 'college', 'degree', 'graduation_year', 'job_title', 'avatar_url'];
  const updates = {};

  for (const key of allowed) {
    if (req.body[key] !== undefined) {
      updates[key] = req.body[key];
    }
  }

  if (Object.keys(updates).length === 0) {
    return res.status(400).json({ success: false, error: 'No valid fields to update.' });
  }

  try {
    const setClauses = Object.keys(updates).map((k) => `${k} = ?`).join(', ');
    const values     = [...Object.values(updates), req.firebaseUser.uid];

    await pool.query(
      `UPDATE users SET ${setClauses} WHERE firebase_uid = ?`,
      values
    );

    // Return fresh profile
    const [rows] = await pool.query(
      `SELECT u.*, c.name AS company_name
       FROM users u
       LEFT JOIN companies c ON c.id = u.company_id
       WHERE u.firebase_uid = ?`,
      [req.firebaseUser.uid]
    );

    res.json({ success: true, user: rows[0] });
  } catch (err) {
    next(err);
  }
});

module.exports = router;
