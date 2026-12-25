import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  ArrowLeft,
  Building2,
  Clock,
  DollarSign,
  Eye,
  FileEdit,
  IndianRupee,
  MapPin,
  Plus,
  RefreshCw,
  Save,
  Sparkles,
  X,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { apiFetch } from '../../config/api';
import Input from '../ui/Input';
import Select from '../ui/Select';
import Textarea from '../ui/Textarea';
import Button from '../ui/Button';
import Card from '../ui/Card';
import Badge from '../ui/Badge';
import Modal from '../ui/Modal';
import ConfirmDialog from '../ui/ConfirmDialog';
import { formatSalaryRange, validateAndParseSalaryInput } from '../../utils/helpers';
import {
  adaptSalaryRangeForCurrencySwitch,
  getExperienceMinYears,
  getExperienceSelectOptions,
  JOB_CURRENCY_OPTIONS,
  normalizeExperienceLevel,
  resolveJobCurrency,
} from '../../utils/jobNormalization';

function buildInitialFormState(initialData, registeredCompany) {
  return {
    title: initialData?.title || '',
    company: initialData?.company || registeredCompany,
    department: initialData?.department || 'Engineering',
    location: initialData?.location ?? 'Bengaluru',
    workplaceType: initialData?.workplaceType || 'Hybrid',
    jobType: initialData?.jobType || 'Full-Time',
    experienceLevel: normalizeExperienceLevel(initialData?.experienceLevel),
    salaryCurrency: resolveJobCurrency(initialData),
    salaryRange: initialData?.salaryRange ?? '₹18 - ₹25 LPA',
    description: initialData?.description || '',
    requirementsText: Array.isArray(initialData?.requirements)
      ? initialData.requirements.filter(Boolean).join('\n')
      : (initialData?.qualifications || ''),
    requiredSkills: initialData?.requiredSkills || ['React', 'Node.js', 'JavaScript'],
    responsibilitiesText: Array.isArray(initialData?.responsibilities)
      ? initialData.responsibilities.filter(Boolean).join('\n')
      : (initialData?.responsibilities || ''),
    status: initialData?.status || 'Active',
  };
}

export default function JobForm({ initialData, isEdit = false }) {
  const navigate = useNavigate();
  const { firebaseUser, user, userOrganizations, activeOrganizationId } = useAuth();

  const activeOrg = userOrganizations?.find(
    (o) => o.id === activeOrganizationId || o.is_active
  );
  const registeredCompany =
    user?.companyName ||
    user?.company_name ||
    activeOrg?.name ||
    '';

  const [submittingMode, setSubmittingMode] = useState(null); // null | 'Draft' | 'Active'
  const [error, setError] = useState('');
  const [fieldErrors, setFieldErrors] = useState({});
  const [previewOpen, setPreviewOpen] = useState(false);
  const [discardDialogOpen, setDiscardDialogOpen] = useState(false);

  const initialSnapshot = useMemo(
    () => buildInitialFormState(initialData, registeredCompany),
    [initialData, registeredCompany]
  );

  const [formData, setFormData] = useState(initialSnapshot);
  const baselineJsonRef = useRef(JSON.stringify(initialSnapshot));

  useEffect(() => {
    const nextState = buildInitialFormState(initialData, registeredCompany);
    baselineJsonRef.current = JSON.stringify(nextState);
    const timer = setTimeout(() => {
      setFormData(nextState);
    }, 0);
    return () => clearTimeout(timer);
  }, [initialData, registeredCompany]);

  const isDirty = useMemo(
    () => JSON.stringify(formData) !== baselineJsonRef.current,
    [formData]
  );

  // Warn user before closing browser tab/reloading with unsaved changes
  useEffect(() => {
    if (!isDirty || submittingMode) return undefined;
    const handleBeforeUnload = (e) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [isDirty, submittingMode]);

  const [newSkill, setNewSkill] = useState('');

  const appendSkillsFromInput = (rawText) => {
    const parts = String(rawText || '')
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    if (parts.length === 0) return;
    setFormData((prev) => {
      const existingLower = new Set(prev.requiredSkills.map((s) => s.toLowerCase()));
      const next = [...prev.requiredSkills];
      parts.forEach((p) => {
        if (!existingLower.has(p.toLowerCase())) {
          existingLower.add(p.toLowerCase());
          next.push(p);
        }
      });
      return { ...prev, requiredSkills: next };
    });
  };

  const handleAddSkill = () => {
    if (!newSkill.trim()) return;
    appendSkillsFromInput(newSkill);
    setNewSkill('');
  };

  const handleSkillInputChange = (e) => {
    const val = e.target.value;
    if (val.includes(',')) {
      const segments = val.split(',');
      const trailing = segments.pop() ?? '';
      appendSkillsFromInput(segments.join(','));
      setNewSkill(trailing.trimStart());
    } else {
      setNewSkill(val);
    }
  };

  const handleRemoveSkill = (skillToRemove) => {
    setFormData({
      ...formData,
      requiredSkills: formData.requiredSkills.filter((s) => s !== skillToRemove),
    });
  };

  const handleSaveJob = async (targetStatus) => {
    setError('');
    setFieldErrors({});
    const nextFieldErrors = {};
    const titleTrimmed = formData.title.trim();
    const descTrimmed = (formData.description || '').trim();
    const locTrimmed = (formData.location || '').trim();

    if (titleTrimmed.length < 2) {
      nextFieldErrors.title = 'Please provide a job title (at least 2 characters).';
    }

    if (targetStatus !== 'Draft') {
      if (!locTrimmed) {
        nextFieldErrors.location = 'Please specify a job location before publishing.';
      }
      if (descTrimmed.length < 10) {
        nextFieldErrors.description = 'Please enter a job description (at least 10 characters) before publishing. You can Save as Draft if incomplete.';
      }
    }

    if (Object.keys(nextFieldErrors).length > 0) {
      setFieldErrors(nextFieldErrors);
      setError(nextFieldErrors.title || nextFieldErrors.location || nextFieldErrors.description);
      return;
    }

    const submitCurrency = resolveJobCurrency(formData);
    const salaryValidation = validateAndParseSalaryInput(formData.salaryRange, submitCurrency, {
      strictCurrency: true,
    });
    if (!salaryValidation.valid) {
      setError(salaryValidation.error || 'Please enter a valid salary range.');
      return;
    }

    setSubmittingMode(targetStatus);
    const skillsString = formData.requiredSkills.join(', ');
    const respString = (formData.responsibilitiesText || '').trim();
    const qualString = (formData.requirementsText || '').trim();

    const { salaryMin, salaryMax } = salaryValidation;

    const backendPayload = {
      title: titleTrimmed,
      department: formData.department || 'Engineering',
      location: locTrimmed || (targetStatus === 'Draft' ? null : 'Bengaluru'),
      workplaceType: formData.workplaceType || 'Hybrid',
      employmentType: formData.jobType || 'Full-time',
      experienceLevel: normalizeExperienceLevel(formData.experienceLevel),
      experienceMin: getExperienceMinYears(formData.experienceLevel),
      educationRequirement: "Bachelor's Degree",
      description: descTrimmed,
      responsibilities: respString,
      qualifications: qualString,
      skillsRequired: skillsString,
      salaryMin,
      salaryMax,
      salaryRange: formData.salaryRange,
      salaryCurrency: submitCurrency,
      status: targetStatus,
    };

    try {
      const endpoint = isEdit && initialData?.id ? `/api/jobs/${initialData.id}` : '/api/jobs';
      const method = isEdit && initialData?.id ? 'PUT' : 'POST';

      const res = await apiFetch(
        endpoint,
        {
          method,
          body: JSON.stringify(backendPayload),
        },
        firebaseUser
      );

      if (res && res.success) {
        baselineJsonRef.current = JSON.stringify(formData);
        setSubmittingMode(null);
        setPreviewOpen(false);
        navigate('/hr/jobs');
        return;
      }
      throw new Error(res?.message || 'Failed to save job position.');
    } catch (apiErr) {
      setError(apiErr.message || 'An error occurred while saving the job requisition.');
      setSubmittingMode(null);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    const defaultSubmitStatus = isEdit && (initialData?.status || '').toLowerCase() === 'closed'
      ? 'Closed'
      : 'Active';
    handleSaveJob(defaultSubmitStatus);
  };

  const handleRequestCancel = () => {
    if (isDirty) {
      setDiscardDialogOpen(true);
    } else {
      navigate('/hr/jobs');
    }
  };

  const effectiveSalaryCurrency = resolveJobCurrency(formData);
  const salaryCheck = validateAndParseSalaryInput(formData.salaryRange, effectiveSalaryCurrency, {
    strictCurrency: true,
  });
  const parsedSalary = salaryCheck;
  const experienceOptions = getExperienceSelectOptions(formData.experienceLevel);
  const currencyOptions = JOB_CURRENCY_OPTIONS.some((o) => o.value === effectiveSalaryCurrency)
    ? JOB_CURRENCY_OPTIONS
    : [...JOB_CURRENCY_OPTIONS, { value: effectiveSalaryCurrency, label: effectiveSalaryCurrency }];
  const salaryPreview = !salaryCheck.valid
    ? salaryCheck.error
    : formData.salaryRange && formData.salaryRange.trim() && !/^(?:competitive|negotiable|tbd|—|-)$/i.test(formData.salaryRange.trim())
      ? (parsedSalary.salaryMin != null || parsedSalary.salaryMax != null
          ? `Displays as: ${formatSalaryRange(parsedSalary.salaryMin, parsedSalary.salaryMax, effectiveSalaryCurrency)}`
          : 'Displays as: Competitive')
      : effectiveSalaryCurrency === 'USD'
        ? 'e.g. $80k - $120k, $95,000, or Competitive'
        : 'e.g. 12.25 - 18.5 LPA, 15 LPA, or Competitive';

  const isDraftRecord = (initialData?.status || '').toLowerCase() === 'draft';
  const showDraftButton = !isEdit || isDraftRecord;
  const submitting = Boolean(submittingMode);
  const formattedUpdated = initialData?.updatedAt
    ? new Date(initialData.updatedAt).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
    : null;

  return (
    <form onSubmit={handleSubmit} className="max-w-4xl mx-auto space-y-8" noValidate>
      {/* Form Card Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <button
            type="button"
            onClick={handleRequestCancel}
            className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-slate-900 transition-colors mb-2"
          >
            <ArrowLeft className="h-4 w-4" />
            Back to All Jobs
          </button>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-2xl font-bold text-slate-900">
              {isEdit ? (isDraftRecord ? 'Edit Draft Job Opening' : 'Edit Job Opening') : 'Post New Position'}
            </h1>
            {isDraftRecord && (
              <Badge variant="warning" size="sm">Draft</Badge>
            )}
            {isDirty && (
              <Badge variant="default" size="sm">Unsaved changes</Badge>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500 mt-1">
            <span>Set up job criteria to enable automatic AI candidate resume screening</span>
            {formattedUpdated && (
              <span className="inline-flex items-center gap-1 text-slate-400">
                <Clock className="h-3 w-3" />
                Last updated: {formattedUpdated}
              </span>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Button type="button" variant="secondary" size="sm" onClick={handleRequestCancel} disabled={submitting}>
            Cancel
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            icon={Eye}
            onClick={() => setPreviewOpen(true)}
            disabled={submitting}
          >
            Preview
          </Button>
          {showDraftButton && (
            <Button
              type="button"
              variant="secondary"
              size="sm"
              icon={submittingMode === 'Draft' ? RefreshCw : Save}
              disabled={submitting}
              onClick={() => handleSaveJob('Draft')}
            >
              {submittingMode === 'Draft'
                ? 'Saving Draft…'
                : isDraftRecord
                ? 'Save Draft'
                : 'Save as Draft'}
            </Button>
          )}
          <Button
            type="submit"
            variant="primary"
            size="sm"
            icon={submittingMode === 'Active' ? RefreshCw : Sparkles}
            disabled={submitting}
          >
            {submittingMode === 'Active'
              ? 'Publishing…'
              : isDraftRecord
              ? 'Publish Job'
              : isEdit
              ? 'Update Position'
              : 'Publish Job Posting'}
          </Button>
        </div>
      </div>

      {error && (
        <div role="alert" className="p-4 bg-rose-50 border border-rose-200 rounded-xl text-xs font-semibold text-rose-800 flex items-center gap-2">
          <AlertCircle className="h-4 w-4 text-rose-600 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Main Details Section */}
      <Card padding="lg" className="space-y-6">
        <h3 className="font-bold text-slate-900 text-base border-b border-slate-100 pb-3">
          1. Basic Job Information
        </h3>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <Input
            label="Job Title"
            placeholder="e.g. Senior Frontend Engineer"
            value={formData.title}
            error={fieldErrors.title}
            onChange={(e) => {
              setFormData({ ...formData, title: e.target.value });
              if (fieldErrors.title) setFieldErrors((p) => ({ ...p, title: undefined }));
            }}
            required
          />
          <Input
            label="Company Name"
            placeholder={registeredCompany || 'Your Registered Company'}
            icon={Building2}
            value={registeredCompany || formData.company}
            readOnly={Boolean(registeredCompany)}
            onChange={(e) => {
              if (!registeredCompany) {
                setFormData({ ...formData, company: e.target.value });
              }
            }}
            helperText={
              registeredCompany
                ? `Automatically linked to active workspace: ${registeredCompany}`
                : undefined
            }
            className={registeredCompany ? 'bg-slate-50 text-slate-600 cursor-default' : ''}
            required
          />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <Select
            label="Department"
            options={['Engineering', 'Product', 'Design', 'Data Science', 'Marketing', 'Sales']}
            value={formData.department}
            onChange={(e) => setFormData({ ...formData, department: e.target.value })}
          />
          <Select
            label="Workplace Model"
            options={['On-site', 'Hybrid', 'Remote']}
            value={formData.workplaceType}
            onChange={(e) => setFormData({ ...formData, workplaceType: e.target.value })}
          />
          <Select
            label="Job Type"
            options={['Full-Time', 'Internship', 'Contract', 'Part-Time']}
            value={formData.jobType}
            onChange={(e) => setFormData({ ...formData, jobType: e.target.value })}
          />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          <Input
            label="Location"
            placeholder="e.g. Bengaluru, KA"
            icon={MapPin}
            value={formData.location}
            error={fieldErrors.location}
            onChange={(e) => {
              setFormData({ ...formData, location: e.target.value });
              if (fieldErrors.location) setFieldErrors((p) => ({ ...p, location: undefined }));
            }}
          />
          <Select
            label="Experience Level"
            options={experienceOptions}
            value={formData.experienceLevel}
            onChange={(e) => setFormData({ ...formData, experienceLevel: e.target.value })}
          />
          <Select
            label="Currency"
            options={currencyOptions}
            placeholder=""
            value={effectiveSalaryCurrency}
            onChange={(e) => {
              const nextCurrency = e.target.value;
              setFormData((prev) => ({
                ...prev,
                salaryCurrency: nextCurrency,
                salaryRange: adaptSalaryRangeForCurrencySwitch(
                  prev.salaryRange,
                  prev.salaryCurrency,
                  nextCurrency
                ),
              }));
            }}
          />
          <Input
            label={effectiveSalaryCurrency === 'USD' ? 'Salary Range (USD)' : 'Salary Range (LPA)'}
            placeholder={effectiveSalaryCurrency === 'USD' ? 'e.g. $80k - $120k or $95,000' : 'e.g. ₹12.25 - ₹25 LPA or 18 - 25'}
            icon={effectiveSalaryCurrency === 'USD' ? DollarSign : IndianRupee}
            value={formData.salaryRange}
            onChange={(e) => setFormData({ ...formData, salaryRange: e.target.value })}
            error={!salaryCheck.valid ? salaryCheck.error : undefined}
            helperText={salaryCheck.valid ? salaryPreview : undefined}
          />
        </div>
      </Card>

      {/* Required Skills & AI Screening Weights */}
      <Card padding="lg" className="space-y-6">
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <div>
            <h3 className="font-bold text-slate-900 text-base">2. Required Skills &amp; Screening Criteria</h3>
            <p className="text-xs text-slate-500">AI engine will compare candidate resumes against these target skills</p>
          </div>
          <span className="px-2.5 py-1 rounded-full text-xs font-bold bg-primary-100 text-primary-700">
            AI Screening Active
          </span>
        </div>

        {/* Skill Pills */}
        <div>
          <label className="block text-sm font-medium text-slate-700 mb-2">Target Technical Skills</label>
          <div className="flex flex-wrap gap-2 mb-3">
            {formData.requiredSkills.map((skill) => (
              <span
                key={skill}
                className="inline-flex items-center gap-1.5 px-3 py-1 rounded-xl bg-primary-50 text-primary-700 text-xs font-semibold border border-primary-200"
              >
                {skill}
                <button
                  type="button"
                  aria-label={`Remove skill ${skill}`}
                  onClick={() => handleRemoveSkill(skill)}
                  className="hover:text-red-500 transition-colors cursor-pointer"
                >
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </span>
            ))}
          </div>

          <div className="flex gap-2 max-w-md">
            <Input
              placeholder="Add skills (comma-separated or Enter, e.g. TypeScript, AWS)"
              value={newSkill}
              onChange={handleSkillInputChange}
              onBlur={() => {
                if (newSkill.trim()) handleAddSkill();
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  handleAddSkill();
                }
              }}
            />
            <Button type="button" variant="secondary" onClick={handleAddSkill} icon={Plus}>
              Add
            </Button>
          </div>
        </div>

        <Textarea
          label="Job Description (Required before publishing; optional in drafts)"
          placeholder="Provide an overview of the job role, team culture, and objectives..."
          rows={5}
          value={formData.description}
          error={fieldErrors.description}
          onChange={(e) => {
            setFormData({ ...formData, description: e.target.value });
            if (fieldErrors.description) setFieldErrors((p) => ({ ...p, description: undefined }));
          }}
        />

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <Textarea
            label="Key Responsibilities (Optional, one per line)"
            placeholder={"Design resilient backend APIs\nMentor junior engineers & lead architecture reviews"}
            rows={4}
            value={formData.responsibilitiesText}
            onChange={(e) => setFormData({ ...formData, responsibilitiesText: e.target.value })}
          />
          <Textarea
            label="Qualifications & Requirements (Optional, one per line)"
            placeholder={"2+ years Python / FastAPI experience\nProduction PostgreSQL & cloud deployment experience"}
            rows={4}
            value={formData.requirementsText}
            onChange={(e) => setFormData({ ...formData, requirementsText: e.target.value })}
          />
        </div>
      </Card>

      {/* Bottom Sticky/Inline Form Footer */}
      <div className="flex flex-wrap items-center justify-end gap-2.5 pt-2">
        <Button type="button" variant="secondary" size="sm" onClick={handleRequestCancel} disabled={submitting}>
          Cancel
        </Button>
        {showDraftButton && (
          <Button
            type="button"
            variant="secondary"
            size="sm"
            icon={submittingMode === 'Draft' ? RefreshCw : Save}
            disabled={submitting}
            onClick={() => handleSaveJob('Draft')}
          >
            {submittingMode === 'Draft' ? 'Saving Draft…' : isDraftRecord ? 'Save Draft' : 'Save as Draft'}
          </Button>
        )}
        <Button
          type="submit"
          variant="primary"
          size="sm"
          icon={submittingMode === 'Active' ? RefreshCw : Sparkles}
          disabled={submitting}
        >
          {submittingMode === 'Active'
            ? 'Publishing…'
            : isDraftRecord
            ? 'Publish Job'
            : isEdit
            ? 'Update Position'
            : 'Publish Job Posting'}
        </Button>
      </div>

      {/* Draft Preview Modal */}
      <Modal
        isOpen={previewOpen}
        onClose={() => setPreviewOpen(false)}
        title={formData.title.trim() || 'Untitled Job Draft'}
        description={`${formData.company || registeredCompany || 'Organization'} • Draft Preview (Not visible to candidates until published)`}
        size="lg"
        footer={
          <>
            <Button type="button" variant="secondary" size="sm" onClick={() => setPreviewOpen(false)}>
              Close Preview
            </Button>
            {showDraftButton && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                icon={FileEdit}
                onClick={() => handleSaveJob('Draft')}
                disabled={submitting}
              >
                Save as Draft
              </Button>
            )}
            <Button
              type="button"
              variant="primary"
              size="sm"
              icon={Sparkles}
              onClick={() => handleSaveJob('Active')}
              disabled={submitting}
            >
              Publish Job
            </Button>
          </>
        }
      >
        <div className="space-y-4 text-xs">
          <div className="flex flex-wrap gap-2">
            <Badge variant="warning" size="sm">Preview Mode</Badge>
            <Badge variant="primary" size="sm">{formData.department || 'Engineering'}</Badge>
            <Badge variant="default" size="sm">{formData.workplaceType || 'Hybrid'}</Badge>
            <Badge variant="default" size="sm">{formData.jobType || 'Full-Time'}</Badge>
            <Badge variant="teal" size="sm">
              {parsedSalary.salaryMin || parsedSalary.salaryMax
                ? formatSalaryRange(parsedSalary.salaryMin, parsedSalary.salaryMax, effectiveSalaryCurrency)
                : 'Competitive'}
            </Badge>
          </div>

          <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-1">
            <p className="font-semibold text-slate-800">Location &amp; Experience</p>
            <p className="text-slate-600">
              {formData.location || 'Location not set yet'} · {formData.experienceLevel}
            </p>
          </div>

          <div>
            <p className="font-bold text-slate-900 mb-1.5">Required Technical Skills</p>
            {formData.requiredSkills.length > 0 ? (
              <div className="flex flex-wrap gap-1.5">
                {formData.requiredSkills.map((sk) => (
                  <span key={sk} className="px-2.5 py-1 rounded-lg bg-primary-50 text-primary-700 font-semibold border border-primary-100">
                    {sk}
                  </span>
                ))}
              </div>
            ) : (
              <p className="text-slate-400 italic">No target skills specified yet.</p>
            )}
          </div>

          <div>
            <p className="font-bold text-slate-900 mb-1.5">Job Description</p>
            <p className="text-slate-700 whitespace-pre-wrap leading-relaxed bg-slate-50 p-3.5 rounded-xl border border-slate-200">
              {formData.description.trim() || 'No description entered yet. A minimum of 10 characters is required before publishing.'}
            </p>
          </div>
        </div>
      </Modal>

      {/* Unsaved Changes Warning Dialog */}
      <ConfirmDialog
        isOpen={discardDialogOpen}
        onClose={() => setDiscardDialogOpen(false)}
        onConfirm={() => {
          setDiscardDialogOpen(false);
          navigate('/hr/jobs');
        }}
        title="Discard Unsaved Changes?"
        consequences={[
          'You have unsaved edits on this job requisition.',
          'Leaving now will discard changes unless you Save as Draft first.',
        ]}
        confirmLabel="Discard & Leave"
        cancelLabel="Keep Editing"
        variant="warning"
      />
    </form>
  );
}
