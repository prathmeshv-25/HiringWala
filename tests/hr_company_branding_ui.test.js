import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  deleteCompanyLogo,
  isProtectedApiImageUrl,
  isPublicOrganizationLogoUrl,
  uploadCompanyLogo,
} from '../src/config/api.js';
import {
  applyCompanyLogoUpdateToProfile,
  canManageCompanyBranding,
  COMPANY_LOGO_MAX_BYTES,
  formatBrandingApiError,
  resolveActiveOrgRole,
  resolvePublicCompanyLogoUrl,
  shouldApplyAsyncProfileResult,
  validateCompanyLogoFile,
} from '../src/utils/companyBranding.js';
import {
  computeFillLogoZoom,
  computeKeyboardPanOffset,
  computeLogoCropLayout,
  exportCroppedLogoCanvas,
  getDefaultLogoFrameMode,
  getLogoViewportDimensions,
  isAlphaCapableLogoFile,
  LOGO_MAX_ZOOM,
  LOGO_MIN_ZOOM,
  prepareCroppedLogoPayload,
  resolveLogoModalCloseFocusTarget,
} from '../src/utils/logoCrop.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const SRC_ROOT = path.resolve(__dirname, '../src');

function readSrc(relPath) {
  return fs.readFileSync(path.join(SRC_ROOT, relPath), 'utf8');
}

test('Company branding permission helpers enforce OWNER/ADMIN only and track org switching', async (t) => {
  await t.test('allows OWNER and ADMIN, denies RECRUITER, HIRING_MANAGER, and CANDIDATE', () => {
    assert.equal(canManageCompanyBranding({ platformRole: 'hr', orgRole: 'owner' }), true);
    assert.equal(canManageCompanyBranding({ platformRole: 'recruiter', orgRole: 'admin' }), true);
    assert.equal(canManageCompanyBranding({ platformRole: 'hr', orgRole: 'OWNER' }), true);

    assert.equal(canManageCompanyBranding({ platformRole: 'hr', orgRole: 'recruiter' }), false);
    assert.equal(canManageCompanyBranding({ platformRole: 'recruiter', orgRole: 'hiring_manager' }), false);
    assert.equal(canManageCompanyBranding({ platformRole: 'hr', orgRole: null }), false);
    assert.equal(canManageCompanyBranding({ platformRole: 'candidate', orgRole: 'owner' }), false);
    assert.equal(canManageCompanyBranding({ platformRole: null, orgRole: 'owner' }), false);
  });

  await t.test('resolveActiveOrgRole updates deterministically across organization switches', () => {
    const orgs = [
      { id: 'org-1', name: 'Alpha', role: 'owner' },
      { id: 'org-2', name: 'Beta', role: 'recruiter' },
    ];

    const roleInOrg1 = resolveActiveOrgRole({
      activeOrgRole: 'owner',
      activeOrganizationId: 'org-1',
      userOrganizations: orgs,
    });
    assert.equal(roleInOrg1, 'owner');
    assert.equal(canManageCompanyBranding({ platformRole: 'hr', orgRole: roleInOrg1 }), true);

    const roleInOrg2 = resolveActiveOrgRole({
      activeOrgRole: 'owner',
      activeOrganizationId: 'org-2',
      userOrganizations: orgs,
    });
    assert.equal(roleInOrg2, 'recruiter');
    assert.equal(canManageCompanyBranding({ platformRole: 'hr', orgRole: roleInOrg2 }), false);
  });
});

test('Company logo file validation enforces JPEG, PNG, WebP and 5 MB max size', async (t) => {
  await t.test('accepts JPEG, PNG, and WebP up to 5 MB', () => {
    assert.equal(
      validateCompanyLogoFile({ name: 'logo.jpg', type: 'image/jpeg', size: 1024 }).valid,
      true
    );
    assert.equal(
      validateCompanyLogoFile({ name: 'logo.png', type: 'image/png', size: COMPANY_LOGO_MAX_BYTES }).valid,
      true
    );
    assert.equal(
      validateCompanyLogoFile({ name: 'logo.webp', type: 'image/webp', size: 2048 }).valid,
      true
    );
  });

  await t.test('rejects SVG, GIF, empty, oversized, and unsupported files', () => {
    for (const bad of [
      null,
      { name: 'empty.png', type: 'image/png', size: 0 },
      { name: 'big.png', type: 'image/png', size: COMPANY_LOGO_MAX_BYTES + 1 },
      { name: 'brand.svg', type: 'image/svg+xml', size: 512 },
      { name: 'anim.gif', type: 'image/gif', size: 512 },
      { name: 'doc.pdf', type: 'application/pdf', size: 512 },
    ]) {
      assert.equal(validateCompanyLogoFile(bad).valid, false);
    }
  });
});

test('Public org logo URL handling, state replacement/deletion, and error mapping', async (t) => {
  await t.test('treats strict UUID public organization logo endpoint as non-protected and rejects unsafe URLs', () => {
    const orgUuid = '123e4567-e89b-12d3-a456-426614174000';
    const relUrl = `/api/organizations/${orgUuid}/logo?v=1797292246933-d8052405`;
    assert.equal(isPublicOrganizationLogoUrl(relUrl), true);
    assert.equal(isProtectedApiImageUrl(relUrl), false);
    assert.equal(
      resolvePublicCompanyLogoUrl(relUrl, 'http://localhost:5000'),
      `http://localhost:5000/api/organizations/${orgUuid}/logo?v=1797292246933-d8052405`
    );

    // Local preview blob: URLs are permitted cleanly
    assert.equal(resolvePublicCompanyLogoUrl('blob:http://localhost:5173/abc-123'), 'blob:http://localhost:5173/abc-123');

    // Non-UUID, wrong endpoints, data:, javascript:, and arbitrary external URLs are rejected
    assert.equal(isPublicOrganizationLogoUrl('/api/organizations/org-123/logo?v=1'), false);
    assert.equal(isPublicOrganizationLogoUrl(`/api/organizations/${orgUuid}/other`), false);
    assert.equal(resolvePublicCompanyLogoUrl('/api/organizations/org-123/logo?v=1'), null);
    assert.equal(resolvePublicCompanyLogoUrl('/api/candidate/avatar'), null);
    assert.equal(resolvePublicCompanyLogoUrl('https://evil.example/tracker.png'), null);
    assert.equal(resolvePublicCompanyLogoUrl('data:image/png;base64,AAAA'), null);
    assert.equal(resolvePublicCompanyLogoUrl('javascript:alert(1)'), null);
    assert.equal(resolvePublicCompanyLogoUrl(null), null);
  });

  await t.test('applyCompanyLogoUpdateToProfile updates versioned logoUrl and ignores mismatched org updates', () => {
    const initial = {
      id: 'user-1',
      company: {
        id: 'org-1',
        name: 'Acme Corp',
        hasLogo: false,
        logoUrl: null,
        logo_url: null,
      },
    };

    const afterUpload = applyCompanyLogoUpdateToProfile(initial, {
      organizationId: 'org-1',
      hasLogo: true,
      logoUrl: '/api/organizations/123e4567-e89b-12d3-a456-426614174000/logo?v=1001-aaaa1111',
    });
    assert.equal(afterUpload.company.hasLogo, true);
    assert.equal(
      afterUpload.company.logoUrl,
      '/api/organizations/123e4567-e89b-12d3-a456-426614174000/logo?v=1001-aaaa1111'
    );
    assert.equal(afterUpload.company.logo_url, afterUpload.company.logoUrl);

    // Stale callback from org-2 must NOT overwrite org-1's logo state
    const ignoredForeignPayload = applyCompanyLogoUpdateToProfile(afterUpload, {
      organizationId: 'org-2',
      hasLogo: true,
      logoUrl: '/api/organizations/223e4567-e89b-12d3-a456-426614174000/logo?v=9999',
    });
    assert.equal(ignoredForeignPayload, afterUpload);

    const ignoredExpectedOrgMismatch = applyCompanyLogoUpdateToProfile(
      afterUpload,
      { hasLogo: false, logoUrl: null },
      'org-2'
    );
    assert.equal(ignoredExpectedOrgMismatch, afterUpload);

    const afterReplace = applyCompanyLogoUpdateToProfile(afterUpload, {
      organizationId: 'org-1',
      hasLogo: true,
      logoUrl: '/api/organizations/123e4567-e89b-12d3-a456-426614174000/logo?v=1002-bbbb2222',
    });
    assert.notEqual(afterReplace.company.logoUrl, afterUpload.company.logoUrl);

    const afterDelete = applyCompanyLogoUpdateToProfile(afterReplace, {
      organizationId: 'org-1',
      hasLogo: false,
      logoUrl: null,
    });
    assert.equal(afterDelete.company.hasLogo, false);
    assert.equal(afterDelete.company.logoUrl, null);
    assert.equal(afterDelete.company.logo_url, null);
  });

  await t.test('shouldApplyAsyncProfileResult drops out-of-order, aborted, and cross-org profile responses', () => {
    const activeController = new AbortController();
    assert.equal(
      shouldApplyAsyncProfileResult({
        requestSeq: 2,
        latestRequestSeq: 2,
        requestOrgId: 'org-b',
        currentOrgId: 'org-b',
        responseOrgId: 'org-b',
        signal: activeController.signal,
      }),
      true
    );

    // Out-of-order response from earlier request sequence
    assert.equal(
      shouldApplyAsyncProfileResult({
        requestSeq: 1,
        latestRequestSeq: 2,
        requestOrgId: 'org-a',
        currentOrgId: 'org-b',
        responseOrgId: 'org-a',
        signal: activeController.signal,
      }),
      false
    );

    // Silent refresh response whose org changed before completion
    assert.equal(
      shouldApplyAsyncProfileResult({
        requestSeq: 2,
        latestRequestSeq: 2,
        requestOrgId: 'org-a',
        currentOrgId: 'org-b',
        responseOrgId: 'org-a',
        signal: activeController.signal,
      }),
      false
    );

    // Mismatched response org ID
    assert.equal(
      shouldApplyAsyncProfileResult({
        requestSeq: 2,
        latestRequestSeq: 2,
        requestOrgId: 'org-b',
        currentOrgId: 'org-b',
        responseOrgId: 'org-a',
        signal: activeController.signal,
      }),
      false
    );

    // Aborted controller
    activeController.abort();
    assert.equal(
      shouldApplyAsyncProfileResult({
        requestSeq: 2,
        latestRequestSeq: 2,
        requestOrgId: 'org-b',
        currentOrgId: 'org-b',
        responseOrgId: 'org-b',
        signal: activeController.signal,
      }),
      false
    );
  });

  await t.test('formatBrandingApiError produces clear messages for 401, 403, 413, 429, and 503', () => {
    assert.match(formatBrandingApiError({ status: 401 }), /expired/i);
    assert.match(formatBrandingApiError({ status: 403 }), /Owners and Admins/i);
    assert.match(formatBrandingApiError({ status: 413 }), /5 MB/i);
    assert.match(formatBrandingApiError({ status: 429 }), /Too many/i);
    assert.match(formatBrandingApiError({ status: 503 }), /unavailable/i);
  });
});

test('uploadCompanyLogo and deleteCompanyLogo call authenticated backend APIs with active org header', async () => {
  const calls = [];
  const storage = new Map([
    ['token', 'hr-access-token'],
    ['active_org_id', 'org-alpha'],
  ]);

  const origLocalStorage = globalThis.localStorage;
  const origFetch = globalThis.fetch;

  globalThis.localStorage = {
    getItem: (k) => storage.get(k) ?? null,
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k),
  };

  let failForbiddenOnce = false;
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url, init });
    if (failForbiddenOnce) {
      failForbiddenOnce = false;
      return {
        ok: false,
        status: 403,
        json: async () => ({ detail: "Permission 'manage_organization_branding' denied." }),
      };
    }
    return {
      ok: true,
      status: 200,
      json: async () => ({
        success: true,
        data:
          init.method === 'DELETE'
            ? { organizationId: storage.get('active_org_id'), hasLogo: false, logoUrl: null }
            : {
                organizationId: storage.get('active_org_id'),
                hasLogo: true,
                logoUrl: `/api/organizations/${storage.get('active_org_id')}/logo?v=1700000-abcd1234`,
              },
      }),
    };
  };

  try {
    // Upload for org-alpha
    const upRes = await uploadCompanyLogo(new Blob([new Uint8Array([1, 2, 3])], { type: 'image/png' }), {
      filename: 'acme.png',
    });
    assert.equal(upRes.data.hasLogo, true);
    assert.match(calls[0].url, /\/api\/recruiter\/company\/logo$/);
    assert.equal(calls[0].init.method, 'POST');
    assert.equal(calls[0].init.headers.Authorization, 'Bearer hr-access-token');
    assert.equal(calls[0].init.headers['X-Organization-Id'], 'org-alpha');
    assert.ok(calls[0].init.body instanceof FormData);

    // Switch org and delete
    storage.set('active_org_id', 'org-beta');
    const delRes = await deleteCompanyLogo();
    assert.equal(delRes.data.hasLogo, false);
    assert.match(calls[1].url, /\/api\/recruiter\/company\/logo$/);
    assert.equal(calls[1].init.method, 'DELETE');
    assert.equal(calls[1].init.headers['X-Organization-Id'], 'org-beta');

    // Unauthorized backend response propagates status 403 cleanly
    failForbiddenOnce = true;
    await assert.rejects(
      () => uploadCompanyLogo(new Blob([new Uint8Array([1])], { type: 'image/png' })),
      (err) => err.status === 403
    );

    // Aborted upload/delete preserves AbortError rather than throwing backend-offline message
    const abortCtrl = new AbortController();
    globalThis.fetch = async (url, init = {}) => {
      assert.equal(init.signal, abortCtrl.signal);
      const err = new Error('Aborted');
      err.name = 'AbortError';
      throw err;
    };
    abortCtrl.abort();
    await assert.rejects(
      () => uploadCompanyLogo(new Blob([new Uint8Array([1])], { type: 'image/png' }), { signal: abortCtrl.signal }),
      (err) => err.name === 'AbortError'
    );
    await assert.rejects(
      () => deleteCompanyLogo({ signal: abortCtrl.signal }),
      (err) => err.name === 'AbortError'
    );
  } finally {
    globalThis.localStorage = origLocalStorage;
    globalThis.fetch = origFetch;
  }
});

test('HR branding UI components enforce containment, initials fallback, URL cleanup, and access isolation', () => {
  const logoSrc = readSrc('components/ui/CompanyLogo.jsx');
  const cardSrc = readSrc('components/hr/CompanyBrandingCard.jsx');
  const modalSrc = readSrc('components/hr/CompanyLogoModal.jsx');
  const hrProfileSrc = readSrc('pages/hr/HRProfile.jsx');
  const appSrc = readSrc('App.jsx');

  // Uses object-contain (never object-cover) + initials fallback
  assert.match(logoSrc, /object-contain/);
  assert.doesNotMatch(logoSrc, /object-cover/);
  assert.match(logoSrc, /getInitials/);

  // State keyed by resolvedSrc / imgSrc prevents stale/stuck failed logos across src changes
  assert.match(logoSrc, /fetchState\.src === resolvedSrc/);
  assert.match(logoSrc, /failedImgSrc === imgSrc/);

  // Preview object URLs are created & revoked cleanly on change, orgId switch, and unmount inside modal
  assert.match(modalSrc, /URL\.createObjectURL/);
  assert.match(modalSrc, /URL\.revokeObjectURL/);
  assert.match(modalSrc, /\}, \[orgId\]\);/);
  assert.match(cardSrc, /\}, \[orgId\]\);/);
  assert.match(hrProfileSrc, /key=\{company\?\.id \|\| activeOrganizationId \|\| 'no-org'\}/);

  // Confirmation dialog, focus movement/restoration, honest indeterminate progress, same-file reselect, no localStorage persistence
  assert.match(cardSrc, /role="alertdialog"/);
  assert.match(modalSrc, /role="progressbar"/);
  assert.match(modalSrc, /aria-label="Uploading company logo"/);
  assert.doesNotMatch(cardSrc, /uploadProgress|setUploadProgress/);
  assert.doesNotMatch(modalSrc, /uploadProgress|setUploadProgress/);
  assert.match(cardSrc, /cancelRemoveRef\.current\?\.focus\(\)/);
  assert.match(cardSrc, /removeTriggerRef\.current\.focus\(\)/);
  assert.match(cardSrc, /uploadTriggerRef\.current\?\.focus\(\)/);
  assert.match(cardSrc, /resolveLogoModalCloseFocusTarget/);
  assert.doesNotMatch(cardSrc, /fileInputRef/);
  assert.match(modalSrc, /e\.target\.value = ''/);
  assert.match(modalSrc, /keepRemoveBtnRef\.current\?\.focus\(\)/);
  assert.match(modalSrc, /removeBtnRef\.current\?\.focus\(\)/);
  assert.match(cardSrc, /requestControllerRef\.current\.abort\(\)/);
  assert.match(modalSrc, /requestControllerRef\.current\.abort\(\)/);
  assert.match(cardSrc, /canManage \?/);
  assert.doesNotMatch(cardSrc, /localStorage/);
  assert.doesNotMatch(modalSrc, /localStorage/);
  assert.doesNotMatch(cardSrc, /supabase.*sign/i);
  assert.doesNotMatch(modalSrc, /supabase.*sign/i);

  // HRProfile uses AbortController + request sequence + org guard, reloads on activeOrganizationId, blocks candidates
  assert.match(hrProfileSrc, /CompanyBrandingCard/);
  assert.match(hrProfileSrc, /activeOrganizationId/);
  assert.match(hrProfileSrc, /shouldApplyAsyncProfileResult/);
  assert.match(hrProfileSrc, /loadAbortRef\.current\.abort\(\)/);
  assert.match(hrProfileSrc, /canManageCompanyBranding/);
  assert.match(hrProfileSrc, /isCandidateUser/);
  assert.match(appSrc, /<ProtectedRoute requiredRole="hr" redirectTo="\/hr\/login">/);

  // Candidate-style Crop / Zoom modal UI controls, accessibility attributes & no uncropped fallback
  assert.match(cardSrc, /CompanyLogoModal/);
  assert.match(modalSrc, /<Modal/);
  assert.match(modalSrc, /prepareCroppedLogoPayload/);
  assert.match(modalSrc, /computeLogoCropLayout/);
  assert.match(modalSrc, /computeKeyboardPanOffset/);
  assert.match(modalSrc, /role="group"/);
  assert.match(modalSrc, /aria-pressed=\{frameMode === preset\.id\}/);
  assert.match(modalSrc, /aria-pressed=\{framingMode === mode\.id\}/);
  assert.match(modalSrc, /aria-label="Logo zoom level"/);
  assert.match(modalSrc, /aria-valuetext=\{`\$\{zoom\.toFixed\(1\)\}x`\}/);
  assert.match(modalSrc, /aria-describedby=\{cropHelpId\}/);
  assert.match(modalSrc, /handleStageKeyDown/);
  assert.match(modalSrc, /Fit Entire Logo/);
  assert.match(modalSrc, /Fill Frame/);
  assert.match(modalSrc, /Save Logo/);
  assert.match(cardSrc, /Crop \/ Zoom/);
  assert.match(modalSrc, /Square \(1:1\)/);
  assert.match(modalSrc, /Wide \(2:1\)/);
});

test('Company logo crop/zoom layout math handles Original extreme dimensions, Fit vs Fill, and keyboard panning', () => {
  assert.equal(getDefaultLogoFrameMode(400, 400), 'square');
  assert.equal(getDefaultLogoFrameMode(600, 300), 'wide');

  const sqDims = getLogoViewportDimensions('square', 800, 400);
  assert.deepEqual(sqDims, { viewportWidth: 224, viewportHeight: 224, outputWidth: 512, outputHeight: 512 });

  const wideDims = getLogoViewportDimensions('wide', 800, 400);
  assert.deepEqual(wideDims, { viewportWidth: 280, viewportHeight: 140, outputWidth: 1024, outputHeight: 512 });

  // Original mode: preserves extreme aspect ratios, never upscales small logos, caps at 1024x512
  const extremeBanner = getLogoViewportDimensions('original', 1000, 50);
  assert.deepEqual(extremeBanner, { viewportWidth: 280, viewportHeight: 14, outputWidth: 1000, outputHeight: 50 });

  const extremePortrait = getLogoViewportDimensions('original', 50, 1000);
  assert.equal(extremePortrait.outputHeight, 512);
  assert.equal(extremePortrait.outputWidth, 26);
  assert.ok(extremePortrait.viewportWidth >= 1 && extremePortrait.viewportWidth <= 12);
  assert.equal(extremePortrait.viewportHeight, 168);

  const tinySquare = getLogoViewportDimensions('original', 64, 64);
  assert.deepEqual(tinySquare, { viewportWidth: 168, viewportHeight: 168, outputWidth: 64, outputHeight: 64 });

  const largeLandscape = getLogoViewportDimensions('original', 2048, 1024);
  assert.deepEqual(largeLandscape, { viewportWidth: 280, viewportHeight: 140, outputWidth: 1024, outputHeight: 512 });

  // Uniform output aspect ratio even when extreme portrait viewport has integer rounding
  const portraitLayout = computeLogoCropLayout({
    naturalWidth: 50,
    naturalHeight: 1000,
    ...extremePortrait,
    framingMode: 'fit',
    zoom: 1,
  });
  const sourceRatio = 50 / 1000;
  const destRatio = portraitLayout.destWidth / portraitLayout.destHeight;
  assert.ok(Math.abs(destRatio - sourceRatio) < 1e-6);

  // Fit vs Fill framing modes on 800x400 inside Square 224x224
  const fitLayout = computeLogoCropLayout({
    naturalWidth: 800,
    naturalHeight: 400,
    ...sqDims,
    framingMode: 'fit',
    zoom: 1,
    offsetX: 500,
    offsetY: 500,
  });
  assert.ok(Math.abs(fitLayout.drawnWidth - 224) < 1e-6);
  assert.ok(Math.abs(fitLayout.drawnHeight - 112) < 1e-6);
  assert.equal(fitLayout.offsetX, 0);
  assert.equal(fitLayout.offsetY, 0);
  assert.ok(Math.abs(fitLayout.topInViewport - 56) < 1e-6);
  assert.equal(computeKeyboardPanOffset({ key: 'ArrowLeft', layout: fitLayout }), null);

  const fillLayout = computeLogoCropLayout({
    naturalWidth: 800,
    naturalHeight: 400,
    ...sqDims,
    framingMode: 'fill',
    zoom: 1,
    offsetX: 0,
    offsetY: 0,
  });
  assert.ok(Math.abs(fillLayout.drawnWidth - 448) < 1e-6);
  assert.ok(Math.abs(fillLayout.drawnHeight - 224) < 1e-6);
  assert.ok(Math.abs(fillLayout.maxOffsetX - 112) < 1e-6);
  assert.equal(fillLayout.maxOffsetY, 0);
  assert.ok(Math.abs(fillLayout.destWidth - 1024) < 1e-6);
  assert.ok(Math.abs(fillLayout.destHeight - 512) < 1e-6);

  // Keyboard arrow-key panning moves horizontally and clamps at bounds
  const panLeft = computeKeyboardPanOffset({ key: 'ArrowLeft', layout: fillLayout });
  assert.equal(panLeft.x, -12);
  assert.equal(panLeft.y, 0);
  const panShiftClamp = computeKeyboardPanOffset({
    key: 'ArrowRight',
    shiftKey: true,
    step: 200,
    layout: fillLayout,
  });
  assert.ok(Math.abs(panShiftClamp.x - fillLayout.maxOffsetX) < 1e-6);
  assert.equal(computeKeyboardPanOffset({ key: 'Enter', layout: fillLayout }), null);

  // Zoom-to-fill brings 800x400 height up to 224 (2.0x) and unlocks horizontal pan
  const fillZoom = computeFillLogoZoom({
    naturalWidth: 800,
    naturalHeight: 400,
    viewportWidth: 224,
    viewportHeight: 224,
  });
  assert.equal(fillZoom, 2);

  const zoomedLayout = computeLogoCropLayout({
    naturalWidth: 800,
    naturalHeight: 400,
    ...sqDims,
    framingMode: 'fit',
    zoom: LOGO_MAX_ZOOM + 5, // clamped to LOGO_MAX_ZOOM (4)
    offsetX: -1000,
    offsetY: 1000,
  });
  assert.ok(Math.abs(zoomedLayout.drawnWidth - 224 * LOGO_MAX_ZOOM) < 1e-6);
  assert.ok(Math.abs(zoomedLayout.drawnHeight - 112 * LOGO_MAX_ZOOM) < 1e-6);
  assert.equal(zoomedLayout.offsetX, -zoomedLayout.maxOffsetX);
  assert.equal(zoomedLayout.offsetY, zoomedLayout.maxOffsetY);
  assert.ok(zoomedLayout.destWidth > zoomedLayout.outputWidth);
});

test('exportCroppedLogoCanvas handles opaque JPEG vs alpha PNG/WebP, WebP->PNG fallback, and export failure guards', async () => {
  assert.equal(isAlphaCapableLogoFile({ name: 'logo.png', type: 'image/png' }), true);
  assert.equal(isAlphaCapableLogoFile({ name: 'logo.webp', type: 'image/webp' }), true);
  assert.equal(isAlphaCapableLogoFile({ name: 'card.jpg', type: 'image/jpeg' }), false);

  const fitWithMargins = computeLogoCropLayout({
    naturalWidth: 800,
    naturalHeight: 400,
    viewportWidth: 224,
    viewportHeight: 224,
    outputWidth: 512,
    outputHeight: 512,
    framingMode: 'fit',
    zoom: 1,
  });

  function makeMockCanvas(blobPlan) {
    const ops = [];
    let canvasW = 0;
    let canvasH = 0;
    const ctx = {
      fillStyle: '',
      imageSmoothingEnabled: false,
      imageSmoothingQuality: '',
      clearRect: (...args) => ops.push(['clearRect', ...args]),
      fillRect: (...args) => ops.push(['fillRect', ctx.fillStyle, ...args]),
      drawImage: (...args) => ops.push(['drawImage', ...args]),
    };
    const canvas = {
      get width() { return canvasW; },
      set width(v) { canvasW = v; },
      get height() { return canvasH; },
      set height(v) { canvasH = v; },
      getContext: (kind) => (kind === '2d' ? ctx : null),
      toBlob: (cb, mime, quality) => {
        ops.push(['toBlob', mime, quality ?? null]);
        cb(blobPlan[mime] ?? null);
      },
    };
    return { canvas, ops };
  }

  // 1. Opaque JPEG in Fit mode with top/bottom margins fills white (#ffffff) before drawImage
  const jpegMock = makeMockCanvas({
    'image/webp': new Blob([new Uint8Array([1, 2, 3])], { type: 'image/webp' }),
  });
  const jpegRes = await exportCroppedLogoCanvas({
    imageEl: { id: 'img' },
    layout: fitWithMargins,
    preserveAlpha: false,
    createCanvas: () => jpegMock.canvas,
  });
  assert.equal(jpegRes.filename, 'logo.webp');
  assert.deepEqual(jpegMock.ops[0], ['clearRect', 0, 0, 512, 512]);
  assert.deepEqual(jpegMock.ops[1], ['fillRect', '#ffffff', 0, 0, 512, 512]);
  assert.deepEqual(jpegMock.ops[2], ['drawImage', { id: 'img' }, 0, 128, 512, 256]);

  // 2. Transparent PNG in Fit mode preserves transparency (no white fillRect) & falls back WebP -> PNG
  const pngFallbackMock = makeMockCanvas({
    'image/webp': null,
    'image/png': new Blob([new Uint8Array([4, 5, 6, 7])], { type: 'image/png' }),
  });
  const pngRes = await exportCroppedLogoCanvas({
    imageEl: { id: 'png-img' },
    layout: fitWithMargins,
    preserveAlpha: true,
    createCanvas: () => pngFallbackMock.canvas,
  });
  assert.equal(pngRes.filename, 'logo.png');
  assert.equal(pngRes.blob.type, 'image/png');
  assert.equal(pngFallbackMock.ops.some((op) => op[0] === 'fillRect'), false);
  assert.deepEqual(pngFallbackMock.ops[1], ['drawImage', { id: 'png-img' }, 0, 128, 512, 256]);
  assert.deepEqual(pngFallbackMock.ops[2], ['toBlob', 'image/webp', 0.92]);
  assert.deepEqual(pngFallbackMock.ops[3], ['toBlob', 'image/png', null]);

  // 3. Export failure rejects and never triggers uploadCompanyLogo
  const failMock = makeMockCanvas({ 'image/webp': null, 'image/png': null });
  let uploadCalls = 0;
  const guardedUpload = async () => { uploadCalls += 1; };
  await assert.rejects(
    async () => {
      const payload = await prepareCroppedLogoPayload({
        selectedFile: { name: 'logo.png', type: 'image/png', size: 1024 },
        imageEl: { id: 'fail-img' },
        naturalSize: { width: 800, height: 400 },
        layout: fitWithMargins,
        exportBlobFn: (img, layout, opts) =>
          exportCroppedLogoCanvas({
            imageEl: img,
            layout,
            preserveAlpha: opts.preserveAlpha,
            createCanvas: () => failMock.canvas,
          }),
      });
      await guardedUpload(payload);
    },
    /Could not encode cropped logo image/
  );
  assert.equal(uploadCalls, 0);

  // 4. Post-removal focus restoration resolver focuses upload trigger when old trigger unmounts
  const bodyStub = { tagName: 'BODY' };
  const uploadBtnStub = { id: 'upload-trigger' };
  assert.equal(
    resolveLogoModalCloseFocusTarget({
      postRemoval: true,
      activeElement: bodyStub,
      bodyElement: bodyStub,
      uploadTriggerEl: uploadBtnStub,
    }),
    uploadBtnStub
  );
  assert.equal(
    resolveLogoModalCloseFocusTarget({
      postRemoval: false,
      activeElement: { id: 'replace-btn' },
      bodyElement: bodyStub,
      uploadTriggerEl: uploadBtnStub,
    }),
    null
  );
});

test('prepareCroppedLogoPayload validates exported logo blob and never falls back to uncropped file', async () => {
  const sampleFile = { name: 'padded-logo.png', type: 'image/png', size: 12000 };
  const sampleLayout = computeLogoCropLayout({
    naturalWidth: 800,
    naturalHeight: 800,
    viewportWidth: 192,
    viewportHeight: 192,
    outputWidth: 512,
    outputHeight: 512,
    zoom: 2,
  });

  await assert.rejects(
    () =>
      prepareCroppedLogoPayload({
        selectedFile: sampleFile,
        imageEl: {},
        naturalSize: { width: 800, height: 800 },
        layout: sampleLayout,
        exportBlobFn: async () => {
          throw new Error('Canvas tainted');
        },
      }),
    /Could not crop company logo/
  );

  await assert.rejects(
    () =>
      prepareCroppedLogoPayload({
        selectedFile: sampleFile,
        imageEl: {},
        naturalSize: { width: 800, height: 800 },
        layout: sampleLayout,
        exportBlobFn: async () => ({ blob: new Blob([]), filename: 'logo.webp' }),
      }),
    /empty/
  );

  const ok = await prepareCroppedLogoPayload({
    selectedFile: sampleFile,
    imageEl: {},
    naturalSize: { width: 800, height: 800 },
    layout: sampleLayout,
    exportBlobFn: async () => ({
      blob: new Blob([new Uint8Array([1, 2, 3, 4])], { type: 'image/webp' }),
      filename: 'logo.webp',
    }),
  });
  assert.equal(ok.filename, 'logo.webp');
  assert.equal(ok.blob.size, 4);
  assert.equal(LOGO_MIN_ZOOM, 1);
});
