import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiFetch } from '../../config/api';
import { Sparkles, ArrowLeft, Plus, X, Building2, MapPin, IndianRupee, Briefcase, RefreshCw, AlertCircle } from 'lucide-react';
import Input from '../ui/Input';
import Select from '../ui/Select';
import Textarea from '../ui/Textarea';
import Button from '../ui/Button';
import Card from '../ui/Card';
import { parseSalaryRange, formatSalaryRange } from '../../utils/helpers';

export default function JobForm({ initialData, isEdit = false }) {
  const navigate = useNavigate();
  const { firebaseUser, user, userOrganizations, activeOrganizationId } = useAuth();

  // Resolve the current recruiter's registered company
  const activeOrg = userOrganizations?.find(
    (o) => o.id === activeOrganizationId || o.is_active
  );
  const registeredCompany =
    user?.companyName ||
    user?.company_name ||
    activeOrg?.name ||
    '';

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  const [formData, setFormData] = useState({
    title: initialData?.title || '',
    company: initialData?.company || registeredCompany,
    department: initialData?.department || 'Engineering',
    location: initialData?.location || 'Bengaluru',
    workplaceType: initialData?.workplaceType || 'Hybrid',
    jobType: initialData?.jobType || 'Full-Time',
    experienceLevel: initialData?.experienceLevel || 'Mid Level (2-4 yrs)',
    salaryRange: initialData?.salaryRange || '₹18 - ₹25 LPA',
    description: initialData?.description || '',
    requirements: initialData?.requirements || ['', '', ''],
    requiredSkills: initialData?.requiredSkills || ['React', 'Node.js', 'JavaScript'],
    responsibilities: initialData?.responsibilities || ['', ''],
    status: initialData?.status || 'Active',
  });

  // Sync initialData or registered company when auth profile hydrates asynchronously
  useEffect(() => {
    if (initialData) {
      setFormData((prev) => ({
        ...prev,
        title: initialData.title ?? prev.title,
        company: initialData.company || registeredCompany || prev.company,
        department: initialData.department ?? prev.department,
        location: initialData.location ?? prev.location,
        workplaceType: initialData.workplaceType ?? prev.workplaceType,
        jobType: initialData.jobType ?? prev.jobType,
        experienceLevel: initialData.experienceLevel ?? prev.experienceLevel,
        salaryRange: initialData.salaryRange ?? prev.salaryRange,
        description: initialData.description ?? prev.description,
        requirements: initialData.requirements ?? prev.requirements,
        requiredSkills: initialData.requiredSkills ?? prev.requiredSkills,
        responsibilities: initialData.responsibilities ?? prev.responsibilities,
        status: initialData.status ?? prev.status,
      }));
    } else if (!isEdit && registeredCompany) {
      setFormData((prev) => {
        if (!prev.company || prev.company === 'TechCorp India') {
          return { ...prev, company: registeredCompany };
        }
        return prev;
      });
    }
  }, [initialData, registeredCompany, isEdit]);

  const [newSkill, setNewSkill] = useState('');

  const handleAddSkill = () => {
    if (newSkill.trim() && !formData.requiredSkills.includes(newSkill.trim())) {
      setFormData({
        ...formData,
        requiredSkills: [...formData.requiredSkills, newSkill.trim()]
      });
      setNewSkill('');
    }
  };

  const handleRemoveSkill = (skillToRemove) => {
    setFormData({
      ...formData,
      requiredSkills: formData.requiredSkills.filter((s) => s !== skillToRemove)
    });
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!formData.title.trim()) {
      setError('Please provide a job title.');
      return;
    }

    setSubmitting(true);
    setError('');

    const skillsString = formData.requiredSkills.join(', ');
    const companyDisplay = formData.company?.trim() || registeredCompany || 'our team';
    const desc = formData.description?.trim() || `We are actively hiring a talented ${formData.title} to join ${companyDisplay} in the ${formData.department} department. This role involves building high-impact products and scalable applications.`;
    const respString = Array.isArray(formData.responsibilities)
      ? formData.responsibilities.filter(Boolean).join('\n')
      : (formData.responsibilities || '');
    const qualString = Array.isArray(formData.requirements)
      ? formData.requirements.filter(Boolean).join('\n')
      : (formData.requirements || '');

    const { salaryMin, salaryMax } = parseSalaryRange(formData.salaryRange);

    const backendPayload = {
      title: formData.title.trim(),
      department: formData.department || 'Engineering',
      location: formData.location || 'Bengaluru',
      workplaceType: formData.workplaceType || 'Hybrid',
      employmentType: formData.jobType || 'Full-time',
      experienceLevel: formData.experienceLevel || 'Mid Level (2-4 yrs)',
      experienceMin: 2.0,
      educationRequirement: "Bachelor's Degree",
      description: desc,
      responsibilities: respString,
      qualifications: qualString,
      skillsRequired: skillsString,
      salaryMin: salaryMin,
      salaryMax: salaryMax,
      salaryRange: formData.salaryRange,
      salaryCurrency: 'INR',
      status: formData.status || 'Active',
    };

    try {
      const endpoint = isEdit && initialData?.id ? `/api/jobs/${initialData.id}` : '/api/jobs';
      const method = isEdit && initialData?.id ? 'PUT' : 'POST';

      const res = await apiFetch(endpoint, {
        method,
        body: JSON.stringify(backendPayload),
      }, firebaseUser);

      if (res && res.success) {
        setSubmitting(false);
        navigate('/hr/jobs');
        return;
      }
      throw new Error(res?.message || 'Failed to save job position.');
    } catch (apiErr) {
      setError(apiErr.message || 'An error occurred while saving the job requisition.');
      setSubmitting(false);
    }
  };

  const parsedSalary = parseSalaryRange(formData.salaryRange);
  const salaryPreview =
    formData.salaryRange && formData.salaryRange.trim() && !/^competitive$/i.test(formData.salaryRange.trim())
      ? (parsedSalary.salaryMin || parsedSalary.salaryMax
          ? `Displays as: ${formatSalaryRange(parsedSalary.salaryMin, parsedSalary.salaryMax)}`
          : 'Displays as: Competitive')
      : 'e.g. 18 - 25 LPA, 15 LPA, or Competitive';

  return (
    <form onSubmit={handleSubmit} className="max-w-4xl mx-auto space-y-8">
      {/* Form Card Header */}
      <div className="flex items-center justify-between">
        <div>
          <button
            type="button"
            onClick={() => navigate('/hr/jobs')}
            className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-slate-900 transition-colors mb-2"
          >
            <ArrowLeft className="h-4 w-4" />
            Back to All Jobs
          </button>
          <h1 className="text-2xl font-bold text-slate-900">
            {isEdit ? 'Edit Job Opening' : 'Post New Position'}
          </h1>
          <p className="text-xs text-slate-500 mt-0.5">
            Set up job criteria to enable automatic AI candidate resume screening
          </p>
        </div>
        <div className="flex items-center gap-3">
          <Button type="button" variant="secondary" onClick={() => navigate('/hr/jobs')}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" icon={submitting ? RefreshCw : Sparkles} disabled={submitting}>
            {submitting ? 'Publishing…' : (isEdit ? 'Update Position' : 'Publish Job Posting')}
          </Button>
        </div>
      </div>

      {error && (
        <div className="p-4 bg-rose-50 border border-rose-200 rounded-xl text-xs font-semibold text-rose-800 flex items-center gap-2">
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
            placeholder={registeredCompany || "Your Registered Company"}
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
            required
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
            <h3 className="font-bold text-slate-900 text-base">2. Required Skills & Screening Criteria</h3>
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
          label="Job Description"
          placeholder="Provide a overview of the job role, team culture, and objectives..."
          rows={5}
          value={formData.description}
          onChange={(e) => setFormData({ ...formData, description: e.target.value })}
          required
        />
      </Card>
    </form>
  );
}
