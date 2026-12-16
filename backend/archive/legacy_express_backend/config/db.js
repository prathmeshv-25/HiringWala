require('dotenv').config();
const mysql = require('mysql2/promise');

// MySQL connection pool — reuse connections across requests
const pool = mysql.createPool({
  host:     process.env.DB_HOST     || 'localhost',
  port:     parseInt(process.env.DB_PORT || '3306', 10),
  user:     process.env.DB_USER     || 'root',
  password: process.env.DB_PASSWORD || '',
  database: process.env.DB_NAME     || 'hiringwala',
  waitForConnections: true,
  connectionLimit: 10,
  queueLimit: 0,
  // Return JS Date objects for datetime columns
  dateStrings: false,
});

/**
 * Test the DB connection on startup.
 * Throws if the database is unreachable.
 */
async function testConnection() {
  const conn = await pool.getConnection();
  console.log(`✅  MySQL connected → ${process.env.DB_HOST}:${process.env.DB_PORT} / ${process.env.DB_NAME}`);
  conn.release();
}

module.exports = { pool, testConnection };
