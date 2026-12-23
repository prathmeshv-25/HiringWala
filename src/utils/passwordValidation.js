/**
 * Password validation and strength evaluation utilities aligned with backend rules:
 * minimum 8 characters, at least 1 uppercase letter, 1 digit, and 1 special character.
 */

export const SPECIAL_CHAR_REGEX = /[!@#$%^&*()_+\-=[\]{}|;:,.<>?]/;

export function evaluatePasswordStrength(password = '') {
  const value = String(password || '');
  const requirements = {
    minLength: value.length >= 8,
    hasUppercase: /[A-Z]/.test(value),
    hasDigit: /\d/.test(value),
    hasSpecial: SPECIAL_CHAR_REGEX.test(value),
  };

  const passedCount = Object.values(requirements).filter(Boolean).length;
  const isValid = passedCount === 4;

  if (!value) {
    return {
      score: 0,
      label: 'Enter a password',
      barPercent: 0,
      colorClass: 'bg-slate-200',
      textClass: 'text-slate-400',
      requirements,
      isValid: false,
    };
  }

  let score = passedCount;
  if (isValid && value.length >= 12) {
    score = 5;
  }

  const metaByScore = {
    0: { label: 'Very Weak', barPercent: 15, colorClass: 'bg-red-500', textClass: 'text-red-600' },
    1: { label: 'Weak', barPercent: 25, colorClass: 'bg-red-500', textClass: 'text-red-600' },
    2: { label: 'Fair', barPercent: 50, colorClass: 'bg-amber-500', textClass: 'text-amber-600' },
    3: { label: 'Good', barPercent: 75, colorClass: 'bg-blue-500', textClass: 'text-blue-600' },
    4: { label: 'Strong', barPercent: 90, colorClass: 'bg-emerald-500', textClass: 'text-emerald-600' },
    5: { label: 'Very Strong', barPercent: 100, colorClass: 'bg-emerald-600', textClass: 'text-emerald-700' },
  };

  const meta = metaByScore[score] || metaByScore[1];
  return {
    score,
    ...meta,
    requirements,
    isValid,
  };
}

export function isValidEmailAddress(email = '') {
  const cleaned = String(email || '').trim().toLowerCase();
  if (!cleaned || !cleaned.includes('@')) return false;
  const parts = cleaned.split('@');
  if (parts.length !== 2 || !parts[0] || !parts[1].includes('.')) return false;
  return /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(cleaned);
}
