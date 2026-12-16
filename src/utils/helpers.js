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
  return date.toLocaleDateString('en-IN', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}

/**
 * Format date with time
 */
export function formatDateTime(dateString, timeString) {
  if (!dateString) return '—';
  const formatted = formatDate(dateString);
  return timeString ? `${formatted}, ${timeString}` : formatted;
}

/**
 * Relative time from now
 */
export function timeAgo(dateString) {
  if (!dateString) return '';
  const now = new Date();
  const date = new Date(dateString);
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
 * Parse any salary input (number or string representation) into Lakhs (float)
 */
export function toLakhs(val) {
  if (val === null || val === undefined || val === '') return null;
  if (typeof val === 'number') {
    if (isNaN(val) || val <= 0) return null;
    return val >= 100000 ? val / 100000 : val;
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
  return num >= 100000 ? num / 100000 : num;
}

/**
 * Format salary for display using LPA / L
 * Examples:
 *   1000000 -> "₹10 LPA"
 *   "12,00,000" -> "₹12 LPA"
 *   "₹16,00,000 PA" -> "₹16 LPA"
 *   18 -> "₹18 LPA"
 */
export function formatSalary(amount, currency = 'INR') {
  if (!amount) return '—';

  // If already cleanly formatted like "₹12 LPA" or "12 LPA"
  if (typeof amount === 'string') {
    const trimmed = amount.trim();
    if (/^₹?\s*[\d.]+\s*(?:LPA|L)\s*$/i.test(trimmed)) {
      return trimmed.startsWith('₹') ? trimmed : `₹${trimmed}`;
    }
  }

  const lakhs = toLakhs(amount);
  if (lakhs !== null) {
    const formatted = lakhs % 1 === 0 ? lakhs.toFixed(0) : lakhs.toFixed(1);
    if (currency === 'INR') {
      return `₹${formatted} LPA`;
    }
    return `$${formatted}L`;
  }

  return String(amount);
}

/**
 * Format salary range using LPA
 * Examples:
 *   (800000, 1500000) -> "₹8 - ₹15 LPA"
 *   (1800000, 2400000) -> "₹18 - ₹24 LPA"
 *   (8, 15) -> "₹8 - ₹15 LPA"
 */
export function formatSalaryRange(min, max, currency = 'INR') {
  const minLakhs = toLakhs(min);
  const maxLakhs = toLakhs(max);

  const fmt = (val) => (val % 1 === 0 ? val.toFixed(0) : val.toFixed(1));

  if (minLakhs !== null && maxLakhs !== null) {
    if (minLakhs === maxLakhs) {
      return currency === 'INR' ? `₹${fmt(minLakhs)} LPA` : `$${fmt(minLakhs)}`;
    }
    return currency === 'INR'
      ? `₹${fmt(minLakhs)} - ₹${fmt(maxLakhs)} LPA`
      : `$${fmt(minLakhs)} - $${fmt(maxLakhs)}`;
  }

  if (minLakhs !== null) {
    return currency === 'INR' ? `₹${fmt(minLakhs)} LPA` : `$${fmt(minLakhs)}`;
  }

  if (maxLakhs !== null) {
    return currency === 'INR' ? `Up to ₹${fmt(maxLakhs)} LPA` : `Up to $${fmt(maxLakhs)}`;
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
 * Get status display info
 */
export function getStatusConfig(status) {
  const configs = {
    'applied': { label: 'Applied', color: 'bg-blue-50 text-blue-700', dot: 'bg-blue-500' },
    'resume-processing': { label: 'Resume Processing', color: 'bg-amber-50 text-amber-700', dot: 'bg-amber-500' },
    'under-review': { label: 'Under Review', color: 'bg-purple-50 text-purple-700', dot: 'bg-purple-500' },
    'shortlisted': { label: 'Shortlisted', color: 'bg-teal-50 text-teal-700', dot: 'bg-teal-500' },
    'interview-scheduled': { label: 'Interview Scheduled', color: 'bg-indigo-50 text-indigo-700', dot: 'bg-indigo-500' },
    'interview-completed': { label: 'Interview Completed', color: 'bg-indigo-50 text-indigo-700', dot: 'bg-indigo-500' },
    'selected': { label: 'Selected', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    'rejected': { label: 'Rejected', color: 'bg-red-50 text-red-700', dot: 'bg-red-500' },
    'offer-released': { label: 'Offer Released', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    'offer-accepted': { label: 'Offer Accepted', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    'offer-declined': { label: 'Offer Declined', color: 'bg-red-50 text-red-700', dot: 'bg-red-500' },
    'active': { label: 'Active', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    'closed': { label: 'Closed', color: 'bg-slate-100 text-slate-600', dot: 'bg-slate-400' },
    'draft': { label: 'Draft', color: 'bg-amber-50 text-amber-700', dot: 'bg-amber-500' },
    'uploaded': { label: 'Uploaded', color: 'bg-blue-50 text-blue-700', dot: 'bg-blue-500' },
    'processing': { label: 'Processing', color: 'bg-amber-50 text-amber-700', dot: 'bg-amber-500' },
    'processed': { label: 'Processed', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    'failed': { label: 'Failed', color: 'bg-red-50 text-red-700', dot: 'bg-red-500' },
    'scheduled': { label: 'Scheduled', color: 'bg-blue-50 text-blue-700', dot: 'bg-blue-500' },
    'completed': { label: 'Completed', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    'pending': { label: 'Pending', color: 'bg-amber-50 text-amber-700', dot: 'bg-amber-500' },
    'released': { label: 'Released', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
    'approved': { label: 'Approved', color: 'bg-emerald-50 text-emerald-700', dot: 'bg-emerald-500' },
  };
  return configs[status] || { label: status, color: 'bg-slate-100 text-slate-600', dot: 'bg-slate-400' };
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
