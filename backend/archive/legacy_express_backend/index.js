require('dotenv').config();

const express = require('express');
const morgan  = require('morgan');

const corsMiddleware = require('./middleware/cors');
const errorHandler  = require('./middleware/errorHandler');

// ── Route modules ────────────────────────────────────────
const healthRouter    = require('./routes/health');
const authRouter      = require('./routes/auth');       // Phase 2
const usersRouter     = require('./routes/users');      // Phase 2
const candidateRouter    = require('./routes/candidate');    // Phase 3
const recruiterRouter    = require('./routes/recruiter');    // Phase 3
const jobsRouter         = require('./routes/jobs');         // Phase 4
const applicationsRouter = require('./routes/applications'); // Phase 4
const analysisRouter     = require('./routes/analysis');     // Phase 6
const rankingsRouter     = require('./routes/rankings');     // Phase 8
const interviewsRouter   = require('./routes/interviews');   // Phase 9
const offersRouter       = require('./routes/offers');       // Phase 10
const { router: notificationsRouter } = require('./routes/notifications'); // Phase 11

const { testConnection } = require('./config/db');

// ── App setup ────────────────────────────────────────────
const app  = express();
const PORT = parseInt(process.env.PORT || '5000', 10);

const path = require('path');

// ── Global Middleware ─────────────────────────────────────
app.use(corsMiddleware);
app.use(express.json());
app.use(express.urlencoded({ extended: true }));
app.use('/uploads', express.static(path.join(__dirname, '../uploads')));

// HTTP request logger (skip in test env)
if (process.env.NODE_ENV !== 'test') {
  app.use(morgan('dev'));
}

// ── Routes ───────────────────────────────────────────────
app.use('/api/health',        healthRouter);
app.use('/api/auth',          authRouter);
app.use('/api/users',         usersRouter);
app.use('/api/candidate',     candidateRouter);    // Phase 3
app.use('/api/recruiter',     recruiterRouter);    // Phase 3
app.use('/api/jobs',          jobsRouter);         // Phase 4
app.use('/api/applications',  applicationsRouter); // Phase 4
app.use('/api/analysis',      analysisRouter);     // Phase 6
app.use('/api/rankings',      rankingsRouter);     // Phase 8
app.use('/api/interviews',    interviewsRouter);   // Phase 9
app.use('/api/offers',        offersRouter);       // Phase 10
app.use('/api/notifications', notificationsRouter); // Phase 11

// Root route
app.get('/', (req, res) => {
  res.json({
    success: true,
    name: 'HiringWala API Server',
    version: '1.0.0',
    status: 'online',
    endpoints: {
      health: '/api/health',
      jobs: '/api/jobs',
      auth: '/api/auth',
      rankings: '/api/rankings',
      interviews: '/api/interviews',
      offers: '/api/offers',
      notifications: '/api/notifications',
    },
    frontendUrl: process.env.CLIENT_URL || 'http://localhost:5173',
  });
});

// 404 handler — must come AFTER all routes
app.use((req, res) => {
  res.status(404).json({
    success: false,
    error: `Route not found: ${req.method} ${req.url}`,
  });
});

// Global error handler — must be LAST middleware
app.use(errorHandler);

// ── Start Server ─────────────────────────────────────────
async function start() {
  try {
    await testConnection();
  } catch (err) {
    console.warn('⚠️  MySQL Connection Warning:', err.message);
    console.warn('⚠️  Express server starting anyway on http://localhost:' + PORT + ' (Database endpoints will require running MySQL).');
  }

  app.listen(PORT, () => {
    console.log(`🚀  HiringWala API running on http://localhost:${PORT}`);
    console.log(`📋  Health check: http://localhost:${PORT}/api/health`);
  });
}

start();
