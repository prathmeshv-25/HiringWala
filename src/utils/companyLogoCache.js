export const DEFAULT_MISSING_LOGO_TTL_MS = 60 * 1000;
export const DEFAULT_MAX_MISSING_LOGO_ENTRIES = 200;

const ORG_LOGO_URL_PARTS_REGEX =
  /\/api\/organizations\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\/logo(?:\?([^#]*))?(?:#.*)?$/i;

/**
 * Parse organization UUID and optional `v` version query parameter from a public org-logo URL.
 *
 * @param {string | null | undefined} url
 * @returns {{ orgId: string, version: string | null, cacheKey: string } | null}
 */
export function extractOrgLogoKeyParts(url) {
  if (!url || typeof url !== 'string') {
    return null;
  }
  const match = url.trim().match(ORG_LOGO_URL_PARTS_REGEX);
  if (!match) {
    return null;
  }
  const orgId = match[1].toLowerCase();
  let version = null;
  if (match[2]) {
    const params = new URLSearchParams(match[2]);
    const rawVersion = params.get('v');
    if (rawVersion && rawVersion.trim()) {
      version = rawVersion.trim();
    }
  }
  const cacheKey = version ? `${orgId}::${version}` : orgId;
  return { orgId, version, cacheKey };
}

/**
 * Creates a bounded, expiring negative cache for confirmed HTTP 404 missing-logo responses,
 * with per-organization invalidation epochs so older in-flight 404s cannot overwrite newer invalidations.
 */
export function createMissingLogoCache({
  ttlMs = DEFAULT_MISSING_LOGO_TTL_MS,
  maxEntries = DEFAULT_MAX_MISSING_LOGO_ENTRIES,
} = {}) {
  const entries = new Map();
  const orgEpochs = new Map();

  function purgeExpired(now) {
    for (const [key, entry] of entries.entries()) {
      if (!entry || entry.expiresAt <= now) {
        entries.delete(key);
      }
    }
  }

  function getEpochForOrg(orgId) {
    if (!orgId) return 0;
    return orgEpochs.get(orgId) || 0;
  }

  function bumpEpochForOrg(orgId) {
    if (!orgId) return;
    const nextEpoch = (orgEpochs.get(orgId) || 0) + 1;
    if (!orgEpochs.has(orgId) && orgEpochs.size >= maxEntries * 2) {
      const oldestOrg = orgEpochs.keys().next().value;
      if (oldestOrg !== undefined) {
        orgEpochs.delete(oldestOrg);
      }
    } else {
      orgEpochs.delete(orgId);
    }
    orgEpochs.set(orgId, nextEpoch);
  }

  return {
    getOrgEpoch(urlOrOrgId) {
      const parts = extractOrgLogoKeyParts(urlOrOrgId);
      const orgId = parts ? parts.orgId : String(urlOrOrgId || '').trim().toLowerCase();
      return getEpochForOrg(orgId);
    },

    isMissing(url, now = Date.now()) {
      const parts = extractOrgLogoKeyParts(url);
      if (!parts) return false;
      const entry = entries.get(parts.cacheKey);
      if (!entry) return false;
      if (entry.expiresAt <= now) {
        entries.delete(parts.cacheKey);
        return false;
      }
      // Refresh recency for bounded LRU eviction
      entries.delete(parts.cacheKey);
      entries.set(parts.cacheKey, entry);
      return true;
    },

    markMissing(url, now = Date.now(), { expectedEpoch } = {}) {
      const parts = extractOrgLogoKeyParts(url);
      if (!parts) return false;
      if (expectedEpoch !== undefined && getEpochForOrg(parts.orgId) !== expectedEpoch) {
        return false;
      }
      purgeExpired(now);
      if (!entries.has(parts.cacheKey) && entries.size >= maxEntries) {
        const oldestKey = entries.keys().next().value;
        if (oldestKey !== undefined) {
          entries.delete(oldestKey);
        }
      }
      entries.set(parts.cacheKey, {
        orgId: parts.orgId,
        version: parts.version,
        expiresAt: now + ttlMs,
      });
      return true;
    },

    invalidateOrg(orgId) {
      if (!orgId || typeof orgId !== 'string') return;
      const normalized = orgId.trim().toLowerCase();
      if (!normalized) return;
      bumpEpochForOrg(normalized);
      for (const [key, entry] of entries.entries()) {
        if (entry?.orgId === normalized) {
          entries.delete(key);
        }
      }
    },

    size(now = Date.now()) {
      purgeExpired(now);
      return entries.size;
    },

    clear() {
      entries.clear();
      orgEpochs.clear();
    },
  };
}

export const defaultMissingLogoCache = createMissingLogoCache();
const _inFlightLogoRequests = new Map();

export function isOrganizationLogoKnownMissing(url, now = Date.now()) {
  return defaultMissingLogoCache.isMissing(url, now);
}

export function invalidateOrganizationLogoMissingCache(orgId, inFlightMap = _inFlightLogoRequests) {
  defaultMissingLogoCache.invalidateOrg(orgId);
  if (!orgId || typeof orgId !== 'string') return;
  const normalized = orgId.trim().toLowerCase();
  for (const [reqUrl, entry] of inFlightMap.entries()) {
    const parts = extractOrgLogoKeyParts(reqUrl);
    if (parts?.orgId === normalized) {
      entry?.controller?.abort();
      inFlightMap.delete(reqUrl);
    }
  }
}

function awaitWithSubscriberSignal(sharedPromise, signal, onSubscriberAbort) {
  if (!signal) {
    return sharedPromise;
  }
  if (signal.aborted) {
    onSubscriberAbort?.();
    return Promise.resolve({ status: 'aborted', fromCache: false });
  }
  return new Promise((resolve) => {
    const onAbort = () => {
      onSubscriberAbort?.();
      resolve({ status: 'aborted', fromCache: false });
    };
    signal.addEventListener('abort', onAbort, { once: true });
    sharedPromise.then(
      (val) => {
        signal.removeEventListener('abort', onAbort);
        resolve(val);
      },
      () => {
        signal.removeEventListener('abort', onAbort);
        resolve({ status: 'error', fromCache: false });
      }
    );
  });
}

/**
 * Fetches a public organization logo endpoint without attaching authentication credentials,
 * coalescing concurrent identical requests across cards, cancelling only when all subscribers
 * abort, and caching ONLY confirmed HTTP 404 responses (protected by per-org invalidation epochs).
 */
export async function fetchPublicOrgLogo(
  url,
  {
    signal,
    fetchImpl = typeof fetch === 'function' ? fetch : null,
    cache = defaultMissingLogoCache,
    inFlightMap = _inFlightLogoRequests,
    nowFn = Date.now,
  } = {}
) {
  if (!url || typeof url !== 'string') {
    return { status: 'missing', fromCache: false };
  }
  if (signal?.aborted) {
    return { status: 'aborted', fromCache: false };
  }

  if (cache.isMissing(url, nowFn())) {
    return { status: 'missing', fromCache: true };
  }

  if (!fetchImpl) {
    return { status: 'error', fromCache: false };
  }

  let inFlightEntry = inFlightMap.get(url);
  if (!inFlightEntry) {
    const controller = new AbortController();
    const subscriberIdPrefix = { count: 0 };
    const activeSubscribers = new Set();
    const startEpoch = cache.getOrgEpoch(url);

    const promise = (async () => {
      try {
        const res = await fetchImpl(url, {
          method: 'GET',
          credentials: 'omit',
          signal: controller.signal,
        });

        if (res.status === 404) {
          cache.markMissing(url, nowFn(), { expectedEpoch: startEpoch });
          return { status: 'missing', fromCache: false, httpStatus: 404 };
        }

        if (!res.ok) {
          return { status: 'error', fromCache: false, httpStatus: res.status };
        }

        const blob = await res.blob();
        if (!blob || blob.size === 0) {
          return { status: 'error', fromCache: false, httpStatus: res.status };
        }

        const parts = extractOrgLogoKeyParts(url);
        if (parts?.orgId && cache.getOrgEpoch(parts.orgId) === startEpoch) {
          cache.invalidateOrg(parts.orgId);
        }
        return { status: 'ok', fromCache: false, blob };
      } catch (err) {
        if (err?.name === 'AbortError' || controller.signal.aborted) {
          return { status: 'aborted', fromCache: false };
        }
        return { status: 'error', fromCache: false };
      } finally {
        inFlightEntry.settled = true;
        if (inFlightMap.get(url) === inFlightEntry) {
          inFlightMap.delete(url);
        }
      }
    })();

    inFlightEntry = { controller, activeSubscribers, subscriberIdPrefix, settled: false, promise };
    inFlightMap.set(url, inFlightEntry);
  }

  const subToken = ++inFlightEntry.subscriberIdPrefix.count;
  inFlightEntry.activeSubscribers.add(subToken);

  const handleSubscriberAbort = () => {
    if (inFlightEntry.settled) return;
    inFlightEntry.activeSubscribers.delete(subToken);
    if (inFlightEntry.activeSubscribers.size === 0) {
      inFlightEntry.controller.abort();
      if (inFlightMap.get(url) === inFlightEntry) {
        inFlightMap.delete(url);
      }
    }
  };

  return awaitWithSubscriberSignal(inFlightEntry.promise, signal, handleSubscriberAbort);
}
