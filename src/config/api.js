// ── API Configuration ──────────────────────────────────────────
// FastAPI is the sole backend authority for HiringWala.
// When running in Docker production with Nginx, Nginx exposes port 80 and
// proxies /api/ to backend:5000/api/. VITE_API_URL must contain only the origin
// (e.g. 'http://localhost' or 'http://YOUR_SERVER_IP' or 'https://yourdomain.com').
// In development, default fallback is 'http://localhost:5000'.

const rawEnvApiUrl = typeof import.meta !== 'undefined' && import.meta.env ? import.meta.env.VITE_API_URL : undefined;

/**
 * Normalizes an API base URL by stripping trailing slashes and any trailing '/api'.
 * Prevents double slashes and duplicated '/api/api/' prefixes.
 *
 * @param {string|undefined|null} url
 * @returns {string} - Clean base origin (e.g. 'http://localhost', 'http://192.168.1.100')
 */
export function normalizeApiBase(url = rawEnvApiUrl) {
  if (url === undefined || url === null) {
    return 'http://localhost:5000';
  }
  const trimmed = String(url).trim();
  if (!trimmed || trimmed === '/') {
    return '';
  }
  // Remove trailing slashes and any trailing '/api' or '/api/'
  return trimmed.replace(/\/+$/, '').replace(/\/api\/?$/i, '');
}

export const BASE_URL = normalizeApiBase(rawEnvApiUrl);

/**
 * Construct an authoritative API URL for a given endpoint or path.
 * Guarantees:
 * 1. Preserves full external URLs (e.g. 'https://...', 'http://...', 'blob:...') untouched.
 * 2. Normalizes endpoint to ensure it has a leading slash.
 * 3. Prevents duplicate '/api/api/' even if base URL or endpoint includes redundant '/api'.
 * 4. Ensures normal API endpoints retain their '/api/' prefix exactly once.
 *
 * @param {string} endpoint - e.g. '/api/auth/register', '/api/resumes/123/download', or 'api/jobs'
 * @param {string} [baseOverride] - Optional base URL override (defaults to BASE_URL)
 * @returns {string} - Complete resolved API URL
 */
export function getApiUrl(endpoint, baseOverride = BASE_URL) {
  if (!endpoint || typeof endpoint !== 'string') {
    return baseOverride || '';
  }

  const trimmedEndpoint = endpoint.trim();

  // If already a complete absolute URL (e.g. Supabase presigned URL or blob), return as-is
  if (/^(https?:)?\/\//i.test(trimmedEndpoint) || trimmedEndpoint.startsWith('blob:') || trimmedEndpoint.startsWith('data:')) {
    return trimmedEndpoint;
  }

  // Ensure path starts with '/'
  let path = trimmedEndpoint.startsWith('/') ? trimmedEndpoint : `/${trimmedEndpoint}`;

  // Defensively collapse any accidental duplicated '/api/api/' in endpoint
  path = path.replace(/^\/api\/api\//, '/api/');

  // Clean base URL (strips trailing slashes and trailing /api)
  const base = normalizeApiBase(baseOverride);

  return `${base}${path}`;
}

let _refreshPromise = null;

function getStorageItem(key) {
  if (typeof localStorage === 'undefined') return null;
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function setStorageItem(key, value) {
  if (typeof localStorage === 'undefined') return;
  try {
    localStorage.setItem(key, value);
  } catch {
    // ignore storage errors
  }
}

function clearAuthStorage() {
  if (typeof localStorage !== 'undefined') {
    try {
      localStorage.removeItem('token');
      localStorage.removeItem('refresh_token');
      localStorage.removeItem('user_role');
      localStorage.removeItem('active_org_id');
    } catch {
      // ignore storage errors
    }
  }
  if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
    window.dispatchEvent(new CustomEvent('hw:auth-expired'));
  }
}

function buildAuthHeaders(extraHeaders = {}, includeJsonContentType = true) {
  const headers = includeJsonContentType
    ? { 'Content-Type': 'application/json', ...extraHeaders }
    : { ...extraHeaders };

  const token = getStorageItem('token');
  if (token && !headers['Authorization']) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const activeOrgId = getStorageItem('active_org_id');
  if (activeOrgId && !headers['X-Organization-Id']) {
    headers['X-Organization-Id'] = activeOrgId;
  }

  return headers;
}

async function tryRefreshAccessToken() {
  const refreshToken = getStorageItem('refresh_token');
  if (!refreshToken) return null;

  if (_refreshPromise) {
    return _refreshPromise;
  }

  _refreshPromise = (async () => {
    try {
      const refreshUrl = getApiUrl('/api/auth/refresh');
      const refreshRes = await fetch(refreshUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (refreshRes.ok) {
        const refreshData = await refreshRes.json();
        const newToken = refreshData.token || refreshData.access_token;
        if (newToken) {
          setStorageItem('token', newToken);
          if (refreshData.refresh_token) {
            setStorageItem('refresh_token', refreshData.refresh_token);
          }
          return newToken;
        }
      } else {
        clearAuthStorage();
      }
    } catch {
      // Fall through to caller error handling
    } finally {
      _refreshPromise = null;
    }
    return null;
  })();

  return _refreshPromise;
}

/**
 * Make an authenticated API request to the FastAPI backend.
 * Automatically attaches the FastAPI JWT from localStorage as a Bearer token.
 *
 * @param {string} endpoint  - e.g. '/api/auth/register'
 * @param {object} options   - fetch options (method, body, etc.)
 * @param {any} [_legacyAuthContext] - preserved for backward-compatibility; token is read from localStorage
 */
export async function apiFetch(endpoint, options = {}, _legacyAuthContext = null) {
  const headers = buildAuthHeaders(options.headers, true);
  const url = getApiUrl(endpoint);

  let res;
  try {
    res = await fetch(url, {
      ...options,
      headers,
    });
  } catch (netErr) {
    if (netErr?.name === 'AbortError' || options.signal?.aborted) {
      throw netErr;
    }
    const err = new Error(`Cannot connect to FastAPI backend server (${BASE_URL}). Please verify backend is running on port 5000.`);
    err.code = 'ERR_BACKEND_OFFLINE';
    throw err;
  }

  const data = await res.json().catch(() => ({}));

  if (!res.ok) {
    // Attempt silent token refresh on HTTP 401 using stored refresh_token
    if (res.status === 401 && !options._retry && !endpoint.includes('/auth/login') && !endpoint.includes('/auth/refresh')) {
      const newToken = await tryRefreshAccessToken();
      if (newToken) {
        const retryHeaders = { ...headers, Authorization: `Bearer ${newToken}` };
        return apiFetch(endpoint, { ...options, headers: retryHeaders, _retry: true });
      }
    }

    const errorMsg = data.detail || data.error || data.message || `API request failed with status ${res.status}`;
    const err = new Error(typeof errorMsg === 'string' ? errorMsg : JSON.stringify(errorMsg));
    err.status = res.status;
    err.data = data;
    throw err;
  }

  return data;
}

/**
 * Make an authenticated multipart FormData upload API request to FastAPI.
 * (e.g. for uploading PDF/DOCX resumes or candidate avatars)
 *
 * @param {string} endpoint
 * @param {FormData} formData
 * @param {any} [_legacyAuthContext]
 * @param {{ method?: string, _retry?: boolean }} [options]
 */
export async function apiUpload(endpoint, formData, _legacyAuthContext = null, options = {}) {
  const headers = buildAuthHeaders(options.headers, false);
  const url = getApiUrl(endpoint);

  let res;
  try {
    res = await fetch(url, {
      method: options.method || 'POST',
      headers,
      body: formData,
      signal: options.signal,
    });
  } catch (netErr) {
    if (netErr?.name === 'AbortError' || options.signal?.aborted) {
      throw netErr;
    }
    const err = new Error(`Cannot connect to FastAPI backend server (${BASE_URL}). Please verify backend is running on port 5000.`);
    err.code = 'ERR_BACKEND_OFFLINE';
    throw err;
  }

  const data = await res.json().catch(() => ({}));

  if (!res.ok) {
    if (res.status === 401 && !options._retry) {
      const newToken = await tryRefreshAccessToken();
      if (newToken) {
        const retryHeaders = { ...headers, Authorization: `Bearer ${newToken}` };
        return apiUpload(endpoint, formData, _legacyAuthContext, { ...options, headers: retryHeaders, _retry: true });
      }
    }

    const errorMsg = data.detail || data.error || data.message || `Upload failed with status ${res.status}`;
    const err = new Error(typeof errorMsg === 'string' ? errorMsg : JSON.stringify(errorMsg));
    err.status = res.status;
    err.data = data;
    throw err;
  }

  return data;
}

/**
 * Returns true if the URL points to a protected FastAPI /api/... binary endpoint
 * that requires Bearer authorization headers rather than a bare <img src>.
 *
 * @param {string|null|undefined} src
 * @returns {boolean}
 */
const PUBLIC_ORG_LOGO_PATH_REGEX =
  /^\/?api\/organizations\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/logo(?:[?#].*)?$/i;

export function isPublicOrganizationLogoUrl(src) {
  if (!src || typeof src !== 'string') return false;
  const trimmed = src.trim();
  if (!trimmed) return false;
  if (PUBLIC_ORG_LOGO_PATH_REGEX.test(trimmed)) {
    return true;
  }
  if (BASE_URL && trimmed.startsWith(`${BASE_URL}/api/organizations/`)) {
    const suffix = trimmed.slice(BASE_URL.length);
    return PUBLIC_ORG_LOGO_PATH_REGEX.test(suffix);
  }
  if (typeof window !== 'undefined' && window.location?.origin && trimmed.startsWith(`${window.location.origin}/api/organizations/`)) {
    const suffix = trimmed.slice(window.location.origin.length);
    return PUBLIC_ORG_LOGO_PATH_REGEX.test(suffix);
  }
  return false;
}

export function isProtectedApiImageUrl(src) {
  if (!src || typeof src !== 'string') return false;
  const trimmed = src.trim();
  if (!trimmed || /^(blob:|data:)/i.test(trimmed)) return false;
  if (isPublicOrganizationLogoUrl(trimmed)) return false;

  if (trimmed.startsWith('/api/') || trimmed.startsWith('api/')) {
    return true;
  }
  if (BASE_URL && trimmed.startsWith(`${BASE_URL}/api/`)) {
    return true;
  }
  if (typeof window !== 'undefined' && window.location?.origin && trimmed.startsWith(`${window.location.origin}/api/`)) {
    return true;
  }
  return false;
}

/**
 * Fetches an authenticated image endpoint and returns an Object URL (`blob:...`).
 * Callers must revoke the returned URL via URL.revokeObjectURL when done.
 *
 * @param {string} endpoint
 * @param {{ signal?: AbortSignal, _retry?: boolean }} [options]
 * @returns {Promise<string>}
 */
export async function fetchProtectedImageUrl(endpoint, options = {}) {
  const headers = buildAuthHeaders({}, false);
  const url = getApiUrl(endpoint);

  const res = await fetch(url, {
    method: 'GET',
    headers,
    credentials: 'omit',
    cache: 'no-store',
    signal: options.signal,
  });

  if (res.status === 401 && !options._retry) {
    const newToken = await tryRefreshAccessToken();
    if (newToken) {
      return fetchProtectedImageUrl(endpoint, { ...options, _retry: true });
    }
  }

  if (!res.ok) {
    const err = new Error(`Image request failed with status ${res.status}`);
    err.status = res.status;
    throw err;
  }

  const blob = await res.blob();
  if (!blob || blob.size === 0) {
    throw new Error('Empty image payload');
  }
  return URL.createObjectURL(blob);
}

const _inFlightAvatarRefresh = new Map();

function raceWithAbort(promise, signal) {
  if (!signal) return promise;
  if (signal.aborted) {
    const abortErr = new Error('Aborted');
    abortErr.name = 'AbortError';
    return Promise.reject(abortErr);
  }
  return new Promise((resolve, reject) => {
    const onAbort = () => {
      const abortErr = new Error('Aborted');
      abortErr.name = 'AbortError';
      reject(abortErr);
    };
    signal.addEventListener('abort', onAbort, { once: true });
    promise.then(
      (val) => {
        signal.removeEventListener('abort', onAbort);
        resolve(val);
      },
      (err) => {
        signal.removeEventListener('abort', onAbort);
        reject(err);
      }
    );
  });
}

/**
 * Requests a fresh avatar delivery URL from an authenticated backend endpoint,
 * deduplicating concurrent refreshes for the same endpoint key.
 *
 * @param {string} endpoint - e.g. '/api/candidate/avatar-url' or '/api/recruiter/candidates/:id/avatar-url'
 * @param {{ signal?: AbortSignal }} [options]
 * @returns {Promise<string | null>}
 */
export async function refreshSignedAvatarUrl(endpoint, options = {}) {
  if (!endpoint || typeof endpoint !== 'string') return null;
  const trimmed = endpoint.trim();
  if (!trimmed) return null;

  const activeOrgId = getStorageItem('active_org_id') || '';
  const cacheKey = `${trimmed}::${activeOrgId}`;

  let sharedPromise = _inFlightAvatarRefresh.get(cacheKey);
  if (!sharedPromise) {
    sharedPromise = apiFetch(trimmed, { cache: 'no-store' })
      .then((res) => res?.data?.avatarUrl || res?.avatarUrl || null)
      .finally(() => {
        _inFlightAvatarRefresh.delete(cacheKey);
      });
    _inFlightAvatarRefresh.set(cacheKey, sharedPromise);
  }

  return raceWithAbort(sharedPromise, options.signal);
}

/**
 * Upload or replace the authenticated candidate's profile photo.
 *
 * @param {File|Blob} fileOrBlob
 * @param {string} [filename]
 */
export async function uploadCandidateAvatar(fileOrBlob, filename = 'avatar.webp') {
  const formData = new FormData();
  const resolvedName = fileOrBlob?.name || filename;
  formData.append('file', fileOrBlob, resolvedName);
  return apiUpload('/api/candidate/avatar', formData);
}

/**
 * Remove the authenticated candidate's profile photo.
 */
export async function deleteCandidateAvatar() {
  return apiFetch('/api/candidate/avatar', { method: 'DELETE' });
}

/**
 * Upload or replace the active organization's company logo (OWNER / ADMIN / scoped Platform Admin).
 *
 * @param {File|Blob} fileOrBlob
 * @param {{ filename?: string }} [options]
 */
export async function uploadCompanyLogo(fileOrBlob, options = {}) {
  const formData = new FormData();
  const resolvedName = fileOrBlob?.name || options.filename || 'logo.webp';
  formData.append('file', fileOrBlob, resolvedName);
  const uploadOpts = options.signal ? { signal: options.signal } : {};
  return apiUpload('/api/recruiter/company/logo', formData, null, uploadOpts);
}

/**
 * Remove the active organization's company logo (OWNER / ADMIN / scoped Platform Admin).
 *
 * @param {{ signal?: AbortSignal }} [options]
 */
export async function deleteCompanyLogo(options = {}) {
  const fetchOpts = options.signal ? { method: 'DELETE', signal: options.signal } : { method: 'DELETE' };
  return apiFetch('/api/recruiter/company/logo', fetchOpts);
}

export default BASE_URL;
