/**
 * Construct secure WebSocket URL dynamically based on environment, current origin, and protocol.
 * SEC-08: Prevents browser Mixed Content blocking by ensuring HTTPS pages always use 'wss:'.
 * Also guarantees no tokens are passed in query parameters (auth is sent via in-band handshake frame).
 *
 * @param {string|undefined} envApiUrl - Configured API URL (e.g. import.meta.env.VITE_API_URL)
 * @param {Window|object|null} windowObj - Reference to window object (null in Node/SSR)
 * @returns {string} - Secure WebSocket URL (e.g. 'wss://app.example.com/api/ws' or 'ws://localhost:5000/api/ws')
 */
export function getWsUrl(
  envApiUrl = (typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_URL),
  windowObj = (typeof window !== 'undefined' ? window : null)
) {
  const isBrowser = !!windowObj && !!windowObj.location;
  const isHttps = isBrowser && windowObj.location.protocol === 'https:';
  const currentHost = isBrowser ? windowObj.location.host : 'localhost:5000';
  const currentHostname = isBrowser ? windowObj.location.hostname : 'localhost';

  // 1. If no VITE_API_URL or it is relative ('/api' or '/'), use current origin
  if (!envApiUrl || envApiUrl === '/' || envApiUrl.startsWith('/')) {
    const proto = isHttps ? 'wss:' : 'ws:';
    return `${proto}//${currentHost}/api/ws`;
  }

  const trimmed = envApiUrl.trim();

  // 2. If page is served over HTTPS, but VITE_API_URL was set to localhost during build
  // (e.g. docker default fallback) and the browser is NOT on localhost, use the current host with wss:
  const isLocalhostUrl = /^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/i.test(trimmed);
  const isLocalhostHost = /^(localhost|127\.0\.0\.1)$/i.test(currentHostname);
  if (isHttps && isLocalhostUrl && !isLocalhostHost) {
    return `wss://${currentHost}/api/ws`;
  }

  // 3. Select protocol: if either the page is HTTPS or the API URL is HTTPS, enforce wss:
  const wsProto = isHttps || trimmed.startsWith('https') ? 'wss:' : 'ws:';
  // Strip scheme, trailing slashes, and any redundant trailing '/api'
  const host = trimmed
    .replace(/^https?:\/\//i, '')
    .replace(/\/+$/, '')
    .replace(/\/api\/?$/i, '');

  return `${wsProto}//${host}/api/ws`;
}
