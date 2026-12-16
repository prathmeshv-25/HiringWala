const admin = require('firebase-admin');

/**
 * Firebase Admin SDK initialisation.
 */
const apps = admin.apps || [];
if (apps.length === 0) {
  if (process.env.FIREBASE_SERVICE_ACCOUNT_JSON) {
    try {
      const serviceAccount = JSON.parse(process.env.FIREBASE_SERVICE_ACCOUNT_JSON);
      admin.initializeApp({
        credential: admin.credential.cert(serviceAccount),
      });
    } catch (err) {
      console.warn('⚠️  Could not parse FIREBASE_SERVICE_ACCOUNT_JSON, falling back to projectId.');
      admin.initializeApp({
        projectId: process.env.FIREBASE_PROJECT_ID || 'hiringwala-117b7',
      });
    }
  } else {
    admin.initializeApp({
      projectId: process.env.FIREBASE_PROJECT_ID || 'hiringwala-117b7',
    });
  }
}

module.exports = admin;
