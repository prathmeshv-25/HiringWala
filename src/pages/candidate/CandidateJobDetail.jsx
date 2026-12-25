import { useState, useEffect } from 'react';
import { useParams, Link, useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiFetch } from '../../config/api';
import {
  Building2,
  MapPin,
  IndianRupee,
  DollarSign,
  Briefcase,
  Clock,
  Sparkles,
  ArrowLeft,
  CheckCircle2,
  Check,
  Send,
  BrainCircuit,
  Share2,
  RefreshCw,
  AlertCircle,
  AlertTriangle
} from 'lucide-react';
import Card from '../../components/ui/Card';
import Badge from '../../components/ui/Badge';
import Button from '../../components/ui/Button';
import ProgressRing from '../../components/ui/ProgressRing';
import EmptyState from '../../components/ui/EmptyState';
import CompanyLogo from '../../components/ui/CompanyLogo';
import { formatSalaryRange, getStatusConfig } from '../../utils/helpers';
import { resolveJobCompanyLogoUrl } from '../../utils/companyBranding';

export default function CandidateJobDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const { user } = useAuth();

  const [job, setJob] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [existingApp, setExistingApp] = useState(null);
  const [candidateProfile, setCandidateProfile] = useState(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let isMounted = true;

    async function loadJobAndContext() {
      setLoading(true);
      setError('');
      try {
        const res = await apiFetch(`/api/jobs/${id}`);
        if (!res || !res.success || !res.data) {
          throw new Error('Position not found');
        }

        const j = res.data;
        if (isMounted) {
          setJob({
            id: j.id,
            title: j.title,
            company: j.company_name || j.company || 'Hiring Company',
            companyId: j.organization_id || null,
            companyLogo: resolveJobCompanyLogoUrl(j),
            department: j.department || 'Engineering',
            location: j.location || 'Bengaluru, India',
            workMode: j.workplace_type || 'Hybrid',
            workplaceType: j.workplace_type || 'Hybrid',
            employmentType: j.employment_type || 'Full-time',
            jobType: j.employment_type || 'Full-Time',
            experience: j.experience_level || '2-4 years',
            experienceLevel: j.experience_level || '2-4 years',
            salaryRange: formatSalaryRange(j.salary_min, j.salary_max, j.salary_currency || 'INR'),
            description: j.description || '',
            responsibilities: j.responsibilities ? j.responsibilities.split('\n').filter(Boolean) : [],
            requirements: j.qualifications ? j.qualifications.split('\n').filter(Boolean) : [],
            requiredSkills: j.skills_required
              ? j.skills_required.split(',').map((s) => s.trim()).filter(Boolean)
              : [],
            status: j.status || 'Active',
            postedDate: j.created_at ? j.created_at.split('T')[0] : 'Recent',
            applicantsCount: j.applicants_count || 0,
          });
        }

        // Fetch application status for this candidate if authenticated
        if (user) {
          try {
            const appsRes = await apiFetch('/api/applications/mine');
            if (isMounted && appsRes?.data) {
              const appMatch = appsRes.data.find((a) => String(a.job_id || a.jobId) === String(id));
              setExistingApp(appMatch || null);
            }
          } catch (_) {}

          try {
            const profRes = await apiFetch('/api/candidate/profile');
            if (isMounted && profRes?.data) {
              setCandidateProfile(profRes.data);
            }
          } catch (_) {}
        }
      } catch (err) {
        if (isMounted) {
          setError(err.message || 'Job position could not be found.');
          setJob(null);
        }
      } finally {
        if (isMounted) setLoading(false);
      }
    }

    loadJobAndContext();
    return () => {
      isMounted = false;
    };
  }, [id, user]);

  // Compute live match score based on candidate's real profile
  const candSkills = candidateProfile?.skills || [];
  const reqSkills = job?.requiredSkills || [];
  const matchedSkills = reqSkills.filter((rs) =>
    candSkills.some((cs) => cs.toLowerCase() === rs.toLowerCase())
  );
  const skillMatchPct = reqSkills.length > 0 ? Math.round((matchedSkills.length / reqSkills.length) * 100) : null;
  const matchPotential = skillMatchPct;
  const completionPct = candidateProfile?.completeness?.percentage ?? (candidateProfile ? 0 : null);
  const isProfileEligible = candidateProfile?.completeness
    ? Boolean(candidateProfile.completeness.is_eligible && completionPct >= 85)
    : false;

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[400px]">
        <RefreshCw className="h-8 w-8 animate-spin text-primary-500 mb-3" />
        <span className="text-sm font-semibold text-slate-600">Loading job requisition details…</span>
      </div>
    );
  }

  if (error || !job) {
    return (
      <div className="max-w-xl mx-auto my-12">
        <EmptyState
          icon={AlertCircle}
          title="Job Requisition Not Found"
          description="This position may have been closed or removed by the hiring team."
          actionLabel="Browse Available Jobs"
          onAction={() => navigate('/candidate/jobs')}
        />
      </div>
    );
  }

  return (
    <div className="max-w-5xl mx-auto space-y-8">
      {/* Top back button */}
      <button
        type="button"
        onClick={() => navigate(`/candidate/jobs${location.search}`)}
        className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-slate-900 transition-colors cursor-pointer"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to Jobs Listing
      </button>

      {/* Main Job Hero Header */}
      <div className="bg-white rounded-3xl p-6 sm:p-8 border border-slate-200 shadow-xs relative overflow-hidden">
        <div className="flex flex-col md:flex-row md:items-start justify-between gap-6">
          <div className="flex items-start gap-4 min-w-0">
            <CompanyLogo
              src={job.companyLogo}
              name={job.company || 'Company'}
              size="lg"
              className="rounded-2xl shadow-md"
              alt={`${job.company || 'Company'} company logo`}
            />
            <div className="space-y-1 min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900">{job.title}</h1>
                <Badge variant={job.jobType === 'Full-Time' ? 'primary' : 'purple'}>
                  {job.jobType}
                </Badge>
                {job.status !== 'Active' && (
                  <Badge variant="danger">Closed</Badge>
                )}
              </div>
              <p className="text-sm font-semibold text-slate-600 flex items-center gap-1.5">
                <Building2 className="h-4 w-4 text-slate-400" />
                {job.company} • {job.department} Department
              </p>
              <div className="flex flex-wrap items-center gap-4 pt-2 text-xs text-slate-500 font-medium">
                <span className="flex items-center gap-1">
                  <MapPin className="h-3.5 w-3.5 text-slate-400" />
                  {job.location} ({job.workplaceType})
                </span>
                <span className="flex items-center gap-1 text-emerald-700 font-bold">
                  {job.salaryRange && !job.salaryRange.toLowerCase().includes('competitive') ? (
                    <>
                      {job.salaryRange.includes('$') ? (
                        <DollarSign className="h-3.5 w-3.5" />
                      ) : (
                        <IndianRupee className="h-3.5 w-3.5" />
                      )}
                      {job.salaryRange.replace(/^[₹$]\s*/, '')}
                    </>
                  ) : (
                    <>
                      <Sparkles className="h-3.5 w-3.5 text-emerald-600" />
                      Competitive
                    </>
                  )}
                </span>
                <span className="flex items-center gap-1">
                  <Briefcase className="h-3.5 w-3.5 text-slate-400" />
                  {job.experienceLevel}
                </span>
              </div>
            </div>
          </div>

          {/* Action CTA */}
          <div className="flex flex-col sm:flex-row md:flex-col items-stretch sm:items-center gap-3 shrink-0">
            {existingApp ? (
              <div className="space-y-2">
                <div className="px-4 py-2.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs font-bold flex items-center gap-2">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  <span>Applied ({getStatusConfig(existingApp.status).label})</span>
                </div>
                <Link to="/candidate/applications">
                  <Button size="sm" variant="outline" className="w-full justify-center">
                    View My Applications
                  </Button>
                </Link>
              </div>
            ) : job.status !== 'Active' ? (
              <div className="px-4 py-2.5 rounded-xl bg-slate-100 border border-slate-200 text-slate-500 text-xs font-semibold text-center">
                Position Closed
              </div>
            ) : candidateProfile?.completeness && (!candidateProfile.completeness.is_eligible || (candidateProfile.completeness.percentage ?? 0) < 85) ? (
              <div className="space-y-2 w-full max-w-xs">
                <Link to="/candidate/profile" className="block w-full">
                  <Button size="lg" variant="secondary" className="w-full justify-center bg-amber-50 text-amber-900 border-amber-300 hover:bg-amber-100 font-bold text-xs py-3 shadow-xs">
                    <AlertTriangle className="h-4 w-4 mr-1.5 text-amber-600 shrink-0" />
                    Complete Profile to Apply ({candidateProfile.completeness.percentage ?? 0}% / 85%)
                  </Button>
                </Link>
                <p className="text-[11px] text-amber-700 text-center font-medium">
                  Resume & required profile sections mandatory
                </p>
              </div>
            ) : (
              <Link to={`/candidate/apply/${job.id}`}>
                <Button size="lg" variant="primary" icon={Send} className="w-full justify-center">
                  Apply for Position
                </Button>
              </Link>
            )}
            <button
              type="button"
              onClick={() => {
                if (navigator.clipboard) {
                  navigator.clipboard.writeText(window.location.href).then(() => {
                    setCopied(true);
                    setTimeout(() => setCopied(false), 2500);
                  }).catch(() => {});
                }
              }}
              aria-label={copied ? 'Job link copied' : 'Share job link'}
              className="px-4 py-2 text-xs font-semibold text-slate-600 hover:text-slate-800 flex items-center justify-center gap-1.5 border border-slate-200 rounded-xl hover:bg-slate-50 cursor-pointer"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Share2 className="h-3.5 w-3.5" />}
              {copied ? 'Link Copied' : 'Share Job'}
            </button>
          </div>
        </div>
      </div>

      {/* Grid: Details & AI Fit Score */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
        {/* Left Column: Job Description & Details */}
        <div className="lg:col-span-8 space-y-8">
          <Card padding="lg" className="space-y-6">
            <div>
              <h3 className="font-bold text-slate-900 text-lg border-b border-slate-100 pb-3">
                Role Overview
              </h3>
              <p className="text-slate-600 text-sm leading-relaxed mt-4 whitespace-pre-line">
                {job.description}
              </p>
            </div>

            <div>
              <h3 className="font-bold text-slate-900 text-base mb-3">Target Technical Stack</h3>
              <div className="flex flex-wrap gap-2">
                {job.requiredSkills.map((skill) => (
                  <span key={skill} className="px-3 py-1 rounded-xl bg-primary-50 text-primary-700 text-xs font-semibold border border-primary-200">
                    {skill}
                  </span>
                ))}
              </div>
            </div>

            {job.responsibilities && job.responsibilities.length > 0 && (
              <div>
                <h3 className="font-bold text-slate-900 text-base mb-3">Key Responsibilities</h3>
                <ul className="space-y-2 text-xs text-slate-600">
                  {job.responsibilities.map((resp, i) => (
                    <li key={i} className="flex items-start gap-2">
                      <CheckCircle2 className="h-4 w-4 text-primary-500 shrink-0 mt-0.5" />
                      <span>{resp}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {job.requirements && job.requirements.length > 0 && (
              <div>
                <h3 className="font-bold text-slate-900 text-base mb-3">Requirements & Qualifications</h3>
                <ul className="space-y-2 text-xs text-slate-600">
                  {job.requirements.map((req, i) => (
                    <li key={i} className="flex items-start gap-2">
                      <CheckCircle2 className="h-4 w-4 text-teal-500 shrink-0 mt-0.5" />
                      <span>{req}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </Card>
        </div>

        {/* Right Column: AI Estimated Profile Match */}
        <div className="lg:col-span-4 space-y-6">
          <Card padding="lg" className="bg-gradient-to-br from-slate-900 to-indigo-950 text-white space-y-4 shadow-xl border-slate-800">
            <div className="flex items-center gap-2 text-teal-300 text-xs font-bold uppercase tracking-wider">
              <BrainCircuit className="h-4 w-4" />
              <span>AI Match Estimation</span>
            </div>

            <div className="flex items-center justify-around py-3">
              {matchPotential !== null ? (
                <ProgressRing value={matchPotential} size={90} colorScheme="teal" variant="dark" />
              ) : (
                <div className="text-center px-3 py-2 rounded-lg bg-slate-800/70 border border-slate-700 text-xs text-slate-300">
                  Skill match score calculates after skills are specified for this role.
                </div>
              )}
              <div className="space-y-1">
                <span className="text-xs text-slate-400">Match Potential</span>
                <p className="text-lg font-extrabold text-white">
                  {matchPotential >= 80 ? 'High Compatibility' : 'Moderate Compatibility'}
                </p>
                <p className="text-[11px] text-teal-300">
                  {matchedSkills.length}/{reqSkills.length} skills matched
                </p>
              </div>
            </div>

            <div className="space-y-2 pt-2 border-t border-slate-800 text-xs">
              <div className="flex justify-between text-slate-300">
                <span>Matched Skills</span>
                <span className="font-bold font-mono text-teal-400">{matchedSkills.length} of {reqSkills.length}</span>
              </div>
              <div className="flex justify-between text-slate-300">
                <span>Skill Match Ratio</span>
                <span className="font-bold font-mono text-indigo-300">{skillMatchPct}%</span>
              </div>
            </div>

            {!existingApp && job.status === 'Active' && (
              <div className="pt-2">
                {candidateProfile && !isProfileEligible ? (
                  <Link to="/candidate/profile">
                    <Button size="md" className="w-full bg-amber-400 hover:bg-amber-300 text-slate-950 font-bold justify-center">
                      Complete Profile to Apply ({completionPct ?? 0}% / 85%)
                    </Button>
                  </Link>
                ) : (
                  <Link to={`/candidate/apply/${job.id}`}>
                    <Button size="md" className="w-full bg-teal-500 hover:bg-teal-400 text-slate-950 font-bold justify-center">
                      Apply Now with AI Resume
                    </Button>
                  </Link>
                )}
              </div>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
