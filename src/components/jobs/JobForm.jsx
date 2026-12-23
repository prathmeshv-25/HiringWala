import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  ArrowLeft,
  Building2,
  Clock,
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
import { parseSalaryRange, formatSalaryRange } from '../../utils/helpers';

function buildInitialFormState(initialData, registeredCompany) {
  return {
    title: initialData?.title || '',
    company: initialData?.company || registeredCompany,
    department: initialData?.department || 'Engineering',
    location: initialData?.location ?? 'Bengaluru',
    workplaceType: initialData?.workplaceType || 'Hybrid',
    jobType: initialData?.jobType || 'Full-Time',
    experienceLevel: initialData?.experienceLevel || 'Mid Level (2-4 yrs)',
    salaryRange: initialData?.salaryRange ?? '₹18 - ₹25 LPA',
    description: initialData?.description || '',
    requirements: initialData?.requirements || ['', '', ''],
    requiredSkills: initialData?.requiredSkills || ['React', 'Node.js', 'JavaScript'],
    responsibilities: initialData?.responsibilities || ['', ''],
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

  const handleAddSkill = () => {
    const trimmed = newSkill.trim();
    if (trimmed && !formData.requiredSkills.includes(trimmed)) {
      setFormData({
        ...formData,
        requiredSkills: [...formData.requiredSkills, trimmed],
      });
      setNewSkill('');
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
    const titleTrimmed = formData.title.trim();
    const descTrimmed = (formData.description || '').trim();
    const locTrimmed = (formData.location || '').trim();

    if (titleTrimmed.length < 2) {
      setError('Please provide a job title (at least 2 characters).');
      return;
    }

    if (targetStatus !== 'Draft') {
      if (!locTrimmed) {
        setError('Please specify a job location before publishing.');
        return;
      }
      if (descTrimmed.length < 10) {
        setError('Please enter a job description (at least 10 characters) before publishing. You can Save as Draft if incomplete.');
        return;
      }
    }

    setSubmittingMode(targetStatus);
    const skillsString = formData.requiredSkills.join(', ');
    const respString = Array.isArray(formData.responsibilities)
      ? formData.responsibilities.filter(Boolean).join('\n')
      : (formData.responsibilities || '');
    const qualString = Array.isArray(formData.requirements)
      ? formData.requirements.filter(Boolean).join('\n')
      : (formData.requirements || '');

    const { salaryMin, salaryMax } = parseSalaryRange(formData.salaryRange);

    const backendPayload = {
      title: titleTrimmed,
      department: formData.department || 'Engineering',
      location: locTrimmed || (targetStatus === 'Draft' ? null : 'Bengaluru'),
      workplaceType: formData.workplaceType || 'Hybrid',
      employmentType: formData.jobType || 'Full-time',
      experienceLevel: formData.experienceLevel || 'Mid Level (2-4 yrs)',
      experienceMin: 2.0,
      educationRequirement: "Bachelor's Degree",
      description: descTrimmed,
      responsibilities: respString,
      qualifications: qualString,
      skillsRequired: skillsString,
      salaryMin,
      salaryMax,
      salaryRange: formData.salaryRange,
      salaryCurrency: 'INR',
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

  const parsedSalary = parseSalaryRange(formData.salaryRange);
  const salaryPreview =
    formData.salaryRange && formData.salaryRange.trim() && !/^competitive$/i.test(formData.salaryRange.trim())
      ? (parsedSalary.salaryMin || parsedSalary.salaryMax
          ? `Displays as: ${formatSalaryRange(parsedSalary.salaryMin, parsedSalary.salaryMax)}`
          : 'Displays as: Competitive')
      : 'e.g. 18 - 25 LPA, 15 LPA, or Competitive';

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
            onChange={(e) => setFormData({ ...formData, title: e.target.value })}
            required
          />
          <Input
            label="Company Name"
            placeholder={registeredCompany || 'Your Registered Company'}
            icon={Building2}
            value={formData.company}
            onChange={(e) => setFormData({ ...formData, company: e.target.value })}
            helperText={registeredCompany ? `Registered organization: ${registeredCompany}` : undefined}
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

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <Input
            label="Location"
            placeholder="e.g. Bengaluru, KA"
            icon={MapPin}
            value={formData.location}
            onChange={(e) => setFormData({ ...formData, location: e.target.value })}
          />
          <Select
            label="Experience Level"
            options={['Entry Level (0-1 yrs)', 'Mid Level (2-4 yrs)', 'Senior Level (5+ yrs)', 'Lead / Manager (8+ yrs)']}
            value={formData.experienceLevel}
            onChange={(e) => setFormData({ ...formData, experienceLevel: e.target.value })}
          />
          <Input
            label="Salary Range (LPA)"
            placeholder="e.g. ₹18 - ₹25 LPA or 18 - 25"
            icon={IndianRupee}
            value={formData.salaryRange}
            onChange={(e) => setFormData({ ...formData, salaryRange: e.target.value })}
            helperText={salaryPreview}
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
                  onClick={() => handleRemoveSkill(skill)}
                  className="hover:text-red-500 transition-colors"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </span>
            ))}
          </div>

          <div className="flex gap-2 max-w-md">
            <Input
              placeholder="Add skill (e.g. TypeScript, GraphQL, AWS)"
              value={newSkill}
              onChange={(e) => setNewSkill(e.target.value)}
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
          onChange={(e) => setFormData({ ...formData, description: e.target.value })}
        />
      </Card>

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
                ? formatSalaryRange(parsedSalary.salaryMin, parsedSalary.salaryMax)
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
