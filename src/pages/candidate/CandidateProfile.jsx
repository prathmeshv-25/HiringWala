import { useState, useEffect, useCallback, useRef } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiFetch, apiUpload, getApiUrl } from '../../config/api';
import { applyAvatarUpdateToProfile } from '../../utils/avatarSync';
import {
  User, Mail, Phone, MapPin, GraduationCap, Briefcase, Code, FolderGit2,
  FileText, Upload, Sparkles, Plus, Trash2, Edit2, Save, CheckCircle2,
  X, GitBranch, Link2, Globe, AlertCircle, RefreshCw, ExternalLink,
  FileCheck, Award, AlertTriangle, ShieldCheck, Download, Calendar, Languages,
  Camera, Settings
} from 'lucide-react';
import Card from '../../components/ui/Card';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';
import Select from '../../components/ui/Select';
import Textarea from '../../components/ui/Textarea';
import Badge from '../../components/ui/Badge';
import Header from '../../components/layout/Header';
import Avatar from '../../components/ui/Avatar';
import Modal from '../../components/ui/Modal';
import ConfirmDialog from '../../components/ui/ConfirmDialog';
import CandidateAvatarModal from '../../components/candidate/CandidateAvatarModal';
import {
  buildPersonalProfileForm,
  hasUnsavedProfileChanges,
  normalizeExperienceForm,
  validateExperienceForm,
  normalizeProjectForm,
  validateProjectForm,
  normalizeCertificationForm,
  validateCertificationForm,
  validatePersonalProfileForm,
  resolveProfileRefreshState,
} from '../../utils/profileFormUtils';

// ─────────────────────────────────────────────────────────────
// Section Header
// ─────────────────────────────────────────────────────────────
function SectionHeader({ icon: Icon, title, badge, action }) {
  return (
    <div className="flex items-center justify-between border-b border-slate-100 pb-3 mb-4">
      <h3 className="font-bold text-slate-900 text-base flex items-center gap-2">
        <Icon className="h-4 w-4 text-primary-600 shrink-0" />
        <span>{title}</span>
        {badge && <span className="ml-1 text-xs text-slate-400 font-normal font-mono">{badge}</span>}
      </h3>
      {action}
    </div>
  );
}

// ─────────────────────────────────────────────────────────────
// Experience Modal
// ─────────────────────────────────────────────────────────────
function ExperienceModal({ initial, onSave, onClose }) {
  const [form, setForm] = useState(() => normalizeExperienceForm(initial));
  const [fieldErrors, setFieldErrors] = useState({});
  const [submitError, setSubmitError] = useState('');
  const [saving, setSaving] = useState(false);

  const set = (k, v) => {
    setForm((f) => ({ ...f, [k]: v }));
    setFieldErrors((prev) => {
      if (!prev[k] && !(k === 'isCurrent' && prev.endDate)) return prev;
      const next = { ...prev };
      delete next[k];
      if (k === 'isCurrent') delete next.endDate;
      return next;
    });
    if (submitError) setSubmitError('');
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (saving) return;
    const validation = validateExperienceForm(form);
    if (!validation.valid) {
      setFieldErrors(validation.errors);
      setSubmitError('Please fix the highlighted experience fields before saving.');
      return;
    }

    setSaving(true);
    setSubmitError('');
    try {
      await onSave(validation.sanitized);
    } catch (err) {
      setSubmitError(err.message || 'Unable to save work experience. Please try again.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      isOpen
      onClose={saving ? undefined : onClose}
      closeDisabled={saving}
      loading={saving}
      title={initial ? 'Edit Experience' : 'Add Experience'}
      description="Add full-time roles, internships, or part-time work history to your profile."
      size="md"
      footer={
        <>
          <Button type="button" size="sm" variant="outline" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button
            type="submit"
            form="experience-modal-form"
            size="sm"
            variant="primary"
            icon={saving ? RefreshCw : Save}
            loading={saving}
            disabled={saving}
          >
            {saving ? 'Saving…' : 'Save Experience'}
          </Button>
        </>
      }
    >
      <form id="experience-modal-form" onSubmit={handleSubmit} className="space-y-3" noValidate>
        {submitError && (
          <div role="alert" className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs font-medium text-red-800 flex items-start gap-2">
            <AlertCircle className="h-4 w-4 text-red-600 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{submitError}</span>
          </div>
        )}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div className="sm:col-span-2">
            <Input
              label="Job / Internship Title"
              required
              disabled={saving}
              error={fieldErrors.title}
              value={form.title}
              onChange={(e) => set('title', e.target.value)}
              placeholder="e.g. Software Engineer Intern"
            />
          </div>
          <Input
            label="Company"
            required
            disabled={saving}
            error={fieldErrors.company}
            value={form.company}
            onChange={(e) => set('company', e.target.value)}
            placeholder="e.g. Acme Tech"
          />
          <Input
            label="Location"
            helperText="Optional"
            disabled={saving}
            value={form.location}
            onChange={(e) => set('location', e.target.value)}
            placeholder="e.g. Bengaluru, Remote"
          />
          <Input
            label="Start Date"
            required
            type="month"
            disabled={saving}
            error={fieldErrors.startDate}
            value={form.startDate}
            onChange={(e) => set('startDate', e.target.value)}
          />
          <div>
            <Input
              label="End Date"
              type="month"
              disabled={saving || form.isCurrent}
              error={fieldErrors.endDate}
              value={form.isCurrent ? '' : form.endDate}
              onChange={(e) => set('endDate', e.target.value)}
            />
            <label className="flex items-center gap-2 mt-1.5 text-xs text-slate-600 cursor-pointer">
              <input
                type="checkbox"
                checked={form.isCurrent}
                disabled={saving}
                onChange={(e) => set('isCurrent', e.target.checked)}
                className="accent-primary-600"
              />
              Currently working here
            </label>
          </div>
          <div className="sm:col-span-2">
            <Textarea
              label="Description"
              helperText="Optional • Summarize key responsibilities or measurable impact"
              rows={3}
              disabled={saving}
              value={form.description}
              onChange={(e) => set('description', e.target.value)}
            />
          </div>
        </div>
      </form>
    </Modal>
  );
}

// ─────────────────────────────────────────────────────────────
// Project Modal
// ─────────────────────────────────────────────────────────────
function ProjectModal({ initial, onSave, onClose }) {
  const [form, setForm] = useState(() => normalizeProjectForm(initial));
  const [fieldErrors, setFieldErrors] = useState({});
  const [submitError, setSubmitError] = useState('');
  const [saving, setSaving] = useState(false);

  const set = (k, v) => {
    setForm((f) => ({ ...f, [k]: v }));
    setFieldErrors((prev) => {
      if (!prev[k]) return prev;
      const next = { ...prev };
      delete next[k];
      return next;
    });
    if (submitError) setSubmitError('');
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (saving) return;
    const validation = validateProjectForm(form);
    if (!validation.valid) {
      setFieldErrors(validation.errors);
      setSubmitError('Please fix the highlighted project fields before saving.');
      return;
    }

    setSaving(true);
    setSubmitError('');
    try {
      await onSave(validation.sanitized);
    } catch (err) {
      setSubmitError(err.message || 'Unable to save project. Please try again.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      isOpen
      onClose={saving ? undefined : onClose}
      closeDisabled={saving}
      loading={saving}
      title={initial ? 'Edit Project' : 'Add Project'}
      description="Highlight personal, academic, or open-source software projects."
      size="md"
      footer={
        <>
          <Button type="button" size="sm" variant="outline" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button
            type="submit"
            form="project-modal-form"
            size="sm"
            variant="primary"
            icon={saving ? RefreshCw : Save}
            loading={saving}
            disabled={saving}
          >
            {saving ? 'Saving…' : 'Save Project'}
          </Button>
        </>
      }
    >
      <form id="project-modal-form" onSubmit={handleSubmit} className="space-y-3" noValidate>
        {submitError && (
          <div role="alert" className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs font-medium text-red-800 flex items-start gap-2">
            <AlertCircle className="h-4 w-4 text-red-600 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{submitError}</span>
          </div>
        )}
        <Input
          label="Project Title"
          required
          disabled={saving}
          error={fieldErrors.title}
          value={form.title}
          onChange={(e) => set('title', e.target.value)}
          placeholder="e.g. Real-Time Collaborative Whiteboard"
        />
        <Textarea
          label="Description"
          helperText="Optional"
          rows={3}
          disabled={saving}
          value={form.description}
          onChange={(e) => set('description', e.target.value)}
        />
        <Input
          label="Tech Stack"
          helperText="Comma-separated technologies used"
          placeholder="React, FastAPI, PostgreSQL"
          disabled={saving}
          value={form.techStack}
          onChange={(e) => set('techStack', e.target.value)}
        />
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Input
            label="GitHub / Repo URL"
            placeholder="https://github.com/..."
            disabled={saving}
            error={fieldErrors.repoUrl}
            value={form.repoUrl}
            onChange={(e) => set('repoUrl', e.target.value)}
          />
          <Input
            label="Live Demo URL"
            placeholder="https://..."
            disabled={saving}
            error={fieldErrors.demoUrl}
            value={form.demoUrl}
            onChange={(e) => set('demoUrl', e.target.value)}
          />
        </div>
      </form>
    </Modal>
  );
}

// ─────────────────────────────────────────────────────────────
// Certification Modal
// ─────────────────────────────────────────────────────────────
function CertificationModal({ initial, onSave, onClose }) {
  const [form, setForm] = useState(() => normalizeCertificationForm(initial));
  const [fieldErrors, setFieldErrors] = useState({});
  const [submitError, setSubmitError] = useState('');
  const [saving, setSaving] = useState(false);

  const set = (k, v) => {
    setForm((f) => ({ ...f, [k]: v }));
    setFieldErrors((prev) => {
      if (!prev[k] && !(k === 'issueDate' && prev.expiryDate)) return prev;
      const next = { ...prev };
      delete next[k];
      if (k === 'issueDate') delete next.expiryDate;
      return next;
    });
    if (submitError) setSubmitError('');
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (saving) return;
    const validation = validateCertificationForm(form);
    if (!validation.valid) {
      setFieldErrors(validation.errors);
      setSubmitError('Please fix the highlighted certification fields before saving.');
      return;
    }

    setSaving(true);
    setSubmitError('');
    try {
      await onSave(validation.sanitized);
    } catch (err) {
      setSubmitError(err.message || 'Unable to save certification. Please try again.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      isOpen
      onClose={saving ? undefined : onClose}
      closeDisabled={saving}
      loading={saving}
      title={initial ? 'Edit Certification' : 'Add Certification'}
      description="List verified credentials, licenses, and technical certifications."
      size="md"
      footer={
        <>
          <Button type="button" size="sm" variant="outline" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button
            type="submit"
            form="certification-modal-form"
            size="sm"
            variant="primary"
            icon={saving ? RefreshCw : Save}
            loading={saving}
            disabled={saving}
          >
            {saving ? 'Saving…' : 'Save Certification'}
          </Button>
        </>
      }
    >
      <form id="certification-modal-form" onSubmit={handleSubmit} className="space-y-3" noValidate>
        {submitError && (
          <div role="alert" className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs font-medium text-red-800 flex items-start gap-2">
            <AlertCircle className="h-4 w-4 text-red-600 shrink-0 mt-0.5" aria-hidden="true" />
            <span>{submitError}</span>
          </div>
        )}
        <Input
          label="Certification Title"
          required
          disabled={saving}
          error={fieldErrors.name}
          placeholder="AWS Certified Solutions Architect"
          value={form.name}
          onChange={(e) => set('name', e.target.value)}
        />
        <Input
          label="Issuing Organization"
          disabled={saving}
          placeholder="Amazon Web Services, Coursera, Google"
          value={form.issuer}
          onChange={(e) => set('issuer', e.target.value)}
        />
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Input
            label="Issue Date"
            type="month"
            disabled={saving}
            error={fieldErrors.issueDate}
            value={form.issueDate}
            onChange={(e) => set('issueDate', e.target.value)}
          />
          <Input
            label="Expiry Date"
            helperText="Optional"
            type="month"
            disabled={saving}
            error={fieldErrors.expiryDate}
            value={form.expiryDate}
            onChange={(e) => set('expiryDate', e.target.value)}
          />
        </div>
        <Input
          label="Credential / Verification URL"
          placeholder="https://www.credly.com/badges/..."
          disabled={saving}
          error={fieldErrors.credentialUrl}
          value={form.credentialUrl}
          onChange={(e) => set('credentialUrl', e.target.value)}
        />
      </form>
    </Modal>
  );
}

// ─────────────────────────────────────────────────────────────
// Main Page Component
// ─────────────────────────────────────────────────────────────
export default function CandidateProfile() {
  const { firebaseUser, refreshProfile, syncUserAvatar } = useAuth();

  const [profileData, setProfileData]         = useState(null);
  const [loading, setLoading]                 = useState(true);
  const [saving, setSaving]                   = useState(false);
  const [error, setError]                     = useState('');
  const [saveSuccess, setSaveSuccess]         = useState(false);
  const [avatarNotice, setAvatarNotice]       = useState('');
  const avatarNoticeTimerRef                  = useRef(null);

  const [isEditing, setIsEditing]             = useState(false);
  const [formData, setFormData]               = useState({});
  const [profileFieldErrors, setProfileFieldErrors] = useState({});
  const [discardPersonalConfirm, setDiscardPersonalConfirm] = useState(false);
  const [deleteConfirm, setDeleteConfirm]     = useState(null);
  const [deletingEntry, setDeletingEntry]     = useState(false);
  const [deleteEntryError, setDeleteEntryError] = useState('');
  const mountedRef                            = useRef(true);
  const saveSuccessTimerRef                   = useRef(null);
  const loadSeqRef                            = useRef(0);
  const hasLoadedOnceRef                      = useRef(false);
  const isEditingRef                          = useRef(isEditing);
  const formDataRef                           = useRef(formData);
  const profileFieldErrorsRef                 = useRef(profileFieldErrors);

  useEffect(() => {
    isEditingRef.current = isEditing;
  }, [isEditing]);

  useEffect(() => {
    formDataRef.current = formData;
  }, [formData]);

  useEffect(() => {
    profileFieldErrorsRef.current = profileFieldErrors;
  }, [profileFieldErrors]);

  // Language input state
  const [newLangName, setNewLangName]         = useState('');
  const [newLangProf, setNewLangProf]         = useState('Native/Fluent');

  // Skill input
  const [newSkill, setNewSkill]               = useState('');
  const [skillSaving, setSkillSaving]         = useState(false);

  // Modals
  const [expModal, setExpModal]               = useState(null);
  const [projModal, setProjModal]             = useState(null);
  const [certModal, setCertModal]             = useState(null);
  const [avatarModalOpen, setAvatarModalOpen] = useState(false);

  // Resume state
  const [resumeUploading, setResumeUploading] = useState(false);
  const [resumeUploadError, setResumeUploadError] = useState('');
  const [reExtracting, setReExtracting]       = useState(false);

  // ── Load profile from authoritative backend ────────────────
  const loadProfile = useCallback(async ({ preservePersonalDraft = false, silent = false } = {}) => {
    if (!firebaseUser && !localStorage.getItem('token')) return;
    const seq = ++loadSeqRef.current;
    if (!silent && !hasLoadedOnceRef.current) {
      setLoading(true);
    }
    setError('');
    try {
      const data = await apiFetch('/api/candidate/profile', {}, firebaseUser);
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      hasLoadedOnceRef.current = true;
      const refreshed = resolveProfileRefreshState({
        nextProfile: data.data,
        currentForm: formDataRef.current,
        currentFieldErrors: profileFieldErrorsRef.current,
        isEditing: isEditingRef.current,
        preservePersonalDraft,
      });
      setProfileData(refreshed.profileData);
      if (!refreshed.preservedDraft) {
        setFormData(refreshed.formData);
        setProfileFieldErrors(refreshed.fieldErrors);
      }
    } catch (err) {
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setError(err.message || 'Failed to load candidate profile.');
    } finally {
      if (mountedRef.current && seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [firebaseUser]);

  useEffect(() => {
    mountedRef.current = true;
    loadProfile();
    return () => {
      mountedRef.current = false;
      if (avatarNoticeTimerRef.current) {
        clearTimeout(avatarNoticeTimerRef.current);
      }
      if (saveSuccessTimerRef.current) {
        clearTimeout(saveSuccessTimerRef.current);
      }
    };
  }, [loadProfile]);

  const isPersonalDirty = isEditing && hasUnsavedProfileChanges(profileData, formData);

  useEffect(() => {
    if (!isPersonalDirty || saving) return undefined;
    const handleBeforeUnload = (e) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [isPersonalDirty, saving]);

  const handleRequestCancelEdit = () => {
    if (saving) return;
    if (isPersonalDirty) {
      setDiscardPersonalConfirm(true);
      return;
    }
    setIsEditing(false);
    setFormData(buildPersonalProfileForm(profileData));
    setProfileFieldErrors({});
    setError('');
  };

  // ── Save profile partial or full ───────────────────────────
  const handleSave = async () => {
    if (saving) return;
    const validation = validatePersonalProfileForm(formData);
    if (!validation.valid) {
      setProfileFieldErrors(validation.errors);
      setError(validation.summaryError);
      return;
    }

    setSaving(true);
    setError('');
    setProfileFieldErrors({});
    try {
      await apiFetch('/api/candidate/profile', {
        method: 'PATCH',
        body: JSON.stringify(formData),
      }, firebaseUser);
      await loadProfile({ preservePersonalDraft: false, silent: true });
      if (!mountedRef.current) return;
      setIsEditing(false);
      setSaveSuccess(true);
      if (saveSuccessTimerRef.current) clearTimeout(saveSuccessTimerRef.current);
      saveSuccessTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setSaveSuccess(false);
      }, 3000);
    } catch (err) {
      if (mountedRef.current) {
        setError(err.message || 'Failed to save profile changes.');
      }
    } finally {
      if (mountedRef.current) {
        setSaving(false);
      }
    }
  };

  // ── Languages handlers ─────────────────────────────────────
  const handleAddLanguage = () => {
    if (!newLangName.trim()) return;
    const trimmed = newLangName.trim();
    const current = formData.languages || [];
    if (current.some(l => (typeof l === 'string' ? l : l.language).toLowerCase() === trimmed.toLowerCase())) {
      setNewLangName('');
      return;
    }
    const updated = [...current, { language: trimmed, proficiency: newLangProf }];
    setFormData(f => ({ ...f, languages: updated }));
    setNewLangName('');
  };

  const handleRemoveLanguage = (idx) => {
    const current = formData.languages || [];
    const updated = current.filter((_, i) => i !== idx);
    setFormData(f => ({ ...f, languages: updated }));
  };

  // ── Skills CRUD ────────────────────────────────────────────
  const handleAddSkill = async (rawInput) => {
    const textToProcess = typeof rawInput === 'string' ? rawInput : newSkill;
    if (!textToProcess || !textToProcess.trim()) return;

    // Split by commas, semicolons, or newlines
    const newItems = textToProcess
      .split(/[,;\n]+/)
      .map(s => s.trim())
      .filter(Boolean);

    if (newItems.length === 0) return;

    // Filter out duplicates that the candidate already has
    const existingSet = new Set((profileData?.skills || []).map(s => s.toLowerCase()));
    const uniqueToAdd = newItems.filter(s => !existingSet.has(s.toLowerCase()));

    // Optimistically update the UI immediately
    if (uniqueToAdd.length > 0) {
      setProfileData(prev => prev ? {
        ...prev,
        skills: [...(prev.skills || []), ...uniqueToAdd]
      } : prev);
    }

    setNewSkill('');
    setSkillSaving(true);
    try {
      await apiFetch('/api/candidate/skills', {
        method: 'POST',
        body: JSON.stringify({ skills: newItems }),
      }, firebaseUser);
      await loadProfile({ preservePersonalDraft: true, silent: true });
    } catch (err) {
      setError(err.message || 'Failed to add skills.');
      await loadProfile({ preservePersonalDraft: true, silent: true });
    } finally {
      setSkillSaving(false);
    }
  };

  const handleDeleteSkill = async (skillIdOrName) => {
    if (!skillIdOrName) return;

    // Optimistically remove from local state immediately for snappy UI
    setProfileData(prev => {
      if (!prev) return prev;
      return {
        ...prev,
        skills: (prev.skills || []).filter(
          s => s !== skillIdOrName && s.toLowerCase() !== String(skillIdOrName).toLowerCase()
        )
      };
    });

    try {
      await apiFetch(`/api/candidate/skills/${encodeURIComponent(skillIdOrName)}`, { method: 'DELETE' }, firebaseUser);
      await loadProfile({ preservePersonalDraft: true, silent: true });
    } catch (err) {
      setError(err.message || 'Failed to remove skill.');
      await loadProfile({ preservePersonalDraft: true, silent: true });
    }
  };

  const handleSkillInputChange = (e) => {
    const val = e.target.value;
    // If user enters a comma, automatically separate and add whatever was before the comma
    if (val.includes(',')) {
      const parts = val.split(',');
      const toAdd = parts.slice(0, -1).map(p => p.trim()).filter(Boolean);
      const remaining = parts[parts.length - 1]; // Keep trailing partial skill in input

      if (toAdd.length > 0) {
        handleAddSkill(toAdd.join(', '));
      }
      setNewSkill(remaining);
    } else {
      setNewSkill(val);
    }
  };

  const handleSkillInputKeyDown = (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      handleAddSkill();
    } else if (e.key === ',') {
      e.preventDefault();
      if (newSkill.trim()) {
        handleAddSkill(newSkill);
      }
    }
  };

  const handleSkillInputPaste = (e) => {
    const pasted = e.clipboardData?.getData('text');
    if (pasted && (pasted.includes(',') || pasted.includes('\n'))) {
      e.preventDefault();
      const combined = (newSkill ? newSkill + ', ' : '') + pasted;
      handleAddSkill(combined);
    }
  };

  // ── Experience CRUD ────────────────────────────────────────
  const handleSaveExperience = async (form) => {
    if (form.id) {
      await apiFetch(`/api/candidate/experience/${form.id}`, {
        method: 'PATCH', body: JSON.stringify(form),
      }, firebaseUser);
    } else {
      await apiFetch('/api/candidate/experience', {
        method: 'POST', body: JSON.stringify(form),
      }, firebaseUser);
    }
    setExpModal(null);
    await loadProfile({ preservePersonalDraft: true, silent: true });
  };

  // ── Projects CRUD ──────────────────────────────────────────
  const handleSaveProject = async (form) => {
    if (form.id) {
      await apiFetch(`/api/candidate/projects/${form.id}`, {
        method: 'PATCH', body: JSON.stringify(form),
      }, firebaseUser);
    } else {
      await apiFetch('/api/candidate/projects', {
        method: 'POST', body: JSON.stringify(form),
      }, firebaseUser);
    }
    setProjModal(null);
    await loadProfile({ preservePersonalDraft: true, silent: true });
  };

  // ── Certifications CRUD ────────────────────────────────────
  const handleSaveCertification = async (form) => {
    if (form.id) {
      await apiFetch(`/api/candidate/certifications/${form.id}`, {
        method: 'PATCH', body: JSON.stringify(form),
      }, firebaseUser);
    } else {
      await apiFetch('/api/candidate/certifications', {
        method: 'POST', body: JSON.stringify(form),
      }, firebaseUser);
    }
    setCertModal(null);
    await loadProfile({ preservePersonalDraft: true, silent: true });
  };

  const handleRequestDeleteEntry = (type, id, label) => {
    setDeleteEntryError('');
    setDeleteConfirm({ type, id, label });
  };

  const handleConfirmDeleteEntry = async () => {
    if (!deleteConfirm || deletingEntry) return;
    setDeletingEntry(true);
    setDeleteEntryError('');
    try {
      const endpointMap = {
        experience: `/api/candidate/experience/${deleteConfirm.id}`,
        project: `/api/candidate/projects/${deleteConfirm.id}`,
        certification: `/api/candidate/certifications/${deleteConfirm.id}`,
      };
      await apiFetch(endpointMap[deleteConfirm.type], { method: 'DELETE' }, firebaseUser);
      setDeleteConfirm(null);
      await loadProfile({ preservePersonalDraft: true, silent: true });
    } catch (err) {
      setDeleteEntryError(err.message || 'Unable to remove entry. Please try again.');
    } finally {
      setDeletingEntry(false);
    }
  };

  // ── Resume Upload (PDF & DOCX) ─────────────────────────────
  const handleResumeUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const lowerName = file.name.toLowerCase();
    const isPdf = file.type === 'application/pdf' || lowerName.endsWith('.pdf');
    const isDocx = file.type === 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' || lowerName.endsWith('.docx') || lowerName.endsWith('.doc');

    if (!isPdf && !isDocx) {
      setResumeUploadError('Only PDF (.pdf) and Word documents (.docx) are supported.');
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      setResumeUploadError('Resume file must not exceed 10 MB.');
      return;
    }

    setResumeUploading(true);
    setResumeUploadError('');

    try {
      const formData = new FormData();
      formData.append('resume', file);

      const result = await apiUpload('/api/candidate/resume', formData, firebaseUser);
      if (result?.success) {
        await loadProfile({ preservePersonalDraft: true, silent: true });
        if (result.data?.extraction_status === 'failed') {
          setResumeUploadError('Resume was uploaded, but text extraction failed. Please review your profile manually or retry.');
        }
      }
    } catch (err) {
      setResumeUploadError(err.message || 'Failed to upload and parse resume file.');
    } finally {
      setResumeUploading(false);
    }
  };

  // ── Resume Retry Extraction ────────────────────────────────
  const handleRetryExtraction = async () => {
    setReExtracting(true);
    setResumeUploadError('');
    try {
      await apiFetch('/api/candidate/resume/retry-extraction', { method: 'POST' }, firebaseUser);
      await loadProfile({ preservePersonalDraft: true, silent: true });
    } catch (err) {
      setResumeUploadError(err.message || 'Failed to re-extract resume.');
    } finally {
      setReExtracting(false);
    }
  };

  // ── Secure Private Resume Download ──────────────────────────
  const [downloadingResume, setDownloadingResume] = useState(false);
  const handleDownloadResume = async (resumeId, filename = 'My_Resume.pdf') => {
    if (!resumeId) return;
    setDownloadingResume(true);
    try {
      const token = localStorage.getItem('token') || '';
      const downloadUrl = getApiUrl(`/api/resumes/${resumeId}/download`);
      const res = await fetch(downloadUrl, {
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });
      if (!res.ok) throw new Error('Download failed');
      const blob = await res.blob();
      const objectUrl = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = objectUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(objectUrl);
    } catch (err) {
      console.error('Failed to download resume securely:', err);
      setResumeUploadError(err.message || 'Unable to download resume. Please try again.');
    } finally {
      setDownloadingResume(false);
    }
  };

  // ── Derived from Authoritative Backend ──────────────────────
  const completeness = profileData?.completeness;
  const completionScore = completeness?.percentage ?? profileData?.completion_percentage ?? 0;
  const isEligible = completeness?.is_eligible ?? profileData?.is_eligible ?? false;
  const checklist = completeness?.checklist || [];

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <div className="flex items-center gap-3 text-slate-500">
          <RefreshCw className="h-6 w-6 animate-spin text-primary-600" />
          <span className="text-sm font-semibold">Loading candidate profile…</span>
        </div>
      </div>
    );
  }

  if (!profileData) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[400px] gap-4">
        <AlertCircle className="h-10 w-10 text-red-500" />
        <p className="text-sm text-slate-700 font-medium">{error || 'Could not load profile.'}</p>
        <Button type="button" size="sm" variant="outline" onClick={() => loadProfile()}>Retry</Button>
      </div>
    );
  }

  const { skills = [], experience = [], projects = [], certifications = [], resume = null } = profileData;
  const candidateAvatarUrl = profileData.avatarUrl || profileData.avatar_url || null;
  const hasCandidateAvatar = Boolean(profileData.hasAvatar ?? candidateAvatarUrl);
  const set = (k, v) => {
    setFormData((f) => ({ ...f, [k]: v }));
    setProfileFieldErrors((prev) => {
      if (!prev[k]) return prev;
      const next = { ...prev };
      delete next[k];
      return next;
    });
  };

  const showTemporaryAvatarNotice = (message) => {
    if (avatarNoticeTimerRef.current) {
      clearTimeout(avatarNoticeTimerRef.current);
    }
    setAvatarNotice(message);
    avatarNoticeTimerRef.current = setTimeout(() => {
      setAvatarNotice('');
      avatarNoticeTimerRef.current = null;
    }, 3500);
  };

  const handleAvatarSaved = async (avatarData) => {
    setProfileData((prev) => applyAvatarUpdateToProfile(prev, avatarData));
    syncUserAvatar?.(avatarData);
    await refreshProfile();
    showTemporaryAvatarNotice('Profile photo updated successfully.');
  };

  const handleAvatarRemoved = async () => {
    setProfileData((prev) => applyAvatarUpdateToProfile(prev, null));
    syncUserAvatar?.(null);
    await refreshProfile();
    showTemporaryAvatarNotice('Profile photo removed.');
  };

  return (
    <div className="space-y-6 max-w-6xl mx-auto pb-12">
      <Header
        title="Candidate Profile & Onboarding"
        subtitle="Manage your personal details, resume extraction, credentials, and track application eligibility"
        showSearch={false}
        showNotifications={false}
      />

      {/* ── Alerts ───────────────────────────────────────────── */}
      {error && (
        <div role="alert" className="flex items-center gap-3 p-4 bg-red-50 border border-red-200 rounded-2xl text-sm text-red-800 animate-fadeIn">
          <AlertCircle className="h-5 w-5 shrink-0 text-red-600" aria-hidden="true" />
          <span className="flex-1">{error}</span>
          <button
            type="button"
            aria-label="Dismiss error banner"
            className="text-red-400 hover:text-red-700 cursor-pointer"
            onClick={() => setError('')}
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      )}

      {saveSuccess && (
        <div className="flex items-center gap-3 p-4 bg-emerald-50 border border-emerald-200 rounded-2xl text-sm text-emerald-800 animate-fadeIn">
          <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" />
          <span className="flex-1 font-medium">Profile updated successfully! Completion score recalculated.</span>
        </div>
      )}

      {avatarNotice && (
        <div role="status" aria-live="polite" className="flex items-center gap-3 p-4 bg-emerald-50 border border-emerald-200 rounded-2xl text-sm text-emerald-800 animate-fadeIn">
          <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" />
          <span className="flex-1 font-medium">{avatarNotice}</span>
        </div>
      )}

      {/* ── Hero Profile Card ─────────────────────────────────── */}
      <Card padding="lg" className="bg-gradient-to-r from-slate-900 via-indigo-950 to-slate-900 text-white shadow-xl relative overflow-hidden">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-6 relative z-10">
          <div className="flex items-center gap-5">
            <div className="flex flex-col items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={() => setAvatarModalOpen(true)}
                className="group relative rounded-full focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-400 cursor-pointer"
                aria-label={hasCandidateAvatar ? 'Edit profile photo' : 'Add profile photo'}
                title={hasCandidateAvatar ? 'Edit or remove profile photo' : 'Upload profile photo'}
              >
                <Avatar
                  src={candidateAvatarUrl}
                  refreshEndpoint="/api/candidate/avatar-url"
                  name={profileData.name}
                  size="xl"
                  className="ring-4 ring-white/20 shadow-md"
                />
                <span className="pointer-events-none absolute inset-0 rounded-full bg-slate-950/45 opacity-0 transition-opacity group-hover:opacity-100 flex items-center justify-center">
                  <Camera className="h-5 w-5 text-white" />
                </span>
                <span className="absolute -bottom-1 -right-1 flex h-7 w-7 items-center justify-center rounded-full bg-white text-slate-800 shadow-md ring-2 ring-slate-900 transition-transform group-hover:scale-105">
                  <Camera className="h-3.5 w-3.5" />
                </span>
              </button>
              <button
                type="button"
                onClick={() => setAvatarModalOpen(true)}
                className="text-[11px] font-semibold text-teal-300 hover:text-teal-200 transition-colors cursor-pointer"
              >
                {hasCandidateAvatar ? 'Edit Photo' : 'Add Photo'}
              </button>
            </div>
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-2xl font-extrabold text-white">{profileData.name || 'Candidate'}</h1>
                <Badge variant={isEligible ? 'teal' : 'amber'} size="sm" className="flex items-center gap-1 font-semibold">
                  {isEligible ? <ShieldCheck className="h-3.5 w-3.5" /> : <AlertTriangle className="h-3.5 w-3.5" />}
                  {isEligible ? 'Eligible to Apply' : 'Profile Incomplete'}
                </Badge>
                <Link
                  to="/candidate/settings"
                  className="inline-flex items-center gap-1.5 rounded-lg bg-white/10 hover:bg-white/20 px-2.5 py-1 text-xs font-semibold text-white border border-white/15 transition-colors"
                >
                  <Settings className="h-3.5 w-3.5" />
                  <span>Account & AI Settings</span>
                </Link>
              </div>
              <p className="text-xs text-slate-300 flex items-center gap-1.5">
                <GraduationCap className="h-4 w-4 text-teal-400 shrink-0" />
                <span>{profileData.degree || 'Degree not specified'} • {profileData.college || 'College not specified'} {profileData.graduationYear ? `(${profileData.graduationYear})` : ''}</span>
              </p>
              <div className="flex items-center gap-4 text-xs text-slate-400">
                {profileData.location && <span className="flex items-center gap-1"><MapPin className="h-3.5 w-3.5 text-slate-400" />{profileData.location}</span>}
                <span className="flex items-center gap-1">
                  <Briefcase className="h-3.5 w-3.5 text-slate-400" />
                  {profileData.experienceYrs > 0 ? `${profileData.experienceYrs} yrs exp` : 'Fresher / Entry Level'}
                </span>
              </div>
              {/* Social / Portfolio Links */}
              <div className="flex items-center gap-3 pt-1">
                {profileData.linkedinUrl && (
                  <a href={profileData.linkedinUrl} target="_blank" rel="noreferrer" className="text-blue-400 hover:text-blue-300 transition-colors flex items-center gap-1 text-xs">
                    <Link2 className="h-3.5 w-3.5" /> LinkedIn
                  </a>
                )}
                {profileData.githubUrl && (
                  <a href={profileData.githubUrl} target="_blank" rel="noreferrer" className="text-slate-300 hover:text-white transition-colors flex items-center gap-1 text-xs">
                    <GitBranch className="h-3.5 w-3.5" /> GitHub
                  </a>
                )}
                {profileData.portfolioUrl && (
                  <a href={profileData.portfolioUrl} target="_blank" rel="noreferrer" className="text-purple-300 hover:text-purple-200 transition-colors flex items-center gap-1 text-xs">
                    <Globe className="h-3.5 w-3.5" /> Portfolio
                  </a>
                )}
              </div>
            </div>
          </div>

          {/* Authoritative Completion Meter */}
          <div className="bg-white/10 backdrop-blur-md p-4 rounded-2xl border border-white/15 min-w-[270px] space-y-2.5">
            <div className="flex justify-between items-center text-xs">
              <span className="text-slate-300 font-semibold">Profile Completion</span>
              <div className="flex items-center gap-1">
                <span className={`font-extrabold font-mono text-sm ${completionScore >= 85 ? 'text-teal-300' : 'text-amber-300'}`}>
                  {completionScore}%
                </span>
                <span className="text-[10px] text-slate-400 font-mono">/ 100%</span>
              </div>
            </div>

            {/* Visual Progress Bar with 85% threshold marker */}
            <div className="space-y-1">
              <div className="w-full bg-slate-700/60 rounded-full h-2.5 overflow-hidden relative">
                <div
                  className={`h-full rounded-full transition-all duration-500 ${completionScore >= 85 ? 'bg-teal-400' : 'bg-amber-400'}`}
                  style={{ width: `${Math.min(100, completionScore)}%` }}
                />
              </div>
              <div className="flex justify-between text-[10px] text-slate-400 font-mono">
                <span>0%</span>
                <span className="text-teal-300 font-bold">85% Eligibility Threshold</span>
                <span>100%</span>
              </div>
            </div>

            <div className="text-[11px] text-slate-300 flex items-center justify-between pt-1 border-t border-white/10">
              <span>{isEligible ? '✨ Eligible to Apply' : '⚠️ 85% Required to Apply'}</span>
              <span className={`font-bold font-mono text-[10px] px-2 py-0.5 rounded-full ${isEligible ? 'bg-teal-500/20 text-teal-300 border border-teal-500/30' : 'bg-amber-500/20 text-amber-300 border border-amber-500/30'}`}>
                {isEligible ? '≥85% Eligible' : `${completionScore}% / 85%`}
              </span>
            </div>
          </div>
        </div>
      </Card>

      {/* ── Main Two-Column Layout ────────────────────────────── */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">

        {/* LEFT COLUMN: Personal Info + Skills + Experience + Projects + Certifications */}
        <div className="lg:col-span-8 space-y-6">

          {/* 1. Personal & Contact Information Card */}
          <Card padding="lg" className="space-y-4">
            <SectionHeader
              icon={User}
              title="Personal & Academic Information"
              badge={isPersonalDirty ? 'Unsaved changes' : undefined}
              action={
                isEditing ? (
                  <div className="flex gap-2">
                    <Button type="button" size="sm" variant="outline" onClick={handleRequestCancelEdit} disabled={saving}>Cancel</Button>
                    <Button type="button" size="sm" variant="success" icon={saving ? RefreshCw : Save} onClick={handleSave} loading={saving} disabled={saving}>
                      {saving ? 'Saving…' : 'Save Details'}
                    </Button>
                  </div>
                ) : (
                  <Button type="button" size="sm" variant="outline" icon={Edit2} onClick={() => {
                    setFormData(buildPersonalProfileForm(profileData));
                    setProfileFieldErrors({});
                    setError('');
                    setIsEditing(true);
                  }}>
                    Edit Details
                  </Button>
                )
              }
            />

            {isEditing ? (
              <div className="space-y-4">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <Input
                    label="Full Name"
                    required
                    error={profileFieldErrors.name}
                    helperText="Required for application eligibility"
                    value={formData.name}
                    onChange={e => set('name', e.target.value)}
                  />
                  <Input
                    label="Email (Verified Account)"
                    type="email"
                    helperText="Verified account email"
                    value={formData.email}
                    disabled
                  />
                  <Input
                    label="Contact Phone Number"
                    required
                    error={profileFieldErrors.phone}
                    helperText="Required for HR interview contact"
                    value={formData.phone}
                    onChange={e => set('phone', e.target.value)}
                    placeholder="+91 98765 43210"
                  />
                  <Input
                    label="Location (City, State)"
                    helperText="Optional"
                    value={formData.location}
                    onChange={e => set('location', e.target.value)}
                    placeholder="Mumbai, India"
                  />
                  <Input
                    label="College / University"
                    required
                    error={profileFieldErrors.college}
                    helperText="Required education institution"
                    value={formData.college}
                    onChange={e => set('college', e.target.value)}
                    placeholder="IIT Bombay, NIT Trichy, etc."
                  />
                  <Input
                    label="Degree Program"
                    required
                    error={profileFieldErrors.degree}
                    helperText="Required degree or credential"
                    value={formData.degree}
                    onChange={e => set('degree', e.target.value)}
                    placeholder="B.Tech Computer Science, B.Sc, etc."
                  />
                  <Input
                    label="Graduation Year"
                    type="number"
                    error={profileFieldErrors.graduationYear}
                    helperText="Optional (e.g. 2026)"
                    value={formData.graduationYear}
                    onChange={e => set('graduationYear', e.target.value)}
                    placeholder="2026"
                  />
                  <Input
                    label="Years of Work Experience"
                    type="number"
                    min={0}
                    step={0.5}
                    error={profileFieldErrors.experienceYrs}
                    helperText="Optional (Freshers enter 0)"
                    value={formData.experienceYrs}
                    onChange={e => set('experienceYrs', e.target.value)}
                  />

                  {/* Date of Birth field */}
                  <Input
                    label="Date of Birth"
                    type="date"
                    max={new Date().toISOString().split('T')[0]}
                    error={profileFieldErrors.dateOfBirth}
                    helperText="Optional • Private personal data"
                    value={formData.dateOfBirth || ''}
                    onChange={e => set('dateOfBirth', e.target.value)}
                  />

                  {/* Gender selection */}
                  <Select
                    label="Gender"
                    value={formData.gender || ''}
                    onChange={e => set('gender', e.target.value)}
                    placeholder="Select Gender (Optional)"
                    helperText="Optional • Not used in hiring decisions"
                    options={[
                      { value: 'Male', label: 'Male' },
                      { value: 'Female', label: 'Female' },
                      { value: 'Non-Binary', label: 'Non-Binary' },
                      { value: 'Prefer not to say', label: 'Prefer not to say' },
                      { value: 'Other', label: 'Other' },
                    ]}
                  />
                </div>

                {/* Languages Multi-Select / Tag Management */}
                <div className="p-3.5 bg-slate-50 border border-slate-200 rounded-2xl space-y-2.5">
                  <div className="flex items-center justify-between">
                    <label className="text-xs font-bold text-slate-800 flex items-center gap-1.5">
                      <Languages className="h-4 w-4 text-primary-600" />
                      Languages Known (Optional)
                    </label>
                    <span className="text-[10px] text-slate-500">Record proficiency levels</span>
                  </div>

                  <div className="flex flex-col sm:flex-row gap-2 items-stretch sm:items-start">
                    <div className="flex-1">
                      <Input
                        aria-label="Language name"
                        placeholder="Language name (e.g. English, Hindi, Spanish)…"
                        value={newLangName}
                        onChange={e => setNewLangName(e.target.value)}
                        onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); handleAddLanguage(); } }}
                      />
                    </div>
                    <div className="sm:w-44 shrink-0">
                      <Select
                        aria-label="Language proficiency"
                        value={newLangProf}
                        onChange={e => setNewLangProf(e.target.value)}
                        options={[
                          { value: 'Beginner', label: 'Beginner' },
                          { value: 'Intermediate', label: 'Intermediate' },
                          { value: 'Advanced', label: 'Advanced' },
                          { value: 'Native/Fluent', label: 'Native/Fluent' },
                        ]}
                      />
                    </div>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={handleAddLanguage}
                      disabled={!newLangName.trim()}
                      className="shrink-0 h-[38px]"
                    >
                      Add Language
                    </Button>
                  </div>

                  {/* Render added languages */}
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {(formData.languages || []).length === 0 ? (
                      <span className="text-[11px] text-slate-400 italic">No languages added yet.</span>
                    ) : (
                      (formData.languages || []).map((l, idx) => {
                        const name = typeof l === 'string' ? l : l.language;
                        const prof = typeof l === 'object' && l.proficiency ? l.proficiency : 'Intermediate';
                        return (
                          <span
                            key={idx}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl bg-white border border-slate-200 text-xs text-slate-800 shadow-2xs"
                          >
                            <span className="font-semibold">{name}</span>
                            <span className="text-[10px] text-primary-700 font-mono bg-primary-50 px-1.5 py-0.2 rounded border border-primary-100">
                              {prof}
                            </span>
                            <button
                              type="button"
                              aria-label={`Remove language ${name}`}
                              onClick={() => handleRemoveLanguage(idx)}
                              className="text-slate-400 hover:text-red-500 ml-0.5 cursor-pointer"
                            >
                              <X className="h-3 w-3" aria-hidden="true" />
                            </button>
                          </span>
                        );
                      })
                    )}
                  </div>
                </div>

                <Textarea
                  label="Professional Summary / Bio"
                  required
                  rows={4}
                  error={profileFieldErrors.about}
                  helperText="Required: non-empty summary (minimum 10 characters)"
                  value={formData.about}
                  onChange={e => set('about', e.target.value)}
                  placeholder="Write a clear professional summary highlighting your key skills, background, and career focus..."
                />

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
                  <Input
                    label="LinkedIn Profile URL"
                    error={profileFieldErrors.linkedinUrl}
                    helperText="Optional (+3% Link bonus)"
                    value={formData.linkedinUrl}
                    onChange={e => set('linkedinUrl', e.target.value)}
                    placeholder="https://linkedin.com/in/…"
                  />
                  <Input
                    label="GitHub Profile URL"
                    error={profileFieldErrors.githubUrl}
                    helperText="Optional (+3% Link bonus)"
                    value={formData.githubUrl}
                    onChange={e => set('githubUrl', e.target.value)}
                    placeholder="https://github.com/…"
                  />
                  <Input
                    label="Personal Portfolio URL"
                    error={profileFieldErrors.portfolioUrl}
                    helperText="Optional (+3% Link bonus)"
                    value={formData.portfolioUrl}
                    onChange={e => set('portfolioUrl', e.target.value)}
                    placeholder="https://yoursite.com"
                  />
                </div>

                {error && (
                  <div role="alert" className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs font-semibold text-red-700 flex items-center gap-2">
                    <AlertCircle className="h-4 w-4 shrink-0 text-red-600" aria-hidden="true" />
                    <span>{error}</span>
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-end gap-2 pt-3 border-t border-slate-100">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={saving}
                    onClick={handleRequestCancelEdit}
                  >
                    Cancel
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="primary"
                    icon={saving ? RefreshCw : Save}
                    loading={saving}
                    disabled={saving}
                    onClick={handleSave}
                  >
                    {saving ? 'Saving…' : 'Save Changes'}
                  </Button>
                </div>
              </div>
            ) : (
              <div className="space-y-4 text-xs">
                {profileData.about ? (
                  <div className="p-4 bg-slate-50 rounded-xl border border-slate-100 space-y-1">
                    <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider">Professional Summary</span>
                    <p className="text-slate-800 leading-relaxed italic">{profileData.about}</p>
                  </div>
                ) : (
                  <div className="p-4 bg-amber-50/70 border border-amber-200 rounded-xl text-amber-800 flex items-center gap-2">
                    <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                    <span>No professional summary added yet. Click <strong>Edit Details</strong> to write your summary (Required to apply).</span>
                  </div>
                )}

                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                  {[
                    { label: 'Full Name *',    icon: User,          val: profileData.name || 'Missing', req: true },
                    { label: 'Email *',        icon: Mail,          val: profileData.email, req: true },
                    { label: 'Phone *',        icon: Phone,         val: profileData.phone || 'Missing', req: true },
                    { label: 'College *',      icon: GraduationCap, val: profileData.college || 'Missing', req: true },
                    { label: 'Degree *',       icon: GraduationCap, val: profileData.degree || 'Missing', req: true },
                    { label: 'Location',       icon: MapPin,        val: profileData.location || '—', req: false },
                    { label: 'Date of Birth',  icon: Calendar,      val: profileData.dateOfBirth || profileData.date_of_birth || 'Not disclosed', req: false },
                    { label: 'Gender',         icon: User,          val: profileData.gender || 'Not disclosed', req: false },
                  ].map(({ label, icon: Icon, val, req }) => (
                    <div key={label} className={`p-3 rounded-xl border space-y-0.5 ${val === 'Missing' && req ? 'bg-amber-50 border-amber-200' : 'bg-slate-50 border-slate-100'}`}>
                      <div className="flex items-center justify-between">
                        <span className="text-slate-400 text-[10px] font-bold uppercase">{label}</span>
                        {req && <span className="text-[9px] text-primary-600 font-bold font-mono">REQ</span>}
                      </div>
                      <p className={`font-semibold flex items-center gap-1.5 truncate ${val === 'Missing' && req ? 'text-amber-800' : 'text-slate-800'}`}>
                        <Icon className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                        <span className="truncate">{val}</span>
                      </p>
                    </div>
                  ))}
                </div>

                {/* Languages in View Mode */}
                <div className="p-3 bg-slate-50 border border-slate-100 rounded-xl space-y-1.5">
                  <div className="flex items-center gap-1.5 text-slate-600 font-bold text-[11px] uppercase tracking-wider">
                    <Languages className="h-3.5 w-3.5 text-primary-600" />
                    <span>Languages Known</span>
                  </div>
                  <div className="flex flex-wrap gap-1.5 pt-0.5">
                    {(profileData.languages && profileData.languages.length > 0) ? (
                      profileData.languages.map((l, i) => {
                        const name = typeof l === 'string' ? l : l.language;
                        const prof = typeof l === 'object' && l.proficiency ? l.proficiency : 'Intermediate';
                        return (
                          <span key={i} className="px-2.5 py-1 bg-white border border-slate-200 rounded-lg text-xs font-medium text-slate-800 shadow-2xs flex items-center gap-1.5">
                            <span>{name}</span>
                            <span className="text-[10px] font-mono text-primary-700 bg-primary-50 px-1 py-0.2 rounded">{prof}</span>
                          </span>
                        );
                      })
                    ) : (
                      <span className="text-slate-400 text-[11px] italic">No languages added yet (optional).</span>
                    )}
                  </div>
                </div>

                {/* Privacy Callout */}
                <div className="p-2.5 bg-slate-50 border border-slate-200/70 rounded-xl text-[11px] text-slate-500 flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4 text-emerald-600 shrink-0" />
                  <span><strong>Candidate Privacy Guarantee:</strong> Date of Birth and Gender are treated as private personal data. They are never shared with recruiters or used in candidate screening or ranking.</span>
                </div>
              </div>
            )}
          </Card>

          {/* 2. Technical Skills Card */}
          <Card padding="lg" className="space-y-4">
            <SectionHeader
              icon={Code}
              title="Technical Skills"
              badge={skills.length > 0 ? `${skills.length} listed (At least 1 required)` : '0 listed — Required'}
            />
            {skills.length === 0 ? (
              <div className="p-4 bg-amber-50 border border-amber-200 rounded-xl text-amber-800 text-xs flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                <span>At least one skill is required for job eligibility. Add your technical competencies below.</span>
              </div>
            ) : (
              <div className="flex flex-wrap gap-2 min-h-[36px]">
                {skills.map((s, idx) => (
                  <span
                    key={idx}
                    className="px-3 py-1.5 rounded-xl bg-primary-50 text-primary-900 text-xs font-semibold border border-primary-200 flex items-center gap-1.5 group hover:border-primary-300 transition-all"
                  >
                    <span>{s}</span>
                    <button
                      type="button"
                      onClick={() => handleDeleteSkill(s)}
                      className="text-primary-400 hover:text-red-500 transition-colors cursor-pointer"
                      aria-label={`Remove skill ${s}`}
                      title="Remove skill"
                    >
                      <X className="h-3 w-3" aria-hidden="true" />
                    </button>
                  </span>
                ))}
              </div>
            )}

            <div className="flex items-center gap-2 pt-1">
              <div className="flex-1">
                <Input
                  aria-label="Add technical skill"
                  placeholder="Add skill (e.g. Python, React, PostgreSQL, Docker)…"
                  value={newSkill}
                  onChange={handleSkillInputChange}
                  onKeyDown={handleSkillInputKeyDown}
                  onPaste={handleSkillInputPaste}
                />
              </div>
              <Button type="button" size="sm" variant="secondary" icon={Plus} onClick={() => handleAddSkill()} disabled={skillSaving || !newSkill.trim()}>
                Add Skill
              </Button>
            </div>
          </Card>

          {/* 3. Work & Internship Experience (Optional for Freshers) */}
          <Card padding="lg" className="space-y-4">
            <SectionHeader
              icon={Briefcase}
              title="Work & Internship Experience"
              badge={experience.length > 0 ? `${experience.length} ${experience.length === 1 ? 'entry' : 'entries'}` : 'Optional for Freshers'}
              action={<Button size="sm" variant="outline" icon={Plus} onClick={() => setExpModal('add')}>Add Experience</Button>}
            />
            {experience.length === 0 ? (
              <div className="text-center py-6 text-slate-400 bg-slate-50 rounded-xl border border-dashed border-slate-200 space-y-1">
                <Briefcase className="h-7 w-7 mx-auto opacity-40 text-slate-400" />
                <p className="text-xs font-medium text-slate-600">No work experience listed.</p>
                <p className="text-[11px] text-slate-400">Fresh graduates are welcome to apply without prior work experience!</p>
              </div>
            ) : (
              <div className="space-y-3 divide-y divide-slate-100">
                {experience.map(exp => (
                  <div key={exp.id} className="pt-3 first:pt-0">
                    <div className="flex items-start justify-between gap-2">
                      <div className="space-y-0.5 min-w-0">
                        <h4 className="font-bold text-slate-900 text-sm">{exp.title}</h4>
                        <p className="text-xs font-semibold text-primary-600">{exp.company}{exp.location ? ` • ${exp.location}` : ''}</p>
                        <p className="text-[11px] font-mono text-slate-400">
                          {exp.startDate || exp.start_date || '—'} to {exp.isCurrent || exp.is_current ? 'Present' : (exp.endDate || exp.end_date || '—')}
                        </p>
                        {exp.description && <p className="text-xs text-slate-600 mt-1 leading-relaxed">{exp.description}</p>}
                      </div>
                      <div className="flex gap-1 shrink-0">
                        <button
                          type="button"
                          aria-label={`Edit experience ${exp.title}`}
                          onClick={() => setExpModal(normalizeExperienceForm(exp))}
                          className="p-1.5 text-slate-400 hover:text-primary-600 hover:bg-primary-50 rounded-lg transition-colors cursor-pointer"
                        >
                          <Edit2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                        <button
                          type="button"
                          aria-label={`Delete experience ${exp.title}`}
                          onClick={() => handleRequestDeleteEntry('experience', exp.id, `${exp.title}${exp.company ? ` at ${exp.company}` : ''}`)}
                          className="p-1.5 text-slate-400 hover:text-red-600 hover:bg-red-50 rounded-lg transition-colors cursor-pointer"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>

          {/* 4. Projects Portfolio (Optional) */}
          <Card padding="lg" className="space-y-4">
            <SectionHeader
              icon={FolderGit2}
              title="Projects Portfolio"
              badge={projects.length > 0 ? `${projects.length} ${projects.length === 1 ? 'project' : 'projects'}` : 'Optional'}
              action={<Button size="sm" variant="outline" icon={Plus} onClick={() => setProjModal('add')}>Add Project</Button>}
            />
            {projects.length === 0 ? (
              <div className="text-center py-6 text-slate-400 bg-slate-50 rounded-xl border border-dashed border-slate-200">
                <FolderGit2 className="h-7 w-7 mx-auto mb-1 opacity-40 text-slate-400" />
                <p className="text-xs text-slate-600 font-medium">No projects added yet.</p>
                <p className="text-[11px] text-slate-400">Showcase your capstone, GitHub repositories, or live applications.</p>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {projects.map(proj => (
                  <div key={proj.id} className="p-4 bg-slate-50 border border-slate-200 rounded-xl space-y-2 hover:border-primary-300 transition-colors">
                    <div className="flex items-start justify-between gap-2">
                      <h4 className="font-bold text-slate-900 text-sm truncate">{proj.title}</h4>
                      <div className="flex gap-1 shrink-0">
                        <button
                          type="button"
                          aria-label={`Edit project ${proj.title}`}
                          onClick={() => setProjModal(normalizeProjectForm(proj))}
                          className="p-1 text-slate-400 hover:text-primary-600 transition-colors cursor-pointer"
                        >
                          <Edit2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                        <button
                          type="button"
                          aria-label={`Delete project ${proj.title}`}
                          onClick={() => handleRequestDeleteEntry('project', proj.id, proj.title)}
                          className="p-1 text-slate-400 hover:text-red-600 transition-colors cursor-pointer"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      </div>
                    </div>
                    {proj.description && <p className="text-xs text-slate-600 leading-relaxed line-clamp-2">{proj.description}</p>}
                    {(proj.techStack || proj.tech_stack) && (
                      <div className="flex flex-wrap gap-1">
                        {(proj.techStack || proj.tech_stack).split(',').map((t, ti) => (
                          <span key={ti} className="px-2 py-0.5 bg-indigo-50 text-indigo-700 text-[10px] font-semibold rounded-md border border-indigo-100">{t.trim()}</span>
                        ))}
                      </div>
                    )}
                    <div className="flex items-center gap-3 pt-1 text-xs">
                      {(proj.repoUrl || proj.repo_url) && (
                        <a href={proj.repoUrl || proj.repo_url} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-slate-600 hover:text-slate-900 transition-colors">
                          <GitBranch className="h-3.5 w-3.5" /> Repo
                        </a>
                      )}
                      {(proj.demoUrl || proj.demo_url) && (
                        <a href={proj.demoUrl || proj.demo_url} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-primary-600 hover:text-primary-800 transition-colors font-medium">
                          <ExternalLink className="h-3.5 w-3.5" /> Live Demo
                        </a>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>

          {/* 5. Certifications & Credentials (Optional) */}
          <Card padding="lg" className="space-y-4">
            <SectionHeader
              icon={Award}
              title="Certifications & Credentials"
              badge={certifications.length > 0 ? `${certifications.length} ${certifications.length === 1 ? 'credential' : 'credentials'}` : 'Optional'}
              action={<Button size="sm" variant="outline" icon={Plus} onClick={() => setCertModal('add')}>Add Credential</Button>}
            />
            {certifications.length === 0 ? (
              <div className="text-center py-6 text-slate-400 bg-slate-50 rounded-xl border border-dashed border-slate-200">
                <Award className="h-7 w-7 mx-auto mb-1 opacity-40 text-slate-400" />
                <p className="text-xs text-slate-600 font-medium">No certifications listed.</p>
                <p className="text-[11px] text-slate-400">Add cloud certificates, degrees, or verified credentials.</p>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {certifications.map(cert => (
                  <div key={cert.id} className="p-3.5 bg-slate-50 border border-slate-200 rounded-xl space-y-1.5 hover:border-primary-300 transition-colors">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <h4 className="font-bold text-slate-900 text-xs truncate">{cert.name}</h4>
                        {cert.issuer && <p className="text-[11px] text-primary-600 font-semibold">{cert.issuer}</p>}
                        {cert.issueDate && <p className="text-[10px] text-slate-400 font-mono">Issued: {cert.issueDate}</p>}
                      </div>
                      <div className="flex gap-1 shrink-0">
                        <button
                          type="button"
                          aria-label={`Edit certification ${cert.name}`}
                          onClick={() => setCertModal(normalizeCertificationForm(cert))}
                          className="p-1 text-slate-400 hover:text-primary-600 transition-colors cursor-pointer"
                        >
                          <Edit2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                        <button
                          type="button"
                          aria-label={`Delete certification ${cert.name}`}
                          onClick={() => handleRequestDeleteEntry('certification', cert.id, cert.name)}
                          className="p-1 text-slate-400 hover:text-red-600 transition-colors cursor-pointer"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      </div>
                    </div>
                    {cert.credentialUrl && (
                      <a href={cert.credentialUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[11px] text-indigo-600 hover:underline">
                        <ExternalLink className="h-3 w-3" /> Verify Credential
                      </a>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>

        {/* RIGHT COLUMN: Mandatory Resume Onboarding & Readiness Checklist */}
        <div className="lg:col-span-4 space-y-6">

          {/* Mandatory Resume Onboarding Card */}
          <Card padding="lg" className="space-y-4 border-2 border-primary-200 shadow-md">
            <SectionHeader
              icon={FileText}
              title="Resume Onboarding"
              badge={resume ? 'Uploaded' : 'Mandatory *'}
            />

            {resumeUploadError && (
              <div className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs text-red-700 flex items-start gap-2">
                <AlertCircle className="h-4 w-4 shrink-0 text-red-600 mt-0.5" />
                <span className="flex-1">{resumeUploadError}</span>
              </div>
            )}

            {resumeUploading ? (
              <div className="p-6 border-2 border-dashed border-primary-300 rounded-2xl bg-primary-50/50 text-center space-y-3">
                <RefreshCw className="h-8 w-8 text-primary-600 animate-spin mx-auto" />
                <p className="text-xs font-bold text-slate-800">Processing & Extracting Resume…</p>
                <p className="text-[11px] text-slate-500">Storing in private storage & parsing candidate profile</p>
              </div>
            ) : resume ? (
              <div className="p-4 bg-slate-50 border border-slate-200 rounded-2xl space-y-3">
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-xl bg-primary-600 text-white flex items-center justify-center shrink-0 shadow-xs">
                    <FileCheck className="h-5 w-5" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-xs font-bold text-slate-900 truncate">{resume.filename || 'Resume'}</p>
                    <div className="flex items-center gap-2 mt-0.5">
                      <span className={`inline-flex items-center gap-1 text-[10px] font-bold ${resume.extraction_status === 'failed' ? 'text-amber-700' : 'text-emerald-700'}`}>
                        {resume.extraction_status === 'failed' ? <AlertTriangle className="h-3 w-3" /> : <CheckCircle2 className="h-3 w-3" />}
                        {resume.extraction_status === 'failed' ? 'Extraction Warning' : 'Verified & Parsed'}
                      </span>
                      {resume.file_type && <span className="text-[9px] uppercase font-mono px-1.5 py-0.5 bg-slate-200 rounded text-slate-700">{resume.file_type}</span>}
                    </div>
                  </div>
                </div>

                {/* Actions: Download private resume & Replace */}
                <div className="flex gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => handleDownloadResume(resume.id, resume.filename)}
                    disabled={downloadingResume}
                    className="flex-1 py-1.5 px-3 bg-white hover:bg-slate-100 border border-slate-200 rounded-xl text-xs font-semibold text-slate-700 flex items-center justify-center gap-1.5 transition-colors shadow-2xs cursor-pointer"
                  >
                    <Download className="h-3.5 w-3.5 text-slate-600" />
                    {downloadingResume ? 'Downloading…' : 'Download'}
                  </button>

                  <label className="flex-1 cursor-pointer">
                    <span className="w-full py-1.5 px-3 bg-white hover:bg-slate-100 border border-slate-200 rounded-xl text-xs font-semibold text-slate-700 flex items-center justify-center gap-1.5 transition-colors shadow-2xs">
                      Replace
                    </span>
                    <input type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" onChange={handleResumeUpload} className="hidden" />
                  </label>
                </div>

                {/* Re-extract button */}
                <button
                  type="button"
                  onClick={handleRetryExtraction}
                  disabled={reExtracting}
                  className="w-full py-1.5 px-3 bg-primary-50 hover:bg-primary-100 border border-primary-200 rounded-xl text-xs font-semibold text-primary-800 flex items-center justify-center gap-1.5 transition-colors"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${reExtracting ? 'animate-spin text-primary-600' : 'text-primary-700'}`} />
                  {reExtracting ? 'Re-extracting…' : 'Re-extract / Retry Parsing'}
                </button>
              </div>
            ) : (
              <label className="block p-6 border-2 border-dashed border-primary-300 hover:border-primary-500 rounded-2xl text-center space-y-3 cursor-pointer bg-primary-50/20 hover:bg-primary-50/40 transition-all group">
                <Upload className="h-8 w-8 text-primary-600 group-hover:scale-110 transition-transform mx-auto" />
                <div>
                  <p className="text-xs font-bold text-slate-900">Upload Valid Resume *</p>
                  <p className="text-[11px] text-slate-500 mt-0.5">Supports verified PDF (.pdf) & Word (.docx) up to 10MB</p>
                </div>
                <div className="inline-block px-3 py-1 bg-white border border-slate-200 text-primary-700 rounded-lg text-xs font-semibold shadow-2xs">
                  Browse Files
                </div>
                <input
                  type="file"
                  accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                  onChange={handleResumeUpload}
                  className="hidden"
                />
              </label>
            )}
          </Card>

          {/* Profile Completion Checklist Card */}
          <Card padding="lg" className="space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <ShieldCheck className={`h-5 w-5 ${isEligible ? 'text-emerald-600' : 'text-amber-500'}`} />
                <h3 className="font-bold text-slate-900 text-sm">Eligibility Checklist</h3>
              </div>
              <Badge variant={isEligible ? 'teal' : 'amber'} size="xs" className="font-bold">
                {isEligible ? 'Eligible to Apply (≥85%)' : 'Needs Action (<85%)'}
              </Badge>
            </div>

            <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/80 text-[11px] text-slate-600 space-y-1">
              <p className="font-semibold text-slate-800">
                Application Requirement: <span className="text-primary-700 font-bold font-mono">85% Minimum Score</span>
              </p>
              <p className="leading-relaxed">
                Mandatory profile items contribute <strong>85%</strong>. All mandatory fields must pass independently. Optional sections contribute <strong>15%</strong> to reach a 100% profile score, but candidates without professional experience or certifications can apply once mandatory items are satisfied.
              </p>
            </div>

            {/* Section 1: Mandatory Requirements (85%) */}
            <div className="space-y-2">
              <div className="flex justify-between items-center text-xs font-bold text-slate-800 pt-1">
                <span className="flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-primary-600"></span>
                  Mandatory Requirements (85% Total)
                </span>
                <span className="text-[11px] font-mono text-primary-700">Required</span>
              </div>

              {checklist.filter(item => item.required).map((item) => (
                <div
                  key={item.key}
                  className={`p-2.5 rounded-xl border text-xs flex flex-col gap-1 transition-colors ${
                    item.completed
                      ? 'bg-emerald-50/40 border-emerald-100 text-slate-800'
                      : 'bg-amber-50/70 border-amber-300 text-amber-950'
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2 min-w-0">
                      {item.completed ? (
                        <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
                      ) : (
                        <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0" />
                      )}
                      <span className={`truncate font-medium ${item.completed ? 'text-slate-800' : 'font-bold text-amber-900'}`}>
                        {item.label}
                      </span>
                    </div>

                    <div className="flex items-center gap-1.5 shrink-0 ml-2">
                      <span className="text-[10px] font-mono text-slate-500 font-semibold">{item.weight}%</span>
                    </div>
                  </div>

                  {!item.completed && item.guidance && (
                    <div className="pl-6 text-[10px] text-amber-800 flex items-center justify-between">
                      <span>{item.guidance}</span>
                      {item.target_section && (
                        <span className="font-semibold text-primary-700 shrink-0 ml-1">
                          ↳ {item.target_section}
                        </span>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>

            {/* Section 2: Optional Profile Suggestions (15%) */}
            <div className="space-y-2 pt-2 border-t border-slate-100">
              <div className="flex justify-between items-center text-xs font-bold text-slate-800">
                <span className="flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-teal-500"></span>
                  Optional Profile Suggestions (15% Total)
                </span>
                <span className="text-[10px] font-mono text-slate-400">Boosts to 100%</span>
              </div>

              {checklist.filter(item => !item.required).map((item) => (
                <div
                  key={item.key}
                  className={`p-2.5 rounded-xl border text-xs flex items-center justify-between transition-colors ${
                    item.completed
                      ? 'bg-emerald-50/40 border-emerald-100 text-slate-800'
                      : 'bg-slate-50 border-slate-100 text-slate-600'
                  }`}
                >
                  <div className="flex items-center gap-2 min-w-0">
                    {item.completed ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
                    ) : (
                      <div className="h-2 w-2 rounded-full bg-slate-300 ml-1 mr-1 shrink-0" />
                    )}
                    <span className={`truncate font-medium ${item.completed ? 'text-slate-800' : 'text-slate-600'}`}>
                      {item.label}
                    </span>
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0 ml-2">
                    <span className="text-[10px] font-mono text-teal-700 bg-teal-50 px-1.5 py-0.5 rounded font-semibold">
                      +{item.weight}%
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </Card>

          {/* AI Screening Readiness Advice Card */}
          <Card variant="dark" padding="lg" className="bg-slate-900 text-white space-y-3">
            <div className="flex items-center gap-2 text-teal-400 text-xs font-bold uppercase tracking-wider">
              <Sparkles className="h-4 w-4" />
              <span>AI Screening Readiness</span>
            </div>
            <p className="text-xs text-slate-300 leading-relaxed">
              When applying, your profile and resume are screened against job requirements across eligibility, skill matching, and semantic relevance.
            </p>
            <div className="pt-2 border-t border-slate-800 space-y-2 text-xs">
              <div className="flex justify-between text-slate-300">
                <span>Resume Uploaded</span>
                <span className={`font-bold font-mono ${resume ? 'text-teal-300' : 'text-amber-400'}`}>{resume ? 'Yes' : 'No'}</span>
              </div>
              <div className="flex justify-between text-slate-300">
                <span>Skills Added</span>
                <span className="font-bold font-mono text-teal-300">{skills.length}</span>
              </div>
              <div className="flex justify-between text-slate-300">
                <span>Application Readiness</span>
                <span className={`font-bold font-mono ${isEligible ? 'text-emerald-400' : 'text-amber-400'}`}>
                  {isEligible ? '100% Ready' : `${completionScore}% (Action needed)`}
                </span>
              </div>
            </div>
          </Card>
        </div>
      </div>

      {/* ── Modals ───────────────────────────────────────────── */}
      {expModal && (
        <ExperienceModal
          initial={expModal === 'add' ? null : expModal}
          onSave={handleSaveExperience}
          onClose={() => setExpModal(null)}
        />
      )}
      {projModal && (
        <ProjectModal
          initial={projModal === 'add' ? null : projModal}
          onSave={handleSaveProject}
          onClose={() => setProjModal(null)}
        />
      )}
      {certModal && (
        <CertificationModal
          initial={certModal === 'add' ? null : certModal}
          onSave={handleSaveCertification}
          onClose={() => setCertModal(null)}
        />
      )}
      <CandidateAvatarModal
        isOpen={avatarModalOpen}
        onClose={() => setAvatarModalOpen(false)}
        currentAvatarUrl={candidateAvatarUrl}
        hasAvatar={hasCandidateAvatar}
        candidateName={profileData.name}
        onSaved={handleAvatarSaved}
        onRemoved={handleAvatarRemoved}
      />

      <ConfirmDialog
        isOpen={Boolean(deleteConfirm)}
        onClose={() => {
          if (!deletingEntry) {
            setDeleteConfirm(null);
            setDeleteEntryError('');
          }
        }}
        onConfirm={handleConfirmDeleteEntry}
        title={
          deleteConfirm?.type === 'experience'
            ? 'Remove Work Experience'
            : deleteConfirm?.type === 'project'
            ? 'Remove Project'
            : 'Remove Certification'
        }
        description={deleteConfirm ? `Remove "${deleteConfirm.label}" from your profile?` : ''}
        consequences={[
          'This entry will be removed from your candidate profile and recruiter dossier.',
          'Profile completeness will be recalculated automatically.',
        ]}
        confirmLabel="Remove Entry"
        cancelLabel="Keep Entry"
        variant="danger"
        loading={deletingEntry}
        error={deleteEntryError}
      />

      <ConfirmDialog
        isOpen={discardPersonalConfirm}
        onClose={() => setDiscardPersonalConfirm(false)}
        onConfirm={() => {
          setDiscardPersonalConfirm(false);
          setIsEditing(false);
          setFormData(buildPersonalProfileForm(profileData));
          setProfileFieldErrors({});
          setError('');
        }}
        title="Discard Unsaved Profile Changes?"
        consequences={[
          'You have unsaved changes in Personal & Academic Information.',
          'Discarding will restore the last saved values.',
        ]}
        confirmLabel="Discard Changes"
        cancelLabel="Keep Editing"
        variant="warning"
      />
    </div>
  );
}
