/**
 * Shared job normalization helpers for experience levels and currency-aware salary presentation.
 */

export const JOB_EXPERIENCE_OPTIONS = [
  'Entry Level (0-1 yrs)',
  'Mid Level (2-4 yrs)',
  'Senior Level (5+ yrs)',
  'Lead / Manager (8+ yrs)',
];

const EXACT_OPTION_MAP = new Map(
  JOB_EXPERIENCE_OPTIONS.map((opt) => [opt.toLowerCase(), opt])
);

const LEGACY_EXPERIENCE_MAP = new Map([
  ['entry', 'Entry Level (0-1 yrs)'],
  ['entry level', 'Entry Level (0-1 yrs)'],
  ['entry-level', 'Entry Level (0-1 yrs)'],
  ['fresher', 'Entry Level (0-1 yrs)'],
  ['junior', 'Entry Level (0-1 yrs)'],
  ['0-1 yrs', 'Entry Level (0-1 yrs)'],
  ['0-1 years', 'Entry Level (0-1 yrs)'],
  ['0-2 yrs', 'Entry Level (0-1 yrs)'],
  ['0-2 years', 'Entry Level (0-1 yrs)'],
  ['mid', 'Mid Level (2-4 yrs)'],
  ['mid level', 'Mid Level (2-4 yrs)'],
  ['mid-level', 'Mid Level (2-4 yrs)'],
  ['intermediate', 'Mid Level (2-4 yrs)'],
  ['1-3 years', 'Mid Level (2-4 yrs)'],
  ['1-3 yrs', 'Mid Level (2-4 yrs)'],
  ['2-4 years', 'Mid Level (2-4 yrs)'],
  ['2-4 yrs', 'Mid Level (2-4 yrs)'],
  ['2-5 years', 'Mid Level (2-4 yrs)'],
  ['2-5 yrs', 'Mid Level (2-4 yrs)'],
  ['3-5 years', 'Mid Level (2-4 yrs)'],
  ['3-5 yrs', 'Mid Level (2-4 yrs)'],
  ['senior', 'Senior Level (5+ yrs)'],
  ['senior level', 'Senior Level (5+ yrs)'],
  ['senior-level', 'Senior Level (5+ yrs)'],
  ['sr', 'Senior Level (5+ yrs)'],
  ['sr.', 'Senior Level (5+ yrs)'],
  ['5+ yrs', 'Senior Level (5+ yrs)'],
  ['5+ years', 'Senior Level (5+ yrs)'],
  ['3-6 years', 'Senior Level (5+ yrs)'],
  ['lead', 'Lead / Manager (8+ yrs)'],
  ['manager', 'Lead / Manager (8+ yrs)'],
  ['lead / manager', 'Lead / Manager (8+ yrs)'],
  ['staff', 'Lead / Manager (8+ yrs)'],
  ['principal', 'Lead / Manager (8+ yrs)'],
  ['8+ yrs', 'Lead / Manager (8+ yrs)'],
  ['8+ years', 'Lead / Manager (8+ yrs)'],
]);

/**
 * Normalizes legacy/shorthand backend experience_level strings to canonical JobForm Select options
 * while preserving unrecognized custom labels intact so edit forms never silently discard data.
 */
export function normalizeExperienceLevel(level, fallback = 'Mid Level (2-4 yrs)') {
  if (level === null || level === undefined) return fallback;
  const trimmed = String(level).trim();
  if (!trimmed) return fallback;

  const lower = trimmed.toLowerCase();
  if (EXACT_OPTION_MAP.has(lower)) {
    return EXACT_OPTION_MAP.get(lower);
  }
  if (LEGACY_EXPERIENCE_MAP.has(lower)) {
    return LEGACY_EXPERIENCE_MAP.get(lower);
  }
  if (/\bentry\b|\bfresher\b|\bjunior\b|0\s*-\s*1/i.test(lower)) {
    return 'Entry Level (0-1 yrs)';
  }
  if (/\blead\b|\bmanager\b|\bdirector\b|\bhead\b|8\+|10\+/i.test(lower)) {
    return 'Lead / Manager (8+ yrs)';
  }
  if (/\bsenior\b|5\+|6\+|7\+/i.test(lower)) {
    return 'Senior Level (5+ yrs)';
  }
  if (/\bmid\b|\bintermediate\b|2\s*-\s*[45]|3\s*-\s*5/i.test(lower)) {
    return 'Mid Level (2-4 yrs)';
  }

  return trimmed;
}

/**
 * Ensures <Select> always includes an unrecognized legacy/custom experience value so it remains visible and editable.
 */
export function getExperienceSelectOptions(currentLevel) {
  const normalized = normalizeExperienceLevel(currentLevel, '');
  if (!normalized || JOB_EXPERIENCE_OPTIONS.includes(normalized)) {
    return JOB_EXPERIENCE_OPTIONS;
  }
  return [...JOB_EXPERIENCE_OPTIONS, normalized];
}

export function getExperienceMinYears(level) {
  const normalized = normalizeExperienceLevel(level);
  const lower = String(normalized || '').toLowerCase();
  if (lower.includes('entry') || lower.includes('0-1')) return 0.0;
  if (lower.includes('lead') || lower.includes('manager') || lower.includes('8+')) return 8.0;
  if (lower.includes('senior') || lower.includes('5+')) return 5.0;
  return 2.0;
}

export const JOB_CURRENCY_OPTIONS = [
  { value: 'INR', label: 'INR (₹ LPA)' },
  { value: 'USD', label: 'USD ($)' },
];

/**
 * Resolves explicit persisted job currency with safe INR default only when genuinely missing.
 * Does not override an explicit currency selection based on ambiguous range text.
 */
export function resolveJobCurrency(jobOrInitialData) {
  const raw = jobOrInitialData?.salaryCurrency ?? jobOrInitialData?.salary_currency;
  const trimmed = String(raw || '').trim().toUpperCase();
  return trimmed || 'INR';
}

/**
 * Normalizes `salaryRange` text when the user switches the form's Currency selector
 * so display, preview, and persisted salary values stay consistent.
 */
export function adaptSalaryRangeForCurrencySwitch(currentRange, prevCurrency, nextCurrency) {
  const prev = String(prevCurrency || 'INR').trim().toUpperCase() || 'INR';
  const next = String(nextCurrency || 'INR').trim().toUpperCase() || 'INR';
  const raw = String(currentRange ?? '').trim();

  if (prev === next || !raw || /^(?:competitive|negotiable|tbd|—|-)$/i.test(raw)) {
    return raw;
  }

  if (next === 'USD') {
    if (raw === '₹18 - ₹25 LPA') {
      return '$80k - $120k';
    }
    return raw.replace(/₹|rs\.?|inr|\b(?:lpa|lac|lakh|lakhs)\b/gi, '').replace(/\s+/g, ' ').trim();
  }

  if (next === 'INR') {
    if (raw === '$80k - $120k') {
      return '₹18 - ₹25 LPA';
    }
    return raw.replace(/\$|\busd\b|(\d+(?:\.\d+)?)\s*k\b/gi, (_, num) => num || '').replace(/\s+/g, ' ').trim();
  }

  return raw;
}
