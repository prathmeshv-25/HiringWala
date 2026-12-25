/**
 * Validation & normalization helpers for Candidate Profile forms and modals.
 */

export const EMPTY_EXPERIENCE_FORM = {
  title: '',
  company: '',
  location: '',
  startDate: '',
  endDate: '',
  isCurrent: false,
  description: '',
};

export const EMPTY_PROJECT_FORM = {
  title: '',
  description: '',
  techStack: '',
  repoUrl: '',
  demoUrl: '',
};

export const EMPTY_CERTIFICATION_FORM = {
  name: '',
  issuer: '',
  issueDate: '',
  expiryDate: '',
  credentialUrl: '',
};

export function parseYearMonthValue(value) {
  const trimmed = String(value || '').trim();
  if (!trimmed) {
    return { valid: true, normalized: '', comparable: '' };
  }

  const ymMatch = /^(\d{4})-(\d{2})$/.exec(trimmed);
  if (ymMatch) {
    const year = Number(ymMatch[1]);
    const month = Number(ymMatch[2]);
    if (year >= 1950 && year <= 2100 && month >= 1 && month <= 12) {
      return { valid: true, normalized: trimmed, comparable: `${trimmed}-01` };
    }
    return { valid: false, normalized: trimmed, comparable: '', error: 'Enter a valid year and month (YYYY-MM).' };
  }

  const ymdMatch = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed);
  if (ymdMatch) {
    const year = Number(ymdMatch[1]);
    const month = Number(ymdMatch[2]);
    const day = Number(ymdMatch[3]);
    const dt = new Date(Date.UTC(year, month - 1, day));
    if (
      year >= 1950 &&
      year <= 2100 &&
      dt.getUTCFullYear() === year &&
      dt.getUTCMonth() === month - 1 &&
      dt.getUTCDate() === day
    ) {
      return { valid: true, normalized: `${ymdMatch[1]}-${ymdMatch[2]}`, comparable: trimmed };
    }
    return { valid: false, normalized: trimmed, comparable: '', error: 'Enter a valid calendar date.' };
  }

  return { valid: false, normalized: trimmed, comparable: '', error: 'Use YYYY-MM format (e.g. 2025-06).' };
}

export function isValidHttpUrl(value) {
  const trimmed = String(value || '').trim();
  if (!trimmed) return true;
  if (!/^https?:\/\/\S+$/i.test(trimmed)) return false;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:';
  } catch {
    return false;
  }
}

export function normalizeExperienceForm(initial) {
  if (!initial || initial === 'add') return { ...EMPTY_EXPERIENCE_FORM };
  return {
    ...EMPTY_EXPERIENCE_FORM,
    ...initial,
    title: initial.title || '',
    company: initial.company || '',
    location: initial.location || '',
    startDate: initial.startDate || initial.start_date || '',
    endDate: initial.isCurrent || initial.is_current ? '' : (initial.endDate || initial.end_date || ''),
    isCurrent: Boolean(initial.isCurrent || initial.is_current),
    description: initial.description || '',
  };
}

export function validateExperienceForm(form) {
  const errors = {};
  const title = (form?.title || '').trim();
  const company = (form?.company || '').trim();
  const startRaw = (form?.startDate || '').trim();
  const endRaw = form?.isCurrent ? '' : (form?.endDate || '').trim();
  const startParsed = parseYearMonthValue(startRaw);
  const endParsed = form?.isCurrent ? { valid: true, normalized: '', comparable: '' } : parseYearMonthValue(endRaw);

  if (title.length < 2) {
    errors.title = 'Job or internship title is required (at least 2 characters).';
  }
  if (company.length < 2) {
    errors.company = 'Company or organization name is required.';
  }
  if (!startRaw) {
    errors.startDate = 'Start date is required.';
  } else if (!startParsed.valid) {
    errors.startDate = startParsed.error;
  }
  if (!form?.isCurrent && endRaw) {
    if (!endParsed.valid) {
      errors.endDate = endParsed.error;
    } else if (startParsed.valid && startParsed.comparable && endParsed.comparable < startParsed.comparable) {
      errors.endDate = 'End date cannot be earlier than start date.';
    }
  }

  return {
    valid: Object.keys(errors).length === 0,
    errors,
    sanitized: {
      ...(form?.id ? { id: form.id } : {}),
      title,
      company,
      location: (form?.location || '').trim(),
      startDate: startParsed.valid ? startParsed.normalized : startRaw,
      endDate: form?.isCurrent ? '' : (endParsed.valid ? endParsed.normalized : endRaw),
      isCurrent: Boolean(form?.isCurrent),
      description: (form?.description || '').trim(),
    },
  };
}

export function normalizeProjectForm(initial) {
  if (!initial || initial === 'add') return { ...EMPTY_PROJECT_FORM };
  return {
    ...EMPTY_PROJECT_FORM,
    ...initial,
    title: initial.title || '',
    description: initial.description || '',
    techStack: initial.techStack || initial.tech_stack || '',
    repoUrl: initial.repoUrl || initial.repo_url || '',
    demoUrl: initial.demoUrl || initial.demo_url || '',
  };
}

export function validateProjectForm(form) {
  const errors = {};
  const title = (form?.title || '').trim();
  const repoUrl = (form?.repoUrl || '').trim();
  const demoUrl = (form?.demoUrl || '').trim();

  if (title.length < 2) {
    errors.title = 'Project title is required (at least 2 characters).';
  }
  if (repoUrl && !isValidHttpUrl(repoUrl)) {
    errors.repoUrl = 'Repository URL must start with https:// or http://.';
  }
  if (demoUrl && !isValidHttpUrl(demoUrl)) {
    errors.demoUrl = 'Live demo URL must start with https:// or http://.';
  }

  return {
    valid: Object.keys(errors).length === 0,
    errors,
    sanitized: {
      ...(form?.id ? { id: form.id } : {}),
      title,
      description: (form?.description || '').trim(),
      techStack: (form?.techStack || '').trim(),
      repoUrl,
      demoUrl,
    },
  };
}

export function normalizeCertificationForm(initial) {
  if (!initial || initial === 'add') return { ...EMPTY_CERTIFICATION_FORM };
  return {
    ...EMPTY_CERTIFICATION_FORM,
    ...initial,
    name: initial.name || initial.title || '',
    issuer: initial.issuer || '',
    issueDate: initial.issueDate || initial.issue_date || '',
    expiryDate: initial.expiryDate || initial.expiry_date || '',
    credentialUrl: initial.credentialUrl || initial.credential_url || '',
  };
}

export function validateCertificationForm(form) {
  const errors = {};
  const name = (form?.name || '').trim();
  const issueRaw = (form?.issueDate || '').trim();
  const expiryRaw = (form?.expiryDate || '').trim();
  const issueParsed = parseYearMonthValue(issueRaw);
  const expiryParsed = parseYearMonthValue(expiryRaw);
  const credentialUrl = (form?.credentialUrl || '').trim();

  if (name.length < 2) {
    errors.name = 'Certification or credential title is required.';
  }
  if (issueRaw && !issueParsed.valid) {
    errors.issueDate = issueParsed.error;
  }
  if (expiryRaw) {
    if (!expiryParsed.valid) {
      errors.expiryDate = expiryParsed.error;
    } else if (issueParsed.valid && issueParsed.comparable && expiryParsed.comparable < issueParsed.comparable) {
      errors.expiryDate = 'Expiry date cannot be earlier than issue date.';
    }
  }
  if (credentialUrl && !isValidHttpUrl(credentialUrl)) {
    errors.credentialUrl = 'Credential URL must start with https:// or http://.';
  }

  return {
    valid: Object.keys(errors).length === 0,
    errors,
    sanitized: {
      ...(form?.id ? { id: form.id } : {}),
      name,
      issuer: (form?.issuer || '').trim(),
      issueDate: issueParsed.valid ? issueParsed.normalized : issueRaw,
      expiryDate: expiryParsed.valid ? expiryParsed.normalized : expiryRaw,
      credentialUrl,
    },
  };
}

export function buildPersonalProfileForm(data) {
  const d = data || {};
  return {
    name: d.name || '',
    email: d.email || '',
    phone: d.phone || '',
    college: d.college || '',
    degree: d.degree || '',
    graduationYear: d.graduationYear || '',
    location: d.location || '',
    about: d.about || '',
    experienceYrs: d.experienceYrs ?? 0,
    linkedinUrl: d.linkedinUrl || '',
    githubUrl: d.githubUrl || '',
    portfolioUrl: d.portfolioUrl || '',
    dateOfBirth: d.dateOfBirth || d.date_of_birth || '',
    gender: d.gender || '',
    languages: Array.isArray(d.languages) ? d.languages : [],
  };
}

export function hasUnsavedProfileChanges(savedProfile, currentForm) {
  if (!savedProfile || !currentForm) return false;
  return JSON.stringify(buildPersonalProfileForm(savedProfile)) !== JSON.stringify(currentForm);
}

/**
 * Resolves refreshed CandidateProfile state without clobbering unsaved
 * personal-information drafts when secondary sections (Experience, Projects,
 * Certifications, Skills, Resume) trigger a profile reload.
 */
export function resolveProfileRefreshState({
  nextProfile,
  currentForm,
  currentFieldErrors = {},
  isEditing = false,
  preservePersonalDraft = false,
}) {
  if (preservePersonalDraft && isEditing && currentForm) {
    return {
      profileData: nextProfile,
      formData: currentForm,
      fieldErrors: currentFieldErrors || {},
      preservedDraft: true,
    };
  }

  return {
    profileData: nextProfile,
    formData: buildPersonalProfileForm(nextProfile),
    fieldErrors: {},
    preservedDraft: false,
  };
}

export function validatePersonalProfileForm(formData, referenceDateStr) {
  const errors = {};
  const todayStr = referenceDateStr || new Date().toISOString().split('T')[0];

  if (!formData?.name || !formData.name.trim()) {
    errors.name = 'Full name is required.';
  }
  if (!formData?.phone || !formData.phone.trim()) {
    errors.phone = 'Contact phone number is required.';
  }
  if (!formData?.college || !formData.college.trim()) {
    errors.college = 'College / university name is required.';
  }
  if (!formData?.degree || !formData.degree.trim()) {
    errors.degree = 'Degree / branch is required.';
  }
  if (!formData?.about || formData.about.trim().length < 10) {
    errors.about = 'Professional summary must be at least 10 characters.';
  }
  if (formData?.dateOfBirth && formData.dateOfBirth > todayStr) {
    errors.dateOfBirth = 'Date of birth cannot be in the future.';
  }
  if (formData?.graduationYear !== '' && formData?.graduationYear !== null && formData?.graduationYear !== undefined) {
    const gy = Number(formData.graduationYear);
    if (!Number.isInteger(gy) || gy < 1950 || gy > 2100) {
      errors.graduationYear = 'Enter a valid graduation year (1950–2100).';
    }
  }
  if (formData?.experienceYrs !== '' && formData?.experienceYrs !== null && formData?.experienceYrs !== undefined) {
    const exp = Number(formData.experienceYrs);
    if (Number.isNaN(exp) || exp < 0 || exp > 80) {
      errors.experienceYrs = 'Years of experience must be between 0 and 80.';
    }
  }

  const urlChecks = [
    { key: 'linkedinUrl', label: 'LinkedIn URL' },
    { key: 'githubUrl', label: 'GitHub URL' },
    { key: 'portfolioUrl', label: 'Portfolio URL' },
  ];
  for (const { key, label } of urlChecks) {
    const val = (formData?.[key] || '').trim();
    if (val && !isValidHttpUrl(val)) {
      errors[key] = `${label} must start with https:// or http://.`;
    }
  }

  const firstKey = Object.keys(errors)[0];
  return {
    valid: Object.keys(errors).length === 0,
    errors,
    summaryError: firstKey ? errors[firstKey] : '',
  };
}
