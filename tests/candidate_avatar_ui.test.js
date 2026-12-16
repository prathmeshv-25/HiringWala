import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  isProtectedApiImageUrl,
  fetchProtectedImageUrl,
  refreshSignedAvatarUrl,
  uploadCandidateAvatar,
  deleteCandidateAvatar,
} from '../src/config/api.js';
import {
  AVATAR_MAX_BYTES,
  validateAvatarFile,
  computeAvatarPreviewLayout,
  prepareCroppedAvatarPayload,
} from '../src/utils/avatarCrop.js';
import { applyAvatarUpdateToProfile } from '../src/utils/avatarSync.js';
import { getFocusableElements, getNextModalFocusTarget } from '../src/utils/modalFocus.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const SRC_ROOT = path.resolve(__dirname, '../src');

function readSrc(relPath) {
  return fs.readFileSync(path.join(SRC_ROOT, relPath), 'utf8');
}

test('Protected API image URL detection', async (t) => {
  await t.test('identifies relative and local API avatar endpoints as protected', () => {
    assert.equal(isProtectedApiImageUrl('/api/candidate/avatar?v=1734190000'), true);
    assert.equal(isProtectedApiImageUrl('/api/recruiter/candidates/123/avatar?v=1734190000'), true);
    assert.equal(isProtectedApiImageUrl('http://localhost:5000/api/candidate/avatar?v=1'), true);
  });

  await t.test('treats Supabase signed URLs, static assets, and blob/data URLs as direct', () => {
    assert.equal(
      isProtectedApiImageUrl('https://demo.supabase.co/storage/v1/object/sign/avatars/u1/a.webp?token=abc'),
      false
    );
    assert.equal(isProtectedApiImageUrl('/avatars/candidate_aarav.jpg'), false);
    assert.equal(isProtectedApiImageUrl('blob:http://localhost:5173/1234-5678'), false);
    assert.equal(isProtectedApiImageUrl('data:image/webp;base64,AAAA'), false);
    assert.equal(isProtectedApiImageUrl(null), false);
    assert.equal(isProtectedApiImageUrl(''), false);
  });
});

test('Avatar file validation mirrors backend safety constraints', async (t) => {
  await t.test('accepts JPEG, PNG, and WebP up to 5 MB', () => {
    assert.equal(
      validateAvatarFile({ name: 'photo.jpg', type: 'image/jpeg', size: 1024 }).valid,
      true
    );
    assert.equal(
      validateAvatarFile({ name: 'photo.png', type: 'image/png', size: AVATAR_MAX_BYTES }).valid,
      true
    );
    assert.equal(
      validateAvatarFile({ name: 'photo.webp', type: 'image/webp', size: 51200 }).valid,
      true
    );
  });

  await t.test('rejects SVG, GIF, empty, oversized, and unsupported files', () => {
    assert.equal(
      validateAvatarFile({ name: 'vector.svg', type: 'image/svg+xml', size: 1024 }).valid,
      false
    );
    assert.equal(
      validateAvatarFile({ name: 'anim.gif', type: 'image/gif', size: 1024 }).valid,
      false
    );
    assert.equal(
      validateAvatarFile({ name: 'huge.jpg', type: 'image/jpeg', size: AVATAR_MAX_BYTES + 1 }).valid,
      false
    );
    assert.equal(
      validateAvatarFile({ name: 'empty.png', type: 'image/png', size: 0 }).valid,
      false
    );
    assert.equal(
      validateAvatarFile({ name: 'resume.pdf', type: 'application/pdf', size: 1024 }).valid,
      false
    );
  });
});

test('Avatar cover-crop layout geometry stays within image bounds', async (t) => {
  await t.test('centers landscape image and clamps excessive pan offsets', () => {
    const layout = computeAvatarPreviewLayout({
      naturalWidth: 1200,
      naturalHeight: 800,
      viewportSize: 224,
      zoom: 1,
      offsetX: 9999,
      offsetY: 9999,
    });

    assert.ok(Math.abs(layout.drawnHeight - 224) < 1e-6);
    assert.ok(Math.abs(layout.drawnWidth - 336) < 1e-6);
    assert.equal(layout.maxOffsetY, 0);
    assert.equal(layout.offsetY, 0);
    assert.ok(Math.abs(layout.offsetX - layout.maxOffsetX) < 1e-6);
    assert.ok(layout.sourceX >= 0 && layout.sourceX + layout.sourceSize <= 1200.001);
    assert.ok(layout.sourceY >= 0 && layout.sourceY + layout.sourceSize <= 800.001);
  });

  await t.test('clamps zoom to [1, 3]', () => {
    const zoomedOut = computeAvatarPreviewLayout({
      naturalWidth: 500,
      naturalHeight: 500,
      viewportSize: 200,
      zoom: 0.2,
    });
    const zoomedIn = computeAvatarPreviewLayout({
      naturalWidth: 500,
      naturalHeight: 500,
      viewportSize: 200,
      zoom: 10,
    });

    assert.ok(Math.abs(zoomedOut.drawnWidth - 200) < 1e-6);
    assert.ok(Math.abs(zoomedIn.drawnWidth - 600) < 1e-6);
  });
});

test('Crop export failure rejects explicitly and never uploads the original uncropped file', async (t) => {
  await t.test('rejects when canvas export throws instead of falling back', async () => {
    const fakeOriginal = { name: 'uncropped.jpg', type: 'image/jpeg', size: 4096 };
    await assert.rejects(
      () =>
        prepareCroppedAvatarPayload({
          selectedFile: fakeOriginal,
          imageEl: { naturalWidth: 800, naturalHeight: 600 },
          naturalSize: { width: 800, height: 600 },
          layout: { sourceX: 100, sourceY: 0, sourceSize: 600 },
          exportBlobFn: async () => {
            throw new Error('Canvas tainted');
          },
        }),
      /Could not crop image/
    );
  });

  await t.test('rejects when canvas export yields an empty or missing blob', async () => {
    const fakeOriginal = { name: 'uncropped.jpg', type: 'image/jpeg', size: 4096 };
    await assert.rejects(
      () =>
        prepareCroppedAvatarPayload({
          selectedFile: fakeOriginal,
          imageEl: { naturalWidth: 800, naturalHeight: 600 },
          naturalSize: { width: 800, height: 600 },
          layout: { sourceX: 100, sourceY: 0, sourceSize: 600 },
          exportBlobFn: async () => ({ blob: new Blob([]), filename: 'avatar.webp' }),
        }),
      /empty/
    );
  });

  await t.test('returns cropped WebP blob when export succeeds', async () => {
    const fakeOriginal = { name: 'uncropped.jpg', type: 'image/jpeg', size: 4096 };
    const croppedBlob = new Blob([new Uint8Array([1, 2, 3, 4])], { type: 'image/webp' });
    const result = await prepareCroppedAvatarPayload({
      selectedFile: fakeOriginal,
      imageEl: { naturalWidth: 800, naturalHeight: 600 },
      naturalSize: { width: 800, height: 600 },
      layout: { sourceX: 100, sourceY: 0, sourceSize: 600 },
      exportBlobFn: async () => ({ blob: croppedBlob, filename: 'avatar.webp' }),
    });

    assert.equal(result.blob, croppedBlob);
    assert.equal(result.filename, 'avatar.webp');
  });

  await t.test('CandidateAvatarModal uses prepareCroppedAvatarPayload with no uncropped fallback', () => {
    const modalSource = readSrc('components/candidate/CandidateAvatarModal.jsx');
    assert.match(modalSource, /prepareCroppedAvatarPayload/);
    assert.doesNotMatch(modalSource, /Fall back to uploading the validated original file/);
  });
});

test('Authenticated avatar fetch, retry after transient failure, upload, delete, and abort safety', async () => {
  const calls = [];
  const storage = new Map([
    ['token', 'access-123'],
    ['active_org_id', 'org-456'],
  ]);

  const origLocalStorage = globalThis.localStorage;
  const origFetch = globalThis.fetch;
  const origCreateObjectURL = URL.createObjectURL;

  globalThis.localStorage = {
    getItem: (k) => storage.get(k) ?? null,
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k),
  };

  let blobCounter = 0;
  URL.createObjectURL = () => `blob:mock-avatar-url-${++blobCounter}`;

  let transientFailOnce = true;
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url, init });
    if (String(url).endsWith('/api/candidate/avatar?v=retry-test')) {
      if (transientFailOnce) {
        transientFailOnce = false;
        return { ok: false, status: 503 };
      }
      return {
        ok: true,
        status: 200,
        blob: async () => new Blob([new Uint8Array([1, 2, 3])], { type: 'image/webp' }),
      };
    }
    if (String(url).endsWith('/api/candidate/avatar?v=1')) {
      return {
        ok: true,
        status: 200,
        blob: async () => new Blob([new Uint8Array([1, 2, 3])], { type: 'image/webp' }),
      };
    }
    return {
      ok: true,
      status: 200,
      json: async () => ({ success: true, data: { hasAvatar: false, avatarUrl: null } }),
    };
  };

  try {
    // 1. Transient failure does not block subsequent retry of the same URL
    await assert.rejects(
      () => fetchProtectedImageUrl('/api/candidate/avatar?v=retry-test'),
      (err) => err.status === 503
    );
    const retriedBlob = await fetchProtectedImageUrl('/api/candidate/avatar?v=retry-test');
    assert.equal(retriedBlob, 'blob:mock-avatar-url-1');

    // 2. AbortController signal is forwarded to fetch
    const controller = new AbortController();
    const objUrl = await fetchProtectedImageUrl('/api/candidate/avatar?v=1', {
      signal: controller.signal,
    });
    assert.equal(objUrl, 'blob:mock-avatar-url-2');
    assert.equal(calls[2].init.headers.Authorization, 'Bearer access-123');
    assert.equal(calls[2].init.headers['X-Organization-Id'], 'org-456');
    assert.equal(calls[2].init.signal, controller.signal);

    // 3. Upload & Delete attach expected HTTP methods and auth headers
    await uploadCandidateAvatar(new Blob([new Uint8Array([9, 8, 7])], { type: 'image/webp' }), 'me.webp');
    assert.equal(calls[3].init.method, 'POST');
    assert.equal(calls[3].init.headers.Authorization, 'Bearer access-123');
    assert.ok(calls[3].init.body instanceof FormData);

    await deleteCandidateAvatar();
    assert.equal(calls[4].init.method, 'DELETE');
    assert.equal(calls[4].init.headers.Authorization, 'Bearer access-123');
  } finally {
    globalThis.localStorage = origLocalStorage;
    globalThis.fetch = origFetch;
    URL.createObjectURL = origCreateObjectURL;
  }
});

test('Signed URL renewal deduplicates concurrent refreshes, honors AbortController, and prevents loops', async (t) => {
  await t.test('refreshSignedAvatarUrl coalesces concurrent calls and supports per-caller abort', async () => {
    const calls = [];
    const storage = new Map([
      ['token', 'access-xyz'],
      ['active_org_id', 'org-999'],
    ]);

    const origLocalStorage = globalThis.localStorage;
    const origFetch = globalThis.fetch;

    globalThis.localStorage = {
      getItem: (k) => storage.get(k) ?? null,
      setItem: (k, v) => storage.set(k, String(v)),
      removeItem: (k) => storage.delete(k),
    };

    let releaseFetch;
    const fetchGate = new Promise((resolve) => {
      releaseFetch = resolve;
    });

    globalThis.fetch = async (url, init = {}) => {
      calls.push({ url, init });
      await fetchGate;
      return {
        ok: true,
        status: 200,
        json: async () => ({
          success: true,
          data: { avatarUrl: 'https://demo.supabase.co/storage/v1/object/sign/avatars/u/fresh.webp?token=new' },
        }),
      };
    };

    try {
      const c1 = new AbortController();
      const c2 = new AbortController();

      const p1 = refreshSignedAvatarUrl('/api/candidate/avatar-url', { signal: c1.signal });
      const p2 = refreshSignedAvatarUrl('/api/candidate/avatar-url', { signal: c2.signal });

      // Caller 1 unmounts/aborts before response arrives; Caller 2 still completes using shared request
      c1.abort();
      await assert.rejects(() => p1, (err) => err.name === 'AbortError');

      releaseFetch();
      const freshUrl = await p2;
      assert.equal(
        freshUrl,
        'https://demo.supabase.co/storage/v1/object/sign/avatars/u/fresh.webp?token=new'
      );
      assert.equal(calls.length, 1);
      assert.equal(calls[0].init.headers.Authorization, 'Bearer access-xyz');
      assert.equal(calls[0].init.headers['X-Organization-Id'], 'org-999');
    } finally {
      globalThis.localStorage = origLocalStorage;
      globalThis.fetch = origFetch;
    }
  });

  await t.test('Avatar.jsx keys instances by src, revokes aborted blobs, guards against renewal loops, and routes candidate/HR renewal endpoints', () => {
    const avatarSource = readSrc('components/ui/Avatar.jsx');
    const navSource = readSrc('components/layout/CandidateNav.jsx');
    const profSource = readSrc('pages/candidate/CandidateProfile.jsx');
    const hrCandSource = readSrc('pages/hr/HRCandidates.jsx');
    const hrDetailSource = readSrc('pages/hr/HRCandidateDetail.jsx');

    // Remounts cleanly when src is cleared and re-supplied, preventing permanent failure latch
    assert.match(avatarSource, /key=\{`\$\{src \|\| '__empty__'\}/);
    // Synchronous ref + state guard prevent infinite refresh loops
    assert.match(avatarSource, /renewalStartedRef\.current/);
    assert.match(avatarSource, /!renewalAttempted/);
    // Aborted/late blob URLs are revoked cleanly
    assert.match(avatarSource, /if \(!isActive \|\| controller\.signal\.aborted\) \{\s*URL\.revokeObjectURL\(objectUrl\);/s);

    // Endpoint routing for candidate vs HR views
    assert.match(navSource, /refreshEndpoint=\{[^}]*'\/api\/candidate\/avatar-url'/);
    assert.match(profSource, /refreshEndpoint="\/api\/candidate\/avatar-url"/);
    assert.match(hrCandSource, /\/api\/recruiter\/candidates\/\$\{cand\.candidateId\}\/avatar-url/);
    assert.match(hrCandSource, /\/api\/recruiter\/candidates\/\$\{selectedCandidate\.candidateId\}\/avatar-url/);
    assert.match(hrDetailSource, /\/api\/recruiter\/candidates\/\$\{candidate\.candidateId\}\/avatar-url/);
  });
});

test('AuthContext synchronization updates in-memory state immediately without persisting signed URLs', async (t) => {
  await t.test('applyAvatarUpdateToProfile merges uploaded and removed avatar states safely', () => {
    const initial = {
      id: 'u-1',
      full_name: 'Gauri Thakre',
      avatar_url: null,
      avatarUrl: null,
      hasAvatar: false,
      avatarUpdatedAt: null,
    };

    const uploaded = applyAvatarUpdateToProfile(initial, {
      hasAvatar: true,
      avatarUrl: 'https://demo.supabase.co/storage/v1/object/sign/avatars/u-1/a.webp?token=xyz',
      updatedAt: '2026-12-15T01:00:00Z',
    });

    assert.equal(uploaded.hasAvatar, true);
    assert.equal(uploaded.avatarUrl, 'https://demo.supabase.co/storage/v1/object/sign/avatars/u-1/a.webp?token=xyz');
    assert.equal(uploaded.avatar_url, uploaded.avatarUrl);
    assert.equal(uploaded.avatarUpdatedAt, '2026-12-15T01:00:00Z');

    const removed = applyAvatarUpdateToProfile(uploaded, null);
    assert.equal(removed.hasAvatar, false);
    assert.equal(removed.avatarUrl, null);
    assert.equal(removed.avatar_url, null);
    assert.equal(removed.avatarUpdatedAt, null);
  });

  await t.test('AuthContext and CandidateProfile sync immediately without persisting avatar URLs in localStorage', () => {
    const authSource = readSrc('context/AuthContext.jsx');
    const profSource = readSrc('pages/candidate/CandidateProfile.jsx');

    assert.match(authSource, /const syncUserAvatar = useCallback/);
    assert.match(authSource, /syncUserAvatar,/);
    assert.doesNotMatch(authSource, /localStorage\.setItem\([^)]*avatar/i);
    assert.doesNotMatch(profSource, /localStorage\.setItem\([^)]*avatar/i);

    // Profile syncs AuthContext immediately before waiting for backend refresh
    assert.match(profSource, /syncUserAvatar\?\.\(avatarData\);\s*await refreshProfile\(\);/s);
    assert.match(profSource, /syncUserAvatar\?\.\(null\);\s*await refreshProfile\(\);/s);
  });
});

test('Modal accessibility attributes, focus targeting, and keyboard Tab wrapping', async (t) => {
  await t.test('getFocusableElements filters disabled and aria-hidden elements', () => {
    const enabledBtn = { disabled: false, getAttribute: () => null };
    const disabledBtn = { disabled: true, getAttribute: () => null };
    const hiddenBtn = { disabled: false, getAttribute: (k) => (k === 'aria-hidden' ? 'true' : null) };
    const rangeInput = { disabled: false, getAttribute: () => null };

    const container = {
      querySelectorAll: () => [enabledBtn, disabledBtn, hiddenBtn, rangeInput],
    };

    assert.deepEqual(getFocusableElements(container), [enabledBtn, rangeInput]);
  });

  await t.test('getNextModalFocusTarget wraps Tab and Shift+Tab cleanly within modal bounds', () => {
    const first = { id: 'close', disabled: false, getAttribute: () => null };
    const middle = { id: 'zoom', disabled: false, getAttribute: () => null };
    const last = { id: 'save', disabled: false, getAttribute: () => null };
    const container = {
      querySelectorAll: () => [first, middle, last],
    };

    // Forward Tab from last wraps to first
    assert.equal(
      getNextModalFocusTarget({ container, activeElement: last, shiftKey: false }),
      first
    );
    // Forward Tab from middle moves to last
    assert.equal(
      getNextModalFocusTarget({ container, activeElement: middle, shiftKey: false }),
      last
    );
    // Shift+Tab from first wraps to last
    assert.equal(
      getNextModalFocusTarget({ container, activeElement: first, shiftKey: true }),
      last
    );
    // Shift+Tab from outside container wraps to last
    assert.equal(
      getNextModalFocusTarget({ container, activeElement: { id: 'outside' }, shiftKey: true }),
      last
    );
    // Empty container falls back to dialog container itself
    const emptyContainer = { querySelectorAll: () => [] };
    assert.equal(
      getNextModalFocusTarget({ container: emptyContainer, activeElement: null, shiftKey: false }),
      emptyContainer
    );
  });

  await t.test('Modal.jsx implements ARIA dialog attributes, Escape closing, focus move, and focus restore', () => {
    const modalSource = readSrc('components/ui/Modal.jsx');
    assert.match(modalSource, /role="dialog"/);
    assert.match(modalSource, /aria-modal="true"/);
    assert.match(modalSource, /aria-labelledby=\{title \? titleId : undefined\}/);
    assert.match(modalSource, /aria-label=\{closeLabel\}/);
    assert.match(modalSource, /previousFocusRef\.current = document\.activeElement/);
    assert.match(modalSource, /triggerEl\.focus\(\)/);
    assert.match(modalSource, /e\.key === 'Escape'/);
    assert.match(modalSource, /e\.key === 'Tab'/);
  });
});
