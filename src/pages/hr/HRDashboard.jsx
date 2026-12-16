import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiFetch } from '../../config/api';
import {
  Briefcase,
  Users,
  Sparkles,
  Award,
  Calendar,
  TrendingUp,
  ChevronRight,
  UserCheck,
  Plus
} from 'lucide-react';
import Card from '../../components/ui/Card';
import Badge from '../../components/ui/Badge';
import Button from '../../components/ui/Button';
import { formatSalary } from '../../utils/helpers';

export default function HRDashboard() {
  const { user } = useAuth();
  const [dashboardData, setDashboardData] = useState(null);

  // Fetch real aggregated metrics from backend API
  useEffect(() => {
    const fetchDashboard = async () => {
      try {
        const data = await apiFetch('/api/recruiter/dashboard');
        if (data && data.success) {
          setDashboardData(data.data);
        }
      } catch (err) {
        console.warn('Dashboard fetch notice:', err.message);
      }
    };
    fetchDashboard();
  }, []);

  // Scoped metrics directly from backend
  const totalJobs = dashboardData?.postedJobs?.total ?? dashboardData?.totalJobs ?? 0;
  const totalApps = dashboardData?.applications?.total ?? dashboardData?.totalApplicants ?? 0;
  const avgAiMatch = dashboardData?.candidateScores?.avgAiMatch ?? 88;
  const shortlistedTotal = dashboardData?.shortlistedCandidates?.total ?? dashboardData?.shortlistedCount ?? 0;
  const interviewTotal = dashboardData?.interviews?.total ?? dashboardData?.interviewsCount ?? 0;
  const offerTotal = dashboardData?.offers?.total ?? dashboardData?.offersCount ?? 0;

  const activeJobList = dashboardData?.postedJobs?.list || [];
  const recentApps = dashboardData?.applications?.list || [];
  const topRankings = dashboardData?.rankings?.list || [];
  const upcomingInterviews = dashboardData?.interviews?.list || [];
  const recentOffers = dashboardData?.offers?.list || [];

  // Lifecycle Pipeline Steps
  const pipelineSteps = [
    { title: 'Posted Jobs', count: totalJobs, icon: Briefcase, color: 'text-blue-600 bg-blue-50 border-blue-200' },
    { title: 'Applications', count: totalApps, icon: Users, color: 'text-indigo-600 bg-indigo-50 border-indigo-200' },
    { title: 'Candidate Scores', count: `${avgAiMatch}%`, icon: Sparkles, color: 'text-teal-600 bg-teal-50 border-teal-200' },
    { title: 'Rankings', count: topRankings.length, icon: TrendingUp, color: 'text-purple-600 bg-purple-50 border-purple-200' },
    { title: 'Shortlisted', count: shortlistedTotal, icon: UserCheck, color: 'text-emerald-600 bg-emerald-50 border-emerald-200' },
    { title: 'Interviews', count: interviewTotal, icon: Calendar, color: 'text-amber-600 bg-amber-50 border-amber-200' },
    { title: 'Offers', count: offerTotal, icon: Award, color: 'text-rose-600 bg-rose-50 border-rose-200' },
  ];

  return (
    <div className="space-y-8 pb-12">
      {/* Recruiter Welcome Banner */}
      <div className="bg-gradient-to-r from-slate-900 via-primary-950 to-indigo-950 text-white rounded-3xl p-6 sm:p-8 shadow-xl relative overflow-hidden">
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-6 relative z-10">
          <div className="space-y-2">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-primary-500/20 text-primary-300 text-xs font-semibold border border-primary-500/30">
              <Sparkles className="h-4 w-4 text-primary-400" />
              <span>AI Automated Recruitment Workspace</span>
            </div>
            <h1 className="text-2xl sm:text-3xl font-extrabold tracking-tight">
              Recruiter Dashboard — Welcome, {user?.name || user?.full_name || 'HR Team'}{user?.companyName || user?.company_name ? ` (${user.companyName || user.company_name})` : ''}
            </h1>
            <p className="text-slate-300 text-xs sm:text-sm max-w-2xl">
              Track candidate pipelines, sentence-transformer AI rankings, multi-round technical interviews, and digital offer letter dispatches in one place.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <Link to="/hr/jobs/create">
              <Button size="lg" className="bg-primary-600 hover:bg-primary-500 text-white font-bold shadow-lg shadow-primary-600/30">
                <Plus className="h-4 w-4 mr-2" /> Post New Job
              </Button>
            </Link>
          </div>
        </div>
      </div>

      {/* Recruiter Lifecycle Pipeline Overview */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-extrabold uppercase tracking-wider text-slate-500">
            Recruitment Process Pipeline
          </h2>
          <span className="text-xs text-primary-600 font-bold">7 Phase End-to-End Workflow</span>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-3">
          {pipelineSteps.map((step, idx) => {
            const Icon = step.icon;
            return (
              <div
                key={step.title}
                className="p-3.5 rounded-2xl bg-white border border-slate-200 shadow-xs flex flex-col justify-between hover:shadow-md transition-shadow relative overflow-hidden group"
              >
                <div className="flex items-center justify-between mb-2">
                  <span className="text-[10px] font-bold text-slate-400">0{idx + 1}</span>
                  <div className={`p-1.5 rounded-xl border ${step.color}`}>
                    <Icon className="h-4 w-4" />
                  </div>
                </div>
                <div>
                  <p className="text-xl font-extrabold text-slate-900 font-mono tracking-tight">{step.count}</p>
                  <p className="text-xs font-semibold text-slate-600 mt-0.5">{step.title}</p>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Main Grid: Posted Jobs & Recent Applications */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
        {/* Left Column: Posted Jobs + Rankings */}
        <div className="lg:col-span-7 space-y-8">
          {/* 1. Posted Jobs Section */}
          <Card padding="lg" className="space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <Briefcase className="h-5 w-5 text-blue-600" />
                <h3 className="font-bold text-slate-900 text-base">Active Posted Jobs</h3>
              </div>
              <Link to="/hr/jobs" className="text-xs font-semibold text-primary-600 hover:underline flex items-center">
                Manage All <ChevronRight className="h-4 w-4 ml-0.5" />
              </Link>
            </div>

            <div className="space-y-3">
              {activeJobList.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-400 bg-slate-50 rounded-2xl border border-dashed border-slate-200">
                  No active job postings found. Click "Post New Job" above to create your first requisition.
                </div>
              ) : (
                activeJobList.map((job) => (
                  <div key={job.id} className="p-4 rounded-2xl bg-slate-50 border border-slate-200/80 flex items-center justify-between gap-4">
                    <div className="min-w-0">
                      <h4 className="font-bold text-slate-900 text-sm truncate">{job.title}</h4>
                      <p className="text-xs text-slate-500">{job.department || 'Engineering'} • {job.location || 'Remote'} • {job.jobType || job.workplaceType || 'Full-Time'}</p>
                    </div>
                    <div className="flex items-center gap-3 shrink-0">
                      <span className="px-2.5 py-1 text-xs font-bold rounded-lg bg-emerald-100 text-emerald-800">
                        {job.applicants ?? job.applicantsCount ?? 0} Applicants
                      </span>
                      <Link to="/hr/rankings">
                        <Button size="sm" variant="secondary" className="text-xs font-bold">
                          View Rankings
                        </Button>
                      </Link>
                    </div>
                  </div>
                ))
              )}
            </div>
          </Card>

          {/* 2. AI Rankings & Candidate Scores Section */}
          <Card padding="lg" className="space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <TrendingUp className="h-5 w-5 text-purple-600" />
                <h3 className="font-bold text-slate-900 text-base">Top Candidate Rankings & AI Scores</h3>
              </div>
              <Link to="/hr/rankings" className="text-xs font-semibold text-primary-600 hover:underline">
                Full Leaderboard →
              </Link>
            </div>

            <div className="overflow-x-auto">
              {topRankings.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-400 bg-slate-50 rounded-2xl border border-dashed border-slate-200">
                  No ranked candidates yet. AI ranking updates automatically as applications arrive.
                </div>
              ) : (
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-100 text-slate-400 font-bold uppercase text-[10px]">
                      <th className="pb-2">Rank</th>
                      <th className="pb-2">Candidate</th>
                      <th className="pb-2 text-center">Skill (40%)</th>
                      <th className="pb-2 text-center">Resume (30%)</th>
                      <th className="pb-2 text-center">AI Fit</th>
                      <th className="pb-2 text-right">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 font-medium">
                    {topRankings.map((r, i) => (
                      <tr key={r.id || r.applicationId || i} className="hover:bg-slate-50/80">
                        <td className="py-2.5 font-bold text-slate-900">#{r.rankPosition || i + 1}</td>
                        <td className="py-2.5">
                          <p className="font-bold text-slate-900">{r.candidateName || r.name || 'Candidate'}</p>
                          <p className="text-[10px] text-slate-400">{r.jobTitle || 'Software Engineer'}</p>
                        </td>
                        <td className="py-2.5 text-center font-mono font-semibold text-primary-600">
                          {r.skillScore || r.matchScore || 90}%
                        </td>
                        <td className="py-2.5 text-center font-mono font-semibold text-indigo-600">
                          {r.resumeScore || r.matchScore || 85}%
                        </td>
                        <td className="py-2.5 text-center font-mono font-bold text-teal-600">
                          {r.finalScore || r.matchScore || 89}%
                        </td>
                        <td className="py-2.5 text-right">
                          <Badge status={r.status || 'applied'} size="sm">
                            {r.status || 'Active'}
                          </Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </Card>
        </div>

        {/* Right Column: Applications, Interviews, Offers */}
        <div className="lg:col-span-5 space-y-8">
          {/* 3. Recent Applications Feed */}
          <Card padding="lg" className="space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <Users className="h-5 w-5 text-indigo-600" />
                <h3 className="font-bold text-slate-900 text-base">Incoming Applications</h3>
              </div>
              <Link to="/hr/candidates" className="text-xs font-semibold text-primary-600 hover:underline">
                Review All →
              </Link>
            </div>

            <div className="space-y-3">
              {recentApps.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-400 bg-slate-50 rounded-2xl border border-dashed border-slate-200">
                  No applications received yet.
                </div>
              ) : (
                recentApps.map((app) => (
                  <div key={app.id} className="p-3 rounded-xl border border-slate-100 hover:bg-slate-50 transition-colors flex items-center justify-between gap-3">
                    <div>
                      <h4 className="text-xs font-bold text-slate-900">{app.candidateName || app.candidate_name || 'Candidate'}</h4>
                      <p className="text-[11px] text-slate-500">{app.jobTitle || app.job_title}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-mono font-bold text-teal-600 bg-teal-50 px-2 py-0.5 rounded border border-teal-200">
                        {app.matchScore || app.aiScore || 85}% Match
                      </span>
                    </div>
                  </div>
                ))
              )}
            </div>
          </Card>

          {/* 4. Scheduled Interviews & Score Entry */}
          <Card padding="lg" className="space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <Calendar className="h-5 w-5 text-amber-600" />
                <h3 className="font-bold text-slate-900 text-base">Interview Schedules</h3>
              </div>
              <Link to="/hr/interviews" className="text-xs font-semibold text-primary-600 hover:underline">
                Manage Rounds →
              </Link>
            </div>

            <div className="space-y-3">
              {upcomingInterviews.map((int) => (
                <div key={int.id} className="p-3 rounded-xl bg-amber-50/50 border border-amber-200/60 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <h4 className="text-xs font-bold text-slate-900">{int.candidateName || int.candidate}</h4>
                    <span className="px-2 py-0.5 text-[10px] font-bold bg-amber-100 text-amber-800 rounded-md">
                      {int.roundType || int.round}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-600">Scheduled: {int.scheduledAt || 'Tomorrow, 2:00 PM'}</p>
                  <div className="flex items-center justify-between pt-1">
                    <span className="text-[10px] text-slate-500">Interviewer: {int.interviewerName || 'Tech Lead'}</span>
                    <Link to="/hr/interviews" className="text-[11px] font-bold text-amber-700 hover:underline">
                      Enter Score & Feedback →
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          </Card>

          {/* 5. Released Offer Letters */}
          <Card padding="lg" className="space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2">
                <Award className="h-5 w-5 text-rose-600" />
                <h3 className="font-bold text-slate-900 text-base">Released Offer Status</h3>
              </div>
              <Link to="/hr/offers" className="text-xs font-semibold text-primary-600 hover:underline">
                View Letters →
              </Link>
            </div>

            <div className="space-y-3">
              {recentOffers.map((off) => (
                <div key={off.id} className="p-3 rounded-xl border border-slate-100 flex items-center justify-between">
                  <div>
                    <h4 className="text-xs font-bold text-slate-900">{off.candidateName || off.candidate}</h4>
                    <p className="text-[11px] text-slate-500">Package: {formatSalary(off.offeredSalary || off.salary)}</p>
                  </div>
                  <Badge status={off.status || 'Released'} size="sm">
                    {off.status || 'Released'}
                  </Badge>
                </div>
              ))}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
