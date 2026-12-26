import { useState, useEffect, useCallback } from 'react';
import { useParams, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiFetch, getApiUrl } from '../../config/api';
import {
  ArrowLeft,
  Users,
  Sparkles,
  FileText,
  BrainCircuit,
  CheckCircle2,
  AlertCircle,
  Calendar,
  Award,
  Mail,
  Phone,
  MapPin,
  GraduationCap,
  Briefcase,
  ExternalLink,
  Download,
  RefreshCw,
  Clock,
  ShieldAlert,
  ChevronRight,
  UserCheck,
  Send,
  Layers
} from 'lucide-react';
import Card from '../../components/ui/Card';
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

export default function HRCandidateDetail() {
  const { id } = useParams();
  const { firebaseUser } = useAuth();

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [accessDenied, setAccessDenied] = useState(false);
  const [candidate, setCandidate] = useState(null);
  const [activeTab, setActiveTab] = useState('overview'); // 'overview' | 'resume' | 'ai' | 'activity'

  const [updatingStatus, setUpdatingStatus] = useState(false);
  const [isRescreening, setIsRescreening] = useState(false);
  const [actionSuccess, setActionSuccess] = useState('');
  const [actionError, setActionError] = useState('');
  const [pendingStageConfirm, setPendingStageConfirm] = useState(null);
  const [reversalReason, setReversalReason] = useState('');
  const [downloadingResume, setDownloadingResume] = useState(false);

  // Load application/candidate with tenant check
  const fetchCandidateData = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    setError('');
    setAccessDenied(false);

    try {
      // 1. Try fetching application directly via /api/applications/:id (explicitly tracking first employer view)
      let appData = null;
      let viewTrackedOnFetch = false;
      try {
        const appRes = await apiFetch(`/api/applications/${id}?track_view=true`, {}, firebaseUser);
        if (appRes && appRes.success && appRes.data) {
          appData = appRes.data;
          viewTrackedOnFetch = true;
        }
      } catch (err) {
        if (err.status === 403 || err.message?.includes('Access denied')) {
          setAccessDenied(true);
          setLoading(false);
          return;
        }
        // If not found by application ID, we fall back to recruiter candidate pool lookup
      }

      // 2. If appData not found directly (e.g. ID was candidateId or custom route param), search recruiter pool
      if (!appData) {
        const poolRes = await apiFetch('/api/recruiter/candidates', {}, firebaseUser);
        if (poolRes && poolRes.success && Array.isArray(poolRes.data)) {
          const match = poolRes.data.find(
            (c) => String(c.id) === String(id) ||
                   String(c.applicationId) === String(id) ||
                   String(c.candidateId) === String(id)
          );
          if (match) {
            appData = match;
          }
        }
      }

      if (!appData) {
        setError('Candidate application record was not found or has been archived.');
        setLoading(false);
        return;
      }

      if (!viewTrackedOnFetch && (appData.applicationId || appData.id)) {
        try {
          const targetAppId = appData.applicationId || appData.id;
          const viewRes = await apiFetch(`/api/applications/${targetAppId}/view`, { method: 'POST' }, firebaseUser);
          if (viewRes?.viewed || viewRes?.viewed_at) {
            appData = { ...appData, viewed_at: viewRes.viewed_at, is_viewed: true };
          }
        } catch {
          // Non-critical; candidate view remains accessible
        }
      }

      // Normalize candidate state object
      const normalized = {
        id: appData.id || appData.applicationId || id,
        applicationId: appData.applicationId || appData.id || id,
        candidateId: appData.candidateId || appData.candidate_id || '',
        name: appData.name || appData.candidateName || appData.candidate_name || 'Candidate',
        email: appData.email || appData.candidateEmail || appData.candidate_email || '',
        phone: appData.phone || appData.candidatePhone || appData.candidate_phone || '',
        jobTitle: appData.jobTitle || appData.job_title || 'Role',
        jobId: appData.jobId || appData.job_id || '',
        status: appData.status || 'applied',
        experience: typeof appData.experience === 'number' ? appData.experience : (parseInt(appData.experience, 10) || 0),
        education: appData.education || "Bachelor's Degree",
        college: appData.college || '',
        degree: appData.degree || '',
        location: appData.location || 'India',
        skills: appData.skills || [],
        about: appData.about || '',
        hasAvatar: appData.hasAvatar,
        avatarUrl: appData.avatarUrl || appData.avatar_url || null,
        matchScore: appData.matchScore ?? appData.ai_score ?? null,
        skillMatchScore: appData.skillMatchScore ?? appData.skill_match_score ?? null,
        resumeScore: appData.resumeScore ?? appData.resume_score ?? null,
        interviewScore: appData.interviewScore ?? appData.interview_score ?? null,
        finalScore: appData.finalScore ?? appData.final_score ?? null,
        appliedDate: appData.appliedDate || appData.created_at || '',
        viewedAt: appData.viewedAt || appData.viewed_at || null,
        coverLetter: appData.coverLetter || appData.cover_letter || '',
        expectedCtc: appData.expectedCtc || appData.expected_ctc || '',
        noticePeriod: appData.noticePeriod || appData.notice_period || '',
        resumeUploaded: appData.resumeUploaded ?? Boolean(appData.resumeUrl || appData.resume_url || appData.resumeId),
        resumeUrl: appData.resumeUrl || appData.resume_url || null,
        resumeId: appData.resumeId || null,
        resumeFilename: appData.resumeFilename || appData.resume_filename || 'Candidate_Resume.pdf',
        resumeRawText: appData.resumeRawText || null,
        storageProvider: appData.storageProvider || null,
        experienceHistory: appData.experienceHistory || [],
        projects: appData.projects || [],
        certifications: appData.certifications || [],
        manuallyEditedFields: appData.manuallyEditedFields || [],
        links: appData.links || {},
        screening: appData.screening || (appData.analysis_data ? JSON.parse(appData.analysis_data) : null),
      };

      // If screening is missing, fetch analysis data
      if (!normalized.screening && normalized.applicationId) {
        try {
          const analysisRes = await apiFetch(`/api/analysis/application/${normalized.applicationId}`, {}, firebaseUser);
          if (analysisRes && analysisRes.success && analysisRes.data) {
            normalized.screening = analysisRes.data;
          }
        } catch {
          // Non-critical; screening might not have run yet
        }
      }

      // Fetch candidate avatar URL if /api/applications/:id omitted it
      if (!normalized.avatarUrl && normalized.hasAvatar !== false && normalized.candidateId) {
        try {
          const avatarRes = await apiFetch(`/api/recruiter/candidates/${normalized.candidateId}/avatar-url`, {}, firebaseUser);
          if (avatarRes?.success && avatarRes?.data?.avatarUrl) {
            normalized.avatarUrl = avatarRes.data.avatarUrl;
            normalized.hasAvatar = true;
          }
        } catch {
          // 404 when candidate has no avatar or non-critical; fallback renders initials
        }
      }

      setCandidate(normalized);
    } catch (err) {
      setError(err.message || 'Failed to retrieve candidate application details.');
    } finally {
      setLoading(false);
    }
  }, [id, firebaseUser]);

  useEffect(() => {
    fetchCandidateData();
  }, [fetchCandidateData]);

  // Handle pipeline status update
  const performStatusUpdate = async (newStatus, options = {}) => {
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

      setCandidate((prev) => (prev ? { ...prev, status: newStatus } : null));
      const statusName = getStatusConfig(newStatus).label;
      setActionSuccess(`Application status updated to ${statusName}.`);
      setTimeout(() => setActionSuccess(''), 4000);
    } catch (err) {
      setActionError(err.message || 'Failed to update application stage.');
    } finally {
      setUpdatingStatus(false);
    }
  };

  const handleUpdateStatus = (newStatus) => {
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
      setPendingStageConfirm({ status: newStatus, isReversal });
      return;
    }
    performStatusUpdate(newStatus);
  };

  // Handle real-time explainable AI re-screening
  const handleRescreenCandidate = async () => {
    if (!candidate || isRescreening) return;
    setIsRescreening(true);
    setActionSuccess('');
    setActionError('');

    try {
      const appId = candidate.applicationId || candidate.id;
      const res = await apiFetch(
        `/api/analysis/application/${appId}`,
        { method: 'POST' },
        firebaseUser
      );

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

        setCandidate((prev) => ({
          ...prev,
          matchScore: Math.round(outcome.overallScore),
          screening: updatedScreening,
        }));
        setActionSuccess(`AI Screening re-evaluated (${Math.round(outcome.overallScore)}% overall fit).`);
        setTimeout(() => setActionSuccess(''), 4000);
      }
    } catch (err) {
      setActionError(err.message || 'Unable to trigger AI screening evaluation right now.');
    } finally {
      setIsRescreening(false);
    }
  };

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center py-24 space-y-4">
        <RefreshCw className="h-10 w-10 text-primary-500 animate-spin" />
        <p className="text-sm font-semibold text-slate-700">Loading candidate dossier…</p>
      </div>
    );
  }

  if (accessDenied) {
    return (
      <div className="max-w-xl mx-auto py-16 text-center space-y-4">
        <div className="w-16 h-16 rounded-2xl bg-amber-50 text-amber-600 flex items-center justify-center mx-auto border border-amber-200">
          <ShieldAlert className="h-8 w-8" />
        </div>
        <h2 className="text-xl font-bold text-slate-900">Access Restricted</h2>
        <p className="text-xs text-slate-600 leading-relaxed">
          This candidate application belongs to a different organization or requisition.
          You do not have permission to view applicant dossiers outside your active workspace.
        </p>
        <Link to="/hr/candidates">
          <Button variant="primary" icon={ArrowLeft} className="mt-4">
            Back to Applications & Candidates
          </Button>
        </Link>
      </div>
    );
  }

  if (error || !candidate) {
    return (
      <div className="max-w-xl mx-auto py-16 text-center space-y-4">
        <div className="w-16 h-16 rounded-2xl bg-red-50 text-red-600 flex items-center justify-center mx-auto border border-red-200">
          <AlertCircle className="h-8 w-8" />
        </div>
        <h2 className="text-xl font-bold text-slate-900">Application Not Found</h2>
        <p className="text-xs text-slate-600 leading-relaxed">{error || 'Candidate profile could not be located.'}</p>
        <Link to="/hr/candidates">
          <Button variant="outline" icon={ArrowLeft} className="mt-4">
            Back to Applications & Candidates
          </Button>
        </Link>
      </div>
    );
  }

  const handleDownloadResume = async () => {
    if (!candidate?.resumeUrl) return;
    setDownloadingResume(true);
    try {
      const token = localStorage.getItem('token') || '';
      const cleanPath = getApiUrl(candidate.resumeUrl);
      const res = await fetch(cleanPath, {
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });
      if (!res.ok) {
        if (res.status === 401 || res.status === 403) {
          throw new Error('Access denied. You do not have permission to download this resume.');
        } else if (res.status === 404) {
          throw new Error('Resume document file not found.');
        } else {
          throw new Error(`Download failed with status ${res.status}`);
        }
      }
      const blob = await res.blob();
      const objectUrl = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = objectUrl;
      a.download = candidate.resumeFilename || 'Candidate_Resume.pdf';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(objectUrl);
    } catch (err) {
      setActionError(err.message || 'Failed to download resume document.');
    } finally {
      setDownloadingResume(false);
    }
  };

  return (
    <div className="space-y-6 pb-12">
      <Header
        title={candidate.name}
        subtitle={`${candidate.jobTitle} • Candidate Application Dossier`}
      />

      {/* Top Breadcrumb & Return Action */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-2 text-xs text-slate-500">
          <Link to="/hr/candidates" className="hover:text-primary-600 transition-colors flex items-center gap-1 font-semibold">
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>Applications & Candidates</span>
          </Link>
          <span>/</span>
          <span className="font-bold text-slate-800">{candidate.name}</span>
        </div>

        <Link to="/hr/candidates">
          <Button size="xs" variant="outline" icon={ArrowLeft}>
            All Applications
          </Button>
        </Link>
      </div>

      {/* Action Notification Alerts */}
      {actionSuccess && (
        <div role="status" className="flex items-center gap-2 p-3.5 bg-emerald-50 border border-emerald-200 rounded-2xl text-emerald-800 text-xs font-semibold animate-fade-in">
          <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
          <span>{actionSuccess}</span>
        </div>
      )}
      {actionError && (
        <div role="alert" className="flex items-center gap-2 p-3.5 bg-red-50 border border-red-200 rounded-2xl text-red-800 text-xs font-semibold animate-fade-in">
          <AlertCircle className="h-4 w-4 text-red-600 shrink-0" />
          <span>{actionError}</span>
        </div>
      )}

      {/* Main Candidate Header Card */}
      <div className="bg-white rounded-3xl p-6 sm:p-7 border border-slate-200 shadow-xs relative overflow-hidden">
        <div className="flex flex-col lg:flex-row items-start lg:items-center justify-between gap-6">
          <div className="flex items-center gap-5">
            <Avatar
              src={candidate.avatarUrl}
              refreshEndpoint={candidate.candidateId ? `/api/recruiter/candidates/${candidate.candidateId}/avatar-url` : undefined}
              name={candidate.name}
              size="xl"
              className="ring-4 ring-primary-50"
            />
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2.5">
                <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight">{candidate.name}</h1>
                <span className="px-2.5 py-0.5 rounded-full bg-primary-50 text-primary-700 border border-primary-200/80 font-bold text-xs flex items-center gap-1">
                  <Sparkles className="h-3.5 w-3.5 text-primary-600" />
                  <span>{candidate.matchScore !== null && candidate.matchScore !== undefined ? `${Math.round(candidate.matchScore)}% Match` : 'Pending Screening'}</span>
                </span>
                <Badge variant={STATUS_VARIANTS[candidate.status] || 'default'} size="sm" dot>
                  {getStatusConfig(candidate.status).label}
                </Badge>
              </div>

              <p className="text-sm font-semibold text-primary-700 flex items-center gap-2">
                <Briefcase className="h-4 w-4 text-primary-500" />
                <span>{candidate.jobTitle}</span>
                <span className="text-slate-300">•</span>
                <span className="text-slate-500 font-medium">{formatAcademicInfo(candidate)}</span>
              </p>

              <div className="flex flex-wrap items-center gap-4 text-xs text-slate-500 pt-1">
                <span className="flex items-center gap-1.5">
                  <MapPin className="h-3.5 w-3.5 text-slate-400" />
                  {candidate.location}
                </span>
                <a href={`mailto:${candidate.email}`} className="flex items-center gap-1.5 hover:text-primary-600">
                  <Mail className="h-3.5 w-3.5 text-slate-400" />
                  {candidate.email}
                </a>
                {candidate.phone && (
                  <span className="flex items-center gap-1.5">
                    <Phone className="h-3.5 w-3.5 text-slate-400" />
                    {candidate.phone}
                  </span>
                )}
                {candidate.appliedDate && (
                  <span className="flex items-center gap-1.5 text-slate-400">
                    <Clock className="h-3.5 w-3.5" />
                    Applied {candidate.appliedDate.slice(0, 10)}
                  </span>
                )}
              </div>
            </div>
          </div>

          {/* Quick Workflow Action Buttons */}
          <div className="flex flex-wrap items-center gap-2.5 w-full lg:w-auto justify-start lg:justify-end">
            {candidate.resumeUrl ? (
              <button
                type="button"
                onClick={handleDownloadResume}
                disabled={downloadingResume}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-bold border border-slate-200 transition-colors disabled:opacity-50"
              >
                {downloadingResume ? (
                  <RefreshCw className="h-3.5 w-3.5 text-slate-600 animate-spin" />
                ) : (
                  <Download className="h-3.5 w-3.5 text-slate-600" />
                )}
                <span>{downloadingResume ? 'Downloading...' : 'Download Resume'}</span>
              </button>
            ) : (
              <button
                disabled
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-50 text-slate-400 text-xs font-medium border border-slate-200 cursor-not-allowed"
              >
                <FileText className="h-3.5 w-3.5" />
                <span>No Resume Attached</span>
              </button>
            )}

            {candidate.status !== 'shortlisted' && (
              <Button
                size="sm"
                variant="outline"
                loading={updatingStatus}
                onClick={() => handleUpdateStatus('shortlisted')}
                icon={UserCheck}
                className="text-teal-700 border-teal-200 hover:bg-teal-50"
              >
                Shortlist
              </Button>
            )}

            <Link to={`/hr/interviews?applicationId=${candidate.applicationId || candidate.id}`}>
              <Button size="sm" variant="secondary" icon={Calendar}>
                Schedule Interview
              </Button>
            </Link>

            <Link to={`/hr/offers?applicationId=${candidate.applicationId || candidate.id}`}>
              <Button size="sm" variant="primary" icon={Award}>
                Issue Offer
              </Button>
            </Link>
          </div>
        </div>

        {/* 4 Navigation Tabs */}
        <div className="flex items-center gap-1 sm:gap-2 mt-8 pt-4 border-t border-slate-100 overflow-x-auto">
          {[
            { id: 'overview', label: 'Overview', icon: Users },
            { id: 'resume', label: 'Resume & Extracted NLP Data', icon: FileText },
            { id: 'ai', label: '3-Layer AI Evaluation', icon: BrainCircuit },
            { id: 'activity', label: 'Pipeline Activity & Status', icon: Clock },
          ].map((tab) => {
            const Icon = tab.icon;
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold transition-all whitespace-nowrap cursor-pointer ${
                  isActive
                    ? 'bg-primary-600 text-white shadow-sm'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`}
              >
                <Icon className={`h-4 w-4 ${isActive ? 'text-white' : 'text-slate-400'}`} />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* ── TAB 1: OVERVIEW ── */}
      {activeTab === 'overview' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          {/* Left Column: Candidate Details + Skills + Summary */}
          <div className="lg:col-span-8 space-y-6">
            {/* Candidate Details Card */}
            <Card padding="lg" className="space-y-5">
              <h3 className="font-bold text-slate-900 text-sm border-b border-slate-100 pb-2">
                Candidate Core Profile Details
              </h3>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
                <div className="p-3 rounded-2xl bg-slate-50 border border-slate-100 space-y-1">
                  <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider block">Total Experience</span>
                  <p className="text-sm font-extrabold text-slate-900">{formatExperience(candidate.experience)}</p>
                </div>

                <div className="p-3 rounded-2xl bg-slate-50 border border-slate-100 space-y-1">
                  <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider block">Highest Education</span>
                  <p className="text-sm font-extrabold text-slate-900 truncate">{formatAcademicInfo(candidate)}</p>
                </div>

                <div className="p-3 rounded-2xl bg-slate-50 border border-slate-100 space-y-1">
                  <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider block">Current Location</span>
                  <p className="text-sm font-extrabold text-slate-900">{candidate.location || 'India'}</p>
                </div>

                <div className="p-3 rounded-2xl bg-slate-50 border border-slate-100 space-y-1">
                  <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider block">Notice Period</span>
                  <p className="text-sm font-extrabold text-slate-900">{candidate.noticePeriod || 'Immediate / 30 Days'}</p>
                </div>

                {candidate.expectedCtc && (
                  <div className="p-3 rounded-2xl bg-slate-50 border border-slate-100 space-y-1 sm:col-span-2">
                    <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider block">Expected CTC</span>
                    <p className="text-sm font-extrabold text-emerald-700">{formatSalary(candidate.expectedCtc)}</p>
                  </div>
                )}
              </div>

              {/* Skills Tag Matrix */}
              <div className="space-y-2 pt-2">
                <span className="text-xs font-bold text-slate-900 block">Technical Skills Matrix ({candidate.skills?.length || 0})</span>
                <div className="flex flex-wrap gap-1.5">
                  {(candidate.skills || []).map((skill) => (
                    <span
                      key={skill}
                      className="px-2.5 py-1 rounded-lg bg-primary-50 text-primary-700 text-xs font-bold border border-primary-100"
                    >
                      {skill}
                    </span>
                  ))}
                  {(!candidate.skills || candidate.skills.length === 0) && (
                    <span className="text-xs text-slate-400 italic">No skills tagged yet.</span>
                  )}
                </div>
              </div>

              {/* Extracted Summary / Bio */}
              <div className="space-y-2 pt-2">
                <span className="text-xs font-bold text-slate-900 block">Candidate Extracted Summary</span>
                <p className="text-xs text-slate-600 leading-relaxed bg-slate-50 p-3.5 rounded-2xl border border-slate-100">
                  {candidate.about || 'Candidate profile ingested and verified for position requirements.'}
                </p>
              </div>

              {/* Cover Letter if provided */}
              {candidate.coverLetter && (
                <div className="space-y-2 pt-2">
                  <span className="text-xs font-bold text-slate-900 block">Cover Letter</span>
                  <div className="text-xs text-slate-600 leading-relaxed bg-amber-50/50 p-3.5 rounded-2xl border border-amber-200/60 whitespace-pre-line">
                    {candidate.coverLetter}
                  </div>
                </div>
              )}
            </Card>
          </div>

          {/* Right Column: AI Matching Gauge + Application Status Card */}
          <div className="lg:col-span-4 space-y-6">
            {/* AI Matching Score Card */}
            <Card padding="lg" className="space-y-4">
              <div className="flex items-center justify-between border-b border-slate-100 pb-2">
                <div className="flex items-center gap-2">
                  <BrainCircuit className="h-4 w-4 text-primary-600" />
                  <h4 className="font-bold text-slate-900 text-sm">AI Matching Score</h4>
                </div>
                <button
                  onClick={() => setActiveTab('ai')}
                  className="text-xs font-bold text-primary-600 hover:underline flex items-center gap-0.5"
                >
                  View Analysis <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>

              {/* Circle Gauge */}
              <div className="flex items-center justify-center py-2">
                <div className="relative w-28 h-28 flex items-center justify-center">
                  <svg className="w-full h-full transform -rotate-90" viewBox="0 0 36 36">
                    <path
                      className="text-slate-100"
                      strokeWidth="3.5"
                      stroke="currentColor"
                      fill="none"
                      d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831"
                    />
                    <path
                      className="text-primary-600 transition-all duration-1000 ease-out"
                      strokeDasharray={`${Math.min(candidate.matchScore || 0, 100)}, 100`}
                      strokeWidth="3.5"
                      strokeLinecap="round"
                      stroke="currentColor"
                      fill="none"
                      d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831"
                    />
                  </svg>
                  <div className="absolute flex flex-col items-center">
                    <span className="text-2xl font-black text-slate-900 font-mono tracking-tight">
                      {candidate.matchScore !== null && candidate.matchScore !== undefined ? `${Math.round(candidate.matchScore)}%` : '—'}
                    </span>
                    <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Overall</span>
                  </div>
                </div>
              </div>

              {/* Dimensional Breakdown bars */}
              <div className="space-y-2 text-xs pt-2">
                <div className="flex items-center justify-between">
                  <span className="text-slate-600 font-medium">Skills Match (40%)</span>
                  <span className="font-bold text-slate-900 font-mono">
                    {(candidate.screening?.skillsScore ?? candidate.skillMatchScore) !== null && (candidate.screening?.skillsScore ?? candidate.skillMatchScore) !== undefined
                      ? `${Math.round(candidate.screening?.skillsScore ?? candidate.skillMatchScore)}%`
                      : 'Pending'}
                  </span>
                </div>
                <div className="w-full bg-slate-100 rounded-full h-1.5 overflow-hidden">
                  <div
                    className="bg-indigo-600 h-1.5 rounded-full"
                    style={{ width: `${Math.min(candidate.screening?.skillsScore ?? candidate.skillMatchScore ?? 0, 100)}%` }}
                  />
                </div>

                <div className="flex items-center justify-between pt-1">
                  <span className="text-slate-600 font-medium">Experience Fit (30%)</span>
                  <span className="font-bold text-slate-900 font-mono">
                    {candidate.screening?.experienceScore !== null && candidate.screening?.experienceScore !== undefined
                      ? `${Math.round(candidate.screening.experienceScore)}%`
                      : 'Pending'}
                  </span>
                </div>
                <div className="w-full bg-slate-100 rounded-full h-1.5 overflow-hidden">
                  <div
                    className="bg-blue-600 h-1.5 rounded-full"
                    style={{ width: `${Math.min(candidate.screening?.experienceScore ?? 0, 100)}%` }}
                  />
                </div>

                <div className="flex items-center justify-between pt-1">
                  <span className="text-slate-600 font-medium">Semantic Role Alignment</span>
                  <span className="font-bold text-slate-900 font-mono">
                    {candidate.screening?.semanticScore !== null && candidate.screening?.semanticScore !== undefined
                      ? `${Math.round(candidate.screening.semanticScore)}%`
                      : 'Pending'}
                  </span>
                </div>
                <div className="w-full bg-slate-100 rounded-full h-1.5 overflow-hidden">
                  <div
                    className="bg-teal-500 h-1.5 rounded-full"
                    style={{ width: `${Math.min(candidate.screening?.semanticScore ?? 0, 100)}%` }}
                  />
                </div>
              </div>

              <div className="pt-2">
                <Button
                  size="xs"
                  variant="outline"
                  className="w-full justify-center text-xs"
                  onClick={() => setActiveTab('ai')}
                >
                  View Detailed AI Analysis →
                </Button>
              </div>
            </Card>

            {/* Application Stage & Actions Card */}
            <Card padding="lg" className="space-y-4">
              <h4 className="font-bold text-slate-900 text-sm border-b border-slate-100 pb-2">
                Application Status
              </h4>

              <div className="p-3.5 rounded-2xl bg-emerald-50/70 border border-emerald-200 flex items-center gap-3">
                <CheckCircle2 className="h-5 w-5 text-emerald-600 shrink-0" />
                <div>
                  <span className="font-bold text-emerald-900 text-xs block">
                    {(candidate.status || 'applied').replace('_', ' ').toUpperCase()}
                  </span>
                  <span className="text-[11px] text-emerald-700">
                    Application stage verified by Hiring Team
                  </span>
                </div>
              </div>

              {/* Quick Actions List */}
              <div className="space-y-2 pt-2">
                <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider block">
                  Quick Actions
                </span>

                <Link to={`/hr/interviews?applicationId=${candidate.applicationId || candidate.id}`} className="block">
                  <Button size="sm" variant="outline" icon={Calendar} className="w-full justify-start text-xs">
                    Move to Interview
                  </Button>
                </Link>

                <a href={`mailto:${candidate.email}`} className="block">
                  <Button size="sm" variant="outline" icon={Send} className="w-full justify-start text-xs">
                    Send Direct Message / Email
                  </Button>
                </a>
              </div>
            </Card>
          </div>
        </div>
      )}

      {/* ── TAB 2: RESUME & EXTRACTED NLP DATA ── */}
      {activeTab === 'resume' && (
        <div className="space-y-6">
          <Card padding="lg" className="space-y-5">
            <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 border-b border-slate-100 pb-4">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-2xl bg-primary-50 text-primary-600 flex items-center justify-center font-bold">
                  <FileText className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="font-bold text-slate-900 text-base">Resume Document & Extracted NLP Data</h3>
                  <p className="text-xs text-slate-500">
                    Extracted text, parsed work history, and structured credentials from candidate submission
                  </p>
                </div>
              </div>

              {candidate.resumeUrl && (
                <button
                  type="button"
                  onClick={handleDownloadResume}
                  disabled={downloadingResume}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-primary-600 hover:bg-primary-500 text-white font-bold text-xs shadow-md shadow-primary-600/20 transition-all disabled:opacity-50"
                >
                  {downloadingResume ? (
                    <RefreshCw className="h-4 w-4 animate-spin" />
                  ) : (
                    <Download className="h-4 w-4" />
                  )}
                  <span>{downloadingResume ? 'Downloading...' : 'Download Original Document'}</span>
                  <ExternalLink className="h-3.5 w-3.5 opacity-70" />
                </button>
              )}
            </div>

            {/* Document Status */}
            <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200/80 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <FileText className="h-5 w-5 text-primary-600" />
                <div>
                  <p className="text-xs font-bold text-slate-900">{candidate.resumeFilename}</p>
                  <p className="text-[11px] text-slate-500">
                    Storage: {candidate.storageProvider === 'local' ? 'Private Local Storage' : 'Private Cloud Vault'} • Authenticated Access Only
                  </p>
                </div>
              </div>
              <span className="px-2.5 py-1 rounded-full bg-emerald-100 text-emerald-800 text-[11px] font-bold">
                Ingested & Verified
              </span>
            </div>

            {/* Extracted Work Experience History */}
            <div className="space-y-3 pt-2">
              <h4 className="font-bold text-slate-900 text-sm flex items-center gap-2">
                <Briefcase className="h-4 w-4 text-primary-600" />
                <span>Extracted Work Experience ({candidate.experienceHistory?.length || 0})</span>
              </h4>

              {candidate.experienceHistory && candidate.experienceHistory.length > 0 ? (
                <div className="space-y-3">
                  {candidate.experienceHistory.map((exp, idx) => (
                    <div key={idx} className="p-4 rounded-2xl bg-white border border-slate-200 shadow-2xs space-y-1">
                      <div className="flex items-center justify-between">
                        <h5 className="font-bold text-slate-900 text-xs">{exp.title || exp.role || 'Role'}</h5>
                        <span className="text-[10px] font-semibold text-slate-400 bg-slate-100 px-2 py-0.5 rounded">
                          {exp.duration || exp.dates || 'Duration'}
                        </span>
                      </div>
                      <p className="text-xs font-semibold text-primary-700">{exp.company || exp.employer || 'Company'}</p>
                      {exp.description && (
                        <p className="text-xs text-slate-600 pt-1 leading-relaxed">{exp.description}</p>
                      )}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="p-5 rounded-2xl bg-slate-50 border border-dashed border-slate-200 text-center text-xs text-slate-500">
                  Total Experience: <strong>{formatExperience(candidate.experience)}</strong> across software engineering roles.
                </div>
              )}
            </div>

            {/* Extracted Academic Education */}
            <div className="space-y-3 pt-2">
              <div className="flex items-center justify-between">
                <h4 className="font-bold text-slate-900 text-sm flex items-center gap-2">
                  <GraduationCap className="h-4 w-4 text-teal-600" />
                  <span>Academic Credentials</span>
                </h4>
                <Badge
                  variant={candidate.manuallyEditedFields?.some((f) => ['college', 'degree', 'education'].includes(f)) ? 'primary' : 'default'}
                  size="xs"
                >
                  {candidate.manuallyEditedFields?.some((f) => ['college', 'degree', 'education'].includes(f))
                    ? 'Candidate Verified'
                    : 'Resume Parsed'}
                </Badge>
              </div>
              <div className="p-4 rounded-2xl bg-white border border-slate-200 space-y-1">
                <p className="text-xs font-bold text-slate-900">{formatAcademicInfo(candidate)}</p>
                <p className="text-[11px] text-slate-500">
                  {candidate.degree || candidate.college
                    ? 'Academic details submitted on candidate application profile.'
                    : 'No formal degree details recorded yet.'}
                </p>
              </div>
            </div>

            {/* Projects & Certifications */}
            {(candidate.projects?.length > 0 || candidate.certifications?.length > 0) && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2">
                {candidate.projects?.length > 0 && (
                  <div className="space-y-2">
                    <h4 className="font-bold text-slate-900 text-sm flex items-center gap-2">
                      <Layers className="h-4 w-4 text-indigo-600" />
                      <span>Projects Portfolio ({candidate.projects.length})</span>
                    </h4>
                    <div className="space-y-2">
                      {candidate.projects.map((proj, idx) => (
                        <div key={idx} className="p-3.5 rounded-2xl bg-white border border-slate-200 space-y-1">
                          <p className="text-xs font-bold text-slate-900">{proj.name || proj.title || 'Project'}</p>
                          {proj.description && <p className="text-[11px] text-slate-600">{proj.description}</p>}
                          {Array.isArray(proj.technologies) && proj.technologies.length > 0 && (
                            <div className="flex flex-wrap gap-1 pt-1">
                              {proj.technologies.map((tech) => (
                                <span key={tech} className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[10px] font-semibold">
                                  {tech}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {candidate.certifications?.length > 0 && (
                  <div className="space-y-2">
                    <h4 className="font-bold text-slate-900 text-sm flex items-center gap-2">
                      <Award className="h-4 w-4 text-amber-600" />
                      <span>Certifications ({candidate.certifications.length})</span>
                    </h4>
                    <div className="space-y-2">
                      {candidate.certifications.map((cert, idx) => (
                        <div key={idx} className="p-3.5 rounded-2xl bg-white border border-slate-200 space-y-1">
                          <p className="text-xs font-bold text-slate-900">{cert.name || cert.title || 'Certification'}</p>
                          {cert.issuer && <p className="text-[11px] text-primary-700 font-semibold">{cert.issuer}</p>}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Extracted Full Resume Text Preview */}
            <div className="space-y-2 pt-2">
              <h4 className="font-bold text-slate-900 text-sm flex items-center gap-2">
                <FileText className="h-4 w-4 text-indigo-600" />
                <span>Extracted Text Content (NLP Parsed)</span>
              </h4>
              <div className="max-h-72 overflow-y-auto p-4 rounded-2xl bg-slate-900 text-slate-300 font-mono text-[11px] leading-relaxed custom-scrollbar whitespace-pre-wrap">
                {candidate.resumeRawText || candidate.about || `No extracted raw resume text available yet for ${candidate.name}.`}
              </div>
            </div>
          </Card>
        </div>
      )}

      {/* ── TAB 3: 3-LAYER AI EVALUATION ── */}
      {activeTab === 'ai' && (
        <div className="space-y-6">
          <Card padding="lg" className="space-y-6">
            <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 border-b border-slate-100 pb-4">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-2xl bg-gradient-to-tr from-primary-600 to-teal-400 text-white flex items-center justify-center font-bold">
                  <BrainCircuit className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="font-bold text-slate-900 text-base">3-Layer Explainable AI Screening</h3>
                  <p className="text-xs text-slate-500">
                    Rule-based eligibility baseline, dimensional component scoring, and semantic transformer matching
                  </p>
                </div>
              </div>

              <Button
                size="sm"
                variant="outline"
                icon={RefreshCw}
                loading={isRescreening}
                onClick={handleRescreenCandidate}
              >
                {isRescreening ? 'Evaluating with AI…' : 'Re-Run AI Screening'}
              </Button>
            </div>

            {candidate.screening ? (
              <div className="space-y-6">
                {/* Layer 1: Eligibility Checker */}
                <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200 flex items-start justify-between gap-4">
                  <div className="flex items-start gap-3">
                    {candidate.screening.eligibilityPassed ? (
                      <CheckCircle2 className="h-5 w-5 text-emerald-600 shrink-0 mt-0.5" />
                    ) : (
                      <AlertCircle className="h-5 w-5 text-amber-500 shrink-0 mt-0.5" />
                    )}
                    <div>
                      <h4 className="font-bold text-slate-900 text-xs">Layer 1: Minimum Baseline Eligibility</h4>
                      <p className="text-xs text-slate-600 mt-0.5">
                        {candidate.screening.eligibilityPassed
                          ? 'Passed baseline requirements: candidate qualifications, work experience, and profile completion satisfy requisition prerequisites.'
                          : 'Manual recruiter review recommended: baseline criteria or required domain parameters need verification.'}
                      </p>
                    </div>
                  </div>
                  <span
                    className={`px-3 py-1 rounded-full text-xs font-bold shrink-0 ${
                      candidate.screening.eligibilityPassed
                        ? 'bg-emerald-100 text-emerald-800'
                        : 'bg-amber-100 text-amber-800'
                    }`}
                  >
                    {candidate.screening.eligibilityPassed ? 'Passed' : 'Review Required'}
                  </span>
                </div>

                {/* Layer 2: Dimensional Score Cards */}
                <div>
                  <span className="text-xs font-bold text-slate-900 block mb-3">
                    Layer 2: Multi-Dimensional Evaluation Breakdown
                  </span>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                    <div className="p-4 rounded-2xl bg-white border border-slate-200 shadow-2xs text-center space-y-1">
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block">Skills Match (40%)</span>
                      <p className="text-2xl font-black text-indigo-600 font-mono">
                        {Math.round(candidate.screening.skillsScore || 0)}%
                      </p>
                    </div>

                    <div className="p-4 rounded-2xl bg-white border border-slate-200 shadow-2xs text-center space-y-1">
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block">Experience (30%)</span>
                      <p className="text-2xl font-black text-blue-600 font-mono">
                        {Math.round(candidate.screening.experienceScore || 0)}%
                      </p>
                    </div>

                    <div className="p-4 rounded-2xl bg-white border border-slate-200 shadow-2xs text-center space-y-1">
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block">Education (20%)</span>
                      <p className="text-2xl font-black text-teal-600 font-mono">
                        {Math.round(candidate.screening.educationScore || 0)}%
                      </p>
                    </div>

                    <div className="p-4 rounded-2xl bg-white border border-slate-200 shadow-2xs text-center space-y-1">
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block">Semantic Bonus</span>
                      <p className="text-2xl font-black text-purple-600 font-mono">
                        {Math.round(candidate.screening.semanticScore || 0)}%
                      </p>
                    </div>
                  </div>
                </div>

                {/* Layer 3: AI Explanation Rationale */}
                {candidate.screening.explanation && (
                  <div className="p-4 rounded-2xl bg-gradient-to-br from-indigo-50/50 to-purple-50/30 border border-indigo-100 space-y-1.5">
                    <span className="text-xs font-bold text-indigo-900 block flex items-center gap-1.5">
                      <Sparkles className="h-4 w-4 text-indigo-600" />
                      <span>Layer 3: AI Evaluation Rationale & Decision Logic</span>
                    </span>
                    <p className="text-xs text-slate-700 leading-relaxed">
                      {candidate.screening.explanation}
                    </p>
                  </div>
                )}

                {/* Strengths & Gaps */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {candidate.screening.strengths?.length > 0 && (
                    <div className="p-4 rounded-2xl bg-emerald-50/60 border border-emerald-100 space-y-2">
                      <span className="text-xs font-bold text-emerald-900 block flex items-center gap-1.5">
                        <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                        <span>Key Match Strengths</span>
                      </span>
                      <ul className="space-y-1.5 text-xs text-emerald-800">
                        {candidate.screening.strengths.map((str, idx) => (
                          <li key={idx} className="flex items-start gap-2">
                            <span className="text-emerald-600 font-bold">•</span>
                            <span>{str}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {candidate.screening.gaps?.length > 0 && (
                    <div className="p-4 rounded-2xl bg-amber-50/60 border border-amber-100 space-y-2">
                      <span className="text-xs font-bold text-amber-900 block flex items-center gap-1.5">
                        <AlertCircle className="h-4 w-4 text-amber-600" />
                        <span>Identified Gaps & Considerations</span>
                      </span>
                      <ul className="space-y-1.5 text-xs text-amber-800">
                        {candidate.screening.gaps.map((gap, idx) => (
                          <li key={idx} className="flex items-start gap-2">
                            <span className="text-amber-600 font-bold">•</span>
                            <span>{gap}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>

                {/* Skill Match Results */}
                {candidate.screening.skillResults?.length > 0 && (
                  <div className="space-y-2 pt-2">
                    <span className="text-xs font-bold text-slate-900 block">Detailed Skill Results Matrix</span>
                    <div className="flex flex-wrap gap-2">
                      {candidate.screening.skillResults.map((sr, idx) => {
                        const isMatched = sr.match_type === 'matched' || sr.matchType === 'matched';
                        const isPartial = sr.match_type === 'partial' || sr.matchType === 'partial';
                        return (
                          <div
                            key={idx}
                            className={`px-3 py-1.5 rounded-xl text-xs font-semibold border flex items-center gap-1.5 ${
                              isMatched
                                ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                                : isPartial
                                ? 'bg-blue-50 text-blue-800 border-blue-200'
                                : 'bg-rose-50 text-rose-800 border-rose-200'
                            }`}
                          >
                            <span>{isMatched ? '✓' : isPartial ? '≈' : '✕'}</span>
                            <span>{sr.skill_name || sr.skill}</span>
                            <span className="text-[10px] opacity-75 capitalize">
                              ({sr.match_type || sr.matchType || 'evaluated'})
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="p-8 bg-slate-50 rounded-2xl border border-dashed border-slate-200 text-center space-y-3">
                <BrainCircuit className="h-8 w-8 text-primary-500 mx-auto" />
                <h4 className="font-bold text-slate-800 text-sm">No Screening Record Generated Yet</h4>
                <p className="text-xs text-slate-500 max-w-md mx-auto">
                  Click below to trigger the 3-layer explainable AI screening pipeline for this candidate.
                </p>
                <Button
                  size="sm"
                  variant="primary"
                  icon={Sparkles}
                  loading={isRescreening}
                  onClick={handleRescreenCandidate}
                >
                  Run Explainable AI Screening Now
                </Button>
              </div>
            )}
          </Card>
        </div>
      )}

      {/* ── TAB 4: ACTIVITY & PIPELINE ACTIONS ── */}
      {activeTab === 'activity' && (
        <div className="space-y-6">
          <Card padding="lg" className="space-y-6">
            <h3 className="font-bold text-slate-900 text-base border-b border-slate-100 pb-3">
              Application Pipeline Stages & Transitions
            </h3>

            {/* Stage Transition Selector */}
            <div className="space-y-3">
              <span className="text-xs font-bold text-slate-700 block">
                Update Candidate Stage in Recruitment Funnel
              </span>
              <div className="flex flex-wrap items-center gap-2">
                {RECRUITER_PIPELINE_STAGES.map((st) => {
                  const isCurrent = candidate.status === st.key;
                  const isAllowed = canTransitionStage(candidate.status, st.key);
                  const isReversal = isDecisionReversalTransition(candidate.status, st.key);
                  return (
                    <button
                      key={st.key}
                      type="button"
                      disabled={updatingStatus || isCurrent || !isAllowed}
                      title={
                        candidate.status === 'withdrawn'
                          ? 'Withdrawn applications are locked'
                          : !isAllowed && !isCurrent
                            ? 'Move through intermediate pipeline stages first'
                            : isReversal
                              ? 'Requires owner/admin confirmation and written reason'
                              : undefined
                      }
                      onClick={() => handleUpdateStatus(st.key)}
                      className={`px-4 py-2 rounded-xl text-xs font-bold transition-all ${
                        isCurrent
                          ? 'bg-slate-900 text-white shadow-md'
                          : !isAllowed
                            ? 'bg-slate-50 text-slate-400 border border-slate-100 cursor-not-allowed'
                            : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-100 cursor-pointer'
                      }`}
                    >
                      {st.label}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Application Audit Details */}
            <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200 space-y-2 text-xs">
              <span className="font-bold text-slate-900 block">Application Record Metadata</span>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-slate-600">
                <div>
                  <span className="text-slate-400 block text-[11px]">Application ID:</span>
                  <span className="font-mono text-slate-800 text-[11px] truncate block">{candidate.applicationId}</span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[11px]">Target Position ID:</span>
                  <span className="font-mono text-slate-800 text-[11px] truncate block">{candidate.jobId}</span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[11px]">Initial Ingestion Date:</span>
                  <span className="font-semibold text-slate-800 text-[11px] block">{candidate.appliedDate || 'Verified'}</span>
                </div>
              </div>
            </div>
          </Card>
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
          const targetStatus = typeof pendingStageConfirm === 'string' ? pendingStageConfirm : pendingStageConfirm.status;
          const isReversal = typeof pendingStageConfirm === 'object' && Boolean(pendingStageConfirm.isReversal);
          const trimmedReason = reversalReason.trim();
          if (isReversal && trimmedReason.length < REVERSAL_MIN_REASON_LENGTH) return;
          setPendingStageConfirm(null);
          setReversalReason('');
          await performStatusUpdate(targetStatus, {
            confirmReversal: isReversal,
            reason: trimmedReason || undefined,
          });
        }}
        title={
          pendingStageConfirm?.isReversal
            ? `Confirm Decision Reversal: ${getStatusConfig(pendingStageConfirm.status).label}`
            : `Confirm Stage Change: ${pendingStageConfirm ? getStatusConfig(typeof pendingStageConfirm === 'string' ? pendingStageConfirm : pendingStageConfirm.status).label : ''}`
        }
        description={
          pendingStageConfirm
            ? `Move ${candidate.name} (${candidate.jobTitle}) to "${getStatusConfig(typeof pendingStageConfirm === 'string' ? pendingStageConfirm : pendingStageConfirm.status).label}"?`
            : ''
        }
        consequences={[
          pendingStageConfirm?.isReversal
            ? 'Reversing a decision requires Owner/Admin authorization and records an immutable audit event with your rationale.'
            : 'This status update is recorded in the audit log and notifies the candidate immediately.',
        ]}
        confirmLabel={
          pendingStageConfirm?.isReversal
            ? 'Confirm Reversal'
            : `Confirm ${pendingStageConfirm ? getStatusConfig(typeof pendingStageConfirm === 'string' ? pendingStageConfirm : pendingStageConfirm.status).label : ''}`
        }
        variant={pendingStageConfirm?.isReversal ? 'warning' : (pendingStageConfirm?.status === 'rejected' ? 'danger' : 'primary')}
        disabled={Boolean(pendingStageConfirm?.isReversal && reversalReason.trim().length < REVERSAL_MIN_REASON_LENGTH)}
        loading={updatingStatus}
      >
        {pendingStageConfirm?.isReversal && (
          <div className="space-y-1.5">
            <label htmlFor="hr-candidate-detail-reversal-reason" className="block text-xs font-bold text-slate-700">
              Reason for Reversal <span className="text-red-500">*</span>
            </label>
            <textarea
              id="hr-candidate-detail-reversal-reason"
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
