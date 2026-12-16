const express = require('express');
const { pool } = require('../config/db');
const { verifyToken } = require('../middleware/auth');

const router = express.Router();

/**
 * Helper: Create a notification in MySQL DB
 */
async function createNotification({ userId, title, message, type = 'info', link = null }) {
  if (!userId) return null;
  try {
    const [result] = await pool.query(
      `INSERT INTO notifications (user_id, title, message, type, link, is_read)
       VALUES (?, ?, ?, ?, ?, FALSE)`,
      [userId, title, message, type, link]
    );
    return result.insertId;
  } catch (err) {
    console.warn('⚠️  Failed to insert notification into DB:', err.message);
    return null;
  }
}

/**
 * GET /api/notifications
 * Fetch logged-in user's notifications
 */
router.get('/', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      'SELECT id FROM users WHERE firebase_uid = ?',
      [req.firebaseUser.uid]
    );

    if (!userRows.length) {
      return res.status(404).json({ success: false, error: 'User not found.' });
    }
    const userId = userRows[0].id;

    const [rows] = await pool.query(
      `SELECT id, title, message, type, link, is_read AS isRead, created_at AS createdAt
       FROM notifications
       WHERE user_id = ?
       ORDER BY created_at DESC
       LIMIT 50`,
      [userId]
    );

    const unreadCount = rows.filter(n => !n.isRead).length;

    res.json({
      success: true,
      data: rows,
      unreadCount,
    });
  } catch (err) {
    if (err.name === 'AggregateError' || err.code === 'ECONNREFUSED' || err.message?.includes('ECONNREFUSED')) {
      return res.json({
        success: true,
        data: [],
        unreadCount: 0,
        offline: true,
      });
    }
    next(err);
  }
});

/**
 * PATCH /api/notifications/:id/read
 * Mark a single notification as read
 */
router.patch('/:id/read', verifyToken, async (req, res, next) => {
  try {
    const { id } = req.params;
    const [userRows] = await pool.query(
      'SELECT id FROM users WHERE firebase_uid = ?',
      [req.firebaseUser.uid]
    );
    if (!userRows.length) {
      return res.status(404).json({ success: false, error: 'User not found.' });
    }
    const userId = userRows[0].id;

    await pool.query(
      'UPDATE notifications SET is_read = TRUE WHERE id = ? AND user_id = ?',
      [id, userId]
    );

    res.json({ success: true, message: 'Notification marked as read.' });
  } catch (err) {
    next(err);
  }
});

/**
 * PATCH /api/notifications/read-all
 * Mark all user notifications as read
 */
router.patch('/read-all', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      'SELECT id FROM users WHERE firebase_uid = ?',
      [req.firebaseUser.uid]
    );
    if (!userRows.length) {
      return res.status(404).json({ success: false, error: 'User not found.' });
    }
    const userId = userRows[0].id;

    await pool.query(
      'UPDATE notifications SET is_read = TRUE WHERE user_id = ?',
      [userId]
    );

    res.json({ success: true, message: 'All notifications marked as read.' });
  } catch (err) {
    next(err);
  }
});

module.exports = {
  router,
  createNotification,
};
