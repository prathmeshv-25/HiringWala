import { useState, useEffect, useCallback } from 'react';
import { apiFetch } from '../../config/api';
import { Search, Sparkles, Filter, Briefcase, MapPin, Building2, CheckCircle2, RefreshCw, AlertCircle } from 'lucide-react';
import JobCard from '../../components/jobs/JobCard';
import JobFilters from '../../components/jobs/JobFilters';
import EmptyState from '../../components/ui/EmptyState';
import Button from '../../components/ui/Button';
import { formatSalaryRange } from '../../utils/helpers';
import { resolveJobCompanyLogoUrl } from '../../utils/companyBranding';

export default function CandidateJobs() {
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [searchQuery, setSearchQuery] = useState('');
  const [departmentFilter, setDepartmentFilter] = useState('');
  const [jobTypeFilter, setJobTypeFilter] = useState('');
  const [experienceFilter, setExperienceFilter] = useState('');
  const [workplaceFilter, setWorkplaceFilter] = useState('');

  const fetchJobs = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await apiFetch('/api/jobs');
      if (res && res.success && Array.isArray(res.data)) {
        const formatted = res.data.map((j) => ({
          id: j.id,
          title: j.title,
          company: j.company_name || 'Hiring Company',
          companyId: j.organization_id,
          companyLogo: resolveJobCompanyLogoUrl(j),
          department: j.department || 'Engineering',
          location: j.location || 'Bengaluru, India',
          workMode: j.workplace_type || 'Hybrid',
          workplaceType: j.workplace_type || 'Hybrid',
          employmentType: j.employment_type || 'Full-time',
          jobType: j.employment_type || 'Full-Time',
          experience: j.experience_level || '2-4 years',
          experienceLevel: j.experience_level || '2-4 years',
          salaryRange: formatSalaryRange(j.salary_min, j.salary_max),
          description: j.description || '',
          requiredSkills: j.skills_required
            ? j.skills_required.split(',').map((s) => s.trim()).filter(Boolean)
            : ['Problem Solving', 'Technical Skills'],
          status: j.status || 'Active',
          postedDate: j.created_at ? j.created_at.split('T')[0] : 'Recent',
          applicantsCount: j.applicants_count || 0,
        }));
        setJobs(formatted);
      } else {
        setJobs([]);
      }
    } catch (err) {
      setError(err.message || 'Failed to connect to jobs catalog.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchJobs();
  }, [fetchJobs]);

  const handleReset = () => {
    setSearchQuery('');
    setDepartmentFilter('');
    setJobTypeFilter('');
    setExperienceFilter('');
    setWorkplaceFilter('');
  };

  const filteredJobs = jobs.filter((job) => {
    if (job.status !== 'Active') return false;

    if (searchQuery) {
      const q = searchQuery.toLowerCase();
      const matchTitle = (job.title || '').toLowerCase().includes(q);
      const matchCompany = (job.company || '').toLowerCase().includes(q);
      const matchSkills = (job.requiredSkills || []).some((s) => s.toLowerCase().includes(q));
      const matchDesc = (job.description || '').toLowerCase().includes(q);
      if (!matchTitle && !matchCompany && !matchSkills && !matchDesc) return false;
    }

    if (departmentFilter && job.department !== departmentFilter) return false;
    if (jobTypeFilter && job.jobType !== jobTypeFilter) return false;
    if (experienceFilter && job.experienceLevel !== experienceFilter) return false;
    if (workplaceFilter && job.workplaceType !== workplaceFilter) return false;

    return true;
  });

  return (
    <div className="space-y-8">
      {/* Header Banner */}
      <div className="bg-gradient-to-r from-slate-900 via-primary-950 to-slate-900 rounded-3xl p-6 sm:p-10 text-white relative overflow-hidden shadow-xl">
        <div className="absolute top-0 right-0 w-80 h-80 bg-primary-500/10 rounded-full blur-3xl pointer-events-none" />
        <div className="relative z-10 max-w-2xl space-y-3">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-teal-500/20 text-teal-300 text-xs font-semibold border border-teal-500/30">
            <Sparkles className="h-4 w-4" />
            <span>AI Match Enabled Job Search</span>
          </div>
          <h1 className="text-3xl sm:text-4xl font-extrabold tracking-tight">
            Discover Your Next Career Move
          </h1>
          <p className="text-slate-300 text-sm leading-relaxed">
            Apply to verified roles at tech companies. HiringWala’s AI resume screening engine instantly matches your skills against position requirements.
          </p>
        </div>
      </div>

      {/* Search & Filter Controls */}
      <JobFilters
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        departmentFilter={departmentFilter}
        onDepartmentChange={setDepartmentFilter}
        jobTypeFilter={jobTypeFilter}
        onJobTypeChange={setJobTypeFilter}
        experienceFilter={experienceFilter}
        onExperienceChange={setExperienceFilter}
        workplaceFilter={workplaceFilter}
        onWorkplaceChange={setWorkplaceFilter}
        onReset={handleReset}
      />

      {/* Results Header */}
      <div className="flex items-center justify-between border-b border-slate-200 pb-4">
        <p className="text-sm font-semibold text-slate-700">
          Showing <span className="text-primary-600 font-bold font-mono">{filteredJobs.length}</span> Open Positions
        </p>
        <span className="text-xs text-slate-400">Live backend catalog</span>
      </div>

      {/* Loading State */}
      {loading && (
        <div className="flex flex-col items-center justify-center py-20 bg-white rounded-3xl border border-slate-200">
          <RefreshCw className="h-8 w-8 text-primary-500 animate-spin mb-3" />
          <p className="text-sm font-semibold text-slate-700">Loading open job positions…</p>
        </div>
      )}

      {/* Error State */}
      {!loading && error && (
        <div className="p-8 bg-red-50 border border-red-200 rounded-3xl text-center space-y-3 max-w-md mx-auto my-8">
          <AlertCircle className="h-8 w-8 text-red-500 mx-auto" />
          <h3 className="font-bold text-red-900 text-sm">Unable to Load Jobs</h3>
          <p className="text-xs text-red-700">{error}</p>
          <Button size="sm" variant="outline" icon={RefreshCw} onClick={fetchJobs}>
            Try Again
          </Button>
        </div>
      )}

      {/* Content State: Job Grid or Empty State */}
      {!loading && !error && (
        filteredJobs.length === 0 ? (
          <EmptyState
            icon={Briefcase}
            title={jobs.length === 0 ? "No open job postings currently" : "No matching job postings"}
            description={
              jobs.length === 0
                ? "There are currently no active job openings published. Please check back soon!"
                : "Try broadening your search keywords or clearing filter criteria."
            }
            actionLabel={jobs.length > 0 ? "Clear Filters" : undefined}
            onAction={jobs.length > 0 ? handleReset : undefined}
          />
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
            {filteredJobs.map((job) => (
              <JobCard key={job.id} job={job} isCandidate={true} />
            ))}
          </div>
        )
      )}
    </div>
  );
}
