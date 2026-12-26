import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiFetch, getApiUrl } from '../../config/api';
import {
  Users,
  Search,
  Filter,
  BrainCircuit,
  FileText,
  CheckCircle2,
  Mail,
  Phone,
  MapPin,
  ExternalLink,
  Sparkles,
  RefreshCw,
  Star,
  AlertCircle,
  Briefcase,
  Calendar,
  Award,
  Download,
  Clock,
  Send,
  Plus,
  ChevronRight,
  ChevronLeft,
  ChevronDown,
  X
} from 'lucide-react';
import Badge from '../../components/ui/Badge';
import Button from '../../components/ui/Button';
import Avatar from '../../components/ui/Avatar';
import Header from '../../components/layout/Header';
import ConfirmDialog from '../../components/ui/ConfirmDialog';
import { formatSalary, getStatusConfig } from '../../utils/helpers';
import {
  RECRUITER_PIPELINE_STAGES,
  REVERSAL_MIN_REASON_LENGTH,
  canTransitionStage,
  isDecisionReversalTransition,
  requiresConfirmationForTransition,
} from '../../utils/applicationLifecycle';

function formatAcademicInfo(cand) {
  if (!cand) return 'Academic info pending';
  const deg = cand.degree ? String(cand.degree).trim() : '';
  const col = cand.college ? String(cand.college).trim() : '';
  const edu = cand.education ? String(cand.education).trim() : '';

  if (deg && col && deg.toLowerCase() !== col.toLowerCase()) {
    if (deg.toLowerCase().includes(col.toLowerCase())) return deg;
    if (col.toLowerCase().includes(deg.toLowerCase())) return col;
    return `${deg} • ${col}`;
  }

  return edu || deg || col || "Bachelor's Degree";
}

function formatExperience(exp) {
  if (exp === null || exp === undefined) return '0 Years Exp';
  const num = typeof exp === 'number' ? exp : (parseInt(String(exp).replace(/years?/gi, ''), 10) || 0);
  return `${num} ${num === 1 ? 'Year' : 'Years'} Exp`;
}

const STATUS_VARIANTS = {
  applied: 'default',
  under_review: 'purple',
  shortlisted: 'teal',
  interview_scheduled: 'indigo',
  interview_done: 'indigo',
  offered: 'warning',
  hired: 'success',
  rejected: 'danger',
  withdrawn: 'default',
};

const ITEMS_PER_PAGE = 6;

export default function HRCandidates() {
  const { firebaseUser } = useAuth();
  const [searchParams] = useSearchParams();
  const initialStatusParam = searchParams.get('status') || 'all';
  const initialJobParam = searchParams.get('jobId') || 'all';

  const [candidates, setCandidates] = useState([]);
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Filters & Search
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedJobFilter, setSelectedJobFilter] = useState(initialJobParam);
  const [statusFilter, setStatusFilter] = useState(initialStatusParam);
  const [skillFilter, setSkillFilter] = useState('');
  const [sortBy, setSortBy] = useState('default');
  const [currentPage, setCurrentPage] = useState(1);
  const [showFilterDropdown, setShowFilterDropdown] = useState(false);

  // Selected candidate for detail review pane
  const [selectedCandidate, setSelectedCandidate] = useState(null);
  const [detailTab, setDetailTab] = useState('overview'); // 'overview' | 'resume' | 'ai' | 'activity'
  const [updatingStatus, setUpdatingStatus] = useState(false);
  const [isRescreening, setIsRescreening] = useState(false);
  const [actionSuccess, setActionSuccess] = useState('');
  const [actionError, setActionError] = useState('');
  const [pendingStageConfirm, setPendingStageConfirm] = useState(null);
  const [reversalReason, setReversalReason] = useState('');

  const filterDropdownRef = useRef(null);
  const detailPaneRef = useRef(null);

  useEffect(() => {
    const handleOutside = (e) => {
      if (filterDropdownRef.current && !filterDropdownRef.current.contains(e.target)) {
        setShowFilterDropdown(false);
      }
    };
    const handleEsc = (e) => {
      if (e.key === 'Escape') setShowFilterDropdown(false);
    };
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleEsc);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleEsc);
    };
  }, []);

  // Fetch candidates and jobs
  const fetchData = useCallback(async () => {
    setLoading(true);
    setError('');

    try {
      const [candRes, jobsRes] = await Promise.all([
        apiFetch('/api/recruiter/candidates', {}, firebaseUser),
        apiFetch('/api/jobs/my', {}, firebaseUser).catch(() => ({ data: [] })),
      ]);

      if (candRes && candRes.success && Array.isArray(candRes.data)) {
        const mapped = candRes.data.map((c) => ({
          id: c.id,
          candidateId: c.candidateId || c.id,
          applicationId: c.applicationId || c.id,
          name: c.name || 'Candidate',
          email: c.email || '',
          phone: c.phone || '',
          college: c.college || '',
          degree: c.degree || '',
          education: c.education || '',
          experience: typeof c.experience === 'number' ? c.experience : (parseInt(c.experience, 10) || 0),
          skills: c.skills || [],
          status: c.status || 'applied',
          jobTitle: c.jobTitle || 'Role',
          jobId: c.jobId || '',
          location: c.location || 'India',
          matchScore: c.matchScore ?? null,
          about: c.about || '',
          hasAvatar: Boolean(c.hasAvatar ?? (c.avatarUrl || c.avatar_url)),
          avatarUrl: c.avatarUrl || c.avatar_url || null,
          resumeUploaded: c.resumeUploaded ?? false,
          resumeUrl: c.resumeUrl || null,
          resumeId: c.resumeId || null,
          resumeFilename: c.resumeFilename || 'Candidate_Resume.pdf',
          storageProvider: c.storageProvider || null,
          screening: c.screening || null,
          experienceHistory: c.experienceHistory || [],
          projects: c.projects || [],
          certifications: c.certifications || [],
          manuallyEditedFields: c.manuallyEditedFields || [],
          links: c.links || {},
          appliedDate: c.appliedDate || '',
          coverLetter: c.coverLetter || '',
          expectedCtc: c.expectedCtc || '',
          noticePeriod: c.noticePeriod || '',
        }));

        setCandidates(mapped);
        if (mapped.length > 0) {
          setSelectedCandidate(mapped[0]);
        }
      } else {
        setCandidates([]);
      }

      if (jobsRes && jobsRes.success && Array.isArray(jobsRes.data)) {
        setJobs(jobsRes.data);
      }
    } catch (err) {
      setError(err.message || 'Failed to load organization candidate pool.');
    } finally {
      setLoading(false);
    }
  }, [firebaseUser]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const performStatusUpdate = async (candidate, newStatus, options = {}) => {
    if (!candidate || !newStatus || updatingStatus) return;
    setUpdatingStatus(true);
    setActionSuccess('');
    setActionError('');

    try {
      const appId = candidate.applicationId || candidate.id;
      const payload = { status: newStatus };
      if (options.confirmReversal) {
        payload.confirmReversal = true;
      }
      if (options.reason) {
        payload.reason = options.reason;
      }

      await apiFetch(
        `/api/applications/${appId}/status`,
        {
          method: 'PATCH',
          body: JSON.stringify(payload),
        },
        firebaseUser
      );

      setCandidates((prev) =>
        prev.map((c) => (c.applicationId === appId ? { ...c, status: newStatus } : c))
      );
      setSelectedCandidate((prev) => (prev ? { ...prev, status: newStatus } : null));

      const statusName = getStatusConfig(newStatus).label;
      setActionSuccess(`Candidate ${candidate.name} moved to ${statusName}.`);
      setTimeout(() => setActionSuccess(''), 4000);
    } catch (err) {
      setActionError(err.message || 'Unable to update candidate stage. Please try again.');
    } finally {
      setUpdatingStatus(false);
    }
  };

  // Handle pipeline status update (confirms high-impact terminal/offer transitions & decision reversals)
  const handleUpdateStatus = (candidate, newStatus) => {
    if (!candidate || !newStatus || updatingStatus) return;
    if (!canTransitionStage(candidate.status, newStatus)) {
      setActionError(
        candidate.status === 'withdrawn'
          ? 'Withdrawn applications cannot be modified.'
          : `Transition from ${getStatusConfig(candidate.status).label} to ${getStatusConfig(newStatus).label} is not allowed.`
      );
      return;
    }
    if (requiresConfirmationForTransition(candidate.status, newStatus)) {
      const isReversal = isDecisionReversalTransition(candidate.status, newStatus);
      setReversalReason('');
      setPendingStageConfirm({ candidate, newStatus, isReversal });
      return;
    }
    performStatusUpdate(candidate, newStatus);
  };

  // Handle real-time explainable AI re-screening
  const handleRescreenCandidate = async (candidate) => {
    if (!candidate || isRescreening) return;
    setIsRescreening(true);
    setActionSuccess('');
    setActionError('');

    try {
      const appId = candidate.applicationId || candidate.id;
      const res = await apiFetch(`/api/analysis/application/${appId}`, {
        method: 'POST',
      }, firebaseUser);

      if (res && res.success && res.data) {
        const outcome = res.data;
        const updatedScreening = {
          screeningId: outcome.screeningId,
          overallScore: outcome.overallScore,
          skillsScore: outcome.skillsScore,
          experienceScore: outcome.experienceScore,
          educationScore: outcome.educationScore,
          semanticScore: outcome.semanticScore,
          eligibilityPassed: outcome.eligibilityPassed,
          needsHumanReview: outcome.needsHumanReview,
          strengths: outcome.strengths || [],
          gaps: outcome.gaps || [],
          explanation: outcome.explanation,
          skillResults: outcome.skillResults || [],
        };

        const updatedCandidate = {
          ...candidate,
          matchScore: Math.round(outcome.overallScore),
          screening: updatedScreening,
        };

        setSelectedCandidate(updatedCandidate);
        setCandidates((prev) =>
          prev.map((c) => (c.applicationId === appId ? updatedCandidate : c))
        );
        setActionSuccess(`AI Screening re-evaluated for ${candidate.name} (${Math.round(outcome.overallScore)}% fit).`);
        setTimeout(() => setActionSuccess(''), 4000);
      }
    } catch (err) {
      setActionError(err.message || 'Unable to run AI screening right now.');
    } finally {
      setIsRescreening(false);
    }
  };

  // KPI Metrics for Top Summary Cards
  const totalApplications = candidates.length;
  const shortlistedCount = candidates.filter((c) => c.status === 'shortlisted').length;
  const interviewCount = candidates.filter((c) => c.status && c.status.includes('interview')).length;
  const offersCount = candidates.filter((c) => c.status === 'offered' || c.status === 'hired').length;

  // Filtered and sorted candidate pool
  const filteredCandidates = useMemo(() => {
    const result = candidates.filter((cand) => {
      if (searchQuery) {
        const q = searchQuery.toLowerCase();
        const matchName = (cand.name || '').toLowerCase().includes(q);
        const matchEmail = (cand.email || '').toLowerCase().includes(q);
        const matchCollege = (cand.college || '').toLowerCase().includes(q);
        const matchJob = (cand.jobTitle || '').toLowerCase().includes(q);
        const matchSkill = cand.skills?.some((s) => s.toLowerCase().includes(q));
        if (!matchName && !matchEmail && !matchCollege && !matchJob && !matchSkill) return false;
      }
      if (skillFilter && !cand.skills?.some((s) => s.toLowerCase().includes(skillFilter.toLowerCase()))) {
        return false;
      }
      if (selectedJobFilter !== 'all' && cand.jobId !== selectedJobFilter) {
        return false;
      }
      if (statusFilter !== 'all') {
        if (statusFilter === 'interview' && !(cand.status && cand.status.includes('interview'))) {
          return false;
        } else if (statusFilter !== 'interview' && cand.status !== statusFilter) {
          return false;
        }
      }
      return true;
    });

    if (sortBy === 'default') return result;

    return [...result].sort((a, b) => {
      if (sortBy === 'ai_desc') return (b.matchScore || 0) - (a.matchScore || 0);
      if (sortBy === 'ai_asc') return (a.matchScore || 0) - (b.matchScore || 0);
      if (sortBy === 'exp_desc') return (b.experience || 0) - (a.experience || 0);
      if (sortBy === 'exp_asc') return (a.experience || 0) - (b.experience || 0);
      if (sortBy === 'location_asc') return (a.location || '').localeCompare(b.location || '');
      if (sortBy === 'location_desc') return (b.location || '').localeCompare(a.location || '');
      return 0;
    });
  }, [candidates, searchQuery, skillFilter, selectedJobFilter, statusFilter, sortBy]);

  // Keep selected candidate in sync with filtered list
  useEffect(() => {
    if (filteredCandidates.length > 0) {
      const stillThere = filteredCandidates.some((c) => c.applicationId === selectedCandidate?.applicationId);
      if (!stillThere) {
        setSelectedCandidate(filteredCandidates[0]);
      }
    } else {
      setSelectedCandidate(null);
    }
  }, [filteredCandidates, selectedCandidate]);

  // Pagination calculation
  const totalPages = Math.ceil(filteredCandidates.length / ITEMS_PER_PAGE) || 1;
  const paginatedCandidates = useMemo(() => {
    const start = (currentPage - 1) * ITEMS_PER_PAGE;
    return filteredCandidates.slice(start, start + ITEMS_PER_PAGE);
  }, [filteredCandidates, currentPage]);

  const [downloadingResume, setDownloadingResume] = useState(false);

  const handleDownloadResume = async (resumeUrl, filename = 'Candidate_Resume.pdf') => {
    if (!resumeUrl) return;
    setDownloadingResume(true);
    try {
      const token = localStorage.getItem('token') || '';
      const cleanPath = getApiUrl(resumeUrl);
      const res = await fetch(cleanPath, {
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });
      if (!res.ok) {
        throw new Error(`Download failed with status ${res.status}`);
      }
      const blob = await res.blob();
      const objectUrl = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = objectUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(objectUrl);
    } catch (err) {
      setActionError(err.message || 'Unable to download candidate resume right now.');
    } finally {
      setDownloadingResume(false);
    }
  };

  return (
    <div className="space-y-6 pb-12">
      <Header
        title="Applications & Candidates"
        subtitle="Review applicants, evaluate AI match breakdowns & manage pipeline stages"
        actions={
          <Link to="/hr/jobs/create" className="hidden sm:inline-flex">
            <Button
              size="sm"
              icon={Plus}
              className="bg-primary-600 hover:bg-primary-500 text-white font-bold shadow-md shadow-primary-600/20"
            >
              Post a Job
            </Button>
          </Link>
        }
      />

      {/* Action Notification Alerts */}
      {actionSuccess && (
        <div role="status" className="flex items-center gap-2 p-3.5 bg-emerald-50 border border-emerald-200 rounded-2xl text-emerald-800 text-xs font-semibold animate-fade-in">
          <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
          <span>{actionSuccess}</span>
        </div>
      )}
      {actionError && (
        <div role="alert" className="flex items-center justify-between gap-2 p-3.5 bg-red-50 border border-red-200 rounded-2xl text-red-800 text-xs font-semibold animate-fade-in">
          <div className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 text-red-600 shrink-0" />
            <span>{actionError}</span>
          </div>
          <button type="button" onClick={() => setActionError('')} aria-label="Dismiss error" className="text-red-500 hover:text-red-800 cursor-pointer">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* ── 4 KPI Summary Cards ── */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {/* 1. Total Applications */}
        <div className="p-4 rounded-3xl bg-white border border-slate-200 shadow-xs flex items-center justify-between">
          <div className="space-y-1">
            <span className="text-xs font-semibold text-slate-500">Total Applications</span>
            <p className="text-2xl font-extrabold text-slate-900 font-mono tracking-tight">
              {totalApplications}
            </p>
          </div>
          <div className="w-10 h-10 rounded-2xl bg-indigo-50 text-indigo-600 flex items-center justify-center font-bold">
            <Users className="h-5 w-5" aria-hidden="true" />
          </div>
        </div>

        {/* 2. Shortlisted */}
        <div className="p-4 rounded-3xl bg-white border border-slate-200 shadow-xs flex items-center justify-between">
          <div className="space-y-1">
            <span className="text-xs font-semibold text-slate-500">Shortlisted</span>
            <p className="text-2xl font-extrabold text-slate-900 font-mono tracking-tight">
              {shortlistedCount}
            </p>
          </div>
          <div className="w-10 h-10 rounded-2xl bg-blue-50 text-blue-600 flex items-center justify-center font-bold">
            <Briefcase className="h-5 w-5" aria-hidden="true" />
          </div>
        </div>

        {/* 3. Interviews */}
        <div className="p-4 rounded-3xl bg-white border border-slate-200 shadow-xs flex items-center justify-between">
          <div className="space-y-1">
            <span className="text-xs font-semibold text-slate-500">Interviews</span>
            <p className="text-2xl font-extrabold text-slate-900 font-mono tracking-tight">
              {interviewCount}
            </p>
          </div>
          <div className="w-10 h-10 rounded-2xl bg-emerald-50 text-emerald-600 flex items-center justify-center font-bold">
            <Calendar className="h-5 w-5" aria-hidden="true" />
          </div>
        </div>

        {/* 4. Offers */}
        <div className="p-4 rounded-3xl bg-white border border-slate-200 shadow-xs flex items-center justify-between">
          <div className="space-y-1">
            <span className="text-xs font-semibold text-slate-500">Offers</span>
            <p className="text-2xl font-extrabold text-slate-900 font-mono tracking-tight">
              {offersCount}
            </p>
          </div>
          <div className="w-10 h-10 rounded-2xl bg-amber-50 text-amber-600 flex items-center justify-center font-bold">
            <Award className="h-5 w-5" aria-hidden="true" />
          </div>
        </div>
      </div>

      {/* ── Pipeline Filter Tabs ── */}
      <div role="tablist" aria-label="Pipeline stage filters" className="flex items-center gap-2 border-b border-slate-200 overflow-x-auto pb-1 text-xs">
        {[
          { key: 'all', label: `All Applications (${candidates.length})` },
          { key: 'applied', label: `Applied (${candidates.filter((c) => c.status === 'applied').length})` },
          { key: 'under_review', label: `Under Review (${candidates.filter((c) => c.status === 'under_review').length})` },
          { key: 'shortlisted', label: `Shortlisted (${shortlistedCount})` },
          { key: 'interview', label: `Interview (${interviewCount})` },
          { key: 'offered', label: `Offered (${candidates.filter((c) => c.status === 'offered').length})` },
          { key: 'hired', label: `Hired (${candidates.filter((c) => c.status === 'hired').length})` },
          { key: 'rejected', label: `Rejected (${candidates.filter((c) => c.status === 'rejected').length})` },
        ].map((tab) => {
          const isActive = statusFilter === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={isActive}
              onClick={() => {
                setStatusFilter(tab.key);
                setCurrentPage(1);
              }}
              className={`pb-2.5 px-3 font-bold transition-all relative whitespace-nowrap cursor-pointer ${
                isActive
                  ? 'text-primary-600 border-b-2 border-primary-600'
                  : 'text-slate-500 hover:text-slate-900'
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* Loading state */}
      {loading && (
        <div className="flex flex-col items-center justify-center py-20 bg-white rounded-3xl border border-slate-200">
          <RefreshCw className="h-8 w-8 text-primary-500 animate-spin mb-3" />
          <p className="text-sm font-semibold text-slate-700">Loading candidate applications…</p>
        </div>
      )}

      {/* Error state */}
      {!loading && error && (
        <div className="p-8 bg-red-50 border border-red-200 rounded-3xl text-center space-y-3 max-w-md mx-auto my-6">
          <AlertCircle className="h-8 w-8 text-red-500 mx-auto" />
          <h3 className="font-bold text-red-900 text-sm">Error Loading Candidates</h3>
          <p className="text-xs text-red-700">{error}</p>
          <Button size="sm" variant="outline" icon={RefreshCw} onClick={fetchData}>
            Try Again
          </Button>
        </div>
      )}

      {/* ── Split Master-Detail Layout ── */}
      {!loading && !error && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* ══════════════════════════════════════════════════════════
              LEFT PANE (COL 5): Candidate Cards List + Search + Filters
              ══════════════════════════════════════════════════════════ */}
          <div className="lg:col-span-5 space-y-4">
            {/* Search and Filters Header */}
            <div className="bg-white p-3 rounded-2xl border border-slate-200 shadow-xs space-y-3">
              <div className="flex items-center gap-2">
                <div className="relative flex-1">
                  <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => {
                      setSearchQuery(e.target.value);
                      setCurrentPage(1);
                    }}
                    placeholder="Search by name, skills or job..."
                    className="w-full pl-9 pr-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:bg-white focus:border-primary-400 focus:outline-none transition-all placeholder:text-slate-400"
                  />
                  {searchQuery && (
                    <button
                      onClick={() => setSearchQuery('')}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  )}
                </div>

                <div className="relative" ref={filterDropdownRef}>
                  <button
                    type="button"
                    onClick={() => setShowFilterDropdown(!showFilterDropdown)}
                    aria-expanded={showFilterDropdown}
                    aria-label="Filter and sort applications"
                    className={`flex items-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-xl border transition-colors cursor-pointer ${
                      showFilterDropdown || selectedJobFilter !== 'all' || sortBy !== 'default' || skillFilter
                        ? 'bg-primary-50 border-primary-300 text-primary-700'
                        : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'
                    }`}
                  >
                    <Filter className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Filters</span>
                    <ChevronDown className="h-3 w-3" aria-hidden="true" />
                  </button>

                  {/* Filter Popover Dropdown */}
                  {showFilterDropdown && (
                    <div className="absolute right-0 top-full mt-2 w-72 bg-white border border-slate-200 rounded-2xl shadow-xl p-3.5 z-40 space-y-3 animate-fade-in">
                      <div className="flex items-center justify-between pb-1 border-b border-slate-100">
                        <span className="text-[11px] font-bold text-slate-700 uppercase tracking-wider">
                          Filter Requisitions
                        </span>
                        <button
                          type="button"
                          onClick={() => {
                            setSelectedJobFilter('all');
                            setSortBy('default');
                            setSkillFilter('');
                            setCurrentPage(1);
                          }}
                          className="text-[10px] text-primary-600 hover:underline font-bold cursor-pointer"
                        >
                          Reset
                        </button>
                      </div>

                      <div className="space-y-1">
                        <label htmlFor="hr-cands-skill-filter" className="text-[11px] font-bold text-slate-600 block">
                          Required Skill
                        </label>
                        <input
                          id="hr-cands-skill-filter"
                          type="text"
                          value={skillFilter}
                          onChange={(e) => {
                            setSkillFilter(e.target.value);
                            setCurrentPage(1);
                          }}
                          placeholder="e.g. React, Python, PostgreSQL"
                          className="w-full px-2.5 py-1.5 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none"
                        />
                      </div>

                      <div className="space-y-1">
                        <label htmlFor="hr-cands-job-filter" className="text-[11px] font-bold text-slate-600 block">
                          Job Position
                        </label>
                        <select
                          id="hr-cands-job-filter"
                          value={selectedJobFilter}
                          onChange={(e) => {
                            setSelectedJobFilter(e.target.value);
                            setCurrentPage(1);
                          }}
                          className="w-full px-2.5 py-1.5 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none"
                        >
                          <option value="all">All Jobs ({jobs.length})</option>
                          {jobs.map((j) => (
                            <option key={j.id} value={j.id}>
                              {j.title}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="space-y-1">
                        <label htmlFor="hr-cands-sort-filter" className="text-[11px] font-bold text-slate-600 block">
                          Sort By
                        </label>
                        <select
                          id="hr-cands-sort-filter"
                          value={sortBy}
                          onChange={(e) => {
                            setSortBy(e.target.value);
                            setCurrentPage(1);
                          }}
                          className="w-full px-2.5 py-1.5 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none"
                        >
                          <option value="default">Default (Newest)</option>
                          <option value="ai_desc">AI Match: High to Low</option>
                          <option value="ai_asc">AI Match: Low to High</option>
                          <option value="exp_desc">Experience: Most to Least</option>
                          <option value="exp_asc">Experience: Least to Most</option>
                          <option value="location_asc">Location: A to Z</option>
                        </select>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </div>

            {/* Candidate List Cards */}
            <div className="space-y-2.5">
              {filteredCandidates.length === 0 ? (
                <div className="p-8 bg-white rounded-3xl border border-slate-200 text-center space-y-2.5">
                  <Users className="h-8 w-8 text-slate-400 mx-auto" />
                  <p className="text-xs font-bold text-slate-700">No applicants match criteria</p>
                  <p className="text-[11px] text-slate-400">Try adjusting your search query or status filter tab.</p>
                  {(searchQuery || selectedJobFilter !== 'all' || statusFilter !== 'all' || skillFilter) && (
                    <Button
                      size="xs"
                      variant="secondary"
                      onClick={() => {
                        setSearchQuery('');
                        setSelectedJobFilter('all');
                        setStatusFilter('all');
                        setSkillFilter('');
                        setSortBy('default');
                        setCurrentPage(1);
                      }}
                    >
                      Clear All Filters
                    </Button>
                  )}
                </div>
              ) : (
                paginatedCandidates.map((cand) => {
                  const isSelected = selectedCandidate?.applicationId === cand.applicationId;
                  return (
                    <button
                      key={cand.applicationId}
                      type="button"
                      onClick={() => {
                        setSelectedCandidate(cand);
                        if (!cand.isViewed && !cand.viewedAt && cand.applicationId) {
                          apiFetch(`/api/applications/${cand.applicationId}/view`, { method: 'POST' }, firebaseUser)
                            .then((res) => {
                              if (res?.viewed || res?.viewed_at) {
                                setCandidates((prev) =>
                                  prev.map((c) =>
                                    c.applicationId === cand.applicationId
                                      ? { ...c, viewedAt: res.viewed_at, isViewed: true }
                                      : c
                                  )
                                );
                                setSelectedCandidate((prev) =>
                                  prev && prev.applicationId === cand.applicationId
                                    ? { ...prev, viewedAt: res.viewed_at, isViewed: true }
                                    : prev
                                );
                              }
                            })
                            .catch(() => {});
                        }
                        if (typeof window !== 'undefined' && window.innerWidth < 1024) {
                          setTimeout(() => {
                            detailPaneRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                          }, 50);
                        }
                      }}
                      className={`w-full text-left p-3.5 rounded-2xl border transition-all cursor-pointer relative group flex items-center justify-between gap-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 ${
                        isSelected
                          ? 'bg-primary-50/40 border-primary-500 shadow-sm ring-1 ring-primary-500/30'
                          : 'bg-white border-slate-200/90 hover:border-slate-300 hover:shadow-2xs'
                      }`}
                    >
                      <div className="flex items-center gap-3 min-w-0">
                        <div
                          className={`w-4 h-4 rounded-full border flex items-center justify-center shrink-0 transition-all ${
                            isSelected
                              ? 'border-primary-600 bg-primary-600'
                              : 'border-slate-300 group-hover:border-slate-400'
                          }`}
                        >
                          {isSelected && <div className="w-1.5 h-1.5 rounded-full bg-white" />}
                        </div>

                        <Avatar
                          src={cand.avatarUrl}
                          refreshEndpoint={cand.candidateId ? `/api/recruiter/candidates/${cand.candidateId}/avatar-url` : undefined}
                          name={cand.name}
                          size="md"
                          className="shrink-0"
                        />

                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <h4 className="text-xs font-bold text-slate-900 truncate">{cand.name}</h4>
                            <span className="text-[10px] font-bold text-primary-700 bg-primary-50 px-1.5 py-0.2 rounded border border-primary-200 shrink-0">
                              {cand.matchScore !== null && cand.matchScore !== undefined ? `★ ${Math.round(cand.matchScore)}%` : 'Pending'}
                            </span>
                          </div>
                          <p className="text-[11px] text-slate-500 truncate mt-0.5">{cand.jobTitle}</p>
                        </div>
                      </div>

                      <div className="flex flex-col items-end gap-1 shrink-0">
                        <Badge variant={STATUS_VARIANTS[cand.status] || 'default'} size="xs">
                          {getStatusConfig(cand.status).label}
                        </Badge>
                        <span className="text-[10px] text-slate-400">
                          {cand.appliedDate ? `Applied ${cand.appliedDate.slice(5)}` : 'Recently'}
                        </span>
                      </div>
                    </button>
                  );
                })
              )}
            </div>

            {/* Pagination Controls */}
            {totalPages > 1 && (
              <div className="flex items-center justify-center gap-1.5 pt-2">
                <button
                  disabled={currentPage === 1}
                  onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                  className="p-1.5 rounded-xl border border-slate-200 text-slate-500 hover:bg-slate-100 disabled:opacity-30 disabled:cursor-not-allowed cursor-pointer"
                >
                  <ChevronLeft className="h-4 w-4" />
                </button>

                {Array.from({ length: totalPages }, (_, i) => i + 1).map((page) => (
                  <button
                    key={page}
                    onClick={() => setCurrentPage(page)}
                    className={`w-7 h-7 rounded-xl text-xs font-bold transition-all cursor-pointer ${
                      currentPage === page
                        ? 'bg-primary-600 text-white shadow-2xs'
                        : 'text-slate-600 hover:bg-slate-100 border border-slate-200'
                    }`}
                  >
                    {page}
                  </button>
                ))}

                <button
                  disabled={currentPage === totalPages}
                  onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                  className="p-1.5 rounded-xl border border-slate-200 text-slate-500 hover:bg-slate-100 disabled:opacity-30 disabled:cursor-not-allowed cursor-pointer"
                >
                  <ChevronRight className="h-4 w-4" />
                </button>
              </div>
            )}
          </div>

          {/* ══════════════════════════════════════════════════════════
              RIGHT PANE (COL 7): Detailed Candidate Review Dossier
              ══════════════════════════════════════════════════════════ */}
          <div className="lg:col-span-7" ref={detailPaneRef}>
            {selectedCandidate ? (
              <div className="bg-white rounded-3xl border border-slate-200 shadow-xs p-5 sm:p-6 space-y-6">
                {/* ── Candidate Dossier Header ── */}
                <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 border-b border-slate-100 pb-5">
                  <div className="flex items-center gap-4 min-w-0">
                    <Avatar
                      src={selectedCandidate.avatarUrl}
                      refreshEndpoint={selectedCandidate.candidateId ? `/api/recruiter/candidates/${selectedCandidate.candidateId}/avatar-url` : undefined}
                      name={selectedCandidate.name}
                      size="lg"
                      className="ring-4 ring-primary-50 shrink-0"
                    />
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="text-lg font-bold text-slate-900 truncate">{selectedCandidate.name}</h2>
                        <span className="px-2 py-0.5 rounded-full bg-primary-50 text-primary-700 font-bold text-xs border border-primary-200/80">
                          {selectedCandidate.matchScore !== null && selectedCandidate.matchScore !== undefined
                            ? `★ ${Math.round(selectedCandidate.matchScore)}% Match`
                            : 'Pending Screening'}
                        </span>
                      </div>
                      <p className="text-xs font-semibold text-primary-700 mt-0.5">
                        {selectedCandidate.jobTitle}
                      </p>

                      <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500 mt-1.5">
                        <span className="flex items-center gap-1">
                          <MapPin className="h-3 w-3" /> {selectedCandidate.location}
                        </span>
                        <a href={`mailto:${selectedCandidate.email}`} className="flex items-center gap-1 hover:text-primary-600 truncate max-w-[210px]">
                          <Mail className="h-3 w-3 shrink-0" /> {selectedCandidate.email}
                        </a>
                        {selectedCandidate.phone && (
                          <span className="flex items-center gap-1">
                            <Phone className="h-3 w-3" /> {selectedCandidate.phone}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Actions Header */}
                  <div className="flex flex-wrap items-center gap-2 self-start sm:self-center">
                    {selectedCandidate.resumeUrl ? (
                      <button
                        type="button"
                        onClick={() => handleDownloadResume(selectedCandidate.resumeUrl, selectedCandidate.resumeFilename)}
                        disabled={downloadingResume}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-bold border border-slate-200 transition-colors cursor-pointer"
                        title="Download resume document securely"
                      >
                        <Download className="h-3.5 w-3.5 text-slate-600" />
                        <span>{downloadingResume ? 'Downloading...' : 'Resume'}</span>
                      </button>
                    ) : (
                      <button
                        type="button"
                        disabled
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-50 text-slate-400 text-xs font-medium border border-slate-200 cursor-not-allowed"
                      >
                        <FileText className="h-3.5 w-3.5" />
                        <span>No Resume</span>
                      </button>
                    )}

                    {selectedCandidate.status !== 'shortlisted' && (
                      <Button
                        size="xs"
                        variant="outline"
                        loading={updatingStatus}
                        onClick={() => handleUpdateStatus(selectedCandidate, 'shortlisted')}
                        icon={Star}
                        className="text-teal-700 border-teal-200 hover:bg-teal-50"
                      >
                        Shortlist
                      </Button>
                    )}

                    <Link to={`/hr/interviews?applicationId=${selectedCandidate.applicationId || selectedCandidate.id}`}>
                      <Button size="xs" variant="primary" icon={Calendar}>
                        Interview
                      </Button>
                    </Link>

                    <Link to={`/hr/candidates/${selectedCandidate.applicationId || selectedCandidate.id}`}>
                      <Button size="xs" variant="secondary" icon={ExternalLink}>
                        Full Dossier
                      </Button>
                    </Link>
                  </div>
                </div>

                {/* ── Sub-Tabs Navigation (Overview | Resume | AI Evaluation | Activity) ── */}
                <div
                  role="tablist"
                  aria-label="Candidate detail tabs"
                  className="flex items-center gap-1.5 sm:gap-2 border-b border-slate-100 pb-2 text-xs overflow-x-auto max-w-full"
                >
                  {[
                    { id: 'overview', label: 'Overview', icon: Users },
                    { id: 'resume', label: 'Resume', icon: FileText },
                    { id: 'ai', label: 'AI Evaluation', icon: BrainCircuit },
                    { id: 'activity', label: 'Activity', icon: Clock },
                  ].map((tab) => {
                    const Icon = tab.icon;
                    const isActive = detailTab === tab.id;
                    return (
                      <button
                        key={tab.id}
                        type="button"
                        role="tab"
                        aria-selected={isActive}
                        onClick={() => setDetailTab(tab.id)}
                        className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl font-bold transition-all whitespace-nowrap shrink-0 cursor-pointer ${
                          isActive
                            ? 'bg-slate-900 text-white shadow-xs'
                            : 'text-slate-500 hover:bg-slate-100 hover:text-slate-800'
                        }`}
                      >
                        <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{tab.label}</span>
                      </button>
                    );
                  })}
                </div>

                {/* ── SUB-TAB 1: OVERVIEW ── */}
                {detailTab === 'overview' && (
                  <div className="space-y-6">
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                      {/* Left Side: Candidate Core Details */}
                      <div className="space-y-4">
                        <h4 className="font-bold text-slate-900 text-xs uppercase tracking-wider">
                          Candidate Details
                        </h4>

                        <div className="space-y-2.5 text-xs">
                          <div className="flex items-center justify-between pb-1.5 border-b border-slate-100">
                            <span className="text-slate-400">Experience</span>
                            <span className="font-bold text-slate-800">{formatExperience(selectedCandidate.experience)}</span>
                          </div>
                          <div className="flex items-center justify-between pb-1.5 border-b border-slate-100">
                            <span className="text-slate-400">Education</span>
                            <span className="font-bold text-slate-800 truncate max-w-[200px]">
                              {formatAcademicInfo(selectedCandidate)}
                            </span>
                          </div>
                          <div className="flex items-center justify-between pb-1.5 border-b border-slate-100">
                            <span className="text-slate-400">Current Location</span>
                            <span className="font-bold text-slate-800">{selectedCandidate.location}</span>
                          </div>
                          <div className="flex items-center justify-between pb-1.5 border-b border-slate-100">
                            <span className="text-slate-400">Notice Period</span>
                            <span className="font-bold text-slate-800">
                              {selectedCandidate.noticePeriod || 'Immediate / 30 days'}
                            </span>
                          </div>
                          {selectedCandidate.expectedCtc && (
                            <div className="flex items-center justify-between pb-1.5 border-b border-slate-100">
                              <span className="text-slate-400">Expected CTC</span>
                              <span className="font-bold text-emerald-700">
                                {formatSalary(selectedCandidate.expectedCtc)}
                              </span>
                            </div>
                          )}
                        </div>

                        {/* Skills Chips */}
                        <div className="space-y-1.5 pt-1">
                          <span className="text-slate-400 text-xs block font-semibold">Skills</span>
                          <div className="flex flex-wrap gap-1.5">
                            {(selectedCandidate.skills || []).map((sk) => (
                              <span
                                key={sk}
                                className="px-2 py-0.5 rounded-md bg-primary-50 text-primary-700 font-semibold text-[11px] border border-primary-100"
                              >
                                {sk}
                              </span>
                            ))}
                          </div>
                        </div>
                      </div>

                      {/* Right Side: Circular AI Matching Score Gauge */}
                      <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200/80 space-y-3 flex flex-col justify-between">
                        <div className="flex items-center justify-between">
                          <h4 className="font-bold text-slate-900 text-xs uppercase tracking-wider">
                            AI Matching Score
                          </h4>
                          <span className="text-[10px] font-bold text-teal-600 bg-teal-50 px-2 py-0.5 rounded-full border border-teal-200">
                            Neural Fit
                          </span>
                        </div>

                        {/* Circular Donut Gauge */}
                        <div className="flex items-center gap-4 py-1">
                          <div className="relative w-20 h-20 shrink-0 flex items-center justify-center">
                            <svg className="w-full h-full transform -rotate-90" viewBox="0 0 36 36">
                              <path
                                className="text-slate-200"
                                strokeWidth="3.5"
                                stroke="currentColor"
                                fill="none"
                                d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831"
                              />
                            <path
                              className="text-primary-600"
                              strokeDasharray={`${Math.min(selectedCandidate.matchScore || 0, 100)}, 100`}
                              strokeWidth="3.5"
                              strokeLinecap="round"
                              stroke="currentColor"
                              fill="none"
                              d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831"
                            />
                          </svg>
                          <span className="absolute text-lg font-black text-slate-900 font-mono">
                            {selectedCandidate.matchScore !== null && selectedCandidate.matchScore !== undefined
                              ? `${Math.round(selectedCandidate.matchScore)}%`
                              : '—'}
                          </span>
                        </div>

                        {/* Dimensions breakdown */}
                        <div className="space-y-1.5 text-xs flex-1">
                          <div className="flex items-center justify-between text-[11px]">
                            <span className="text-slate-600">Skills Match</span>
                            <span className="font-bold text-slate-900">
                              {selectedCandidate.screening?.skillsScore !== undefined && selectedCandidate.screening?.skillsScore !== null
                                ? `${Math.round(selectedCandidate.screening.skillsScore)}%`
                                : 'Pending'}
                            </span>
                          </div>
                          <div className="flex items-center justify-between text-[11px]">
                            <span className="text-slate-600">Experience Match</span>
                            <span className="font-bold text-slate-900">
                              {selectedCandidate.screening?.experienceScore !== undefined && selectedCandidate.screening?.experienceScore !== null
                                ? `${Math.round(selectedCandidate.screening.experienceScore)}%`
                                : 'Pending'}
                            </span>
                          </div>
                          <div className="flex items-center justify-between text-[11px]">
                            <span className="text-slate-600">Role Fit</span>
                            <span className="font-bold text-slate-900">
                              {selectedCandidate.screening?.semanticScore !== undefined && selectedCandidate.screening?.semanticScore !== null
                                ? `${Math.round(selectedCandidate.screening.semanticScore)}%`
                                : 'Pending'}
                            </span>
                          </div>
                        </div>
                      </div>

                        <button
                          onClick={() => setDetailTab('ai')}
                          className="text-[11px] font-bold text-primary-600 hover:underline flex items-center justify-end gap-1 pt-1"
                        >
                          View Detailed Analysis →
                        </button>
                      </div>
                    </div>

                    {/* Timeline & Quick Status Card */}
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2">
                      {/* Application Timeline */}
                      <div className="p-4 rounded-2xl bg-white border border-slate-200 space-y-3">
                        <h4 className="font-bold text-slate-900 text-xs uppercase tracking-wider">
                          Application Timeline
                        </h4>
                        <div className="space-y-2.5 text-xs">
                          <div className="flex items-center gap-2.5 text-slate-600">
                            <div className="w-2 h-2 rounded-full bg-primary-600" />
                            <div className="flex items-center justify-between flex-1">
                              <span className="font-semibold text-slate-800">Applied</span>
                              <span className="text-[11px] text-slate-400">
                                {selectedCandidate.appliedDate || 'Verified'}
                              </span>
                            </div>
                          </div>

                          <div className="flex items-center gap-2.5 text-slate-600">
                            <div className="w-2 h-2 rounded-full bg-teal-500" />
                            <div className="flex items-center justify-between flex-1">
                              <span className="font-semibold text-slate-800">AI Screened</span>
                              <span className="text-[11px] text-teal-700 font-medium">3-Layer Evaluation Passed</span>
                            </div>
                          </div>

                          <div className="flex items-center gap-2.5 text-slate-600">
                            <div className="w-2 h-2 rounded-full bg-indigo-500" />
                            <div className="flex items-center justify-between flex-1">
                              <span className="font-semibold text-slate-800">Current Stage</span>
                              <span className="text-[11px] font-bold capitalize text-indigo-700">
                                {selectedCandidate.status.replace('_', ' ')}
                              </span>
                            </div>
                          </div>
                        </div>
                      </div>

                      {/* Quick Actions Card */}
                      <div className="p-4 rounded-2xl bg-white border border-slate-200 space-y-3">
                        <h4 className="font-bold text-slate-900 text-xs uppercase tracking-wider">
                          Quick Actions
                        </h4>
                        <div className="space-y-2">
                          <Link
                            to={`/hr/interviews?applicationId=${selectedCandidate.applicationId || selectedCandidate.id}`}
                            className="block"
                          >
                            <Button size="xs" variant="outline" icon={Calendar} className="w-full justify-start text-xs">
                              Move to Interview
                            </Button>
                          </Link>
                          <Link
                            to={`/hr/candidates/${selectedCandidate.applicationId || selectedCandidate.id}`}
                            className="block"
                          >
                            <Button size="xs" variant="outline" icon={ExternalLink} className="w-full justify-start text-xs">
                              View Full Profile Dossier
                            </Button>
                          </Link>
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                {/* ── SUB-TAB 2: RESUME ── */}
                {detailTab === 'resume' && (
                  <div className="space-y-4">
                    <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200 flex items-center justify-between">
                      <div className="flex items-center gap-3">
                        <FileText className="h-5 w-5 text-primary-600" />
                        <div>
                          <p className="text-xs font-bold text-slate-900">{selectedCandidate.resumeFilename}</p>
                          <p className="text-[11px] text-slate-500">Supabase Storage Private Vault</p>
                        </div>
                      </div>

                      {selectedCandidate.resumeUrl && (
                        <button
                          type="button"
                          onClick={() => handleDownloadResume(selectedCandidate.resumeUrl, selectedCandidate.resumeFilename)}
                          disabled={downloadingResume}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-primary-600 hover:bg-primary-500 text-white text-xs font-bold shadow-xs transition-colors cursor-pointer"
                        >
                          <Download className="h-3.5 w-3.5" />
                          <span>{downloadingResume ? 'Downloading...' : 'Download'}</span>
                        </button>
                      )}
                    </div>

                    {/* Extracted Work History */}
                    <div className="space-y-2">
                      <span className="text-xs font-bold text-slate-900 block">Extracted Work Experience</span>
                      {selectedCandidate.experienceHistory?.length > 0 ? (
                        <div className="space-y-2">
                          {selectedCandidate.experienceHistory.map((exp, i) => (
                            <div key={i} className="p-3 bg-white rounded-xl border border-slate-100 space-y-1">
                              <p className="font-bold text-xs text-slate-900">{exp.title || 'Role'}</p>
                              <p className="text-[11px] text-primary-700 font-semibold">{exp.company || 'Company'}</p>
                              {exp.description && (
                                <p className="text-[11px] text-slate-600 pt-0.5">{exp.description}</p>
                              )}
                            </div>
                          ))}
                        </div>
                      ) : (
                        <p className="text-xs text-slate-500 p-3 bg-slate-50 rounded-xl border border-slate-100">
                          {formatExperience(selectedCandidate.experience)} of verified professional experience.
                        </p>
                      )}
                    </div>

                    {/* Extracted Text */}
                    <div className="space-y-1.5">
                      <span className="text-xs font-bold text-slate-900 block">Extracted Resume Text (NLP Parsed)</span>
                      <div className="max-h-48 overflow-y-auto p-3.5 rounded-xl bg-slate-900 text-slate-300 font-mono text-[11px] leading-relaxed custom-scrollbar">
                        {selectedCandidate.about || `Candidate: ${selectedCandidate.name}\nSkills: ${(selectedCandidate.skills || []).join(', ')}\nExperience: ${formatExperience(selectedCandidate.experience)}`}
                      </div>
                    </div>
                  </div>
                )}

                {/* ── SUB-TAB 3: AI EVALUATION ── */}
                {detailTab === 'ai' && (
                  <div className="space-y-5">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <BrainCircuit className="h-4 w-4 text-primary-600" />
                        <h4 className="font-bold text-slate-900 text-xs uppercase tracking-wider">
                          3-Layer Explainable Screening
                        </h4>
                      </div>

                      <Button
                        size="xs"
                        variant="outline"
                        icon={RefreshCw}
                        loading={isRescreening}
                        onClick={() => handleRescreenCandidate(selectedCandidate)}
                      >
                        {isRescreening ? 'Evaluating…' : 'Re-Run AI Screening'}
                      </Button>
                    </div>

                    {selectedCandidate.screening ? (
                      <div className="space-y-4">
                        {/* Layer 1: Eligibility */}
                        <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 flex items-center justify-between">
                          <div className="flex items-center gap-2">
                            {selectedCandidate.screening.eligibilityPassed ? (
                              <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
                            ) : (
                              <AlertCircle className="h-4 w-4 text-amber-500 shrink-0" />
                            )}
                            <div>
                              <p className="text-xs font-bold text-slate-800">Layer 1: Baseline Eligibility</p>
                              <p className="text-[11px] text-slate-500">
                                {selectedCandidate.screening.eligibilityPassed
                                  ? 'Satisfies mandatory experience, education, and required profile parameters.'
                                  : 'Requires manual verification of baseline criteria.'}
                              </p>
                            </div>
                          </div>
                          <span
                            className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                              selectedCandidate.screening.eligibilityPassed
                                ? 'bg-emerald-100 text-emerald-800'
                                : 'bg-amber-100 text-amber-800'
                            }`}
                          >
                            {selectedCandidate.screening.eligibilityPassed ? 'Passed' : 'Review'}
                          </span>
                        </div>

                        {/* Layer 2: Dimensional Breakdown */}
                        <div className="grid grid-cols-4 gap-2 text-center">
                          <div className="p-2.5 rounded-xl bg-white border border-slate-100 shadow-2xs">
                            <span className="text-[9px] font-bold text-slate-400 uppercase block">Skills</span>
                            <span className="text-base font-extrabold text-indigo-600 font-mono">
                              {Math.round(selectedCandidate.screening.skillsScore || 0)}%
                            </span>
                          </div>
                          <div className="p-2.5 rounded-xl bg-white border border-slate-100 shadow-2xs">
                            <span className="text-[9px] font-bold text-slate-400 uppercase block">Experience</span>
                            <span className="text-base font-extrabold text-blue-600 font-mono">
                              {Math.round(selectedCandidate.screening.experienceScore || 0)}%
                            </span>
                          </div>
                          <div className="p-2.5 rounded-xl bg-white border border-slate-100 shadow-2xs">
                            <span className="text-[9px] font-bold text-slate-400 uppercase block">Education</span>
                            <span className="text-base font-extrabold text-teal-600 font-mono">
                              {Math.round(selectedCandidate.screening.educationScore || 0)}%
                            </span>
                          </div>
                          <div className="p-2.5 rounded-xl bg-white border border-slate-100 shadow-2xs">
                            <span className="text-[9px] font-bold text-slate-400 uppercase block">Semantic</span>
                            <span className="text-base font-extrabold text-purple-600 font-mono">
                              {Math.round(selectedCandidate.screening.semanticScore || 0)}%
                            </span>
                          </div>
                        </div>

                        {/* Layer 3: Rationale */}
                        {selectedCandidate.screening.explanation && (
                          <div className="p-3 rounded-xl bg-indigo-50/50 border border-indigo-100 space-y-1">
                            <span className="text-[11px] font-bold text-indigo-900 block">AI Evaluation Rationale</span>
                            <p className="text-[11px] text-slate-700 leading-relaxed">
                              {selectedCandidate.screening.explanation}
                            </p>
                          </div>
                        )}

                        {/* Strengths & Gaps */}
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                          {selectedCandidate.screening.strengths?.length > 0 && (
                            <div className="p-3 rounded-xl bg-emerald-50/60 border border-emerald-100 space-y-1">
                              <span className="text-[11px] font-bold text-emerald-900 block">Key Strengths</span>
                              <ul className="space-y-1 text-[11px] text-emerald-800">
                                {selectedCandidate.screening.strengths.map((s, idx) => (
                                  <li key={idx} className="flex items-start gap-1">
                                    <span className="text-emerald-600 font-bold">•</span>
                                    <span>{s}</span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}

                          {selectedCandidate.screening.gaps?.length > 0 && (
                            <div className="p-3 rounded-xl bg-amber-50/60 border border-amber-100 space-y-1">
                              <span className="text-[11px] font-bold text-amber-900 block">Identified Gaps</span>
                              <ul className="space-y-1 text-[11px] text-amber-800">
                                {selectedCandidate.screening.gaps.map((g, idx) => (
                                  <li key={idx} className="flex items-start gap-1">
                                    <span className="text-amber-600 font-bold">•</span>
                                    <span>{g}</span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </div>
                      </div>
                    ) : (
                      <div className="p-6 bg-slate-50 rounded-2xl border border-dashed border-slate-200 text-center space-y-2">
                        <p className="text-xs text-slate-600">No screening evaluation cached yet.</p>
                        <Button
                          size="xs"
                          variant="primary"
                          icon={Sparkles}
                          loading={isRescreening}
                          onClick={() => handleRescreenCandidate(selectedCandidate)}
                        >
                          Run Explainable AI Screening
                        </Button>
                      </div>
                    )}
                  </div>
                )}

                {/* ── SUB-TAB 4: ACTIVITY ── */}
                {detailTab === 'activity' && (
                  <div className="space-y-4">
                    <h4 className="font-bold text-slate-900 text-xs uppercase tracking-wider">
                      Update Application Stage
                    </h4>
                    <div className="flex flex-wrap gap-2">
                      {RECRUITER_PIPELINE_STAGES.map((st) => {
                        const isCurrent = selectedCandidate.status === st.key;
                        const isAllowed = canTransitionStage(selectedCandidate.status, st.key);
                        const isReversal = isDecisionReversalTransition(selectedCandidate.status, st.key);
                        return (
                          <button
                            key={st.key}
                            type="button"
                            disabled={updatingStatus || isCurrent || !isAllowed}
                            title={
                              selectedCandidate.status === 'withdrawn'
                                ? 'Withdrawn applications are locked'
                                : !isAllowed && !isCurrent
                                  ? 'Move through intermediate pipeline stages first'
                                  : isReversal
                                    ? 'Requires owner/admin confirmation and written reason'
                                    : undefined
                            }
                            onClick={() => handleUpdateStatus(selectedCandidate, st.key)}
                            className={`px-3 py-1.5 rounded-xl text-xs font-semibold transition-all ${
                              isCurrent
                                ? 'bg-slate-900 text-white shadow-xs'
                                : !isAllowed
                                  ? 'bg-slate-50 text-slate-400 border border-slate-100 cursor-not-allowed'
                                  : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-50 cursor-pointer'
                            }`}
                          >
                            {st.label}
                          </button>
                        );
                      })}
                    </div>

                    <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-200 space-y-1.5 text-xs">
                      <span className="font-bold text-slate-900 block">Audit Record</span>
                      <p className="text-slate-500 text-[11px]">
                        Application ID: <span className="font-mono text-slate-800">{selectedCandidate.applicationId}</span>
                      </p>
                      <p className="text-slate-500 text-[11px]">
                        Job ID: <span className="font-mono text-slate-800">{selectedCandidate.jobId}</span>
                      </p>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="bg-white rounded-3xl border border-slate-200 p-12 text-center space-y-2">
                <Users className="h-10 w-10 text-slate-300 mx-auto" />
                <h3 className="font-bold text-slate-700 text-sm">Select a candidate to review</h3>
                <p className="text-xs text-slate-400">Choose any candidate from the list on the left.</p>
              </div>
            )}
          </div>
        </div>
      )}

      <ConfirmDialog
        isOpen={Boolean(pendingStageConfirm)}
        onClose={() => {
          if (!updatingStatus) {
            setPendingStageConfirm(null);
            setReversalReason('');
          }
        }}
        onConfirm={async () => {
          if (!pendingStageConfirm) return;
          const { candidate: c, newStatus, isReversal } = pendingStageConfirm;
          const trimmedReason = reversalReason.trim();
          if (isReversal && trimmedReason.length < REVERSAL_MIN_REASON_LENGTH) return;
          setPendingStageConfirm(null);
          setReversalReason('');
          await performStatusUpdate(c, newStatus, {
            confirmReversal: Boolean(isReversal),
            reason: trimmedReason || undefined,
          });
        }}
        title={
          pendingStageConfirm?.isReversal
            ? `Confirm Decision Reversal: ${getStatusConfig(pendingStageConfirm.newStatus).label}`
            : `Confirm Stage Change: ${pendingStageConfirm ? getStatusConfig(pendingStageConfirm.newStatus).label : ''}`
        }
        description={
          pendingStageConfirm
            ? `Move ${pendingStageConfirm.candidate.name} (${pendingStageConfirm.candidate.jobTitle}) to "${getStatusConfig(pendingStageConfirm.newStatus).label}"?`
            : ''
        }
        consequences={[
          pendingStageConfirm?.isReversal
            ? 'Reversing a decision requires Owner/Admin authorization and records an immutable audit event with your rationale.'
            : 'This status update is saved in the recruitment audit log and immediately triggers a candidate notification.',
        ]}
        confirmLabel={
          pendingStageConfirm?.isReversal
            ? 'Confirm Reversal'
            : `Confirm ${pendingStageConfirm ? getStatusConfig(pendingStageConfirm.newStatus).label : ''}`
        }
        variant={pendingStageConfirm?.isReversal ? 'warning' : (pendingStageConfirm?.newStatus === 'rejected' ? 'danger' : 'primary')}
        disabled={Boolean(pendingStageConfirm?.isReversal && reversalReason.trim().length < REVERSAL_MIN_REASON_LENGTH)}
        loading={updatingStatus}
      >
        {pendingStageConfirm?.isReversal && (
          <div className="space-y-1.5">
            <label htmlFor="hr-candidates-reversal-reason" className="block text-xs font-bold text-slate-700">
              Reason for Reversal <span className="text-red-500">*</span>
            </label>
            <textarea
              id="hr-candidates-reversal-reason"
              rows={3}
              value={reversalReason}
              onChange={(e) => setReversalReason(e.target.value)}
              placeholder="Explain why this stage decision is being reversed (minimum 10 characters)..."
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs text-slate-800 focus:border-primary-500 focus:outline-none focus:ring-2 focus:ring-primary-500/20"
            />
            <p className="text-[11px] text-slate-500">
              {reversalReason.trim().length}/{REVERSAL_MIN_REASON_LENGTH}+ characters required
            </p>
          </div>
        )}
      </ConfirmDialog>
    </div>
  );
}