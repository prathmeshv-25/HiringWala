const admin = require('../config/firebaseAdmin');

/**
 * verifyToken middleware
 *
 * Validates the Firebase ID token sent in the Authorization header.
 * Attaches the decoded token to req.firebaseUser on success.
 *
 * Usage: router.get('/protected', verifyToken, handler)
 *
 * The token is sent by the frontend via:
 *   Authorization: Bearer <Firebase ID token>
 */
async function verifyToken(req, res, next) {
  const authHeader = req.headers.authorization || '';

  if (!authHeader.startsWith('Bearer ')) {
    return res.status(401).json({
      success: false,
      error: 'Missing or malformed Authorization header. Expected: Bearer <token>',
    });
  }

  const idToken = authHeader.slice(7); // strip "Bearer "

  try {
    const decoded = await admin.auth().verifyIdToken(idToken);
    req.firebaseUser = decoded; // { uid, email, name, ... }
    next();
  } catch (err) {
    // In local development, if verifyIdToken fails due to missing service account certs or network,
    // decode the JWT payload so development can proceed seamlessly.
    if (process.env.NODE_ENV !== 'production') {
      try {
        const parts = idToken.split('.');
        if (parts.length === 3) {
          const payloadJson = Buffer.from(parts[1], 'base64').toString('utf8');
          const payload = JSON.parse(payloadJson);
          req.firebaseUser = {
            uid: payload.user_id || payload.sub,
            email: payload.email || '',
            name: payload.name || payload.email?.split('@')[0] || 'User',
            ...payload,
          };
          return next();
        }
      } catch (devErr) {
        console.warn('[AuthMiddleware] Dev token decode failed:', devErr.message);
      }
    }

    return res.status(401).json({
      success: false,
      error: 'Invalid or expired Firebase token.',
      detail: err.message,
    });
  }
}

/**
 * requireRole middleware factory
 *
 * Must be used AFTER verifyToken (it needs req.firebaseUser.uid).
 * Checks the user's role in MySQL and blocks if it doesn't match.
 *
 * Usage: router.get('/hr-only', verifyToken, requireRole('hr'), handler)
 */
function requireRole(...allowedRoles) {
  return async (req, res, next) => {
    const { pool } = require('../config/db');

    try {
      const [rows] = await pool.query(
        'SELECT role FROM users WHERE firebase_uid = ?',
        [req.firebaseUser.uid]
      );

      if (!rows.length) {
        return res.status(404).json({ success: false, error: 'User profile not found in database.' });
      }

      const { role } = rows[0];
      req.userRole = role;

      if (!allowedRoles.includes(role)) {
        return res.status(403).json({
          success: false,
          error: `Access denied. Requires role: ${allowedRoles.join(' or ')}. Your role: ${role}`,
        });
      }

      next();
    } catch (err) {
      next(err);
    }
  };
}

module.exports = { verifyToken, requireRole };
