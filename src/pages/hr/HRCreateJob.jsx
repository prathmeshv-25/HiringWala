import { useState, useEffect } from 'react';
import { useParams, useOutletContext, Link } from 'react-router-dom';
import Header from '../../components/layout/Header';
import JobForm from '../../components/jobs/JobForm';
import { apiFetch } from '../../config/api';
import { useAuth } from '../../context/AuthContext';
import { RefreshCw, AlertCircle, ArrowLeft } from 'lucide-react';
import Button from '../../components/ui/Button';
import { formatSalaryRange } from '../../utils/helpers';
import { normalizeExperienceLevel } from '../../utils/jobNormalization';

export default function HRCreateJob() {
  const { id } = useParams();
  const { onMenuToggle } = useOutletContext() || {};
  const { user, userOrganizations, activeOrganizationId } = useAuth();

  // Resolve the recruiter's registered company
  const activeOrg = userOrganizations?.find(
    (o) => o.id === activeOrganizationId || o.is_active
  );
  const registeredCompany =
    user?.companyName ||
    user?.company_name ||
    activeOrg?.name ||
    '';

  const [loading, setLoading] = useState(!!id);
  const [error, setError] = useState('');
  const [initialData, setInitialData] = useState(
    id ? null : { company: registeredCompany }
  );

  useEffect(() => {
    if (!id) {
      setInitialData({ company: registeredCompany });
      setLoading(false);
      return;
    }

    let isMounted = true;
    async function fetchJobToEdit() {
      setLoading(true);
      setError('');
      try {
        const res = await apiFetch(`/api/jobs/${id}`);
        if (isMounted && res?.data) {
          const j = res.data;
          setInitialData({
            id: j.id,
            title: j.title || '',
            company: j.company_name || j.company || registeredCompany,
            department: j.department || 'Engineering',
            location: j.location || 'Remote',
            workplaceType: j.workplace_type || 'Hybrid',
            jobType: j.employment_type || 'Full-Time',
            experienceLevel: normalizeExperienceLevel(j.experience_level),
            salaryCurrency: j.salary_currency || 'INR',
            salaryRange:
              j.salary_min != null || j.salary_max != null
                ? formatSalaryRange(j.salary_min, j.salary_max, j.salary_currency || 'INR')
                : '',
            salaryMin: j.salary_min,
            salaryMax: j.salary_max,
            description: j.description || '',
            requirements: j.qualifications ? j.qualifications.split('\n').filter(Boolean) : ['', ''],
            responsibilities: j.responsibilities ? j.responsibilities.split('\n').filter(Boolean) : ['', ''],
            requiredSkills: j.skills_required ? j.skills_required.split(',').map((s) => s.trim()).filter(Boolean) : [],
            status: j.status || 'Active',
            updatedAt: j.updated_at || j.created_at || '',
          });
        }
      } catch (err) {
        if (isMounted) setError(err.message || 'Failed to load job details for editing.');
      } finally {
        if (isMounted) setLoading(false);
      }
    }

    fetchJobToEdit();
    return () => {
      isMounted = false;
    };
  }, [id, registeredCompany]);

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center py-20 bg-white rounded-2xl border border-slate-200">
        <RefreshCw className="h-8 w-8 text-primary-500 animate-spin mb-3" />
        <p className="text-sm font-semibold text-slate-700">Loading position details…</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="p-8 bg-red-50 border border-red-200 rounded-2xl text-center space-y-4 max-w-lg mx-auto my-12">
        <AlertCircle className="h-8 w-8 text-red-500 mx-auto" />
        <h3 className="font-bold text-red-900 text-base">Error Loading Job</h3>
        <p className="text-xs text-red-700">{error}</p>
        <Link to="/hr/jobs">
          <Button variant="outline" size="sm" icon={ArrowLeft}>
            Back to All Jobs
          </Button>
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <Header
        title={id ? 'Edit Job Opening' : 'Create Job Posting'}
        subtitle="Specify position parameters and technical requirements to enable automated AI candidate scoring"
        onMenuToggle={onMenuToggle}
        showSearch={false}
      />
      <JobForm initialData={initialData} isEdit={!!id} />
    </div>
  );
}
