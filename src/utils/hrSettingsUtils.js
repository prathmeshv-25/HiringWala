/**
 * Shared accessible tablist navigation and non-null workspace settings normalization
 * for HRSettings.jsx.
 */

export const HR_SETTINGS_TABS = ['pipeline', 'workspace', 'team', 'notifications', 'security'];

export function getSettingsTabDomIds(tabId) {
  return {
    tabDomId: `hr-settings-tab-${tabId}`,
    panelDomId: `hr-settings-panel-${tabId}`,
  };
}

export function getNextSettingsTabOnKeyDown(currentTab, key) {
  const idx = HR_SETTINGS_TABS.indexOf(currentTab);
  const currentIdx = idx >= 0 ? idx : 0;

  if (key === 'ArrowRight') {
    return HR_SETTINGS_TABS[(currentIdx + 1) % HR_SETTINGS_TABS.length];
  }
  if (key === 'ArrowLeft') {
    return HR_SETTINGS_TABS[(currentIdx - 1 + HR_SETTINGS_TABS.length) % HR_SETTINGS_TABS.length];
  }
  if (key === 'Home') {
    return HR_SETTINGS_TABS[0];
  }
  if (key === 'End') {
    return HR_SETTINGS_TABS[HR_SETTINGS_TABS.length - 1];
  }
  return null;
}

export function buildDefaultWorkspaceSettings(user) {
  return {
    workspaceName: String(user?.companyName || 'Recruitment Workspace'),
    companyWebsite: '',
    industry: 'Software & Technology',
    timezone: 'Asia/Kolkata (IST)',
    currency: 'INR (₹)',
    skillWeight: 40,
    resumeWeight: 30,
    interviewWeight: 30,
    shortlistCutoff: 70,
    autoAcknowledge: true,
    emailNotifications: true,
    offerAlerts: true,
    weeklyDigest: false,
    twoFactorRequired: false,
    dataRetentionDays: '180',
    aiEngineStatus: 'Active — AI Screening & Semantic Matching Engine',
    databaseStatus: 'Operational — Multi-Tenant Architecture',
  };
}

const NUMERIC_KEYS = new Set([
  'skillWeight',
  'resumeWeight',
  'interviewWeight',
  'shortlistCutoff',
]);

const BOOLEAN_KEYS = new Set([
  'autoAcknowledge',
  'emailNotifications',
  'offerAlerts',
  'weeklyDigest',
  'twoFactorRequired',
]);

const STRING_KEYS = new Set([
  'workspaceName',
  'companyWebsite',
  'industry',
  'plan',
  'timezone',
  'currency',
  'dataRetentionDays',
  'aiEngineStatus',
  'databaseStatus',
]);

/**
 * Merges API or cached workspace settings onto defaults while coercing nullish
 * string fields to '' (or default labels) so controlled inputs never receive null.
 */
export function normalizeWorkspaceSettings(rawData, fallbackDefaults) {
  const base = { ...(fallbackDefaults || buildDefaultWorkspaceSettings(null)) };
  if (!rawData || typeof rawData !== 'object') {
    return base;
  }

  for (const [key, rawVal] of Object.entries(rawData)) {
    if (NUMERIC_KEYS.has(key)) {
      const n = Number(rawVal);
      if (rawVal !== null && rawVal !== undefined && rawVal !== '' && Number.isFinite(n)) {
        base[key] = n;
      }
    } else if (BOOLEAN_KEYS.has(key)) {
      if (rawVal !== null && rawVal !== undefined) {
        base[key] = Boolean(rawVal);
      }
    } else if (STRING_KEYS.has(key)) {
      if (key === 'companyWebsite') {
        base[key] = rawVal === null || rawVal === undefined ? '' : String(rawVal);
      } else {
        base[key] =
          rawVal === null || rawVal === undefined
            ? String(base[key] ?? '')
            : String(rawVal);
      }
    } else if (rawVal === null || rawVal === undefined) {
      if (typeof base[key] === 'string' || !(key in base)) {
        base[key] = '';
      }
    } else {
      base[key] = rawVal;
    }
  }

  // Ensure every string setting remains strictly non-null
  for (const strKey of STRING_KEYS) {
    if (base[strKey] === null || base[strKey] === undefined) {
      base[strKey] = '';
    }
  }

  return base;
}

/**
 * Resolves effective workspace settings when `user` metadata hydrates asynchronously
 * after mount, without overwriting server-loaded values or user-edited fields.
 */
export function resolveWorkspaceSettingsForDisplay(
  settings,
  user,
  { hasServerSettings = false, dirtyFields = new Set() } = {}
) {
  const base = normalizeWorkspaceSettings(settings, buildDefaultWorkspaceSettings(null));
  const dirtySet = dirtyFields instanceof Set ? dirtyFields : new Set(dirtyFields || []);

  if (!user || hasServerSettings || dirtySet.has('workspaceName')) {
    return base;
  }

  const asyncCompanyName = String(user.companyName || user.company_name || '').trim();
  if (asyncCompanyName && (!base.workspaceName || base.workspaceName === 'Recruitment Workspace')) {
    return {
      ...base,
      workspaceName: asyncCompanyName,
    };
  }

  return base;
}

/**
 * Computes the Set of setting keys whose effective values differ from the
 * saved server snapshot, removing keys when reverted back to saved values.
 */
export function computeDirtySettingsFields(currentSettings, savedSnapshot, candidateKeys) {
  const dirty = new Set();
  if (!currentSettings || !savedSnapshot) return dirty;
  const keys = Array.isArray(candidateKeys) && candidateKeys.length > 0
    ? candidateKeys
    : Array.from(new Set([...Object.keys(savedSnapshot), ...Object.keys(currentSettings)]));

  for (const key of keys) {
    if (key === 'aiEngineStatus' || key === 'databaseStatus') continue;
    if (currentSettings[key] !== savedSnapshot[key]) {
      dirty.add(key);
    }
  }
  return dirty;
}

export function updateDirtyFieldsForEdit(prevDirtyFields, field, nextValue, savedSnapshot) {
  const nextDirty = new Set(prevDirtyFields instanceof Set ? prevDirtyFields : []);
  if (savedSnapshot && field in savedSnapshot) {
    if (nextValue === savedSnapshot[field]) {
      nextDirty.delete(field);
    } else {
      nextDirty.add(field);
    }
  } else {
    nextDirty.add(field);
  }
  return nextDirty;
}
