import * as Sentry from '@sentry/react';

let _sentryInitialized = false;

// Sensitive keys to scrub from frontend error reports
const SENSITIVE_KEYS = [
  'password',
  'token',
  'access_token',
  'jwt',
  'authorization',
  'secret',
  'resume',
  'resume_text',
  'resume_bytes',
  'file',
  'credit_card',
];

function scrubObject(obj) {
  if (!obj || typeof obj !== 'object') return obj;
  if (Array.isArray(obj)) return obj.map(scrubObject);

  const clean = {};
  for (const [key, value] of Object.entries(obj)) {
    const lowerKey = key.toLowerCase();
    if (SENSITIVE_KEYS.some((sensitive) => lowerKey.includes(sensitive))) {
      clean[key] = '[REDACTED]';
    } else if (typeof value === 'object') {
      clean[key] = scrubObject(value);
    } else {
      clean[key] = value;
    }
  }
  return clean;
}

/**
 * Initializes Sentry for the React frontend application.
 * If VITE_SENTRY_DSN is not configured, Sentry tracking is safely skipped.
 */
export function initSentry() {
  const dsn = import.meta.env.VITE_SENTRY_DSN;
  if (!dsn || !dsn.trim()) {
    console.info('[HiringWala Sentry] VITE_SENTRY_DSN not configured; frontend error tracking disabled.');
    _sentryInitialized = false;
    return false;
  }

  try {
    const environment = import.meta.env.VITE_APP_ENV || (import.meta.env.PROD ? 'production' : 'development');
    const tracesSampleRate = import.meta.env.PROD ? 0.1 : 1.0;

    Sentry.init({
      dsn: dsn.trim(),
      environment,
      tracesSampleRate,
      beforeSend(event) {
        // 1. Scrub sensitive request headers
        if (event.request?.headers) {
          for (const header of ['Authorization', 'authorization', 'Cookie', 'cookie', 'X-API-Key', 'x-api-key']) {
            if (event.request.headers[header]) {
              event.request.headers[header] = '[REDACTED]';
            }
          }
        }

        // 2. Scrub sensitive data from breadcrumbs
        if (event.breadcrumbs) {
          event.breadcrumbs = event.breadcrumbs.map((crumb) => {
            if (crumb.data) {
              crumb.data = scrubObject(crumb.data);
            }
            return crumb;
          });
        }

        // 3. Scrub sensitive extras
        if (event.extra) {
          event.extra = scrubObject(event.extra);
        }

        return event;
      },
    });

    _sentryInitialized = true;
    console.info(`[HiringWala Sentry] Initialized (environment=${environment}, tracesSampleRate=${tracesSampleRate})`);
    return true;
  } catch (err) {
    console.warn('[HiringWala Sentry] Initialization failed:', err);
    _sentryInitialized = false;
    return false;
  }
}

/**
 * Captures an exception to Sentry if initialized, otherwise safely logs to console.
 */
export function captureException(error, context = {}) {
  if (_sentryInitialized) {
    Sentry.captureException(error, { extra: scrubObject(context) });
  } else {
    console.error('[HiringWala Exception]', error, context);
  }
}

export { Sentry };

