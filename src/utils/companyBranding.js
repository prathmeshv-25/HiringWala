import { getApiUrl, isPublicOrganizationLogoUrl } from '../config/api.js';
import { extractOrgLogoKeyParts } from './companyLogoCache.js';

export const COMPANY_LOGO_MAX_BYTES = 5 * 1024 * 1024;
export const ALLOWED_COMPANY_LOGO_MIME_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
export const ALLOWED_COMPANY_LOGO_EXTENSIONS = ['.jpg', '.jpeg', '.png', '.webp'];
export const COMPANY_LOGO_MANAGE_ROLES = ['owner', 'admin'];

const DISALLOWED_VECTOR_OR_ANIMATED_TYPES = ['image/svg+xml', 'image/gif'];
const DISALLOWED_EXTENSIONS = ['.svg', '.gif'];

/**
 * Validate a selected company logo file client-side before previewing or uploading.
 * Mirrors backend constraints (JPEG, PNG, or WebP only; <= 5 MB).
 *
 * @param {File | { name?: string, type?: string, size?: number } | null | undefined} file
 * @returns {{ valid: boolean, error: string | null }}
 */
export function validateCompanyLogoFile(file) {
  if (!file) {
    return { valid: false, error: 'Please select a company logo image file.' };
  }

  const size = typeof file.size === 'number' ? file.size : 0;
  if (size <= 0) {
    return { valid: false, error: 'Selected logo file is empty.' };
  }
  if (size > COMPANY_LOGO_MAX_BYTES) {
    return {
      valid: false,
      error: 'Company logo must be 5 MB or smaller. Please choose a smaller image.',
    };
  }

  const mime = String(file.type || '').trim().toLowerCase();
  const name = String(file.name || '').trim().toLowerCase();
  const extMatch = name.match(/\.[a-z0-9]+$/);
  const ext = extMatch ? extMatch[0] : '';

  if (
    DISALLOWED_VECTOR_OR_ANIMATED_TYPES.includes(mime) ||
    DISALLOWED_EXTENSIONS.includes(ext)
  ) {
    return {
      valid: false,
      error: 'SVG and GIF files are not supported. Please upload a JPEG, PNG, or WebP logo.',
    };
  }

  if (mime) {
    if (!ALLOWED_COMPANY_LOGO_MIME_TYPES.includes(mime)) {
      return {
        valid: false,
        error: 'Unsupported file format. Please upload a JPEG, PNG, or WebP logo.',
      };
    }
    return { valid: true, error: null };
  }

  if (!ALLOWED_COMPANY_LOGO_EXTENSIONS.includes(ext)) {
    return {
      valid: false,
      error: 'Unsupported file type. Please upload a JPEG, PNG, or WebP logo.',
    };
  }

  return { valid: true, error: null };
}

/**
 * Resolve the user's organization role for the currently active organization.
 */
export function resolveActiveOrgRole({
  activeOrgRole,
  activeOrganizationId,
  userOrganizations,
  profileOrgRole,
} = {}) {
  if (activeOrganizationId && Array.isArray(userOrganizations)) {
    const matched = userOrganizations.find(
      (org) => org && String(org.id) === String(activeOrganizationId)
    );
    if (matched?.role) {
      return String(matched.role).trim().toLowerCase();
    }
  }
  const candidateRole = profileOrgRole || activeOrgRole;
  return candidateRole ? String(candidateRole).trim().toLowerCase() : null;
}

/**
 * Determine whether the current authenticated user is allowed to upload, replace,
 * or remove the active organization's company logo.
 *
 * UI gate only — backend RBAC (`manage_organization_branding`) remains authoritative.
 */
export function canManageCompanyBranding({ platformRole, orgRole } = {}) {
  const normalizedPlatform = String(platformRole || '').trim().toLowerCase();
  if (!normalizedPlatform || normalizedPlatform === 'candidate') {
    return false;
  }
  if (normalizedPlatform === 'admin') {
    return true;
  }
  const normalizedOrgRole = String(orgRole || '').trim().toLowerCase();
  return COMPANY_LOGO_MANAGE_ROLES.includes(normalizedOrgRole);
}

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * Resolve a public organization logo URL returned by the backend (`/api/organizations/{uuid}/logo?v=...`)
 * or (when allowed for HR local previews) a `blob:` preview URL. Rejects any unexpected URLs/schemes.
 * Never generates signed URLs or reads/writes storage paths.
 */
export function resolvePublicCompanyLogoUrl(logoUrl, baseOverride, { allowBlob = true } = {}) {
  if (!logoUrl || typeof logoUrl !== 'string') {
    return null;
  }
  const trimmed = logoUrl.trim();
  if (!trimmed) {
    return null;
  }
  if (/^blob:/i.test(trimmed)) {
    return allowBlob ? trimmed : null;
  }
  if (!isPublicOrganizationLogoUrl(trimmed)) {
    return null;
  }
  return baseOverride !== undefined ? getApiUrl(trimmed, baseOverride) : getApiUrl(trimmed);
}

/**
 * Resolve a candidate-facing organization logo URL for a job listing/detail object.
 * Prefers backend-supplied `logoUrl`/`logo_url` when valid (and matching `organization_id`
 * when both exist), rejects `blob:` URLs, and otherwise constructs
 * `/api/organizations/{org_id}/logo` only when `organization_id` is a valid UUID.
 */
export function resolveJobCompanyLogoUrl(job, baseOverride) {
  if (!job || typeof job !== 'object') {
    return null;
  }

  const rawOrgId =
    job.organization_id ||
    job.organizationId ||
    job.companyId ||
    job.organization?.id ||
    null;

  let normalizedOrgId = null;
  if (rawOrgId !== null && rawOrgId !== undefined && String(rawOrgId).trim() !== '') {
    if (typeof rawOrgId !== 'string') {
      return null;
    }
    const trimmedOrgId = rawOrgId.trim();
    if (!UUID_REGEX.test(trimmedOrgId)) {
      return null;
    }
    normalizedOrgId = trimmedOrgId.toLowerCase();
  }

  const explicitUrl =
    job.logoUrl ||
    job.logo_url ||
    job.companyLogo ||
    job.company_logo_url ||
    job.organization?.logoUrl ||
    job.organization?.logo_url ||
    null;

  if (typeof explicitUrl === 'string' && explicitUrl.trim()) {
    const safeExplicit = resolvePublicCompanyLogoUrl(explicitUrl, baseOverride, { allowBlob: false });
    if (safeExplicit) {
      const urlParts = extractOrgLogoKeyParts(safeExplicit);
      if (normalizedOrgId && urlParts?.orgId && urlParts.orgId !== normalizedOrgId) {
        return null;
      }
      return safeExplicit;
    }
  }

  if (!normalizedOrgId) {
    return null;
  }

  return resolvePublicCompanyLogoUrl(`/api/organizations/${normalizedOrgId}/logo`, baseOverride, {
    allowBlob: false,
  });
}

/**
 * Determine whether an async profile fetch result is still current for the active sequence and organization.
 */
export function shouldApplyAsyncProfileResult({
  requestSeq,
  latestRequestSeq,
  requestOrgId,
  currentOrgId,
  responseOrgId,
  signal,
} = {}) {
  if (signal?.aborted) return false;
  if (requestSeq !== latestRequestSeq) return false;
  if (requestOrgId && currentOrgId && String(requestOrgId) !== String(currentOrgId)) {
    return false;
  }
  if (responseOrgId && currentOrgId && String(responseOrgId) !== String(currentOrgId)) {
    return false;
  }
  if (requestOrgId && responseOrgId && String(requestOrgId) !== String(responseOrgId)) {
    return false;
  }
  return true;
}

/**
 * Immutably apply a company logo upload/replace or removal payload onto HR profile state,
 * refusing updates that target a different organization.
 */
export function applyCompanyLogoUpdateToProfile(prevProfileData, logoData, expectedOrgId = null) {
  if (!prevProfileData) return prevProfileData;
  const prevCompany = prevProfileData.company || {};
  const prevOrgId = prevCompany.id ? String(prevCompany.id) : null;
  const payloadOrgId = logoData?.organizationId ? String(logoData.organizationId) : null;
  const targetOrgId = expectedOrgId ? String(expectedOrgId) : null;

  if (targetOrgId && prevOrgId && targetOrgId !== prevOrgId) {
    return prevProfileData;
  }
  if (payloadOrgId && prevOrgId && payloadOrgId !== prevOrgId) {
    return prevProfileData;
  }
  if (targetOrgId && payloadOrgId && targetOrgId !== payloadOrgId) {
    return prevProfileData;
  }

  const nextHasLogo = Boolean(logoData?.hasLogo && logoData?.logoUrl);
  const nextLogoUrl = nextHasLogo ? logoData.logoUrl : null;
  return {
    ...prevProfileData,
    company: {
      ...prevCompany,
      hasLogo: nextHasLogo,
      logoUrl: nextLogoUrl,
      logo_url: nextLogoUrl,
    },
  };
}

/**
 * Convert backend logo API error responses into clear, user-friendly feedback.
 */
export function formatBrandingApiError(err, fallback = 'Unable to update company logo right now.') {
  const status = err?.status;
  if (status === 401) {
    return 'Your session has expired. Please sign in again to manage company branding.';
  }
  if (status === 403) {
    return 'Only Organization Owners and Admins can modify company branding.';
  }
  if (status === 413) {
    return 'Company logo exceeds the 5 MB maximum upload size.';
  }
  if (status === 429) {
    return 'Too many logo updates in a short period. Please wait a moment and try again.';
  }
  if (status === 503) {
    return 'Logo storage service is temporarily unavailable. Please try again shortly.';
  }
  if (err?.message && typeof err.message === 'string' && err.message.trim()) {
    return err.message.trim();
  }
  return fallback;
}
