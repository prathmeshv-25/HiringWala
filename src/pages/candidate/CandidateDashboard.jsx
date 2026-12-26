import { useState, useEffect, useCallback, useRef } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiFetch } from '../../config/api';
import {
  Sparkles,
  Search,
  FileText,
  Calendar,
  Award,
  Clock,
  TrendingUp,
  UserCheck,
  AlertTriangle,
  ShieldCheck,
  AlertCircle,
  RefreshCw
} from 'lucide-react';
import Card from '../../components/ui/Card';
import Badge from '../../components/ui/Badge';
import Button from '../../components/ui/Button';
import ProgressBar from '../../components/ui/ProgressBar';
import TransparencyReportModal from '../../components/candidate/TransparencyReportModal';
import { formatDate, formatDateTime, formatSalary, formatSalaryRange, getStatusConfig } from '../../utils/helpers';

const MANDATORY_FIELD_LABELS = {
  resume: 'Uploaded Resume',
  name: 'Full Name',
  full_name: 'Full Name',
  phone: 'Contact Phone',
  summary: 'Professional Summary',
  about: 'Professional Summary',
  education: 'Education Details',
  college: 'College / University',
  degree: 'Degree Program',
  skills: 'Technical Skills',
};

export default function CandidateDashboard() {
  const { user } = useAuth();
  const [dashboardData, setDashboardData] = useState(null);
  const [recommendedJobs, setRecommendedJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [transparencyApp, setTransparencyApp] = useState(null);
  const mountedRef = useRef(true);
  const fetchSeqRef = useRef(0);

  const fetchCandidateData = useCallback(async () => {
    const seq = ++fetchSeqRef.current;
    setLoading(true);
    setError('');
    try {
      const [dashRes, jobsRes] = await Promise.allSettled([
        apiFetch('/api/candidate/dashboard'),
        apiFetch('/api/jobs?limit=6')
      ]);
      if (!mountedRef.current || seq !== fetchSeqRef.current) return;
      if (dashRes.status === 'fulfilled' && dashRes.value?.success) {
        setDashboardData(dashRes.value.data);
      } else {
        const reasonMsg = dashRes.status === 'rejected'
          ? dashRes.reason?.message
          : 'Unable to load dashboard summary.';
        setError(reasonMsg || 'Unable to load dashboard summary right now.');
      }
      if (jobsRes.status === 'fulfilled' && jobsRes.value?.success && Array.isArray(jobsRes.value.data)) {
        setRecommendedJobs(jobsRes.value.data);
      }
    } catch (err) {
      if (!mountedRef.current || seq !== fetchSeqRef.current) return;
      setError(err.message || 'Unable to load candidate dashboard.');
    } finally {
      if (mountedRef.current && seq === fetchSeqRef.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    fetchCandidateData();
    return () => {
      mountedRef.current = false;
    };
  }, [fetchCandidateData]);

  const myApps = dashboardData ? (dashboardData.appliedJobs?.list || []) : [];
  const myInterviews = dashboardData ? (dashboardData.interviews?.list || []) : [];
  const myOffers = dashboardData ? (dashboardData.offers?.list || []) : [];

  const appliedJobIds = new Set(myApps.map((a) => String(a.jobId || a.job_id || '')));
  const unappliedJobs = recommendedJobs.filter((j) => !appliedJobIds.has(String(j.id)));
  const activeJobs = (unappliedJobs.length > 0 ? unappliedJobs : recommendedJobs).slice(0, 3);

  const activeAppsCount = myApps.filter((a) => !['rejected', 'withdrawn', 'hired'].includes((a.status || '').toLowerCase())).length;
  const shortlistedCount = dashboardData?.applicationStatus?.shortlisted ?? myApps.filter((a) => ['shortlisted', 'interview_scheduled', 'interview_done', 'offered', 'hired'].includes(a.status?.toLowerCase())).length;
  const rejectedCount = dashboardData?.applicationStatus?.rejected ?? myApps.filter((a) => a.status?.toLowerCase() === 'rejected').length;
  const completedInterviewsCount = myInterviews.filter((i) => i.score != null || (i.status || '').toLowerCase() === 'completed').length;

  const candidatePipelineSteps = [
    { title: 'Applied Jobs', count: myApps.length, href: '/candidate/applications', icon: FileText, color: 'text-blue-600 bg-blue-50 border-blue-200' },
    { title: 'Active Applications', count: `${activeAppsCount} Active`, href: '/candidate/applications', icon: Clock, color: 'text-indigo-600 bg-indigo-50 border-indigo-200' },
    { title: 'Shortlisted / Rejected', count: `${shortlistedCount} / ${rejectedCount}`, href: '/candidate/applications', icon: UserCheck, color: 'text-emerald-600 bg-emerald-50 border-emerald-200' },
    { title: 'Interview Schedule', count: myInterviews.length, href: '/candidate/interviews', icon: Calendar, color: 'text-purple-600 bg-purple-50 border-purple-200' },
    { title: 'Completed Rounds', count: completedInterviewsCount, href: '/candidate/interviews', icon: TrendingUp, color: 'text-amber-600 bg-amber-50 border-amber-200' },
    { title: 'Offer Letters', count: myOffers.length, href: '/candidate/offers', icon: Award, color: 'text-rose-600 bg-rose-50 border-rose-200' },
  ];

  const completeness = dashboardData?.completeness;
  const completionScore = completeness?.percentage ?? dashboardData?.completion_percentage ?? 0;
  const isEligible = completeness?.is_eligible ?? false;
  const missingFields = completeness?.missing_required_fields || [];

  return (
    <div className="space-y-8 pb-12">
      {/* Welcome Banner */}
      <div className="bg-gradient-to-r from-slate-900 via-primary-950 to-indigo-900 text-white rounded-3xl p-6 sm:p-8 shadow-xl relative overflow-hidden">
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-6 relative z-10">
          <div className="space-y-2">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-teal-500/20 text-teal-300 text-xs font-semibold border border-teal-500/30">
              <Sparkles className="h-4 w-4" aria-hidden="true" />
              <span>AI Resume Indexed &amp; Semantic Fit Enabled</span>
            </div>
            <h1 className="text-2xl sm:text-3xl font-extrabold tracking-tight">
              Welcome back, {user?.name || user?.full_name || 'Candidate'}!
            </h1>
            <p className="text-slate-300 text-xs sm:text-sm max-w-2xl">
              Track your complete application journey from submission to AI matching, interview rounds, and digital offer acceptance.
            </p>
          </div>
          <Link to="/candidate/jobs">
            <Button size="lg" className="bg-teal-500 hover:bg-teal-400 text-slate-950 font-bold shadow-lg shadow-teal-500/20">
              <Search className="h-4 w-4 mr-1" aria-hidden="true" /> Explore Recommended Jobs
            </Button>
          </Link>
        </div>
      </div>

      {error && (
        <div role="alert" className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-4 rounded-2xl bg-red-50 border border-red-200 text-red-800 text-sm">
          <div className="flex items-center gap-2.5">
            <AlertCircle className="h-5 w-5 text-red-600 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
          <Button size="sm" variant="secondary" icon={RefreshCw} onClick={fetchCandidateData}>
            Retry
          </Button>
        </div>
      )}

      {/* Profile Completion & Mandatory Onboarding Banner */}
      {loading ? (
        <div className="h-36 rounded-3xl animate-shimmer border border-slate-200" />
      ) : (
        <div className={`rounded-3xl p-6 border shadow-sm transition-all ${isEligible ? 'bg-gradient-to-r from-emerald-950 via-slate-900 to-slate-900 border-emerald-800/50 text-white' : 'bg-white border-amber-200'}`}>
          <div className="flex flex-col lg:flex-row items-start lg:items-center justify-between gap-6">
            <div className="space-y-2 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant={isEligible ? 'teal' : 'amber'} size="sm" className="font-bold">
                  {isEligible ? <ShieldCheck className="h-3.5 w-3.5 mr-1" /> : <AlertTriangle className="h-3.5 w-3.5 mr-1" />}
                  {isEligible ? 'Application Eligible (≥85%)' : '85% Completion Required to Apply'}
                </Badge>
                <span className={`text-xs font-mono font-bold ${isEligible ? 'text-teal-300' : 'text-slate-600'}`}>
                  {completionScore}% Completed (Threshold: 85%)
                </span>
              </div>
              <h2 className={`text-lg font-bold ${isEligible ? 'text-white' : 'text-slate-900'}`}>
                {isEligible ? 'Candidate Profile Complete & Application Eligible' : 'Complete Your Profile to Reach 85% Application Eligibility'}
              </h2>
              <p className={`text-xs leading-relaxed max-w-2xl ${isEligible ? 'text-slate-300' : 'text-slate-600'}`}>
                {isEligible
                  ? 'Your profile satisfies all mandatory requirements and meets the 85% eligibility threshold. You can apply directly to open job openings.'
                  : 'HiringWala requires reaching at least 85% completion with all mandatory requirements (resume, contact details, summary, education, and skills) before applying. Freshers can apply without experience once mandatory items are completed.'}
              </p>
              {!isEligible && missingFields.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5 pt-1">
                  <span className="text-[11px] font-semibold text-amber-900 mr-1">Missing mandatory:</span>
                  {missingFields.map((f) => (
                    <Link
                      key={f}
                      to="/candidate/profile"
                      className="px-2 py-0.5 rounded-md bg-amber-100 hover:bg-amber-200 text-amber-900 text-[11px] font-semibold transition-colors"
                    >
                      {MANDATORY_FIELD_LABELS[f] || f.replace(/_/g, ' ')}
                    </Link>
                  ))}
                </div>
              )}
            </div>

            <div className="flex flex-col sm:flex-row lg:flex-col items-stretch lg:items-end gap-3 shrink-0 w-full lg:w-auto lg:min-w-[220px]">
              <div className="w-full space-y-1.5">
                <div className="flex justify-between text-xs font-semibold">
                  <span className={isEligible ? 'text-slate-300' : 'text-slate-600'}>
                    {isEligible ? 'Profile Score' : 'Score / Target'}
                  </span>
                  <span className={isEligible ? 'text-teal-300 font-mono' : 'text-primary-700 font-mono'}>
                    {completionScore}% {isEligible ? '' : '/ 85%'}
                  </span>
                </div>
                <ProgressBar value={completionScore} colorScheme={isEligible ? 'teal' : 'amber'} size="md" showPercentage={false} label="Profile completion" />
              </div>
              <Link to="/candidate/profile" className="w-full">
                <Button
                  variant={isEligible ? 'outline' : 'primary'}
                  size="md"
                  className={`w-full justify-center ${isEligible ? 'text-white border-white/30 hover:bg-white/10' : ''}`}
                >
                  {isEligible ? 'Manage Profile & Resume' : 'Complete Profile Now →'}
                </Button>
              </Link>
            </div>
          </div>
        </div>
      )}

      {/* Candidate Pipeline Tracker */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-extrabold uppercase tracking-wider text-slate-500">
            Candidate Recruitment Journey Pipeline
          </h2>
          <span className="text-xs text-primary-600 font-bold">6-Stage Progress</span>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
          {loading
            ? Array.from({ length: 6 }).map((_, i) => (
                <div key={i} className="h-24 rounded-2xl bg-white border border-slate-200 animate-shimmer" />
              ))
            : candidatePipelineSteps.map((step, idx) => {
                const Icon = step.icon;
                return (
                  <Link
                    key={step.title}
                    to={step.href}
                    className="p-3.5 rounded-2xl bg-white border border-slate-200 shadow-xs flex flex-col justify-between hover:shadow-md hover:border-primary-300 transition-all relative overflow-hidden group focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
                  >
                    <div className="flex items-center justify-between mb-2">
                      <span className="text-[10px] font-bold text-slate-400">Step 0{idx + 1}</span>
                      <div className={`p-1.5 rounded-xl border ${step.color}`}>
                        <Icon className="h-4 w-4" aria-hidden="true" />
                      </div>
                    </div>
                    <div>
                      <p className="text-lg font-extrabold text-slate-900 font-mono tracking-tight">{step.count}</p>
                      <p className="text-xs font-semibold text-slate-600 mt-0.5 group-hover:text-primary-700 transition-colors">{step.title}</p>
                    </div>
                  </Link>
                );
              })}
        </div>
      </div>

      {/* Main Grid Section */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
        {/* Left Column: Applied Jobs + Interview Results */}
        <div className="lg:col-span-7 space-y-8">
          <Card padding="lg" className="space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <FileText className="h-5 w-5 text-blue-600" aria-hidden="true" />
                <h3 className="font-bold text-slate-900 text-base">Applied Jobs &amp; Application Status</h3>
              </div>
              <Link to="/candidate/applications" className="text-xs font-semibold text-primary-600 hover:underline">
                View All →
              </Link>
            </div>

            <div className="space-y-3">
              {loading ? (
                <div className="h-24 rounded-2xl animate-shimmer" />
              ) : myApps.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-500 bg-slate-50 rounded-2xl border border-dashed border-slate-200">
                  No job applications submitted yet. Browse open jobs to apply!
                </div>
              ) : (
                myApps.slice(0, 4).map((app) => {
                  const aiScoreVal = app.aiScore ?? app.ai_score;
                  return (
                    <div
                      key={app.id}
                      className="p-4 rounded-2xl bg-slate-50 border border-slate-200/80 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                    >
                      <div className="min-w-0">
                        <h4 className="font-bold text-slate-900 text-sm truncate">{app.jobTitle || app.title || app.job_title}</h4>
                        <p className="text-xs text-slate-500 truncate">
                          {app.company || app.company_name} • Applied {formatDate(app.appliedAt || app.appliedDate || app.applied_date)}
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 shrink-0">
                        <button
                          type="button"
                          onClick={() => setTransparencyApp(app)}
                          className="text-[11px] font-bold text-cyan-800 hover:text-cyan-900 bg-cyan-50 hover:bg-cyan-100 px-2.5 py-1 rounded-lg border border-cyan-200 transition-all cursor-pointer flex items-center gap-1"
                        >
                          <Sparkles className="w-3 h-3 text-cyan-600" aria-hidden="true" />
                          Feedback Report
                        </button>
                        <span className="font-mono text-xs font-bold text-teal-700 bg-teal-50 px-2 py-0.5 rounded-lg border border-teal-200">
                          {aiScoreVal !== null && aiScoreVal !== undefined ? `${Math.round(aiScoreVal)}% Match` : 'Pending'}
                        </span>
                        <Badge status={app.status} size="sm" />
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </Card>

          <Card padding="lg" className="space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <Calendar className="h-5 w-5 text-purple-600" aria-hidden="true" />
                <h3 className="font-bold text-slate-900 text-base">Interview Schedules &amp; Performance Results</h3>
              </div>
              <Link to="/candidate/interviews" className="text-xs font-semibold text-primary-600 hover:underline">
                Interviews Hub →
              </Link>
            </div>

            <div className="space-y-3">
              {loading ? (
                <div className="h-24 rounded-2xl animate-shimmer" />
              ) : myInterviews.length === 0 ? (
                <p className="text-xs text-slate-500 py-4 text-center">No interview schedules yet</p>
              ) : (
                myInterviews.map((int) => (
                  <div key={int.id} className="p-4 rounded-2xl border border-purple-100 bg-purple-50/30 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2 min-w-0">
                        <span className="px-2.5 py-0.5 text-xs font-bold bg-purple-100 text-purple-800 rounded-md">
                          {int.roundName || (int.roundType === 'hr_managerial' ? 'HR / Managerial' : 'Technical Round')}
                        </span>
                        <h4 className="font-bold text-slate-900 text-sm truncate">{int.jobTitle || 'Role'}</h4>
                      </div>
                      <Badge status={int.status} size="sm" />
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs text-slate-600 pt-1">
                      <p>Date: <span className="font-semibold">{int.scheduledAt || int.date ? formatDateTime(int.scheduledAt || int.date) : 'Schedule pending'}</span></p>
                      <p>Interviewer: <span className="font-semibold">{int.interviewerName || int.interviewer || 'Hiring Team'}</span></p>
                    </div>

                    {int.score != null && (
                      <div className="p-2.5 rounded-xl bg-white border border-purple-200 mt-2 text-xs flex items-center justify-between">
                        <span className="font-bold text-slate-800">Interview Rating Result:</span>
                        <span className="font-mono font-extrabold text-teal-600 text-sm">{int.score}/100</span>
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
          </Card>
        </div>

        {/* Right Column: Offers & Job Recommendations */}
        <div className="lg:col-span-5 space-y-8">
          <Card padding="lg" className="space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <Award className="h-5 w-5 text-amber-600" aria-hidden="true" />
                <h3 className="font-bold text-slate-900 text-base">Digital Offer Letters</h3>
              </div>
              <Link to="/candidate/offers" className="text-xs font-semibold text-primary-600 hover:underline">
                View Offers →
              </Link>
            </div>

            <div className="space-y-3">
              {loading ? (
                <div className="h-24 rounded-2xl animate-shimmer" />
              ) : myOffers.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-500 bg-slate-50 rounded-2xl border border-dashed border-slate-200">
                  Offers will appear here once released by recruiters after interviews.
                </div>
              ) : (
                myOffers.map((off) => (
                  <div key={off.id} className="p-4 rounded-2xl bg-gradient-to-br from-amber-50 to-orange-50 border border-amber-200 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <h4 className="font-bold text-slate-900 text-sm truncate">{off.jobTitle || 'Role Offer'}</h4>
                      <Badge status={off.status} size="sm" />
                    </div>
                    <p className="text-xs font-extrabold text-amber-900">
                      Offered CTC: {formatSalary(off.offeredSalary || off.salary, off.salaryCurrency || 'INR')}
                    </p>
                    <p className="text-[11px] text-slate-600">
                      Joining Date: {off.joiningDate ? formatDate(off.joiningDate) : 'TBD'}
                    </p>
                    <Link to="/candidate/offers" className="inline-block mt-1">
                      <Button size="sm" className="bg-amber-600 hover:bg-amber-500 text-white font-bold text-xs">
                        Review Official Offer Letter →
                      </Button>
                    </Link>
                  </div>
                ))
              )}
            </div>
          </Card>

          <Card padding="lg" className="space-y-4">
            <h3 className="font-bold text-slate-900 text-base border-b border-slate-100 pb-3">
              Recommended Positions for You
            </h3>
            <div className="space-y-3">
              {loading ? (
                <div className="h-24 rounded-2xl animate-shimmer" />
              ) : activeJobs.length === 0 ? (
                <div className="p-4 text-center text-xs text-slate-500 bg-slate-50 rounded-xl border border-dashed border-slate-200">
                  No active openings currently available.
                </div>
              ) : (
                activeJobs.map((j) => {
                  const isApplied = appliedJobIds.has(String(j.id));
                  const sal = j.salaryRange || formatSalaryRange(j.salary_min, j.salary_max, j.salary_currency || 'INR');
                  return (
                    <div key={j.id} className="p-3 rounded-xl border border-slate-100 hover:bg-slate-50 transition-colors">
                      <div className="flex items-center justify-between gap-2">
                        <h4 className="text-xs font-bold text-slate-900 line-clamp-1">{j.title}</h4>
                        {isApplied && <Badge variant="teal" size="xs">Applied</Badge>}
                      </div>
                      <p className="text-[11px] text-slate-500">{j.company || j.company_name} • {j.location || 'Remote'}</p>
                      <div className="mt-2 flex items-center justify-between">
                        <span className="text-[11px] font-semibold text-emerald-700">{sal}</span>
                        <Link to={`/candidate/jobs/${j.id}`} className="text-xs font-bold text-primary-600 hover:underline">
                          {isApplied ? 'View Role →' : 'View & Apply →'}
                        </Link>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </Card>
        </div>
      </div>

      {/* Candidate Transparency & Feedback Modal */}
      <TransparencyReportModal
        isOpen={!!transparencyApp}
        onClose={() => setTransparencyApp(null)}
        application={transparencyApp}
      />
    </div>
  );
}
