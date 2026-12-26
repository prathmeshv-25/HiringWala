import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { useAuth } from '../../context/AuthContext';
import BASE_URL, { apiFetch, getApiUrl } from '../../config/api';
import { formatDate } from '../../utils/helpers';
import {
  FileText, AlertCircle, RefreshCw, ChevronDown, ChevronUp, Sparkles, Search, Mic, BookOpen, MapPin, Check, X
} from 'lucide-react';
import Badge from '../../components/ui/Badge';
import Button from '../../components/ui/Button';
import EmptyState from '../../components/ui/EmptyState';
import Modal from '../../components/ui/Modal';
import ConfirmDialog from '../../components/ui/ConfirmDialog';
import ResumeScoreCard from '../../components/candidate/ResumeScoreCard';
import TransparencyReportModal from '../../components/candidate/TransparencyReportModal';
import { applyWithdrawnApplicationUpdate, isTerminalApplicationStatus } from '../../utils/applicationLifecycle';
import { Link, useNavigate } from 'react-router-dom';

// ─── Status Configuration & Stepper Helpers ───────────────────────
const STATUS_CONFIG = {
  applied:              { label: 'Applied',                subLabel: 'Application submitted successfully', variant: 'indigo',  stepIndex: 0 },
  under_review:         { label: 'Under Review',           subLabel: 'Application under review by HR',     variant: 'purple',  stepIndex: 1 },
  shortlisted:          { label: 'Shortlisted',            subLabel: 'Shortlisted for next round',         variant: 'teal',    stepIndex: 2 },
  interview_scheduled:  { label: 'Interview Scheduled',    subLabel: 'Interview round scheduled',          variant: 'teal',    stepIndex: 3 },
  interview_done:       { label: 'Interview Done',         subLabel: 'Interview completed',                variant: 'purple',  stepIndex: 3 },
  offered:              { label: 'Offer Extended',         subLabel: 'Offer letter extended by HR',        variant: 'success', stepIndex: 4 },
  hired:                { label: 'Hired!',                 subLabel: 'Congratulations! Selected',          variant: 'success', stepIndex: 4 },
  rejected:             { label: 'Not Selected',           subLabel: 'Recruiter selected other candidate', variant: 'danger',  stepIndex: -1 },
  withdrawn:            { label: 'Withdrawn',              subLabel: 'Application withdrawn by you',        variant: 'default', stepIndex: -1 },
};

function getStatusConfig(status) {
  return STATUS_CONFIG[status] || { label: status, subLabel: 'In Progress', variant: 'default', stepIndex: 1 };
}

// Format relative date (e.g. "3 days ago", "4 weeks ago"); returns null when missing
function getRelativeDuration(dateString) {
  if (!dateString) return null;
  const parsed = new Date(dateString);
  if (Number.isNaN(parsed.getTime())) return null;
  const diffMs = new Date() - parsed;
  const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24));
  if (diffDays <= 0) return 'today';
  if (diffDays === 1) return 'yesterday';
  if (diffDays < 7)  return `${diffDays} days ago`;
  if (diffDays < 30) return `${Math.floor(diffDays / 7)} weeks ago`;
  return `${Math.floor(diffDays / 30)} months ago`;
}

// Map status + optional employer view timestamp → human-readable activity label
function getActivityLabel(status, dateString, viewedAt) {
  if (status === 'applied' && viewedAt) {
    const viewWhen = getRelativeDuration(viewedAt);
    return `Application viewed${viewWhen ? ` ${viewWhen}` : ''}`;
  }
  const when = getRelativeDuration(dateString);
  const suffix = when ? ` ${when}` : '';
  switch (status) {
    case 'applied':             return `Application sent${suffix}`;
    case 'under_review':        return `Under review${suffix}`;
    case 'shortlisted':         return `Shortlisted${suffix}`;
    case 'interview_scheduled': return `Interview scheduled${suffix}`;
    case 'interview_done':      return `Interview completed${suffix}`;
    case 'offered':             return `Offer received${suffix}`;
    case 'hired':               return `Selected${suffix} 🎉`;
    case 'rejected':            return `Not selected${when ? ` (updated ${when})` : ''}`;
    case 'withdrawn':           return `Withdrawn${suffix}`;
    default:                    return `Updated${suffix}`;
  }
}

// Recruiter last active label derived from application's updated_at
function getRecruiterActiveLabel(updatedAt) {
  const dur = getRelativeDuration(updatedAt);
  if (!dur) return 'Status synced';
  return dur === 'today' ? 'Updated today' : `Last updated ${dur}`;
}

function getRelativeTimeStr(dateString) {
  const dur = getRelativeDuration(dateString);
  if (!dur) return 'recently';
  return dur === 'today' ? 'today' : dur;
}

// ─── Horizontal Stepper Component ───────────────────────────────────
function ApplicationStatusStepper({ currentStepIndex, isRejected, isWithdrawn, app }) {
  const fmt = (d) => {
    if (!d) return null;
    try {
      const parsed = new Date(d);
      return Number.isNaN(parsed.getTime()) ? null : formatDate(parsed);
    } catch {
      return null;
    }
  };
  const appliedFmt = fmt(app?.applied_at || app?.created_at);
  const viewedFmt = fmt(app?.viewed_at);
  const updatedFmt = fmt(app?.updated_at || app?.applied_at);
  const isClosed = isRejected || isWithdrawn;

  const steps = [
    {
      label: 'Applied',
      date: appliedFmt || 'Submitted',
    },
    {
      label: 'Application Viewed',
      date: viewedFmt || (currentStepIndex >= 1 ? (updatedFmt || 'Viewed') : 'Pending'),
    },
    {
      label: 'Shortlisted',
      date: currentStepIndex >= 2 ? (updatedFmt || 'Shortlisted') : 'Pending',
    },
    {
      label: 'Interview',
      date: currentStepIndex >= 3 ? (updatedFmt || 'In Progress') : 'Pending',
    },
    {
      label: 'Offer / Decision',
      date: currentStepIndex >= 4 ? (updatedFmt || 'Completed') : (isWithdrawn ? 'Withdrawn' : isRejected ? 'Closed' : 'Pending'),
    },
  ];

  return (
    <div className="py-4 px-2 overflow-x-auto">
      <div className="relative flex items-center justify-between min-w-[420px]">
        {/* Background progress line */}
        <div className="absolute top-4 left-6 right-6 h-0.5 bg-slate-200 z-0" />
        {/* Active fill line */}
        <div
          className="absolute top-4 left-6 h-0.5 bg-emerald-500 transition-all duration-700 z-0"
          style={{
            width: isClosed
              ? '0%'
              : `${Math.min(100, Math.max(0, (currentStepIndex / (steps.length - 1)) * 100))}%`
          }}
        />

        {steps.map((step, idx) => {
          const isCompleted = !isClosed && currentStepIndex > idx;
          const isCurrent   = !isClosed && currentStepIndex === idx;

          return (
            <div key={idx} className="relative z-10 flex flex-col items-center flex-1">
              <div
                className={`w-8 h-8 rounded-full flex items-center justify-center text-xs font-bold transition-all ${
                  isRejected && idx === 0
                    ? 'bg-red-500 text-white shadow-lg shadow-red-200'
                    : isWithdrawn && idx === 0
                    ? 'bg-slate-500 text-white'
                    : isCompleted
                    ? 'bg-emerald-500 text-white shadow-lg shadow-emerald-100'
                    : isCurrent
                    ? 'bg-emerald-500 text-white shadow-lg shadow-emerald-100'
                    : 'bg-white border-2 border-slate-300 text-slate-400'
                }`}
              >
                {isClosed && idx === 0 ? (
                  <X className="w-4 h-4" />
                ) : (isCompleted || isCurrent) ? (
                  <Check className="w-4 h-4 stroke-[2.5]" />
                ) : (
                  <span className="w-2 h-2 rounded-full bg-slate-300" />
                )}
              </div>
              <div className="text-center mt-2 px-1">
                <p className={`text-[11px] font-semibold leading-tight ${
                  isCompleted || isCurrent ? 'text-slate-800' : 'text-slate-400'
                }`}>
                  {step.label}
                </p>
                <p className="text-[10px] text-slate-400 mt-0.5 font-medium">
                  {step.date}
                </p>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ─── Match Criteria Row Component ──
function MatchCriteriaRow({ metricText, isMatch = true, label, subtext, breakdown }) {
  return (
    <div className="flex items-start gap-3 py-3 border-b border-slate-100 last:border-0">
      {/* Metric badge */}
      <div className="shrink-0 min-w-[68px] text-right pt-0.5">
        <span className="text-xs font-extrabold text-slate-700">{metricText}</span>
      </div>

      {/* Icon + text */}
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-1.5">
          {isMatch ? (
            <span className="inline-flex items-center justify-center w-4 h-4 rounded-full bg-emerald-500 shrink-0">
              <Check className="w-2.5 h-2.5 text-white stroke-[3]" />
            </span>
          ) : (
            <span className="inline-flex items-center justify-center w-4 h-4 rounded-full border-2 border-slate-300 shrink-0">
              <X className="w-2 h-2 text-slate-400 stroke-[3]" />
            </span>
          )}
          <h4 className="text-xs font-bold text-slate-900">{label}</h4>
        </div>
        <p className="text-xs text-slate-500 mt-0.5 ml-5.5 leading-snug">
          {subtext}
        </p>
        {breakdown && (
          <p className="text-[11px] text-slate-400 mt-0.5 ml-5.5 leading-snug">
            {breakdown}
          </p>
        )}
      </div>
    </div>
  );
}

export default function CandidateApplications() {
  const { firebaseUser } = useAuth();
  const navigate = useNavigate();
  const detailPaneRef = useRef(null);
  const mountedRef = useRef(true);
  const loadSeqRef = useRef(0);
  const activeTimersRef = useRef(new Set());

  const [applications, setApplications] = useState([]);
  const [selectedAppId, setSelectedAppId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [filterTab, setFilterTab] = useState('all'); // 'all', 'actions', 'closed'
  const [searchTerm, setSearchTerm] = useState('');
  const [withdrawingId, setWithdrawingId] = useState(null);
  const [withdrawTarget, setWithdrawTarget] = useState(null);
  const [withdrawError, setWithdrawError] = useState('');
  const [withdrawNotice, setWithdrawNotice] = useState('');
  const [expandedScoreCard, setExpandedScoreCard] = useState(false);

  const handleSelectApplication = (appId) => {
    setSelectedAppId(appId);
    if (typeof window !== 'undefined' && window.innerWidth < 1024 && detailPaneRef.current) {
      setTimeout(() => detailPaneRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50);
    }
  };

  // Interview Prep Modal state
  const [prepModalOpen, setPrepModalOpen] = useState(false);
  const [prepType, setPrepType] = useState('mock'); // 'mock' or 'qa'
  const [targetPrepApp, setTargetPrepApp] = useState(null);

  // Transparency Report Modal state
  const [transparencyModalApp, setTransparencyModalApp] = useState(null);

  const loadApplications = useCallback(async () => {
    if (!firebaseUser && !localStorage.getItem('token')) {
      setLoading(false);
      return;
    }
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError('');
    try {
      const data = await apiFetch('/api/applications/mine', {}, firebaseUser);
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      const apps = Array.isArray(data?.data) ? data.data : [];

      setApplications(apps);
      setSelectedAppId(prev => {
        if (prev && apps.some(a => a.id === prev)) return prev;
        return apps.length > 0 ? apps[0].id : null;
      });
    } catch (err) {
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setError(err.message || 'Failed to load your applications.');
    } finally {
      if (mountedRef.current && seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [firebaseUser]);

  useEffect(() => {
    mountedRef.current = true;
    const activeTimers = activeTimersRef.current;
    loadApplications();
    return () => {
      mountedRef.current = false;
      activeTimers.forEach(clearTimeout);
      activeTimers.clear();
    };
  }, [loadApplications]);

  // Derived application stats (include applications viewed by HR as recruiter actions)
  const isRecruiterAction = (a) =>
    Boolean(a.viewed_at || a.is_viewed) ||
    ['under_review', 'shortlisted', 'interview_scheduled', 'interview_done', 'offered'].includes(a.status);

  const actionAppsCount = useMemo(() => {
    return applications.filter(isRecruiterAction).length;
  }, [applications]);

  const closedAppsCount = useMemo(() => {
    return applications.filter(a => a.status === 'rejected' || a.status === 'withdrawn').length;
  }, [applications]);

  const platformAppsCount = applications.length;

  // Filtered applications list
  const filteredApps = useMemo(() => {
    return applications.filter(app => {
      // Tab filter
      if (filterTab === 'actions') {
        if (!isRecruiterAction(app)) {
          return false;
        }
      } else if (filterTab === 'closed') {
        if (app.status !== 'rejected' && app.status !== 'withdrawn') {
          return false;
        }
      }

      // Search term filter
      if (searchTerm.trim()) {
        const query = searchTerm.toLowerCase();
        const titleMatch = (app.job_title || app.jobTitle || app.title || '').toLowerCase().includes(query);
        const companyMatch = (app.company_name || app.company || '').toLowerCase().includes(query);
        return titleMatch || companyMatch;
      }

      return true;
    });
  }, [applications, filterTab, searchTerm]);

  // Selected application object
  const selectedApp = useMemo(() => {
    return applications.find(a => a.id === selectedAppId) || filteredApps[0] || applications[0] || null;
  }, [applications, selectedAppId, filteredApps]);

  const handleWithdraw = (app) => {
    if (!app) return;
    setWithdrawError('');
    setWithdrawTarget({
      id: app.id,
      jobTitle: app.job_title || app.jobTitle || app.title || 'this position',
      companyName: app.company_name || app.company || 'the hiring company',
    });
  };

  const handleConfirmWithdraw = async () => {
    if (!withdrawTarget || withdrawingId) return;
    const { id: appId, jobTitle } = withdrawTarget;
    setWithdrawingId(appId);
    setWithdrawError('');
    try {
      await apiFetch(`/api/applications/${appId}`, { method: 'DELETE' }, firebaseUser);
      setApplications((prev) => applyWithdrawnApplicationUpdate(prev, appId));
      setWithdrawTarget(null);
      setWithdrawNotice(`Withdrew your application for ${jobTitle}. Historical details remain preserved in Closed applications.`);
      const t = setTimeout(() => {
        if (mountedRef.current) setWithdrawNotice('');
      }, 5000);
      activeTimersRef.current.add(t);
    } catch (err) {
      setWithdrawError(err.message || 'Failed to withdraw application.');
    } finally {
      setWithdrawingId(null);
    }
  };

  const openInterviewPrep = (app, type) => {
    setTargetPrepApp(app);
    setPrepType(type);
    setPrepModalOpen(true);
  };

  // Render loading state
  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[400px] space-y-4">
        <RefreshCw className="h-8 w-8 animate-spin text-primary-600" />
        <p className="text-sm font-medium text-slate-600">Loading your job applications status…</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[350px] space-y-4 text-center max-w-md mx-auto">
        <AlertCircle className="h-12 w-12 text-red-500" />
        <h3 className="text-lg font-bold text-slate-800">Unable to load applications</h3>
        <p className="text-xs text-slate-500">{error}</p>
        <Button size="sm" onClick={loadApplications} icon={RefreshCw}>Try Again</Button>
      </div>
    );
  }

  // Parse application breakdown analysis
  let parsedAnalysis = null;
  if (selectedApp && selectedApp.analysis_data) {
    try {
      parsedAnalysis = typeof selectedApp.analysis_data === 'string'
        ? JSON.parse(selectedApp.analysis_data)
        : selectedApp.analysis_data;
    } catch {
      parsedAnalysis = null;
    }
  }

  // Real metrics for current selected job (never invent numbers)
  const companyName = selectedApp?.company_name || 'Hiring Company';

  const totalJobAppsCount = typeof selectedApp?.applicants_count === 'number'
    ? selectedApp.applicants_count
    : null;

  const isSelectedRejected = selectedApp?.status === 'rejected';
  const isSelectedWithdrawn = selectedApp?.status === 'withdrawn';
  const isSelectedTerminal = selectedApp ? isTerminalApplicationStatus(selectedApp.status) : false;
  const selectedStatusConfig = selectedApp ? getStatusConfig(selectedApp.status) : getStatusConfig('applied');

  return (
    <div className="space-y-6 pb-12">
      {/* ─── Page Top Header & Stats Counter Bar ─────────────────────────── */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-slate-200 pb-5">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">Job application status</h1>
          <p className="text-xs text-slate-500 mt-1">
            Track recruiter activities, status timelines, and candidate match breakdown
          </p>
        </div>

        {/* Overall Counters */}
        <div className="flex items-center gap-6 bg-white px-5 py-2.5 rounded-2xl border border-slate-200 shadow-2xs">
          <div className="flex items-baseline gap-2">
            <span className="text-2xl font-black text-slate-900">{applications.length}</span>
            <div className="text-[11px] font-semibold text-slate-500 leading-tight">
              Total<br />applies
            </div>
          </div>
          <div className="h-8 w-px bg-slate-200" />
          <div className="flex items-baseline gap-2">
            <span className="text-2xl font-black text-slate-900">{actionAppsCount}</span>
            <div className="text-[11px] font-semibold text-slate-500 leading-tight">
              Application<br />updates
            </div>
          </div>
        </div>
      </div>

      {applications.length === 0 ? (
        <EmptyState
          icon={FileText}
          title="No job applications found"
          description="Browse open job positions on HiringWala and submit your resume to view AI match scores and application timeline."
          actionLabel="Explore Jobs"
          onAction={() => navigate('/candidate/jobs')}
        />
      ) : (
        /* ─── Main 2-Column Naukri Split Layout ─────────────────────────── */
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          
          {/* ─── LEFT COLUMN: Filter Tabs & Application Cards List (4 columns) ─── */}
          <div className="lg:col-span-5 space-y-4">
            
            {/* Filter Pills Header */}
            <div className="flex flex-wrap items-center gap-2">
              <button
                onClick={() => setFilterTab('all')}
                className={`px-3 py-1.5 rounded-full text-xs font-bold transition-all ${
                  filterTab === 'all'
                    ? 'bg-slate-900 text-white shadow-xs'
                    : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-50'
                }`}
              >
                All Applies ({platformAppsCount})
              </button>
              <button
                type="button"
                onClick={() => setFilterTab('actions')}
                className={`px-3 py-1.5 rounded-full text-xs font-bold transition-all cursor-pointer ${
                  filterTab === 'actions'
                    ? 'bg-slate-900 text-white shadow-xs'
                    : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-50'
                }`}
              >
                Recruiter Actions ({actionAppsCount})
              </button>
              <button
                type="button"
                onClick={() => setFilterTab('closed')}
                className={`px-3 py-1.5 rounded-full text-xs font-bold transition-all cursor-pointer ${
                  filterTab === 'closed'
                    ? 'bg-slate-900 text-white shadow-xs'
                    : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-50'
                }`}
              >
                Closed ({closedAppsCount})
              </button>
            </div>

            {/* Quick Search */}
            <div className="relative">
              <label htmlFor="applications-search" className="sr-only">
                Search job title or company
              </label>
              <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                id="applications-search"
                type="text"
                placeholder="Search job title or company..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="w-full pl-9 pr-8 py-2 text-xs bg-white border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-primary-500/20 focus:border-primary-500"
              />
              {searchTerm && (
                <button
                  type="button"
                  onClick={() => setSearchTerm('')}
                  aria-label="Clear application search"
                  className="absolute right-2.5 top-2 text-slate-400 hover:text-slate-600 p-0.5 rounded"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>

            {/* Application List Cards */}
            {filteredApps.length === 0 ? (
              <div className="p-6 text-center bg-white rounded-2xl border border-slate-200 space-y-2">
                <p className="text-xs font-semibold text-slate-600">
                  No applications match this filter.
                </p>
                <button
                  type="button"
                  onClick={() => {
                    setFilterTab('all');
                    setSearchTerm('');
                  }}
                  className="text-xs font-bold text-primary-600 hover:underline cursor-pointer"
                >
                  Show all applications
                </button>
              </div>
            ) : (
            <div className="space-y-2">
              {filteredApps.map((app) => {
                const isSelected = selectedApp?.id === app.id;
                const isRejectedOrWithdrawn = app.status === 'rejected' || app.status === 'withdrawn';
                const activityLabel = getActivityLabel(app.status, app.updated_at || app.applied_at, app.viewed_at);
                const recruiterLabel = getRecruiterActiveLabel(app.updated_at);

                return (
                  <div
                    key={app.id}
                    className={`p-4 rounded-xl border transition-all relative ${
                      isSelected
                        ? 'bg-slate-50 border-slate-300 shadow-sm'
                        : 'bg-white border-slate-200 hover:border-slate-300 hover:bg-slate-50/50'
                    }`}
                  >
                    {/* Active left border accent */}
                    {isSelected && (
                      <div className="absolute left-0 top-2 bottom-2 w-0.5 bg-slate-800 rounded-r-full" />
                    )}

                    <div className="space-y-2 pl-1">
                      <button
                        type="button"
                        onClick={() => handleSelectApplication(app.id)}
                        aria-current={isSelected ? 'true' : undefined}
                        className="w-full text-left space-y-2 cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 rounded-lg"
                      >
                        {/* Job Title */}
                        <h3 className={`font-bold text-sm leading-snug ${
                          isSelected ? 'text-slate-900' : 'text-slate-800'
                        }`}>
                          {app.job_title || app.jobTitle || app.title || 'Job Position'}
                        </h3>

                        {/* Company name & location */}
                        <div className="flex flex-wrap items-center gap-1.5 text-xs text-slate-600">
                          <span className="font-medium">{app.company_name || app.company || 'Hiring Company'}</span>
                          {app.job_location && (
                            <>
                              <span className="text-slate-300">•</span>
                              <span className="text-slate-500">{app.job_location}</span>
                            </>
                          )}
                        </div>

                        {/* Activity status + updated time */}
                        <div className="flex items-center gap-2 flex-wrap">
                          <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold">
                            <Check className={`w-3.5 h-3.5 ${
                              isRejectedOrWithdrawn ? 'text-slate-400' : 'text-emerald-600'
                            }`} />
                            <span className={isRejectedOrWithdrawn ? 'text-slate-500' : 'text-emerald-700'}>
                              {activityLabel}
                            </span>
                          </div>
                          <span className="text-[11px] text-slate-400">{recruiterLabel}</span>
                        </div>
                      </button>

                      {/* Interview Prep row */}
                      <div className="pt-1.5 border-t border-slate-100 flex items-center justify-between">
                        <span className="text-[11px] text-slate-400">Prep for this interview</span>
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => openInterviewPrep(app, 'mock')}
                            className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-700 hover:text-primary-700 px-2 py-0.5 rounded border border-slate-200 bg-white hover:bg-primary-50 hover:border-primary-300 transition-colors cursor-pointer"
                          >
                            <Mic className="w-3 h-3" />
                            Mock
                          </button>
                          <button
                            type="button"
                            onClick={() => openInterviewPrep(app, 'qa')}
                            className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-700 hover:text-primary-700 px-2 py-0.5 rounded border border-slate-200 bg-white hover:bg-primary-50 hover:border-primary-300 transition-colors cursor-pointer"
                          >
                            <BookOpen className="w-3 h-3" />
                            Q&A
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
            )}
          </div>

          {/* ─── RIGHT COLUMN: Selected Application Details Pane (7 columns) ─── */}
          {selectedApp ? (
            <div ref={detailPaneRef} className="lg:col-span-7 bg-white rounded-2xl border border-slate-200 shadow-2xs p-6 space-y-6">
              
              {/* Header: Title, Company & View Similar Jobs */}
              <div className="flex flex-col md:flex-row md:items-start justify-between gap-4 pb-4 border-b border-slate-100">
                <div>
                  <h2 className="text-xl font-extrabold text-slate-900 tracking-tight">
                    {selectedApp.job_title || selectedApp.jobTitle || selectedApp.title || 'Job Position'}
                  </h2>
                  <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600 mt-1">
                    <span className="font-semibold text-slate-800">{selectedApp.company_name || selectedApp.company || 'Hiring Company'}</span>
                    {selectedApp.job_department && (
                      <>
                        <span>•</span>
                        <span>{selectedApp.job_department}</span>
                      </>
                    )}
                    {selectedApp.job_location && (
                      <>
                        <span>•</span>
                        <span className="flex items-center gap-1 text-slate-500">
                          <MapPin className="w-3.5 h-3.5" />
                          {selectedApp.job_location}
                        </span>
                      </>
                    )}
                  </div>
                </div>

                <Link
                  to="/candidate/jobs"
                  className="text-xs font-bold text-primary-600 hover:text-primary-700 hover:underline shrink-0"
                >
                  View similar jobs
                </Link>
              </div>

              {/* Transparency & Candidate Feedback Callout Banner */}
              <div className="bg-gradient-to-r from-cyan-950 via-slate-900 to-indigo-950 p-4.5 rounded-2xl text-white flex flex-col sm:flex-row sm:items-center justify-between gap-4 shadow-sm border border-cyan-800/40">
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="w-2 h-2 rounded-full bg-cyan-400 animate-ping" />
                    <span className="text-[11px] font-black uppercase tracking-wider text-cyan-300">
                      Transparent Feedback & Skill Insights
                    </span>
                  </div>
                  <h4 className="text-sm font-extrabold text-white">
                    Stage-Wise Score Breakdown & Improvement Areas
                  </h4>
                  <p className="text-xs text-slate-300">
                    See matched skills, target gaps, and round-by-round ratings.
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => setTransparencyModalApp(selectedApp)}
                  className="bg-cyan-400 hover:bg-cyan-300 text-slate-950 font-bold shrink-0 cursor-pointer shadow-md shadow-cyan-400/20"
                >
                  <Sparkles className="w-3.5 h-3.5 mr-1.5" />
                  View Growth Report
                </Button>
              </div>

              {/* Application Status Stepper Timeline */}
              <div>
                <div className="flex items-center justify-between mb-3">
                  <h3 className="text-sm font-bold text-slate-900">Application status</h3>
                </div>

                <ApplicationStatusStepper
                  currentStepIndex={
                    selectedApp.viewed_at || selectedApp.is_viewed
                      ? Math.max(selectedStatusConfig.stepIndex, 1)
                      : selectedStatusConfig.stepIndex
                  }
                  isRejected={isSelectedRejected}
                  isWithdrawn={isSelectedWithdrawn}
                  app={selectedApp}
                />
              </div>

              {/* Activity on this Job Stat Card */}
              <div className="space-y-3">
                <h3 className="text-xs font-extrabold text-slate-900 uppercase tracking-wider">
                  Activity on this job
                </h3>
                <div className="grid grid-cols-2 gap-4">
                  <div className="bg-white p-4 rounded-2xl border border-slate-200 text-center shadow-2xs">
                    <div className="text-2xl font-black text-slate-900">
                      {totalJobAppsCount !== null ? totalJobAppsCount.toLocaleString() : '—'}
                    </div>
                    <div className="text-xs font-semibold text-slate-500 mt-0.5">
                      Total applications on role
                    </div>
                  </div>
                  <div className="bg-white p-4 rounded-2xl border border-slate-200 text-center shadow-2xs">
                    <div className="text-base sm:text-lg font-black text-slate-900">
                      {selectedApp.viewed_at
                        ? formatDate(selectedApp.viewed_at)
                        : selectedStatusConfig.stepIndex >= 1
                        ? 'Viewed'
                        : 'Pending Review'}
                    </div>
                    <div className="text-xs font-semibold text-slate-500 mt-0.5">
                      Your application review status
                    </div>
                  </div>
                </div>
              </div>

              {/* Match Criteria Section: Honest role alignment summary */}
              <div className="space-y-3 pt-2 border-t border-slate-100">
                <div>
                  <h3 className="text-sm font-bold text-slate-900">Application alignment summary</h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Key job criteria compared with your submitted application data.
                  </p>
                </div>

                <div className="divide-y divide-slate-100">
                  {/* 1. Submission Date */}
                  {(() => {
                    const daysAgo = selectedApp.applied_at
                      ? Math.max(0, Math.floor((new Date() - new Date(selectedApp.applied_at)) / (1000 * 60 * 60 * 24)))
                      : null;
                    return (
                      <MatchCriteriaRow
                        metricText={daysAgo !== null ? `${daysAgo}d ago` : 'Submitted'}
                        isMatch={true}
                        label="Application Submitted"
                        subtext={selectedApp.applied_at ? `Submitted on ${formatDate(selectedApp.applied_at)}` : 'Submission recorded'}
                      />
                    );
                  })()}

                  {/* 2. Keyskills — from AI rule-based match */}
                  {(() => {
                    const rawBreakdown = parsedAnalysis?.skillMatch;
                    const matched = rawBreakdown?.matched?.length || 0;
                    const total = rawBreakdown?.totalRequired || 0;
                    const skillPct = total > 0
                      ? Math.round((matched / total) * 100)
                      : (selectedApp.ai_score !== null && selectedApp.ai_score !== undefined ? Math.round(Number(selectedApp.ai_score)) : null);
                    const matchedStr = rawBreakdown?.matched?.slice(0, 5).join(', ');
                    return (
                      <MatchCriteriaRow
                        metricText={skillPct !== null ? `${skillPct}%` : 'Pending'}
                        isMatch={skillPct !== null ? skillPct >= 50 : false}
                        label="Key Skills Alignment"
                        subtext={total > 0 ? `${matched} of ${total} required skills matched` : 'Skill comparison summary'}
                        breakdown={matchedStr ? `Matched: ${matchedStr}` : (selectedApp.skills_required ? `Required: ${selectedApp.skills_required}` : null)}
                      />
                    );
                  })()}

                  {/* 3. Location */}
                  <MatchCriteriaRow
                    metricText={selectedApp.job_location ? 'Listed' : 'Flexible'}
                    isMatch={Boolean(selectedApp.job_location)}
                    label="Location"
                    subtext={selectedApp.job_location ? `Job location: ${selectedApp.job_location}` : 'Location specified in job posting'}
                  />

                  {/* 4. Work Experience */}
                  {(() => {
                    const expMin = selectedApp.experience_min;
                    const expLevel = selectedApp.experience_level;
                    return (
                      <MatchCriteriaRow
                        metricText={typeof expMin === 'number' ? `${expMin}+ yrs` : (expLevel || 'Listed')}
                        isMatch={true}
                        label="Experience Requirement"
                        subtext="Role experience baseline"
                        breakdown={`Required: ${typeof expMin === 'number' ? `${expMin}+ yrs` : 'Not specified'}${expLevel ? `  •  ${expLevel}` : ''}`}
                      />
                    );
                  })()}

                  {/* 5. Department */}
                  <MatchCriteriaRow
                    metricText={selectedApp.job_department ? 'Listed' : 'General'}
                    isMatch={Boolean(selectedApp.job_department)}
                    label="Department"
                    subtext={selectedApp.job_department ? `Team: ${selectedApp.job_department}` : 'Department not specified on role'}
                  />
                </div>
              </div>

              {/* AI Semantic Fit & Scorecard */}
              <div className="pt-2 border-t border-slate-100 space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Sparkles className="w-4 h-4 text-cyan-600" />
                    <h3 className="text-xs font-extrabold text-slate-900 uppercase tracking-wider">
                      AI Match Scorecard & Semantic Fit
                    </h3>
                  </div>
                  <button
                    type="button"
                    onClick={() => setExpandedScoreCard(!expandedScoreCard)}
                    className="text-xs font-semibold text-cyan-700 hover:text-cyan-800 flex items-center gap-1 cursor-pointer"
                  >
                    {expandedScoreCard ? 'Hide Full Breakdown' : 'View AI Breakdown'}
                    {expandedScoreCard ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                  </button>
                </div>

                {(() => {
                  const displayScore = !isNaN(Number(selectedApp.ai_score)) && selectedApp.ai_score !== null
                    ? Math.round(Number(selectedApp.ai_score))
                    : (selectedApp.matchScore !== null && selectedApp.matchScore !== undefined && !isNaN(Number(selectedApp.matchScore))
                        ? Math.round(Number(selectedApp.matchScore))
                        : null);
                  return (
                    <div className="bg-gradient-to-r from-cyan-500/10 via-indigo-500/10 to-slate-900/5 border border-cyan-200 p-4 rounded-2xl flex items-center justify-between gap-3">
                      <div>
                        <div className="text-xs font-bold text-cyan-950">
                          Composite AI Fit Score:{' '}
                          <span className="text-base text-cyan-600 font-extrabold">
                            {displayScore !== null ? `${displayScore}%` : 'Pending'}
                          </span>
                        </div>
                        <p className="text-[11px] text-slate-600 mt-0.5">
                          {displayScore !== null
                            ? 'Evaluated using semantic resume similarity and skill overlap'
                            : 'AI screening score will appear once analysis completes'}
                        </p>
                      </div>
                      <Badge variant="teal">{displayScore !== null ? 'AI Screened' : 'Queued'}</Badge>
                    </div>
                  );
                })()}

                {expandedScoreCard && (
                  <div className="mt-3">
                    <ResumeScoreCard
                      analysis={{
                        overallScore: !isNaN(Number(selectedApp.ai_score)) && selectedApp.ai_score !== null ? Number(selectedApp.ai_score) : (Number(selectedApp.matchScore) || 0),
                        summary: selectedApp.ai_notes || 'Detailed AI screening notes are shown below.',
                        breakdown: parsedAnalysis || {},
                      }}
                    />
                  </div>
                )}
              </div>

              {/* HR Recruiter Profile Card */}
              <div className="pt-4 border-t border-slate-100">
                <div className="bg-slate-50 p-4 rounded-2xl border border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="flex items-center gap-3">
                    <div className="w-12 h-12 rounded-full bg-slate-200 text-slate-600 font-bold flex items-center justify-center text-sm shrink-0 border border-slate-300">
                      {selectedApp.recruiter_name ? selectedApp.recruiter_name.substring(0, 2).toUpperCase() : 'HR'}
                    </div>
                    <div>
                      <h4 className="text-xs font-extrabold text-slate-900">
                        {selectedApp.recruiter_name || 'Hiring Team'}
                      </h4>
                      <p className="text-xs text-slate-500">
                        {selectedApp.recruiter_title || `Recruitment at ${companyName}`}
                      </p>
                      <p className="text-[11px] text-slate-400 mt-0.5">
                        Updated {getRelativeTimeStr(selectedApp.updated_at || selectedApp.applied_at || selectedApp.created_at)}
                      </p>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {selectedApp.resume_url && (
                      <a
                        href={getApiUrl(selectedApp.resume_url)}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white border border-slate-200 text-xs font-semibold text-slate-700 hover:border-slate-300 hover:bg-slate-50 transition-colors shadow-2xs"
                      >
                        <FileText className="w-3.5 h-3.5" />
                        View PDF
                      </a>
                    )}
                    {!isSelectedTerminal && (
                      <button
                        type="button"
                        onClick={() => handleWithdraw(selectedApp)}
                        disabled={withdrawingId === selectedApp.id}
                        className="text-xs text-slate-500 hover:text-red-600 font-semibold px-2.5 py-1.5 cursor-pointer rounded-lg hover:bg-red-50 transition-colors"
                      >
                        {withdrawingId === selectedApp.id ? 'Withdrawing...' : 'Withdraw'}
                      </button>
                    )}
                  </div>
                </div>
              </div>

            </div>
          ) : (
            <div className="lg:col-span-7 p-12 text-center bg-white rounded-2xl border border-slate-200">
              <p className="text-xs text-slate-500">Select an application from the list to view detailed status timeline.</p>
            </div>
          )}

        </div>
      )}

      {/* ─── Interactive Interview Prep Modal (Mock / Q&A) ──────────────── */}
      {prepModalOpen && targetPrepApp && (
        <Modal
          isOpen={prepModalOpen}
          onClose={() => setPrepModalOpen(false)}
          title={`Interview Prep — ${targetPrepApp.job_title}`}
        >
          <div className="space-y-5 py-2">
            <div className="p-4 bg-primary-50/60 border border-primary-200/60 rounded-2xl flex items-start gap-3">
              <Sparkles className="w-5 h-5 text-primary-600 shrink-0 mt-0.5" />
              <div>
                <h4 className="text-xs font-extrabold text-primary-900">
                  AI Interview Coach for {targetPrepApp.job_title}
                </h4>
                <p className="text-xs text-primary-700 mt-0.5">
                  Prepare for your upcoming rounds at {targetPrepApp.company_name} with tailored practice questions and instant feedback.
                </p>
              </div>
            </div>

            {prepType === 'mock' ? (
              <div className="space-y-4">
                <h4 className="text-xs font-extrabold text-slate-900 uppercase tracking-wider">
                  Recommended AI Mock Interview Simulator
                </h4>
                <div className="space-y-3">
                  <div className="p-3.5 bg-slate-50 border border-slate-200 rounded-xl space-y-1">
                    <p className="text-xs font-bold text-slate-800">Round 1: Technical & Skill Alignment</p>
                    <p className="text-xs text-slate-500">15 mins • 5 scenario-based questions tailored to {targetPrepApp.skills_required || 'role required skills'}</p>
                  </div>
                  <div className="p-3.5 bg-slate-50 border border-slate-200 rounded-xl space-y-1">
                    <p className="text-xs font-bold text-slate-800">Round 2: Behavioral & Cultural Fit</p>
                    <p className="text-xs text-slate-500">10 mins • STAR method response evaluation</p>
                  </div>
                </div>
                <div className="pt-2 flex items-center justify-end gap-2">
                  <Button size="sm" variant="ghost" onClick={() => setPrepModalOpen(false)}>Close</Button>
                  <Button size="sm" icon={Mic} onClick={() => { setPrepModalOpen(false); navigate('/candidate/interviews'); }}>
                    Start AI Mock Interview
                  </Button>
                </div>
              </div>
            ) : (
              <div className="space-y-4">
                <h4 className="text-xs font-extrabold text-slate-900 uppercase tracking-wider">
                  Top Interview Q&A for {targetPrepApp.job_title}
                </h4>
                <div className="space-y-3 max-h-60 overflow-y-auto pr-1">
                  <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl space-y-1">
                    <p className="text-xs font-bold text-slate-900">Q: Can you walk us through your key projects relevant to this role?</p>
                    <p className="text-xs text-slate-600">Tip: Highlight your role, technical architecture choices, key metric improvements, and results achieved.</p>
                  </div>
                  <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl space-y-1">
                    <p className="text-xs font-bold text-slate-900">Q: How do you handle tight deadlines or missing data?</p>
                    <p className="text-xs text-slate-600">Tip: Demonstrate problem-solving, structured communication with stakeholders, and adaptability.</p>
                  </div>
                </div>
                <div className="pt-2 flex items-center justify-end gap-2">
                  <Button size="sm" variant="ghost" onClick={() => setPrepModalOpen(false)}>Close</Button>
                  <Button size="sm" icon={BookOpen} onClick={() => { setPrepModalOpen(false); navigate('/candidate/interviews'); }}>
                    Explore All Questions
                  </Button>
                </div>
              </div>
            )}
          </div>
        </Modal>
      )}

      {/* Candidate Stage-Wise Transparency & Growth Modal */}
      <TransparencyReportModal
        isOpen={!!transparencyModalApp}
        onClose={() => setTransparencyModalApp(null)}
        application={transparencyModalApp}
      />

      {withdrawNotice && (
        <div
          role="status"
          aria-live="polite"
          className="fixed bottom-20 md:bottom-5 right-4 z-40 flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-2.5 text-xs font-semibold text-white shadow-lg"
        >
          <span>{withdrawNotice}</span>
          <button
            type="button"
            aria-label="Dismiss withdrawal confirmation"
            onClick={() => setWithdrawNotice('')}
            className="text-slate-300 hover:text-white cursor-pointer"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
      )}

      <ConfirmDialog
        isOpen={!!withdrawTarget}
        onClose={() => {
          if (!withdrawingId) {
            setWithdrawTarget(null);
            setWithdrawError('');
          }
        }}
        onConfirm={handleConfirmWithdraw}
        title="Withdraw Application"
        description={
          withdrawTarget
            ? `Withdraw your application for ${withdrawTarget.jobTitle} at ${withdrawTarget.companyName}?`
            : ''
        }
        consequences={[
          'Your application will be marked as Withdrawn and preserved in your Closed applications history.',
          'Recruiters will stop considering this application for active rounds.',
          'Withdrawn applications cannot be re-submitted for this same job posting.',
        ]}
        confirmLabel="Withdraw Application"
        cancelLabel="Keep Application"
        variant="danger"
        loading={Boolean(withdrawingId)}
        error={withdrawError}
      />
    </div>
  );
}
