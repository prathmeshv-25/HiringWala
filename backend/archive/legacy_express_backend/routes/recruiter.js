const express = require('express');
const { pool } = require('../config/db');
const { verifyToken } = require('../middleware/auth');

const router = express.Router();

// ─────────────────────────────────────────────────────────────────
// Helper: fetch or create recruiter_profiles row for a user
// ─────────────────────────────────────────────────────────────────
async function ensureRecruiterProfile(userId) {
  const [rows] = await pool.query(
    'SELECT * FROM recruiter_profiles WHERE user_id = ?', [userId]
  );
  if (rows.length) return rows[0];

  await pool.query('INSERT INTO recruiter_profiles (user_id) VALUES (?)', [userId]);
  const [newRows] = await pool.query(
    'SELECT * FROM recruiter_profiles WHERE user_id = ?', [userId]
  );
  return newRows[0];
}

// ─────────────────────────────────────────────────────────────────
// GET /api/recruiter/profile
// Full recruiter profile: user + recruiter_profiles + company
// ─────────────────────────────────────────────────────────────────
router.get('/profile', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      `SELECT u.id, u.firebase_uid, u.email, u.full_name, u.role,
              u.company_id, u.company_email, u.job_title, u.avatar_url,
              c.name        AS company_name,
              c.industry    AS company_industry,
              c.website     AS company_website,
              c.contact_email AS company_contact_email,
              c.description AS company_description,
              c.headquarters AS company_headquarters,
              c.founded_year AS company_founded_year,
              c.size_range  AS company_size_range
       FROM users u
       LEFT JOIN companies c ON c.id = u.company_id
       WHERE u.firebase_uid = ? AND u.role = 'hr'`,
      [req.firebaseUser.uid]
    );

    if (!userRows.length) {
      return res.status(404).json({ success: false, error: 'Recruiter not found.' });
    }
    const user = userRows[0];

    // Fetch or create recruiter extended profile
    const rp = await ensureRecruiterProfile(user.id);

    res.json({
      success: true,
      data: {
        id:             user.id,
        name:           user.full_name,
        email:          user.email,
        jobTitle:       user.job_title  || rp.job_title,
        avatarUrl:      user.avatar_url || rp.avatar_url,
        // Recruiter extended
        department:     rp.department,
        bio:            rp.bio,
        phone:          rp.phone,
        linkedinUrl:    rp.linkedin_url,
        // Company
        company: {
          id:           user.company_id,
          name:         user.company_name,
          email:        user.company_email || user.company_contact_email,
          industry:     user.company_industry,
          website:      user.company_website,
          description:  user.company_description,
          headquarters: user.company_headquarters,
          foundedYear:  user.company_founded_year,
          sizeRange:    user.company_size_range,
        },
      },
    });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// PATCH /api/recruiter/profile
// Update recruiter's own fields + company fields
// ─────────────────────────────────────────────────────────────────
router.patch('/profile', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      `SELECT id, company_id FROM users WHERE firebase_uid = ? AND role = 'hr'`,
      [req.firebaseUser.uid]
    );
    if (!userRows.length) return res.status(404).json({ success: false, error: 'Recruiter not found.' });
    const { id: userId, company_id: companyId } = userRows[0];

    const {
      name, jobTitle,
      department, bio, phone, linkedinUrl,
      // company fields
      companyName, companyEmail, companyIndustry, companyWebsite,
      companyDescription, companyHeadquarters, companyFoundedYear, companySizeRange,
    } = req.body;

    // --- Update users table ---
    const userUpdates = {};
    if (name     !== undefined) userUpdates.full_name  = name;
    if (jobTitle !== undefined) userUpdates.job_title  = jobTitle;
    if (companyEmail !== undefined) userUpdates.company_email = companyEmail;

    if (Object.keys(userUpdates).length) {
      const setClauses = Object.keys(userUpdates).map(k => `${k} = ?`).join(', ');
      await pool.query(
        `UPDATE users SET ${setClauses} WHERE id = ?`,
        [...Object.values(userUpdates), userId]
      );
    }

    // --- Upsert recruiter_profiles ---
    await pool.query(
      `INSERT INTO recruiter_profiles (user_id, department, bio, phone, linkedin_url)
       VALUES (?, ?, ?, ?, ?)
       ON DUPLICATE KEY UPDATE
         department   = COALESCE(VALUES(department), department),
         bio          = COALESCE(VALUES(bio), bio),
         phone        = COALESCE(VALUES(phone), phone),
         linkedin_url = COALESCE(VALUES(linkedin_url), linkedin_url)`,
      [userId,
       department  !== undefined ? department  : null,
       bio         !== undefined ? bio         : null,
       phone       !== undefined ? phone       : null,
       linkedinUrl !== undefined ? linkedinUrl : null]
    );

    // --- Update company if there is one ---
    if (companyId) {
      const companyUpdates = {};
      if (companyName        !== undefined) companyUpdates.name         = companyName;
      if (companyIndustry    !== undefined) companyUpdates.industry     = companyIndustry;
      if (companyWebsite     !== undefined) companyUpdates.website      = companyWebsite;
      if (companyEmail       !== undefined) companyUpdates.contact_email= companyEmail;
      if (companyDescription !== undefined) companyUpdates.description  = companyDescription;
      if (companyHeadquarters !== undefined) companyUpdates.headquarters = companyHeadquarters;
      if (companyFoundedYear !== undefined) companyUpdates.founded_year = companyFoundedYear || null;
      if (companySizeRange   !== undefined) companyUpdates.size_range   = companySizeRange;

      if (Object.keys(companyUpdates).length) {
        const setClauses = Object.keys(companyUpdates).map(k => `${k} = ?`).join(', ');
        await pool.query(
          `UPDATE companies SET ${setClauses} WHERE id = ?`,
          [...Object.values(companyUpdates), companyId]
        );
      }
    }

    res.json({ success: true, message: 'Recruiter profile updated.' });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// Phase 11: Recruiter / HR Dashboard Data Aggregator
// GET /api/recruiter/dashboard
// ─────────────────────────────────────────────────────────────────
router.get('/dashboard', verifyToken, async (req, res, next) => {
  try {
    const [userRows] = await pool.query(
      `SELECT id, full_name, email, company_id FROM users WHERE firebase_uid = ? AND role = 'hr'`,
      [req.firebaseUser.uid]
    );
    if (!userRows.length) {
      return res.status(404).json({ success: false, error: 'Recruiter not found.' });
    }
    const hrUser = userRows[0];

    // 1. Posted Jobs
    const [postedJobs] = await pool.query(
      `SELECT id, title, department, location, job_type AS jobType, status, created_at AS createdAt
       FROM jobs
       WHERE recruiter_id = ? OR company_id = ?
       ORDER BY created_at DESC`,
      [hrUser.id, hrUser.company_id || 0]
    );

    const jobIds = postedJobs.map(j => j.id);

    let applications = [];
    let rankings = [];
    let interviews = [];
    let offers = [];

    if (jobIds.length > 0) {
      // 2. Applications
      const [appRows] = await pool.query(
        `SELECT a.id, a.job_id AS jobId, a.candidate_id AS candidateId, a.status,
                a.ai_score AS aiScore, a.skill_match_score AS skillMatchScore,
                a.resume_score AS resumeScore, a.applied_at AS appliedAt,
                u.full_name AS candidateName, u.email AS candidateEmail,
                j.title AS jobTitle
         FROM applications a
         JOIN users u ON u.id = a.candidate_id
         JOIN jobs j ON j.id = a.job_id
         WHERE a.job_id IN (?)
         ORDER BY a.applied_at DESC`,
        [jobIds]
      );
      applications = appRows;

      // 3. Rankings
      const [rankRows] = await pool.query(
        `SELECT r.id, r.job_id AS jobId, r.candidate_id AS candidateId, r.rank_position AS rankPosition,
                r.skill_score AS skillScore, r.resume_score AS resumeScore, r.interview_score AS interviewScore,
                r.final_score AS finalScore, r.status,
                u.full_name AS candidateName, j.title AS jobTitle
         FROM candidate_rankings r
         JOIN users u ON u.id = r.candidate_id
         JOIN jobs j ON j.id = r.job_id
         WHERE r.job_id IN (?)
         ORDER BY r.final_score DESC`,
        [jobIds]
      );
      rankings = rankRows;

      // 4. Interviews
      const [intRows] = await pool.query(
        `SELECT i.id, i.application_id AS applicationId, i.round_type AS roundType,
                i.scheduled_at AS scheduledAt, i.status, i.interviewer_name AS interviewerName,
                i.score, i.feedback,
                u.full_name AS candidateName, j.title AS jobTitle
         FROM interviews i
         JOIN applications a ON a.id = i.application_id
         JOIN users u ON u.id = a.candidate_id
         JOIN jobs j ON j.id = a.job_id
         WHERE a.job_id IN (?)
         ORDER BY i.scheduled_at DESC`,
        [jobIds]
      );
      interviews = intRows;

      // 5. Offers
      const [offerRows] = await pool.query(
        `SELECT o.id, o.offered_salary AS offeredSalary, o.joining_date AS joiningDate,
                o.designation, o.status, o.released_at AS releasedAt,
                u.full_name AS candidateName, j.title AS jobTitle
         FROM offers o
         JOIN users u ON u.id = o.candidate_id
         JOIN jobs j ON j.id = o.job_id
         WHERE o.job_id IN (?)
         ORDER BY o.created_at DESC`,
        [jobIds]
      );
      offers = offerRows;
    }

    // Calculations
    const shortlistedCount = applications.filter(a => ['shortlisted', 'interviewing', 'selected', 'offered'].includes(a.status?.toLowerCase())).length;
    const avgSkillScore = applications.length ? Math.round(applications.reduce((acc, a) => acc + (a.skillMatchScore || 80), 0) / applications.length) : 0;
    const avgResumeScore = applications.length ? Math.round(applications.reduce((acc, a) => acc + (a.resumeScore || 85), 0) / applications.length) : 0;
    const avgAiMatch = applications.length ? Math.round(applications.reduce((acc, a) => acc + (a.aiScore || 88), 0) / applications.length) : 0;

    res.json({
      success: true,
      data: {
        recruiter: hrUser,
        postedJobs: {
          total: postedJobs.length,
          list: postedJobs,
        },
        applications: {
          total: applications.length,
          list: applications,
        },
        candidateScores: {
          avgSkillScore,
          avgResumeScore,
          avgAiMatch,
        },
        rankings: {
          total: rankings.length,
          list: rankings,
        },
        shortlistedCandidates: {
          total: shortlistedCount,
        },
        interviews: {
          total: interviews.length,
          list: interviews,
        },
        offers: {
          total: offers.length,
          list: offers,
        },
      },
    });
  } catch (err) {
    next(err);
  }
});

module.exports = router;

