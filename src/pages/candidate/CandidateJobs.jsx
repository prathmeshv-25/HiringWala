import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { useLocation, useSearchParams } from 'react-router-dom';
import { apiFetch } from '../../config/api';
import { useAuth } from '../../context/AuthContext';
import { Search, Sparkles, Filter, Briefcase, MapPin, Building2, CheckCircle2, RefreshCw, AlertCircle } from 'lucide-react';
import JobCard from '../../components/jobs/JobCard';
import JobFilters from '../../components/jobs/JobFilters';
import EmptyState from '../../components/ui/EmptyState';
import Button from '../../components/ui/Button';
import { formatSalaryRange, toLakhs } from '../../utils/helpers';
import { resolveJobCompanyLogoUrl } from '../../utils/companyBranding';

export default function CandidateJobs() {
  const location = useLocation();
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const [jobs, setJobs] = useState([]);
  const [appliedJobIds, setAppliedJobIds] = useState(() => new Set());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const mountedRef = useRef(true);
  const fetchSeqRef = useRef(0);

  const [searchQuery, setSearchQuery] = useState(() => searchParams.get('q') || '');
  const [departmentFilter, setDepartmentFilter] = useState(() => searchParams.get('dept') || '');
  const [jobTypeFilter, setJobTypeFilter] = useState(() => searchParams.get('type') || '');
  const [experienceFilter, setExperienceFilter] = useState(() => searchParams.get('exp') || '');
  const [workplaceFilter, setWorkplaceFilter] = useState(() => searchParams.get('workplace') || '');
  const [locationFilter, setLocationFilter] = useState(() => searchParams.get('loc') || '');
  const [salaryFilter, setSalaryFilter] = useState(() => searchParams.get('salary') || '');
  const [skillFilter, setSkillFilter] = useState(() => searchParams.get('skill') || '');

  useEffect(() => {
    const next = new URLSearchParams();
    if (searchQuery) next.set('q', searchQuery);
    if (departmentFilter) next.set('dept', departmentFilter);
    if (jobTypeFilter) next.set('type', jobTypeFilter);
    if (experienceFilter) next.set('exp', experienceFilter);
    if (workplaceFilter) next.set('workplace', workplaceFilter);
    if (locationFilter) next.set('loc', locationFilter);
    if (salaryFilter) next.set('salary', salaryFilter);
    if (skillFilter) next.set('skill', skillFilter);
    const nextStr = next.toString();
    const curStr = searchParams.toString();
    if (nextStr !== curStr) {
      setSearchParams(next, { replace: true });
    }
  }, [searchQuery, departmentFilter, jobTypeFilter, experienceFilter, workplaceFilter, locationFilter, salaryFilter, skillFilter, searchParams, setSearchParams]);

  const fetchJobs = useCallback(async () => {
    const seq = ++fetchSeqRef.current;
    setLoading(true);
    setError('');
    try {
      const [jobsRes, appsRes] = await Promise.all([
        apiFetch('/api/jobs'),
        user?.role === 'candidate'
          ? apiFetch('/api/applications/mine').catch(() => null)
          : Promise.resolve(null),
      ]);
      if (!mountedRef.current || seq !== fetchSeqRef.current) return;

      if (appsRes && appsRes.success && Array.isArray(appsRes.data)) {
        setAppliedJobIds(
          new Set(
            appsRes.data
              .filter((a) => String(a.status || '').toLowerCase() !== 'withdrawn')
              .map((a) => a.job_id)
              .filter(Boolean)
          )
        );
      }

      const res = jobsRes;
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
          salaryMin: j.salary_min,
          salaryMax: j.salary_max,
          salaryCurrency: j.salary_currency || 'INR',
          salaryRange: formatSalaryRange(j.salary_min, j.salary_max, j.salary_currency || 'INR'),
          description: j.description || '',
          requiredSkills: j.skills_required
            ? j.skills_required.split(',').map((s) => s.trim()).filter(Boolean)
            : [],
          status: j.status || 'Active',
          postedDate: j.created_at ? j.created_at.split('T')[0] : 'Recent',
          applicantsCount: j.applicants_count || 0,
        }));
        setJobs(formatted);
      } else {
        setJobs([]);
      }
    } catch (err) {
      if (!mountedRef.current || seq !== fetchSeqRef.current) return;
      setError(err.message || 'Failed to connect to jobs catalog.');
    } finally {
      if (mountedRef.current && seq === fetchSeqRef.current) {
        setLoading(false);
      }
    }
  }, [user?.role]);

  useEffect(() => {
    mountedRef.current = true;
    fetchJobs();
    return () => {
      mountedRef.current = false;
    };
  }, [fetchJobs]);

  const activeJobs = useMemo(() => jobs.filter((job) => job.status === 'Active'), [jobs]);
  const departmentsList = useMemo(
    () => Array.from(new Set(activeJobs.map((j) => j.department).filter(Boolean))).sort(),
    [activeJobs]
  );
  const locationsList = useMemo(
    () => Array.from(new Set(activeJobs.map((j) => j.location).filter(Boolean))).sort(),
    [activeJobs]
  );
  const skillsList = useMemo(
    () => Array.from(new Set(activeJobs.flatMap((j) => j.requiredSkills || []).filter(Boolean))).sort((a, b) => a.localeCompare(b)),
    [activeJobs]
  );

  const handleReset = () => {
    setSearchQuery('');
    setDepartmentFilter('');
    setJobTypeFilter('');
    setExperienceFilter('');
    setWorkplaceFilter('');
    setLocationFilter('');
    setSalaryFilter('');
    setSkillFilter('');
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

    if (departmentFilter && (job.department || '').toLowerCase() !== departmentFilter.toLowerCase()) return false;
    if (jobTypeFilter && (job.jobType || '').toLowerCase() !== jobTypeFilter.toLowerCase()) return false;
    if (experienceFilter) {
      const normExp = (job.experienceLevel || '').toLowerCase();
      const targetExp = experienceFilter.toLowerCase();
      if (normExp !== targetExp && !normExp.startsWith(targetExp) && !normExp.includes(targetExp)) {
        return false;
      }
    }
    if (workplaceFilter && (job.workplaceType || '').toLowerCase() !== workplaceFilter.toLowerCase()) return false;
    if (locationFilter && !(job.location || '').toLowerCase().includes(locationFilter.toLowerCase())) return false;
    if (skillFilter && !(job.requiredSkills || []).some((s) => s.toLowerCase() === skillFilter.toLowerCase())) return false;

    if (salaryFilter) {
      const hasDisclosed = Boolean(
        (job.salaryMin !== null && job.salaryMin !== undefined && String(job.salaryMin).trim() !== '') ||
        (job.salaryMax !== null && job.salaryMax !== undefined && String(job.salaryMax).trim() !== '')
      ) && !String(job.salaryRange || '').toLowerCase().includes('competitive');
      if (!hasDisclosed) return false;

      if (salaryFilter !== 'disclosed') {
        const minLpa = Number(salaryFilter);
        const curr = String(job.salaryCurrency || 'INR').toUpperCase();
        if (curr === 'USD' || String(job.salaryRange || '').includes('$')) {
          const usdThreshold = minLpa === 6 ? 40000 : minLpa === 12 ? 80000 : 120000;
          const parseUsd = (v) => {
            if (v === null || v === undefined || v === '') return 0;
            const n = Number(String(v).replace(/[^0-9.]/g, ''));
            if (!Number.isFinite(n) || n <= 0) return 0;
            return n < 1000 ? n * 1000 : n;
          };
          const maxUsd = Math.max(parseUsd(job.salaryMax), parseUsd(job.salaryMin));
          if (maxUsd < usdThreshold) return false;
        } else {
          const maxLpa = Math.max(toLakhs(job.salaryMax) || 0, toLakhs(job.salaryMin) || 0);
          if (maxLpa < minLpa) return false;
        }
      }
    }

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
        locationFilter={locationFilter}
        onLocationChange={setLocationFilter}
        salaryFilter={salaryFilter}
        onSalaryChange={setSalaryFilter}
        skillFilter={skillFilter}
        onSkillChange={setSkillFilter}
        departmentsList={departmentsList}
        locationsList={locationsList}
        skillsList={skillsList}
        onReset={handleReset}
      />

      {/* Results Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-4">
        <p className="text-sm font-semibold text-slate-700">
          Showing <span className="text-primary-600 font-bold font-mono">{filteredJobs.length}</span>{' '}
          Open {filteredJobs.length === 1 ? 'Position' : 'Positions'}
        </p>
        <span className="text-xs text-slate-500 font-medium">
          {filteredJobs.length === activeJobs.length
            ? `${activeJobs.length} total active roles`
            : `Filtered from ${activeJobs.length} active roles`}
        </span>
      </div>

      {/* Loading State */}
      {loading && (
        <div role="status" aria-label="Loading open job positions" className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {[1, 2, 3, 4, 5, 6].map((n) => (
            <div key={n} className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4 animate-pulse">
              <div className="flex items-center gap-3">
                <div className="h-11 w-11 rounded-xl bg-slate-200" />
                <div className="space-y-2 flex-1">
                  <div className="h-4 w-2/3 bg-slate-200 rounded" />
                  <div className="h-3 w-1/2 bg-slate-100 rounded" />
                </div>
              </div>
              <div className="h-3 w-full bg-slate-100 rounded" />
              <div className="h-3 w-5/6 bg-slate-100 rounded" />
              <div className="flex gap-2 pt-2">
                <div className="h-6 w-16 bg-slate-100 rounded-full" />
                <div className="h-6 w-20 bg-slate-100 rounded-full" />
              </div>
            </div>
          ))}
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
            {filteredJobs.map((rawJob) => {
              const job = {
                ...rawJob,
                isApplied: appliedJobIds.has(rawJob.id),
                backSearch: location.search,
              };
              return <JobCard key={job.id} job={job} isCandidate={true} />;
            })}
          </div>
        )
      )}
    </div>
  );
}
