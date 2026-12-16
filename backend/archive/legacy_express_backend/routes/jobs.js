const express = require('express');
const { pool } = require('../config/db');
const { verifyToken, requireRole } = require('../middleware/auth');

const router = express.Router();

// ─────────────────────────────────────────────────────────────────
// Helper: resolve a user's DB id + company_id from firebase_uid
// ─────────────────────────────────────────────────────────────────
async function getHRUser(uid) {
  const [rows] = await pool.query(
    `SELECT id, company_id FROM users WHERE firebase_uid = ? AND role = 'hr'`,
    [uid]
  );
  return rows[0] || null;
}

// ─────────────────────────────────────────────────────────────────
// GET /api/jobs  — public job listing (candidates browse)
// Query params: status, search, work_mode, job_type, experience_level
// ─────────────────────────────────────────────────────────────────
router.get('/', async (req, res, next) => {
  try {
    const { status = 'Active', search, work_mode, job_type, experience_level } = req.query;

    let sql = `
      SELECT
        j.*,
        c.name  AS company_name,
        c.industry AS company_industry,
        c.logo_url AS company_logo,
        u.full_name AS recruiter_name
      FROM jobs j
      JOIN companies c ON c.id = j.company_id
      JOIN users u     ON u.id = j.recruiter_id
      WHERE 1=1
    `;
    const params = [];

    if (status && status !== 'All') {
      sql += ' AND j.status = ?';
      params.push(status);
    }
    if (search) {
      sql += ' AND (j.title LIKE ? OR c.name LIKE ? OR j.department LIKE ?)';
      const like = `%${search}%`;
      params.push(like, like, like);
    }
    if (work_mode)        { sql += ' AND j.work_mode = ?';        params.push(work_mode); }
    if (job_type)         { sql += ' AND j.job_type = ?';         params.push(job_type); }
    if (experience_level) { sql += ' AND j.experience_level = ?'; params.push(experience_level); }

    sql += ' ORDER BY j.created_at DESC';

    const [rows] = await pool.query(sql, params);
    res.json({ success: true, data: rows });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// GET /api/jobs/:id  — single job detail (public)
// ─────────────────────────────────────────────────────────────────
router.get('/:id', async (req, res, next) => {
  try {
    const [rows] = await pool.query(
      `SELECT j.*,
              c.name AS company_name, c.industry AS company_industry,
              c.logo_url AS company_logo, c.website AS company_website,
              c.description AS company_about,
              u.full_name AS recruiter_name
       FROM jobs j
       JOIN companies c ON c.id = j.company_id
       JOIN users u     ON u.id = j.recruiter_id
       WHERE j.id = ?`,
      [req.params.id]
    );
    if (!rows.length) return res.status(404).json({ success: false, error: 'Job not found.' });
    res.json({ success: true, data: rows[0] });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// POST /api/jobs  — HR creates a job (HR only)
// ─────────────────────────────────────────────────────────────────
router.post('/', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const hrUser = await getHRUser(req.firebaseUser.uid);
    if (!hrUser) return res.status(404).json({ success: false, error: 'HR profile not found.' });

    const {
      title, department, description, requirements, responsibilities,
      skillsRequired, location, workMode, jobType, experienceLevel,
      experienceMin, experienceMax, salaryMin, salaryMax, openings,
      deadline, status,
    } = req.body;

    if (!title) return res.status(400).json({ success: false, error: 'title is required.' });
    if (!hrUser.company_id) return res.status(400).json({ success: false, error: 'HR user is not linked to a company.' });

    const [result] = await pool.query(
      `INSERT INTO jobs
         (recruiter_id, company_id, title, department, description, requirements, responsibilities,
          skills_required, location, work_mode, job_type, experience_level,
          experience_min, experience_max, salary_min, salary_max, openings, deadline, status)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      [
        hrUser.id, hrUser.company_id,
        title,
        department       || null,
        description      || null,
        requirements     || null,
        responsibilities || null,
        Array.isArray(skillsRequired) ? skillsRequired.join(',') : (skillsRequired || null),
        location         || null,
        workMode         || 'On-site',
        jobType          || 'Full-time',
        experienceLevel  || 'Entry',
        experienceMin    ?? 0,
        experienceMax    ?? 0,
        salaryMin        || null,
        salaryMax        || null,
        openings         || 1,
        deadline         || null,
        status           || 'Active',
      ]
    );

    const [jobRows] = await pool.query(
      `SELECT j.*, c.name AS company_name, c.logo_url AS company_logo
       FROM jobs j JOIN companies c ON c.id = j.company_id
       WHERE j.id = ?`,
      [result.insertId]
    );

    res.status(201).json({ success: true, data: jobRows[0] });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// PATCH /api/jobs/:id  — HR updates a job (only owner or same company)
// ─────────────────────────────────────────────────────────────────
router.patch('/:id', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const hrUser = await getHRUser(req.firebaseUser.uid);
    if (!hrUser) return res.status(404).json({ success: false, error: 'HR profile not found.' });

    // Ownership check
    const [jobRows] = await pool.query('SELECT recruiter_id FROM jobs WHERE id = ?', [req.params.id]);
    if (!jobRows.length) return res.status(404).json({ success: false, error: 'Job not found.' });
    if (jobRows[0].recruiter_id !== hrUser.id) {
      return res.status(403).json({ success: false, error: 'You can only edit your own job postings.' });
    }

    const {
      title, department, description, requirements, responsibilities,
      skillsRequired, location, workMode, jobType, experienceLevel,
      experienceMin, experienceMax, salaryMin, salaryMax, openings,
      deadline, status,
    } = req.body;

    const fields = {};
    if (title            !== undefined) fields.title            = title;
    if (department       !== undefined) fields.department       = department;
    if (description      !== undefined) fields.description      = description;
    if (requirements     !== undefined) fields.requirements     = requirements;
    if (responsibilities !== undefined) fields.responsibilities = responsibilities;
    if (skillsRequired   !== undefined) fields.skills_required  = Array.isArray(skillsRequired) ? skillsRequired.join(',') : skillsRequired;
    if (location         !== undefined) fields.location         = location;
    if (workMode         !== undefined) fields.work_mode        = workMode;
    if (jobType          !== undefined) fields.job_type         = jobType;
    if (experienceLevel  !== undefined) fields.experience_level = experienceLevel;
    if (experienceMin    !== undefined) fields.experience_min   = experienceMin;
    if (experienceMax    !== undefined) fields.experience_max   = experienceMax;
    if (salaryMin        !== undefined) fields.salary_min       = salaryMin;
    if (salaryMax        !== undefined) fields.salary_max       = salaryMax;
    if (openings         !== undefined) fields.openings         = openings;
    if (deadline         !== undefined) fields.deadline         = deadline || null;
    if (status           !== undefined) fields.status           = status;

    if (Object.keys(fields).length) {
      const setClauses = Object.keys(fields).map(k => `${k} = ?`).join(', ');
      await pool.query(
        `UPDATE jobs SET ${setClauses} WHERE id = ?`,
        [...Object.values(fields), req.params.id]
      );
    }

    const [updated] = await pool.query(
      `SELECT j.*, c.name AS company_name, c.logo_url AS company_logo
       FROM jobs j JOIN companies c ON c.id = j.company_id
       WHERE j.id = ?`,
      [req.params.id]
    );
    res.json({ success: true, data: updated[0] });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// PATCH /api/jobs/:id/status  — toggle Active / Closed (HR only)
// ─────────────────────────────────────────────────────────────────
router.patch('/:id/status', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const hrUser = await getHRUser(req.firebaseUser.uid);
    if (!hrUser) return res.status(404).json({ success: false, error: 'HR profile not found.' });

    const [jobRows] = await pool.query('SELECT recruiter_id, status FROM jobs WHERE id = ?', [req.params.id]);
    if (!jobRows.length) return res.status(404).json({ success: false, error: 'Job not found.' });
    if (jobRows[0].recruiter_id !== hrUser.id) {
      return res.status(403).json({ success: false, error: 'You can only manage your own job postings.' });
    }

    const newStatus = jobRows[0].status === 'Active' ? 'Closed' : 'Active';
    await pool.query('UPDATE jobs SET status = ? WHERE id = ?', [newStatus, req.params.id]);

    res.json({ success: true, status: newStatus });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// DELETE /api/jobs/:id  — HR deletes a job (owner only)
// ─────────────────────────────────────────────────────────────────
router.delete('/:id', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const hrUser = await getHRUser(req.firebaseUser.uid);
    if (!hrUser) return res.status(404).json({ success: false, error: 'HR profile not found.' });

    const [jobRows] = await pool.query('SELECT recruiter_id FROM jobs WHERE id = ?', [req.params.id]);
    if (!jobRows.length) return res.status(404).json({ success: false, error: 'Job not found.' });
    if (jobRows[0].recruiter_id !== hrUser.id) {
      return res.status(403).json({ success: false, error: 'You can only delete your own job postings.' });
    }

    await pool.query('DELETE FROM jobs WHERE id = ?', [req.params.id]);
    res.json({ success: true, message: 'Job deleted.' });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// GET /api/jobs/hr/mine  — HR: list only their own jobs
// ─────────────────────────────────────────────────────────────────
router.get('/hr/mine', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const hrUser = await getHRUser(req.firebaseUser.uid);
    if (!hrUser) return res.status(404).json({ success: false, error: 'HR profile not found.' });

    const [rows] = await pool.query(
      `SELECT j.*, c.name AS company_name, c.logo_url AS company_logo
       FROM jobs j JOIN companies c ON c.id = j.company_id
       WHERE j.recruiter_id = ?
       ORDER BY j.created_at DESC`,
      [hrUser.id]
    );
    res.json({ success: true, data: rows });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// GET /api/jobs/:id/applications  — HR: list all applicants for a job
// ─────────────────────────────────────────────────────────────────
router.get('/:id/applications', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const hrUser = await getHRUser(req.firebaseUser.uid);
    if (!hrUser) return res.status(404).json({ success: false, error: 'HR profile not found.' });

    // Ensure this HR owns the job
    const [jobRows] = await pool.query('SELECT recruiter_id FROM jobs WHERE id = ?', [req.params.id]);
    if (!jobRows.length) return res.status(404).json({ success: false, error: 'Job not found.' });
    if (jobRows[0].recruiter_id !== hrUser.id) {
      return res.status(403).json({ success: false, error: 'Access denied.' });
    }

    const [rows] = await pool.query(
      `SELECT a.*,
              u.full_name, u.email, u.phone, u.college,
              cp.location AS candidate_location, cp.about AS candidate_about,
              cp.linkedin_url, cp.github_url
       FROM applications a
       JOIN users u ON u.id = a.candidate_id
       LEFT JOIN candidate_profiles cp ON cp.user_id = a.candidate_id
       WHERE a.job_id = ?
       ORDER BY a.applied_at DESC`,
      [req.params.id]
    );
    res.json({ success: true, data: rows });
  } catch (err) {
    next(err);
  }
});

module.exports = router;
