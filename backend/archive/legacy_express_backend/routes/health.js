const express = require('express');
const { pool } = require('../config/db');

const router = express.Router();

/**
 * GET /api/health
 * Returns server + database status.
 * Used to verify the backend is running and MySQL is connected.
 */
router.get('/', async (req, res, next) => {
  try {
    // Lightweight query to verify DB connectivity
    await pool.query('SELECT 1');

    res.json({
      success: true,
      status: 'ok',
      message: 'HiringWala API is running',
      database: 'connected',
      timestamp: new Date().toISOString(),
      environment: process.env.NODE_ENV || 'development',
    });
  } catch (err) {
    // DB is down but server is up — return degraded status with clear guidance
    res.status(503).json({
      success: false,
      status: 'degraded',
      message: 'HiringWala API is running but database is unreachable. Please ensure MySQL is running.',
      database: 'disconnected',
      error: err.message || err.code || 'ECONNREFUSED: Connection refused at 127.0.0.1:3306',
      tip: 'Start MySQL in XAMPP / Windows Services and check DB credentials in backend/.env',
      timestamp: new Date().toISOString(),
    });
  }
});

module.exports = router;
