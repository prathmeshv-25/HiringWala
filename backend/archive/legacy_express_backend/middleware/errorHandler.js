/**
 * Global error-handling middleware.
 * Must have 4 parameters so Express treats it as an error handler.
 */
function errorHandler(err, req, res, next) { // eslint-disable-line no-unused-vars
  let status = err.status || err.statusCode || 500;
  let message = err.message || 'Internal Server Error';

  if (err.name === 'AggregateError' || err.code === 'ECONNREFUSED' || err.message?.includes('ECONNREFUSED')) {
    status = 503;
    message = 'Database is currently unreachable (MySQL ECONNREFUSED on port 3306). Server running in resilient mode.';
  }

  // Log stack in development only
  if (process.env.NODE_ENV !== 'production') {
    console.error(`[ERROR] ${req.method} ${req.url} →`, err.message || err);
  }

  res.status(status).json({
    success: false,
    error: message,
  });
}

module.exports = errorHandler;
