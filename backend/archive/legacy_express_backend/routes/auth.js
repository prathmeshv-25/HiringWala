const express = require('express');
const { pool } = require('../config/db');
const { verifyToken } = require('../middleware/auth');

const router = express.Router();

/**
 * POST /api/auth/register
 *
 * Called by the frontend immediately after createUserWithEmailAndPassword.
 * Saves the user's profile to MySQL.
 *
 * Body:
 *   role         — 'candidate' | 'hr'
 *   name         — full name
 *   email        — email (should match Firebase email)
 *
 *   Candidate only:
 *     phone, college
 *
 *   HR only:
 *     companyName, companyEmail, jobTitle
 */
router.post('/register', verifyToken, async (req, res, next) => {
  const { uid, email: firebaseEmail } = req.firebaseUser;
  const { role, name, email, phone, college, companyName, companyEmail, jobTitle } = req.body;

  // Basic validation
  if (!role || !['candidate', 'hr'].includes(role)) {
    return res.status(400).json({ success: false, error: 'role must be "candidate" or "hr".' });
  }
  if (!name || typeof name !== 'string' || !name.trim()) {
    return res.status(400).json({ success: false, error: 'name is required.' });
  }

  const userEmail = (email || firebaseEmail || '').trim().toLowerCase();

  try {
    let companyId = null;

    // ── HR: upsert the company record first ──────────────────
    if (role === 'hr' && companyName) {
      const [existing] = await pool.query(
        'SELECT id FROM companies WHERE name = ?',
        [companyName.trim()]
      );

      if (existing.length > 0) {
        companyId = existing[0].id;
      } else {
        const [result] = await pool.query(
          'INSERT INTO companies (name, contact_email) VALUES (?, ?)',
          [companyName.trim(), (companyEmail || userEmail) || null]
        );
        companyId = result.insertId;
      }
    }

    // ── Insert user ──────────────────────────────────────────
    const [result] = await pool.query(
      `INSERT INTO users
         (firebase_uid, email, full_name, role, phone, college, company_id, company_email, job_title)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      [
        uid,
        userEmail,
        name.trim(),
        role,
        phone   || null,
        college || null,
        companyId,
        companyEmail ? companyEmail.trim().toLowerCase() : null,
        jobTitle ? jobTitle.trim() : null,
      ]
    );

    const userId = result.insertId;

    // Return the created profile
    const [rows] = await pool.query(
      `SELECT u.*, c.name AS company_name
       FROM users u
       LEFT JOIN companies c ON c.id = u.company_id
       WHERE u.id = ?`,
      [userId]
    );

    res.status(201).json({
      success: true,
      message: 'Profile created successfully.',
      user: rows[0],
    });
  } catch (err) {
    // Duplicate uid or email
    if (err.code === 'ER_DUP_ENTRY') {
      return res.status(409).json({
        success: false,
        error: 'A user with this email or Firebase UID already exists.',
      });
    }
    next(err);
  }
});

module.exports = router;
