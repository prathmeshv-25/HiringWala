/**
 * Generate a unique ID with prefix
 */
export function generateId(prefix = 'id') {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
}

/**
 * Format date to readable string
 */
export function formatDate(dateString) {
  if (!dateString) return '—';
  const date = new Date(dateString);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleDateString('en-IN', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}

/**
 * Format date with localized time & timezone when full ISO timestamp is passed
 */
export function formatDateTime(dateString, timeString) {
  if (!dateString) return '—';
  const formatted = formatDate(dateString);
  if (formatted === '—') return '—';
  if (timeString) return `${formatted}, ${timeString}`;
  const date = new Date(dateString);
  const rawStr = String(dateString);
  if (rawStr.includes('T') || rawStr.includes(':')) {
    const time = date.toLocaleTimeString('en-IN', {
      hour: 'numeric',
      minute: '2-digit',
      timeZoneName: 'short',
    });
    return `${formatted}, ${time}`;
  }
  return formatted;
}

/**
 * Relative time from now
 */
export function timeAgo(dateString) {
  if (!dateString) return '';
  const now = new Date();
  const date = new Date(dateString);
  if (Number.isNaN(date.getTime())) return '';
  const diffMs = now - date;
  const diffMins = Math.floor(diffMs / 60000);
  const diffHours = Math.floor(diffMs / 3600000);
  const diffDays = Math.floor(diffMs / 86400000);

  if (diffMins < 1) return 'Just now';
  if (diffMins < 60) return `${diffMins}m ago`;
  if (diffHours < 24) return `${diffHours}h ago`;
  if (diffDays < 7) return `${diffDays}d ago`;
  if (diffDays < 30) return `${Math.floor(diffDays / 7)}w ago`;
  return formatDate(dateString);
}

/**
 * Format USD amounts cleanly (e.g. 90000 -> "$90k", 120500 -> "$120,500")
 */
function formatUsdValue(num, { compact = true } = {}) {
  const n = Number(num);
  if (!Number.isFinite(n) || n <= 0) return null;
  if (compact && n >= 1000 && n % 1000 === 0) {
    return `$${Math.round(n / 1000)}k`;
  }
  return `$${Math.round(n).toLocaleString('en-US')}`;
}

/**
 * Parse any salary input (number or string representation) into Lakhs (float)
 */
export function toLakhs(val) {
  if (val === null || val === undefined || val === '') return null;
  if (typeof val === 'number') {
    if (isNaN(val) || val <= 0) return null;
    return val >= 1000 ? val / 100000 : val;
  }
  const str = String(val).trim();
  if (!str) return null;

  // Match expressions like "12 LPA", "12.5 LPA", "12L", "₹12"
  const lpaMatch = str.match(/([\d.]+)\s*(?:LPA|L\b)/i);
  if (lpaMatch) {
    const n = parseFloat(lpaMatch[1]);
    return isNaN(n) ? null : n;
  }

  // Remove commas, currency symbols, and extract first numeric sequence
  const cleanStr = str.replace(/,/g, '');
  const numMatch = cleanStr.match(/([\d.]+)/);
  if (!numMatch) return null;
  const num = parseFloat(numMatch[1]);
  if (isNaN(num) || num <= 0) return null;
  return num >= 1000 ? num / 100000 : num;
}

function formatLakhsNumber(val) {
  const rounded = Math.round(val * 100) / 100;
  return String(rounded);
}

/**
 * Format salary for display respecting INR LPA vs USD/rate strings
 * Examples:
 *   1000000 -> "₹10 LPA"
 *   "12,00,000" -> "₹12 LPA"
 *   "$120,000" -> "$120,000"
 *   (120000, 'USD') -> "$120,000"
 */
export function formatSalary(amount, currency = 'INR') {
  if (amount === null || amount === undefined || amount === '') return '—';

  if (typeof amount === 'string') {
    const trimmed = amount.trim();
    if (!trimmed) return '—';
    // Preserve explicit hourly/monthly or custom USD strings directly
    if (/^\$|usd/i.test(trimmed)) {
      const cleaned = Number(trimmed.replace(/[^0-9.]/g, ''));
      if (Number.isFinite(cleaned) && cleaned > 0 && !/\/(?:hr|hour|mo|month|yr|year|wk|week)/i.test(trimmed)) {
        return formatUsdValue(cleaned, { compact: false });
      }
      return trimmed;
    }
    if (/\/(?:hr|hour|mo|month|day|wk|week)/i.test(trimmed)) {
      return trimmed;
    }
    if (/^₹?\s*[\d.]+\s*(?:LPA|L)\s*$/i.test(trimmed)) {
      return trimmed.startsWith('₹') ? trimmed : `₹${trimmed}`;
    }
  }

  if (String(currency).toUpperCase() === 'USD') {
    const num = Number(String(amount).replace(/[^0-9.]/g, ''));
    return formatUsdValue(num, { compact: false }) || String(amount);
  }

  const lakhs = toLakhs(amount);
  if (lakhs !== null) {
    const formatted = formatLakhsNumber(lakhs);
    if (String(currency).toUpperCase() === 'INR') {
      return `₹${formatted} LPA`;
    }
    return `${currency} ${formatted}L`;
  }

  return String(amount);
}

/**
 * Format salary range using LPA (INR) or compact currency (USD)
 */
export function formatSalaryRange(min, max, currency = 'INR') {
  const curr = String(currency || 'INR').toUpperCase();
  const strHasUsd = [min, max].some((v) => typeof v === 'string' && (/\$|usd/i.test(v)));

  if (curr === 'USD' || strHasUsd) {
    const parseRawUsd = (v) => {
      if (v === null || v === undefined || v === '') return null;
      const n = Number(String(v).replace(/[^0-9.]/g, ''));
      if (!Number.isFinite(n) || n <= 0) return null;
      return n < 1000 ? n * 1000 : n;
    };
    const minUsd = parseRawUsd(min);
    const maxUsd = parseRawUsd(max);
    if (minUsd !== null && maxUsd !== null) {
      if (minUsd === maxUsd) return formatUsdValue(minUsd, { compact: true });
      return `${formatUsdValue(minUsd, { compact: true })} - ${formatUsdValue(maxUsd, { compact: true })}`;
    }
    if (minUsd !== null) return formatUsdValue(minUsd, { compact: true });
    if (maxUsd !== null) return `Up to ${formatUsdValue(maxUsd, { compact: true })}`;
  }

  const minLakhs = toLakhs(min);
  const maxLakhs = toLakhs(max);

  const fmt = (val) => formatLakhsNumber(val);

  if (minLakhs !== null && maxLakhs !== null) {
    if (minLakhs === maxLakhs) {
      return curr === 'INR' ? `₹${fmt(minLakhs)} LPA` : `${curr} ${fmt(minLakhs)}`;
    }
    return curr === 'INR'
      ? `₹${fmt(minLakhs)} - ₹${fmt(maxLakhs)} LPA`
      : `${curr} ${fmt(minLakhs)} - ${fmt(maxLakhs)}`;
  }

  if (minLakhs !== null) {
    return curr === 'INR' ? `₹${fmt(minLakhs)} LPA` : `${curr} ${fmt(minLakhs)}`;
  }

  if (maxLakhs !== null) {
    return curr === 'INR' ? `Up to ₹${fmt(maxLakhs)} LPA` : `Up to ${curr} ${fmt(maxLakhs)}`;
  }

  if (typeof min === 'string' && min.trim()) return min.trim();
  if (typeof max === 'string' && max.trim()) return max.trim();

  return 'Competitive';
}

/**
 * Parse any salary input (string or numeric) into { salaryMin, salaryMax } in Rupees
 * Handles:
 *   "₹18 - ₹25 LPA"      -> { salaryMin: 1800000, salaryMax: 2500000 }
 *   "18 - 25 LPA"        -> { salaryMin: 1800000, salaryMax: 2500000 }
 *   "18 - 25"            -> { salaryMin: 1800000, salaryMax: 2500000 }
 *   "18 to 25"           -> { salaryMin: 1800000, salaryMax: 2500000 }
 *   "12 LPA"             -> { salaryMin: 1200000, salaryMax: 1200000 }
 *   "1800000 - 2500000"  -> { salaryMin: 1800000, salaryMax: 2500000 }
 *   "Up to 20 LPA"       -> { salaryMin: null, salaryMax: 2000000 }
 *   "Competitive"        -> { salaryMin: null, salaryMax: null }
 *   (18, 25)             -> { salaryMin: 1800000, salaryMax: 2500000 }
 */
export function parseSalaryRange(minOrRange, possibleMax) {
  if (possibleMax !== undefined && possibleMax !== null) {
    const minParsed = parseSalaryRange(minOrRange);
    const maxParsed = parseSalaryRange(possibleMax);
    return {
      salaryMin: minParsed.salaryMin ?? minParsed.salaryMax,
      salaryMax: maxParsed.salaryMax ?? maxParsed.salaryMin,
    };
  }

  if (minOrRange === null || minOrRange === undefined) {
    return { salaryMin: null, salaryMax: null };
  }

  if (typeof minOrRange === 'number') {
    if (isNaN(minOrRange) || minOrRange <= 0) return { salaryMin: null, salaryMax: null };
    const rupees = minOrRange < 1000 ? Math.round(minOrRange * 100000) : minOrRange;
    return { salaryMin: rupees, salaryMax: rupees };
  }

  if (typeof minOrRange !== 'string') {
    return { salaryMin: null, salaryMax: null };
  }

  const str = minOrRange.trim();
  if (!str || /^competitive$/i.test(str) || /^negotiable$/i.test(str) || str === '—') {
    return { salaryMin: null, salaryMax: null };
  }

  // Handle "Up to X" or "max X"
  const upToMatch = str.match(/(?:up\s*to|max(?:imum)?)\s*₹?\s*([\d.]+)\s*(?:lpa|l|lac|lakh)?/i);
  if (upToMatch) {
    const num = parseFloat(upToMatch[1]);
    if (!isNaN(num) && num > 0) {
      const maxVal = num < 1000 ? Math.round(num * 100000) : num;
      return { salaryMin: null, salaryMax: maxVal };
    }
  }

  // Clean currency symbols and commas
  const clean = str.replace(/₹|rs\.?|\$|,/gi, '');

  // Extract all numbers
  const matches = clean.match(/(\d+(?:\.\d+)?)/g);
  if (!matches || matches.length === 0) {
    return { salaryMin: null, salaryMax: null };
  }

  const nums = matches.map((m) => parseFloat(m)).filter((n) => !isNaN(n) && n > 0);
  if (nums.length === 0) {
    return { salaryMin: null, salaryMax: null };
  }

  if (nums.length === 1) {
    const num = nums[0];
    const rupees = num < 1000 ? Math.round(num * 100000) : num;
    return { salaryMin: rupees, salaryMax: rupees };
  }

  let min = nums[0];
  let max = nums[1];
  if (min > max) {
    [min, max] = [max, min];
  }

  const minRupees = min < 1000 ? Math.round(min * 100000) : min;
  const maxRupees = max < 1000 ? Math.round(max * 100000) : max;

  return { salaryMin: minRupees, salaryMax: maxRupees };
}

const NEGATIVE_SALARY_RE =
  /(?:^\s*(?:up\s*to|max(?:imum)?|₹|\$|rs\.?)?\s*-\s*\d)|(?:(?:to|-|,)\s*(?:₹|\$|rs\.?)?\s*-\s*\d)/i;

/**
 * Validates and parses salary input strictly against the chosen currency (`INR` or `USD`),
 * rejecting negative numbers, inverted ranges, conflicting currency markers, and malformed text.
 */
export function validateAndParseSalaryInput(input, currency = 'INR', { strictCurrency = true } = {}) {
  const curr = String(currency || 'INR').trim().toUpperCase() || 'INR';
  if (input === null || input === undefined) {
    return { valid: true, error: '', salaryMin: null, salaryMax: null };
  }

  const str = String(input).trim();
  if (!str || /^(?:competitive|negotiable|tbd|not disclosed|—|-)$/i.test(str)) {
    return { valid: true, error: '', salaryMin: null, salaryMax: null };
  }

  if (NEGATIVE_SALARY_RE.test(str)) {
    return {
      valid: false,
      error: 'Salary values cannot be negative.',
      salaryMin: null,
      salaryMax: null,
    };
  }

  const hasUsdMarker = /\$|\busd\b/i.test(str);
  const hasInrMarker = /₹|\brs\.?\b|\blpa\b|\blac\b|\blakh\b/i.test(str);

  let effectiveCurrency = curr;
  if (strictCurrency) {
    if (curr === 'INR' && hasUsdMarker) {
      return {
        valid: false,
        error: 'USD symbols were entered while Currency is set to INR. Switch Currency to USD or enter LPA values.',
        salaryMin: null,
        salaryMax: null,
      };
    }
    if (curr === 'USD' && hasInrMarker) {
      return {
        valid: false,
        error: 'INR units (₹/LPA) were entered while Currency is set to USD. Switch Currency to INR or enter USD values.',
        salaryMin: null,
        salaryMax: null,
      };
    }
  } else if (hasUsdMarker && !hasInrMarker) {
    effectiveCurrency = 'USD';
  } else if (hasInrMarker && !hasUsdMarker) {
    effectiveCurrency = 'INR';
  }

  if (effectiveCurrency === 'USD') {
    const normalizeUsdToken = (numStr, hasKSuffix) => {
      const num = parseFloat(numStr);
      if (!Number.isFinite(num) || num <= 0) return null;
      if (hasKSuffix) return Math.round(num * 1000);
      return num < 1000 ? Math.round(num * 1000) : Math.round(num);
    };

    const upToMatch = str.match(/^(?:up\s*to|max(?:imum)?)\s*\$?\s*([\d,.]+)\s*(k)?(?:\s*usd)?$/i);
    if (upToMatch) {
      const val = normalizeUsdToken(upToMatch[1].replace(/,/g, ''), Boolean(upToMatch[2]));
      if (val === null) {
        return { valid: false, error: 'Enter a positive USD salary amount.', salaryMin: null, salaryMax: null };
      }
      return { valid: true, error: '', salaryMin: null, salaryMax: val };
    }

    const cleanUsd = str.replace(/\$|usd|,/gi, '');
    const leftoverUsd = cleanUsd
      .replace(/\d+(?:\.\d+)?\s*k?/gi, '')
      .replace(/\b(?:to|up|max|maximum|per|year|yr|pa)\b/gi, '')
      .replace(/[\s\-–—/]+/g, '');
    if (leftoverUsd.length > 0) {
      return {
        valid: false,
        error: 'Enter a valid USD salary range (e.g. "$80k - $120k" or "$95,000").',
        salaryMin: null,
        salaryMax: null,
      };
    }

    const matches = Array.from(cleanUsd.matchAll(/(\d+(?:\.\d+)?)\s*(k)?/gi));
    const values = matches
      .map((m) => normalizeUsdToken(m[1], Boolean(m[2])))
      .filter((v) => v !== null);

    if (values.length === 0) {
      return {
        valid: false,
        error: 'Enter a positive USD salary amount or "Competitive".',
        salaryMin: null,
        salaryMax: null,
      };
    }
    if (values.length === 1) {
      return { valid: true, error: '', salaryMin: values[0], salaryMax: values[0] };
    }
    const minVal = values[0];
    const maxVal = values[1];
    if (minVal > maxVal) {
      return {
        valid: false,
        error: 'Minimum salary cannot exceed maximum salary.',
        salaryMin: null,
        salaryMax: null,
      };
    }
    return { valid: true, error: '', salaryMin: minVal, salaryMax: maxVal };
  }

  // INR parsing with exact precision (e.g. 12.25 LPA -> 1225000)
  const upToInr = str.match(/^(?:up\s*to|max(?:imum)?)\s*₹?\s*([\d,.]+)\s*(?:lpa|l|lac|lakh)?$/i);
  if (upToInr) {
    const num = parseFloat(upToInr[1].replace(/,/g, ''));
    if (!Number.isFinite(num) || num <= 0) {
      return { valid: false, error: 'Enter a positive INR salary amount.', salaryMin: null, salaryMax: null };
    }
    const maxVal = num < 1000 ? Math.round(num * 100000) : Math.round(num);
    return { valid: true, error: '', salaryMin: null, salaryMax: maxVal };
  }

  const cleanInr = str.replace(/₹|rs\.?|inr|,/gi, '');
  const leftoverInr = cleanInr
    .replace(/\d+(?:\.\d+)?/g, '')
    .replace(/\b(?:lpa|lac|lakh|lakhs|l|pa|to|up|max|maximum|per|annum)\b/gi, '')
    .replace(/[\s\-–—/]+/g, '');
  if (leftoverInr.length > 0) {
    return {
      valid: false,
      error: 'Enter a valid INR LPA range (e.g. "12.25 - 18.5 LPA") or "Competitive".',
      salaryMin: null,
      salaryMax: null,
    };
  }

  const matches = cleanInr.match(/(\d+(?:\.\d+)?)/g);
  const nums = (matches || []).map((m) => parseFloat(m)).filter((n) => Number.isFinite(n) && n > 0);
  if (nums.length === 0) {
    return {
      valid: false,
      error: 'Enter a positive INR salary amount or "Competitive".',
      salaryMin: null,
      salaryMax: null,
    };
  }

  const toRupees = (n) => (n < 1000 ? Math.round(n * 100000) : Math.round(n));
  if (nums.length === 1) {
    const val = toRupees(nums[0]);
    return { valid: true, error: '', salaryMin: val, salaryMax: val };
  }
  const minRupees = toRupees(nums[0]);
  const maxRupees = toRupees(nums[1]);
  if (minRupees > maxRupees) {
    return {
      valid: false,
      error: 'Minimum salary cannot exceed maximum salary.',
      salaryMin: null,
      salaryMax: null,
    };
  }
  return { valid: true, error: '', salaryMin: minRupees, salaryMax: maxRupees };
}

/**
 * Currency-aware salary parser that handles USD strings (e.g. "$80k - $120k", "$95,000", "80k - 120k")
 * and INR precision strings (e.g. "12.25 LPA") without unintended rounding or factor confusion.
 */
export function parseSalaryForCurrency(input, currency = 'INR', options = {}) {
  const { valid, salaryMin, salaryMax } = validateAndParseSalaryInput(input, currency, {
    strictCurrency: options.strictCurrency ?? false,
  });
  return valid ? { salaryMin, salaryMax } : { salaryMin: null, salaryMax: null };
}

/**
 * Capitalize first letter
 */
export function capitalize(str) {
  if (!str) return '';
  return str.charAt(0).toUpperCase() + str.slice(1);
}

/**
 * Truncate text
 */
export function truncate(str, length = 100) {
  if (!str) return '';
  return str.length > length ? str.slice(0, length) + '...' : str;
}

/**
 * Get initials from name
 */
export function getInitials(name) {
  if (!name) return '??';
  return name
    .split(' ')
    .map((n) => n[0])
    .join('')
    .toUpperCase()
    .slice(0, 2);
}

/**
 * Get greeting based on time of day
 */
export function getGreeting() {
  const hour = new Date().getHours();
  if (hour < 12) return 'Good morning';
  if (hour < 17) return 'Good afternoon';
  return 'Good evening';
}

/**
 * Debounce function
 */
export function debounce(fn, delay = 300) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delay);
  };
}

/**
 * Class name helper (like clsx)
 */
export function cn(...classes) {
  return classes.filter(Boolean).join(' ');
}

/**
 * Get status display info (normalizes snake_case and hyphenated statuses)
 */
export function getStatusConfig(status) {
  const raw = String(status || '').trim();
  const normalized = raw.toLowerCase().replace(/[\s-]+/g, '_');

  const configs = {
    applied: { label: 'Applied', color: 'bg-blue-50 text-blue-700', dot: 'bg-blue-500' },
    resume_processing: { label: 'Resume Processing', color: 'bg-amber-50 text-amber-700', dot: 'bg-amber-500' },
    under_review: { label: 'Under Review', color: 'bg-purple-50 text-purple-700', dot: 'bg-purple-500' },
    shortlisted: { label: 'Shortlisted', color: 'bg-teal-50 text-teal-700', dot: 'bg-teal-500' },
    interview_scheduled: { label: 'Interview Scheduled', color: 'bg-indigo-50 text-indigo-700', dot: 'bg-indigo-500' },
    interview_completed: { label: 'Interview Completed', color: 'bg-indigo-50 text-indigo-700', dot: 'bg-indigo-500' },
    interview_done: { label: 'Interview Completed', color: 'bg-indigo-50 text-indigo-700', dot: 'bg-indigo-500' },
    offered: { label: 'Offer Extended', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    hired: { label: 'Hired', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    selected: { label: 'Selected', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    rejected: { label: 'Not Selected', color: 'bg-red-50 text-red-700', dot: 'bg-red-500' },
    withdrawn: { label: 'Withdrawn', color: 'bg-slate-100 text-slate-600', dot: 'bg-slate-400' },
    offer_released: { label: 'Offer Released', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    offer_accepted: { label: 'Offer Accepted', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    offer_declined: { label: 'Offer Declined', color: 'bg-red-50 text-red-700', dot: 'bg-red-500' },
    sent: { label: 'Sent', color: 'bg-indigo-50 text-indigo-700', dot: 'bg-indigo-500' },
    accepted: { label: 'Accepted', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    declined: { label: 'Declined', color: 'bg-red-50 text-red-700', dot: 'bg-red-500' },
    expired: { label: 'Expired', color: 'bg-amber-50 text-amber-800', dot: 'bg-amber-500' },
    revoked: { label: 'Revoked', color: 'bg-slate-100 text-slate-600', dot: 'bg-slate-400' },
    active: { label: 'Active', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    closed: { label: 'Closed', color: 'bg-slate-100 text-slate-600', dot: 'bg-slate-400' },
    draft: { label: 'Draft', color: 'bg-amber-50 text-amber-700', dot: 'bg-amber-500' },
    uploaded: { label: 'Uploaded', color: 'bg-blue-50 text-blue-700', dot: 'bg-blue-500' },
    processing: { label: 'Processing', color: 'bg-amber-50 text-amber-700', dot: 'bg-amber-500' },
    processed: { label: 'Processed', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    failed: { label: 'Failed', color: 'bg-red-50 text-red-700', dot: 'bg-red-500' },
    scheduled: { label: 'Scheduled', color: 'bg-blue-50 text-blue-700', dot: 'bg-blue-500' },
    completed: { label: 'Completed', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    pending: { label: 'Pending', color: 'bg-amber-50 text-amber-700', dot: 'bg-amber-500' },
    released: { label: 'Released', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    approved: { label: 'Approved', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
  };
  if (configs[normalized]) return configs[normalized];
  const fallbackLabel = raw
    ? raw.replace(/[_-]+/g, ' ').replace(/\b\w/g, (ch) => ch.toUpperCase())
    : 'Pending';
  return { label: fallbackLabel, color: 'bg-slate-100 text-slate-600', dot: 'bg-slate-400' };
}

/**
 * Get color scheme based on score (0-100)
 */
export function getScoreColor(score) {
  if (score >= 85) return 'emerald';
  if (score >= 70) return 'teal';
  if (score >= 50) return 'amber';
  return 'rose';
}
