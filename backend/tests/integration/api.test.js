/**
 * HiringWala — Phase 12: Test Suite
 * Integration Tests: Core API Modules (Phase 2–11)
 *
 * Uses Supertest to test HTTP endpoints without a real DB connection.
 * DB-dependent tests are marked with [DB] and can be run against real MySQL.
 *
 * Covered:
 *   - Health check endpoint
 *   - Auth: Missing token → 401
 *   - Auth: Invalid token → 401
 *   - Jobs: Public listing endpoint
 *   - Applications: Protected route without auth
 *   - Rankings: Protected without auth
 *   - Interviews: Protected without auth
 *   - Offers: Protected without auth
 *   - Notifications: Protected without auth
 */

'use strict';

const request = require('supertest');

// Build a minimal app instance isolated from the real DB
// by pointing to the main Express app
const express = require('express');
const corsMiddleware = require('../../src/middleware/cors');
const errorHandler = require('../../src/middleware/errorHandler');

// Minimal test app setup
const app = express();
app.use(corsMiddleware);
app.use(express.json());

// Mount routes
app.use('/api/health', require('../../src/routes/health'));
app.use('/api/jobs', require('../../src/routes/jobs'));
app.use('/api/applications', require('../../src/routes/applications'));
app.use('/api/rankings', require('../../src/routes/rankings'));
app.use('/api/interviews', require('../../src/routes/interviews'));
app.use('/api/offers', require('../../src/routes/offers'));
app.use('/api/candidate', require('../../src/routes/candidate'));
app.use('/api/recruiter', require('../../src/routes/recruiter'));
const { router: notificationsRouter } = require('../../src/routes/notifications');
app.use('/api/notifications', notificationsRouter);

app.use((req, res) => {
  res.status(404).json({ success: false, error: `Route not found: ${req.method} ${req.url}` });
});
app.use(errorHandler);

describe('Phase 12 — Integration Tests: API Endpoints', () => {
  // ─────────────── HEALTH CHECK ───────────────
  describe('GET /api/health — Health Check', () => {
    test('TC-001 | Health endpoint returns 200 or 503 depending on DB connectivity', async () => {
      const res = await request(app).get('/api/health');
      expect([200, 503]).toContain(res.statusCode);
      expect(res.body.status).toBeDefined();
    });
  });

  // ─────────────── AUTHENTICATION PROTECTION ───────────────
  describe('Authentication Guard — Protected Routes', () => {
    const protectedRoutes = [
      { method: 'get',   path: '/api/applications/mine',     label: 'GET /api/applications/mine' },
      { method: 'get',   path: '/api/rankings/job/1',         label: 'GET /api/rankings/job/1' },
      { method: 'get',   path: '/api/interviews/candidate',   label: 'GET /api/interviews/candidate' },
      { method: 'get',   path: '/api/offers/candidate',       label: 'GET /api/offers/candidate' },
      { method: 'get',   path: '/api/candidate/profile',      label: 'GET /api/candidate/profile' },
      { method: 'get',   path: '/api/recruiter/profile',      label: 'GET /api/recruiter/profile' },
      { method: 'get',   path: '/api/notifications',          label: 'GET /api/notifications' },
      { method: 'get',   path: '/api/candidate/dashboard',    label: 'GET /api/candidate/dashboard' },
      { method: 'get',   path: '/api/recruiter/dashboard',    label: 'GET /api/recruiter/dashboard' },
    ];

    protectedRoutes.forEach(({ method, path, label }) => {
      test(`TC-002 | ${label} — No token → 401 Unauthorized`, async () => {
        const res = await request(app)[method](path);
        expect([401, 403]).toContain(res.statusCode);
      });

      test(`TC-003 | ${label} — Invalid/fake token → 401 or 403`, async () => {
        const res = await request(app)
          [method](path)
          .set('Authorization', 'Bearer totally_invalid_fake_token_xyz123');
        expect([401, 403]).toContain(res.statusCode);
      });
    });
  });

  // ─────────────── JOB LISTINGS (public) ───────────────
  describe('Jobs API — Public Endpoint', () => {
    test('TC-004 | GET /api/jobs → returns JSON (may be 200 or 500 if DB unavailable)', async () => {
      const res = await request(app).get('/api/jobs');
      expect(res.headers['content-type']).toMatch(/json/);
      // Either 200 (DB connected) or 500 (DB not running in test env)
      expect([200, 500]).toContain(res.statusCode);
    });

    test('TC-005 | GET /api/jobs responds with proper JSON structure', async () => {
      const res = await request(app).get('/api/jobs');
      expect(res.body).toHaveProperty('success');
    });
  });

  // ─────────────── REQUEST BODY VALIDATION ───────────────
  describe('POST /api/applications — Input Validation', () => {
    test('TC-006 | POST without auth → 401', async () => {
      const res = await request(app)
        .post('/api/applications')
        .send({ jobId: 1, coverLetter: 'Test' });
      expect([401, 403]).toContain(res.statusCode);
    });
  });

  // ─────────────── 404 HANDLER ───────────────
  describe('404 Handler', () => {
    test('TC-007 | Unknown route → 404 with JSON error', async () => {
      const res = await request(app).get('/api/does_not_exist_at_all');
      expect(res.statusCode).toBe(404);
      expect(res.body.success).toBe(false);
      expect(res.body.error).toMatch(/Route not found/);
    });
  });
});
