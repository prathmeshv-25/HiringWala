import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  isProtectedApiImageUrl,
  isPublicOrganizationLogoUrl,
} from '../src/config/api.js';
import {
  resolveJobCompanyLogoUrl,
  resolvePublicCompanyLogoUrl,
} from '../src/utils/companyBranding.js';
import {
  createMissingLogoCache,
  defaultMissingLogoCache,
  extractOrgLogoKeyParts,
  fetchPublicOrgLogo,
  invalidateOrganizationLogoMissingCache,
} from '../src/utils/companyLogoCache.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const SRC_ROOT = path.resolve(__dirname, '../src');

function readSrc(relPath) {
  return fs.readFileSync(path.join(SRC_ROOT, relPath), 'utf8');
}

test('resolveJobCompanyLogoUrl validates strict UUID ownership and rejects blob/external/mismatched URLs', async (t) => {
  const orgUuid = '9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d';
  const otherOrgUuid = '11111111-2222-4333-8444-555555555555';

  await t.test('uses backend-supplied versioned logoUrl or logo_url when matching org UUID', () => {
    assert.equal(
      resolveJobCompanyLogoUrl(
        {
          id: 'job-1',
          organization_id: orgUuid,
          logoUrl: `/api/organizations/${orgUuid}/logo?v=1797292246-a1b2c3d4`,
        },
        'http://localhost:5000'
      ),
      `http://localhost:5000/api/organizations/${orgUuid}/logo?v=1797292246-a1b2c3d4`
    );

    assert.equal(
      resolveJobCompanyLogoUrl(
        {
          id: 'job-2',
          organization_id: orgUuid,
          logo_url: `/api/organizations/${orgUuid}/logo?v=999-ffffffff`,
        },
        'http://localhost:5000'
      ),
      `http://localhost:5000/api/organizations/${orgUuid}/logo?v=999-ffffffff`
    );
  });

  await t.test('falls back to /api/organizations/{org_id}/logo when backend omits logoUrl', () => {
    const url = resolveJobCompanyLogoUrl(
      {
        id: 'job-3',
        organization_id: orgUuid,
        company_name: 'Kavaavi Tech',
      },
      'http://localhost:5000'
    );
    assert.equal(url, `http://localhost:5000/api/organizations/${orgUuid}/logo`);
    assert.equal(isPublicOrganizationLogoUrl(url), true);
    assert.equal(isProtectedApiImageUrl(url), false);
  });

  await t.test('rejects blob: URLs for candidate jobs while keeping HR preview blob: support intact', () => {
    assert.equal(
      resolveJobCompanyLogoUrl({
        logoUrl: 'blob:http://localhost:5173/preview-123',
      }),
      null
    );
    assert.equal(
      resolveJobCompanyLogoUrl(
        {
          organization_id: orgUuid,
          logoUrl: 'blob:http://localhost:5173/preview-123',
        },
        'http://localhost:5000'
      ),
      `http://localhost:5000/api/organizations/${orgUuid}/logo`
    );
    // HR local previews still work via resolvePublicCompanyLogoUrl
    assert.equal(
      resolvePublicCompanyLogoUrl('blob:http://localhost:5173/preview-123'),
      'blob:http://localhost:5173/preview-123'
    );
  });

  await t.test('rejects mismatched explicit URL vs organization_id UUID', () => {
    assert.equal(
      resolveJobCompanyLogoUrl({
        organization_id: orgUuid,
        logoUrl: `/api/organizations/${otherOrgUuid}/logo?v=123-abcd`,
      }),
      null
    );
  });

  await t.test('rejects external URLs, Supabase signed URLs, storage paths, data URLs, and non-UUID IDs', () => {
    assert.equal(
      resolveJobCompanyLogoUrl({
        logoUrl: `https://evil.example/api/organizations/${orgUuid}/logo`,
      }),
      null
    );
    assert.equal(
      resolveJobCompanyLogoUrl(
        {
          organization_id: orgUuid,
          logoUrl: 'https://demo.supabase.co/storage/v1/object/sign/organization-logos/1/a.webp?token=secret',
        },
        'http://localhost:5000'
      ),
      `http://localhost:5000/api/organizations/${orgUuid}/logo`
    );
    assert.equal(
      resolveJobCompanyLogoUrl({
        logoUrl: 'data:image/png;base64,AAAA',
      }),
      null
    );
    assert.equal(
      resolveJobCompanyLogoUrl({
        organization_id: 'not-a-uuid',
        logoUrl: 'organization-logos/not-a-uuid/logo.webp',
      }),
      null
    );
    assert.equal(resolveJobCompanyLogoUrl({ organization_id: '../etc' }), null);
    assert.equal(resolveJobCompanyLogoUrl({}), null);
    assert.equal(resolveJobCompanyLogoUrl(null), null);
  });
});

test('Public org logo 404 cache suppresses repeated 404s, respects TTL/bounds, and never caches 429/500/network errors', async (t) => {
  const orgUuid = '9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d';
  const baseUrl = `http://localhost:5000/api/organizations/${orgUuid}/logo`;

  await t.test('extractOrgLogoKeyParts keys by org UUID and version query string', () => {
    assert.deepEqual(extractOrgLogoKeyParts(baseUrl), {
      orgId: orgUuid,
      version: null,
      cacheKey: orgUuid,
    });
    assert.deepEqual(extractOrgLogoKeyParts(`${baseUrl}?v=100-abcd`), {
      orgId: orgUuid,
      version: '100-abcd',
      cacheKey: `${orgUuid}::100-abcd`,
    });
  });

  await t.test('caches confirmed 404 across remounts, expires after TTL, and evicts oldest past maxEntries', async () => {
    let now = 10_000;
    const cache = createMissingLogoCache({ ttlMs: 5000, maxEntries: 2 });
    const inFlight = new Map();
    const fetchCalls = [];

    const fetch404 = async (url, init) => {
      fetchCalls.push({ url, init });
      return { status: 404, ok: false };
    };

    // First fetch hits backend with credentials: 'omit' and no auth headers
    const r1 = await fetchPublicOrgLogo(baseUrl, { fetchImpl: fetch404, cache, inFlightMap: inFlight, nowFn: () => now });
    assert.equal(r1.status, 'missing');
    assert.equal(r1.fromCache, false);
    assert.equal(fetchCalls.length, 1);
    assert.equal(fetchCalls[0].init.credentials, 'omit');
    assert.equal(fetchCalls[0].init.headers, undefined);

    // Remount before TTL hits cache -> zero fetch requests
    now += 2000;
    const r2 = await fetchPublicOrgLogo(baseUrl, { fetchImpl: fetch404, cache, inFlightMap: inFlight, nowFn: () => now });
    assert.equal(r2.status, 'missing');
    assert.equal(r2.fromCache, true);
    assert.equal(fetchCalls.length, 1);

    // After TTL expiration -> fetches again
    now += 4000;
    const r3 = await fetchPublicOrgLogo(baseUrl, { fetchImpl: fetch404, cache, inFlightMap: inFlight, nowFn: () => now });
    assert.equal(r3.fromCache, false);
    assert.equal(fetchCalls.length, 2);

    // Bounded capacity (maxEntries = 2) evicts oldest
    const url2 = 'http://localhost:5000/api/organizations/22222222-2222-4222-8222-222222222222/logo';
    const url3 = 'http://localhost:5000/api/organizations/33333333-3333-4333-8333-333333333333/logo';
    cache.markMissing(url2, now);
    cache.markMissing(url3, now);
    assert.equal(cache.size(now), 2);
    assert.equal(cache.isMissing(baseUrl, now), false);
    assert.equal(cache.isMissing(url2, now), true);
    assert.equal(cache.isMissing(url3, now), true);
  });

  await t.test('429, 500, and network errors are NOT cached as missing logos', async () => {
    const cache = createMissingLogoCache({ ttlMs: 60_000, maxEntries: 10 });
    const inFlight = new Map();
    let mode = '429';
    let calls = 0;

    const flakyFetch = async () => {
      calls += 1;
      if (mode === '429') return { status: 429, ok: false };
      if (mode === '500') return { status: 500, ok: false };
      if (mode === 'network') throw new TypeError('Failed to fetch');
      return {
        status: 200,
        ok: true,
        blob: async () => new Blob([new Uint8Array([1, 2, 3])], { type: 'image/webp' }),
      };
    };

    const r429 = await fetchPublicOrgLogo(baseUrl, { fetchImpl: flakyFetch, cache, inFlightMap: inFlight });
    assert.equal(r429.status, 'error');
    assert.equal(cache.isMissing(baseUrl), false);

    mode = '500';
    const r500 = await fetchPublicOrgLogo(baseUrl, { fetchImpl: flakyFetch, cache, inFlightMap: inFlight });
    assert.equal(r500.status, 'error');
    assert.equal(cache.isMissing(baseUrl), false);

    mode = 'network';
    const rNet = await fetchPublicOrgLogo(baseUrl, { fetchImpl: flakyFetch, cache, inFlightMap: inFlight });
    assert.equal(rNet.status, 'error');
    assert.equal(cache.isMissing(baseUrl), false);

    // Once transient errors clear, next request succeeds
    mode = '200';
    const rOk = await fetchPublicOrgLogo(baseUrl, { fetchImpl: flakyFetch, cache, inFlightMap: inFlight });
    assert.equal(rOk.status, 'ok');
    assert.equal(calls, 4);
  });

  await t.test('coalesces concurrent job-card requests and invalidates cleanly on new version or HR upload', async () => {
    const cache = createMissingLogoCache();
    const inFlight = new Map();
    let networkCount = 0;

    let releaseFetch;
    const gate = new Promise((resolve) => {
      releaseFetch = resolve;
    });

    const slow404 = async () => {
      networkCount += 1;
      await gate;
      return { status: 404, ok: false };
    };

    // 4 concurrent job cards from the same org share 1 network request
    const p = Promise.all([
      fetchPublicOrgLogo(baseUrl, { fetchImpl: slow404, cache, inFlightMap: inFlight }),
      fetchPublicOrgLogo(baseUrl, { fetchImpl: slow404, cache, inFlightMap: inFlight }),
      fetchPublicOrgLogo(baseUrl, { fetchImpl: slow404, cache, inFlightMap: inFlight }),
      fetchPublicOrgLogo(baseUrl, { fetchImpl: slow404, cache, inFlightMap: inFlight }),
    ]);
    releaseFetch();
    const results = await p;
    assert.equal(networkCount, 1);
    assert.ok(results.every((r) => r.status === 'missing'));

    // New version query parameter bypasses old negative cache & clears unversioned entry on 200 OK
    const rNewVer = await fetchPublicOrgLogo(`${baseUrl}?v=200-newver`, {
      fetchImpl: async () => ({
        status: 200,
        ok: true,
        blob: async () => new Blob([new Uint8Array([9, 8, 7])], { type: 'image/webp' }),
      }),
      cache,
      inFlightMap: inFlight,
    });
    assert.equal(rNewVer.status, 'ok');
    assert.equal(cache.isMissing(baseUrl), false);

    // Explicit org cache invalidation clears default singleton cache
    defaultMissingLogoCache.clear();
    defaultMissingLogoCache.markMissing(`${baseUrl}?v=old-1`);
    assert.equal(defaultMissingLogoCache.isMissing(`${baseUrl}?v=old-1`), true);
    invalidateOrganizationLogoMissingCache(orgUuid);
    assert.equal(defaultMissingLogoCache.isMissing(`${baseUrl}?v=old-1`), false);
  });

  await t.test('older in-flight 404 cannot reinsert stale missing state after upload/invalidation', async () => {
    const cache = createMissingLogoCache({ ttlMs: 60_000, maxEntries: 10 });
    const inFlight = new Map();

    let releaseSlow404;
    const gate404 = new Promise((resolve) => {
      releaseSlow404 = resolve;
    });

    const slow404Fetch = async () => {
      await gate404;
      return { status: 404, ok: false };
    };

    // 1. Start slow unversioned fetch (at epoch 0)
    const staleReq = fetchPublicOrgLogo(baseUrl, { fetchImpl: slow404Fetch, cache, inFlightMap: inFlight });

    // 2. While 404 is still in flight, versioned upload/replacement succeeds and invalidates org epoch
    const uploadOk = await fetchPublicOrgLogo(`${baseUrl}?v=300-uploaded`, {
      fetchImpl: async () => ({
        status: 200,
        ok: true,
        blob: async () => new Blob([new Uint8Array([5, 6, 7])], { type: 'image/webp' }),
      }),
      cache,
      inFlightMap: inFlight,
    });
    assert.equal(uploadOk.status, 'ok');

    // 3. Slow 404 finishes late -> must NOT poison cache for baseUrl
    releaseSlow404();
    await staleReq;
    assert.equal(cache.isMissing(baseUrl), false);

    // 4. Subsequent unversioned fetch still goes to network rather than stale cache
    let retried = false;
    const nextRes = await fetchPublicOrgLogo(baseUrl, {
      fetchImpl: async () => {
        retried = true;
        return {
          status: 200,
          ok: true,
          blob: async () => new Blob([new Uint8Array([8, 9])], { type: 'image/webp' }),
        };
      },
      cache,
      inFlightMap: inFlight,
    });
    assert.equal(retried, true);
    assert.equal(nextRes.status, 'ok');
  });

  await t.test('ref-counted subscriber cancellation keeps shared fetch alive until last subscriber aborts', async () => {
    const cache = createMissingLogoCache({ ttlMs: 60_000, maxEntries: 10 });
    const inFlight = new Map();

    let underlyingSignals = [];
    let releaseShared;
    const sharedGate = new Promise((resolve) => {
      releaseShared = resolve;
    });

    const sharedFetch = async (_url, init) => {
      underlyingSignals.push(init.signal);
      await sharedGate;
      return {
        status: 200,
        ok: true,
        blob: async () => new Blob([new Uint8Array([1, 2])], { type: 'image/webp' }),
      };
    };

    // Two concurrent cards share one fetch; aborting Card 1 keeps fetch alive for Card 2
    const c1 = new AbortController();
    const c2 = new AbortController();
    const p1 = fetchPublicOrgLogo(baseUrl, { signal: c1.signal, fetchImpl: sharedFetch, cache, inFlightMap: inFlight });
    const p2 = fetchPublicOrgLogo(baseUrl, { signal: c2.signal, fetchImpl: sharedFetch, cache, inFlightMap: inFlight });

    c1.abort();
    const res1 = await p1;
    assert.equal(res1.status, 'aborted');
    assert.equal(underlyingSignals[0].aborted, false);

    releaseShared();
    const res2 = await p2;
    assert.equal(res2.status, 'ok');

    // Single subscriber aborting cancels underlying fetch immediately
    const c3 = new AbortController();
    let resolveNever;
    const hangingFetch = (_url, init) => {
      underlyingSignals.push(init.signal);
      return new Promise((resolve) => {
        resolveNever = resolve;
      });
    };

    const p3 = fetchPublicOrgLogo(`${baseUrl}?v=single-abort`, {
      signal: c3.signal,
      fetchImpl: hangingFetch,
      cache,
      inFlightMap: inFlight,
    });
    c3.abort();
    const res3 = await p3;
    assert.equal(res3.status, 'aborted');
    assert.equal(underlyingSignals[1].aborted, true);
    assert.equal(inFlight.size, 0);
    resolveNever?.();
  });
});

test('Candidate job discovery, FeaturedJobs, cards, and detail page enforce accessibility, containment, and safe fallbacks', () => {
  const logoSrc = readSrc('components/ui/CompanyLogo.jsx');
  const jobCardSrc = readSrc('components/jobs/JobCard.jsx');
  const featuredSrc = readSrc('components/landing/FeaturedJobs.jsx');
  const candJobsSrc = readSrc('pages/candidate/CandidateJobs.jsx');
  const candDetailSrc = readSrc('pages/candidate/CandidateJobDetail.jsx');
  const hrBrandingSrc = readSrc('components/hr/CompanyBrandingCard.jsx');

  // Duplicate screen-reader prevention during loading & accessible fallback when failed/missing
  assert.match(logoSrc, /aria-hidden=\{isLoading \? 'true' : undefined\}/);
  assert.match(logoSrc, /aria-label=\{isLoading \? undefined : alt \|\| `\$\{displayName\} initials`\}/);
  assert.match(logoSrc, /fetchPublicOrgLogo/);
  assert.match(logoSrc, /isOrganizationLogoKnownMissing/);
  assert.match(logoSrc, /URL\.revokeObjectURL\(createdObjectUrl\)/);
  assert.match(logoSrc, /object-contain/);
  assert.doesNotMatch(logoSrc, /object-cover/);
  assert.match(logoSrc, /onLoad=\{\(\) => setLoadedImgSrc\(imgSrc\)\}/);
  assert.match(logoSrc, /onError=\{\(\) => setFailedImgSrc\(imgSrc\)\}/);
  assert.match(logoSrc, /controller\.abort\(\)/);
  assert.match(logoSrc, /fetchState\.src === resolvedSrc/);
  assert.match(logoSrc, /referrerPolicy="no-referrer"/);
  assert.match(logoSrc, /getInitials/);
  assert.doesNotMatch(logoSrc, /fetchProtectedImageUrl/);

  // JobCard uses CompanyLogo, resolveJobCompanyLogoUrl, and safe companyName fallback
  assert.match(jobCardSrc, /import CompanyLogo from '\.\.\/ui\/CompanyLogo'/);
  assert.match(jobCardSrc, /resolveJobCompanyLogoUrl\(job\)/);
  assert.match(jobCardSrc, /job\?\.company \|\| job\?\.company_name \|\| 'Company'/);
  assert.doesNotMatch(jobCardSrc, /object-cover/);

  // FeaturedJobs uses shared CompanyLogo, resolveJobCompanyLogoUrl, and safe companyName fallback
  assert.match(featuredSrc, /import CompanyLogo from '\.\.\/ui\/CompanyLogo'/);
  assert.match(featuredSrc, /resolveJobCompanyLogoUrl\(job\)/);
  assert.match(featuredSrc, /job\.company \|\| job\.company_name \|\| 'Company'/);
  assert.doesNotMatch(featuredSrc, /object-cover/);

  // Explore Jobs listing maps organization_id / logo fields via resolveJobCompanyLogoUrl
  assert.match(candJobsSrc, /resolveJobCompanyLogoUrl\(j\)/);
  assert.match(candJobsSrc, /<JobCard key=\{job\.id\} job=\{job\} isCandidate=\{true\} \/>/);

  // Candidate Job Detail page renders CompanyLogo cleanly with safe fallback alt text
  assert.match(candDetailSrc, /import CompanyLogo from '\.\.\/\.\.\/components\/ui\/CompanyLogo'/);
  assert.match(candDetailSrc, /resolveJobCompanyLogoUrl\(j\)/);
  assert.match(candDetailSrc, /<CompanyLogo[\s\S]*src=\{job\.companyLogo\}/);
  assert.match(candDetailSrc, /job\.company \|\| 'Company'/);
  assert.doesNotMatch(candDetailSrc, /object-cover/);

  // HR logo changes invalidate missing-logo negative cache
  assert.match(hrBrandingSrc, /invalidateOrganizationLogoMissingCache\(requestOrgId\)/);

  // None of the candidate job views persist signed URLs or storage paths
  for (const src of [logoSrc, jobCardSrc, featuredSrc, candJobsSrc, candDetailSrc]) {
    assert.doesNotMatch(src, /localStorage\.setItem/);
    assert.doesNotMatch(src, /logo_storage_path/);
  }
});
