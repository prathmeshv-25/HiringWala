const express = require('express');
const { pool } = require('../config/db');
const { verifyToken, requireRole } = require('../middleware/auth');
const { analyzeResume } = require('../utils/resumeAnalyzer');
const { computeSemanticMatch } = require('../utils/semanticAnalyzer');

const router = express.Router();

function parseSkills(skillsStr) {
  if (!skillsStr) return [];
  return skillsStr.split(',').map(s => s.trim()).filter(Boolean);
}

/**
 * Combined Phase 6 (Rule-Based Keyword Matching) + Phase 7 (AI Semantic Sentence Transformer Match)
 */
async function analyzeResumeFull(resumeText, jobRequirements, jobText = '') {
  const ruleResult = analyzeResume(resumeText, jobRequirements);

  const targetJobText = jobText || (jobRequirements?.requiredSkills || []).join(' ') + ' ' + (jobRequirements?.title || '');
  const semanticResult = await computeSemanticMatch(resumeText, targetJobText);

  const compositeScore = Math.round(
    0.50 * ruleResult.overallScore + 0.50 * semanticResult.semanticScore
  );

  const breakdown = {
    ...ruleResult.breakdown,
    semanticMatch: {
      score: semanticResult.semanticScore,
      cosineSimilarity: semanticResult.rawCosineSimilarity,
      model: semanticResult.model,
      vectorDim: semanticResult.vectorDim,
      isTransformerModel: semanticResult.isTransformerModel,
    },
    composite: {
      ruleScore: ruleResult.overallScore,
      semanticScore: semanticResult.semanticScore,
      finalScore: compositeScore,
    },
  };

  const summary = `Rule match: ${ruleResult.overallScore}%, AI Semantic Cosine Fit: ${semanticResult.semanticScore}% (${semanticResult.model}). Composite Score: ${compositeScore}%.`;

  return {
    overallScore: compositeScore,
    ruleScore: ruleResult.overallScore,
    semanticScore: semanticResult.semanticScore,
    rawCosineSimilarity: semanticResult.rawCosineSimilarity,
    summary,
    breakdown,
    extractedSkills: ruleResult.extractedSkills,
  };
}

// ─────────────────────────────────────────────────────────────────
// POST /api/analysis/score
//
// Ad-hoc analysis: pass resumeText + jobId, get instant AI score back.
// ─────────────────────────────────────────────────────────────────
router.post('/score', verifyToken, async (req, res, next) => {
  try {
    const { resumeText, jobId } = req.body;

    if (!resumeText || typeof resumeText !== 'string') {
      return res.status(400).json({ success: false, error: 'resumeText (string) is required.' });
    }

    let jobRequirements = {};
    let jobText = '';

    if (jobId) {
      const [jobRows] = await pool.query(
        'SELECT title, description, skills_required, experience_min, experience_level FROM jobs WHERE id = ?',
        [jobId]
      );
      if (jobRows.length) {
        const j = jobRows[0];
        const levelMap = { Entry: 0, Mid: 2, Senior: 5, Lead: 8, Executive: 12 };
        jobRequirements = {
          title:                 j.title,
          requiredSkills:        parseSkills(j.skills_required),
          minExperienceYears:    j.experience_min || levelMap[j.experience_level] || 0,
          requiredEducationLevel: 2,
        };
        jobText = `${j.title} ${j.description || ''} ${j.skills_required || ''}`;
      }
    }

    const result = await analyzeResumeFull(resumeText, jobRequirements, jobText);
    res.json({ success: true, data: result });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// POST /api/analysis/application/:id
//
// HR or system triggers full analysis on an existing application.
// ─────────────────────────────────────────────────────────────────
router.post('/application/:id', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const appId = req.params.id;

    const [rows] = await pool.query(
      `SELECT
         a.id, a.resume_raw_text AS app_resume_text,
         j.title AS job_title, j.description AS job_description, j.skills_required, j.experience_min, j.experience_level,
         cp.resume_raw_text AS profile_resume_text
       FROM applications a
       JOIN jobs j ON j.id = a.job_id
       LEFT JOIN candidate_profiles cp ON cp.user_id = a.candidate_id
       WHERE a.id = ?`,
      [appId]
    );

    if (!rows.length) {
      return res.status(404).json({ success: false, error: 'Application not found.' });
    }

    const row = rows[0];
    const resumeText = row.app_resume_text || row.profile_resume_text || '';
    if (!resumeText) {
      return res.status(400).json({
        success: false,
        error: 'No resume text found for this application. Candidate must upload a PDF resume first.',
      });
    }

    const levelMap = { Entry: 0, Mid: 2, Senior: 5, Lead: 8, Executive: 12 };
    const jobRequirements = {
      title:                 row.job_title,
      requiredSkills:        parseSkills(row.skills_required),
      minExperienceYears:    row.experience_min || levelMap[row.experience_level] || 0,
      requiredEducationLevel: 2,
    };
    const jobText = `${row.job_title} ${row.job_description || ''} ${row.skills_required || ''}`;

    const analysis = await analyzeResumeFull(resumeText, jobRequirements, jobText);

    await pool.query(
      `UPDATE applications
       SET ai_score = ?, semantic_score = ?, composite_score = ?, ai_notes = ?, analysis_data = ?
       WHERE id = ?`,
      [
        analysis.ruleScore,
        analysis.semanticScore,
        analysis.overallScore,
        analysis.summary,
        JSON.stringify(analysis.breakdown),
        appId,
      ]
    );

    res.json({ success: true, data: { appId, ...analysis } });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// GET /api/analysis/application/:id
// ─────────────────────────────────────────────────────────────────
router.get('/application/:id', verifyToken, async (req, res, next) => {
  try {
    const [rows] = await pool.query(
      `SELECT a.ai_score, a.semantic_score, a.composite_score, a.ai_notes, a.analysis_data, a.candidate_id,
              j.title AS job_title, j.skills_required
       FROM applications a
       JOIN jobs j ON j.id = a.job_id
       WHERE a.id = ?`,
      [req.params.id]
    );
    if (!rows.length) return res.status(404).json({ success: false, error: 'Application not found.' });

    const app = rows[0];
    const uid = req.firebaseUser.uid;

    const [userRows] = await pool.query(
      'SELECT id, role FROM users WHERE firebase_uid = ?', [uid]
    );
    if (!userRows.length) return res.status(403).json({ success: false, error: 'Unauthorized.' });

    const reqUser = userRows[0];
    if (reqUser.role === 'candidate' && reqUser.id !== app.candidate_id) {
      return res.status(403).json({ success: false, error: 'Access denied.' });
    }

    res.json({
      success: true,
      data: {
        jobTitle:       app.job_title,
        aiScore:        app.composite_score || app.ai_score,
        ruleScore:      app.ai_score,
        semanticScore:  app.semantic_score,
        summary:        app.ai_notes,
        breakdown:      app.analysis_data ? JSON.parse(app.analysis_data) : null,
        requiredSkills: parseSkills(app.skills_required),
      },
    });
  } catch (err) {
    next(err);
  }
});

// ─────────────────────────────────────────────────────────────────
// POST /api/analysis/batch/:jobId  — HR bulk score
// ─────────────────────────────────────────────────────────────────
router.post('/batch/:jobId', verifyToken, requireRole('hr'), async (req, res, next) => {
  try {
    const jobId = req.params.jobId;

    const [jobRows] = await pool.query(
      'SELECT title, description, skills_required, experience_min, experience_level, recruiter_id FROM jobs WHERE id = ?',
      [jobId]
    );
    if (!jobRows.length) return res.status(404).json({ success: false, error: 'Job not found.' });

    const levelMap = { Entry: 0, Mid: 2, Senior: 5, Lead: 8, Executive: 12 };
    const job = jobRows[0];
    const jobRequirements = {
      title:                 job.title,
      requiredSkills:        parseSkills(job.skills_required),
      minExperienceYears:    job.experience_min || levelMap[job.experience_level] || 0,
      requiredEducationLevel: 2,
    };
    const jobText = `${job.title} ${job.description || ''} ${job.skills_required || ''}`;

    const [apps] = await pool.query(
      `SELECT
         a.id, a.candidate_id,
         a.resume_raw_text AS app_resume_text,
         cp.resume_raw_text AS profile_resume_text
       FROM applications a
       LEFT JOIN candidate_profiles cp ON cp.user_id = a.candidate_id
       WHERE a.job_id = ?`,
      [jobId]
    );

    if (!apps.length) {
      return res.json({ success: true, processed: 0, message: 'No applications found for this job.' });
    }

    const results = [];
    for (const app of apps) {
      const resumeText = app.app_resume_text || app.profile_resume_text || '';
      if (!resumeText) {
        results.push({ appId: app.id, status: 'skipped', reason: 'No resume text' });
        continue;
      }

      const analysis = await analyzeResumeFull(resumeText, jobRequirements, jobText);

      await pool.query(
        `UPDATE applications
         SET ai_score = ?, semantic_score = ?, composite_score = ?, ai_notes = ?, analysis_data = ?
         WHERE id = ?`,
        [
          analysis.ruleScore,
          analysis.semanticScore,
          analysis.overallScore,
          analysis.summary,
          JSON.stringify(analysis.breakdown),
          app.id,
        ]
      );

      results.push({ appId: app.id, status: 'scored', overallScore: analysis.overallScore, semanticScore: analysis.semanticScore });
    }

    res.json({
      success: true,
      jobId,
      processed: results.filter(r => r.status === 'scored').length,
      skipped:   results.filter(r => r.status === 'skipped').length,
      results,
    });
  } catch (err) {
    next(err);
  }
});

module.exports = router;
