import { useState, useEffect, useCallback, useRef } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiFetch, apiUpload } from '../../config/api';
import {
  Upload, FileText, CheckCircle2, Sparkles, ArrowLeft, Send,
  Building2, AlertCircle, RefreshCw, FileCheck, Eye, X, ExternalLink,
  AlertTriangle, ShieldCheck, UserCheck, ArrowRight, Check
} from 'lucide-react';
import Card from '../../components/ui/Card';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';
import Textarea from '../../components/ui/Textarea';
import Badge from '../../components/ui/Badge';
import EmptyState from '../../components/ui/EmptyState';
import { formatSalaryRange } from '../../utils/helpers';
import {
  applyResumeUploadCompleteness,
  isAuthoritativeCompleteness,
  resolveApplicationSubmissionState,
} from '../../utils/applyEligibilityUtils';

export default function CandidateApplyJob() {
  const { jobId } = useParams();
  const navigate = useNavigate();
  const { firebaseUser } = useAuth();

  // ── Job detail state ───────────────────────────────────────
  const [job, setJob] = useState(null);
  const [jobLoading, setJobLoading] = useState(true);
  const [jobError, setJobError] = useState('');
  const [alreadyApplied, setAlreadyApplied] = useState(null);

  // ── Candidate profile & eligibility state ───────────────────
  const [candidateProfile, setCandidateProfile] = useState(null);
  const [profileLoadError, setProfileLoadError] = useState('');
  const [retryingProfile, setRetryingProfile] = useState(false);
  const [structuredError, setStructuredError] = useState(null);
  const mountedRef = useRef(true);
  const profileSeqRef = useRef(0);
  const retryingProfileRef = useRef(false);

  // ── Resume upload / selection state ─────────────────────────
  const [file, setFile] = useState(null);
  const [useExistingResume, setUseExistingResume] = useState(false);
  const [isExtracting, setIsExtracting] = useState(false);
  const [extractError, setExtractError] = useState('');
  const [extractedData, setExtractedData] = useState(null); // { rawText, resumeUrl, resumeFilename, wordCount, numPages, isExisting }
  const [showRawText, setShowRawText] = useState(false);

  // ── Form state ─────────────────────────────────────────────
  const [coverLetter, setCoverLetter] = useState('');
  const [noticePeriod, setNoticePeriod] = useState('Immediate / 15 Days');
  const [expectedCtc, setExpectedCtc] = useState('');

  // ── Submission state ───────────────────────────────────────
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const [submitted, setSubmitted] = useState(false);
  const [aiScore, setAiScore] = useState(null);

  const extractedDataRef = useRef(extractedData);
  useEffect(() => {
    extractedDataRef.current = extractedData;
  }, [extractedData]);

  const fetchCandidateEligibility = useCallback(async ({ isRetry = false } = {}) => {
    if (isRetry && retryingProfileRef.current) return;
    const seq = ++profileSeqRef.current;
    if (isRetry) {
      retryingProfileRef.current = true;
      setRetryingProfile(true);
    }

    try {
      const profRes = await apiFetch('/api/candidate/profile');
      const prof = profRes?.data || profRes?.profile;
      if (!mountedRef.current || seq !== profileSeqRef.current) return;

      if (!prof || !isAuthoritativeCompleteness(prof.completeness)) {
        setCandidateProfile(prof || null);
        setProfileLoadError('Profile eligibility details could not be verified. Please retry before submitting.');
        return;
      }

      setProfileLoadError('');
      setCandidateProfile(prof);

      if (!extractedDataRef.current && (prof.resume || prof.resumeUrl)) {
        const resObj = prof.resume || {};
        const ext = resObj.extracted_data || {};
        setExtractedData({
          rawText: ext.raw_text || prof.extracted_text || '',
          resumeUrl: resObj.download_url || prof.resumeUrl || `/api/resumes/${resObj.id}/download`,
          resumeFilename: resObj.filename || prof.resumeFilename || 'Saved Onboarded Resume',
          wordCount: ext.word_count || (ext.raw_text ? ext.raw_text.split(/\s+/).length : 0),
          textLength: (ext.raw_text || '').length,
          numPages: ext.num_pages || 1,
          isExisting: true,
          resumeId: resObj.id,
        });
        setUseExistingResume(true);
      }
    } catch (profErr) {
      console.warn('Candidate profile fetch for prefill note:', profErr);
      if (mountedRef.current && seq === profileSeqRef.current) {
        setProfileLoadError(profErr.message || 'Unable to verify profile eligibility right now.');
      }
    } finally {
      if (isRetry) {
        retryingProfileRef.current = false;
        if (mountedRef.current) {
          setRetryingProfile(false);
        }
      }
    }
  }, []);

  // ── Fetch job details, duplicate check, and candidate profile ──
  useEffect(() => {
    mountedRef.current = true;
    if (!jobId) return () => { mountedRef.current = false; };
    let isMounted = true;

    async function loadData() {
      setJobLoading(true);
      setJobError('');

      try {
        const jobRes = await apiFetch(`/api/jobs/${jobId}`);
        if (!jobRes || !jobRes.success || !jobRes.data) {
          throw new Error('Position not found');
        }

        const j = jobRes.data;
        if (isMounted) {
          setJob({
            id: j.id,
            title: j.title,
            company: j.company_name || j.company || 'Hiring Company',
            location: j.location || 'Remote',
            work_mode: j.workplace_type || 'Hybrid',
            job_type: j.employment_type || 'Full-time',
            salary_min: j.salary_min,
            salary_max: j.salary_max,
            salaryRange: formatSalaryRange(j.salary_min, j.salary_max, j.salary_currency || 'INR'),
            description: j.description || '',
            requiredSkills: j.skills_required
              ? j.skills_required.split(',').map((s) => s.trim()).filter(Boolean)
              : [],
          });
        }

        // Check if candidate has already applied
        try {
          const appsRes = await apiFetch('/api/applications/mine');
          if (isMounted && appsRes?.data) {
            const match = appsRes.data.find((a) => String(a.job_id || a.jobId) === String(jobId));
            if (match) {
              setAlreadyApplied(match);
            }
          }
        } catch (_) {}

        await fetchCandidateEligibility({ isRetry: false });
      } catch (err) {
        if (isMounted) {
          setJobError(err.message || 'Failed to load job details.');
        }
      } finally {
        if (isMounted) setJobLoading(false);
      }
    }

    loadData();
    return () => {
      isMounted = false;
      mountedRef.current = false;
    };
  }, [jobId, fetchCandidateEligibility]);

  // ── File pick handler (PDF & DOCX supported) ───────────────
  const handleFileChange = (e) => {
    const picked = e.dataTransfer?.files[0] || e.target?.files[0];
    if (!picked) return;

    const lowerName = picked.name.toLowerCase();
    const isPdf = lowerName.endsWith('.pdf') || picked.type === 'application/pdf';
    const isDocx = lowerName.endsWith('.docx') || picked.type.includes('wordprocessingml');

    if (!isPdf && !isDocx) {
      setExtractError('Only PDF and DOCX files are supported (.pdf, .docx).');
      return;
    }

    if (picked.size > 10 * 1024 * 1024) {
      setExtractError('File size exceeds the 10 MB limit. Please upload a smaller file.');
      return;
    }

    handleExtract(picked);
  };

  // ── Real Resume text extraction via backend ────────────────
  const handleExtract = async (pickedFile) => {
    setFile(pickedFile);
    setUseExistingResume(false);
    setIsExtracting(true);
    setExtractError('');
    setExtractedData(null);
    setShowRawText(false);

    try {
      const formData = new FormData();
      formData.append('file', pickedFile);

      const result = await apiUpload('/api/candidate/resume', formData, firebaseUser);
      const resData = result?.data || result?.resume;
      if (resData) {
        const ext = resData.extracted_data || {};
        setExtractedData({
          rawText: resData.raw_text || resData.rawText || ext.raw_text || '',
          resumeUrl: resData.download_url || resData.resumeUrl || `/api/resumes/${resData.id}/download`,
          resumeFilename: resData.filename || pickedFile.name,
          wordCount: resData.wordCount || ext.word_count || (resData.raw_text ? resData.raw_text.split(/\s+/).length : 0),
          textLength: resData.textLength || (resData.raw_text ? resData.raw_text.length : 0),
          numPages: resData.numPages || ext.num_pages || 1,
          isExisting: false,
        });

        // Update profile completeness only if backend returned authoritative completeness metadata
        const updatedCompleteness = result.data?.completeness || result.completeness;
        const resolved = applyResumeUploadCompleteness({
          prevProfile: candidateProfile,
          prevProfileLoadError: profileLoadError,
          resumeData: resData,
          uploadedCompleteness: updatedCompleteness,
        });
        setCandidateProfile(resolved.candidateProfile);
        setProfileLoadError(resolved.profileLoadError);
        setIsExtracting(false);
        return;
      }
      throw new Error(result?.message || 'Extraction failed');
    } catch (err) {
      console.warn('Backend extract upload note:', err.message);
      setExtractError(err.message || 'Failed to process resume on backend. Please try again.');
      setFile(null);
      setIsExtracting(false);
    }
  };

  // ── Submit application handler ───────────────────────────
  const handleSubmit = async (e) => {
    e.preventDefault();
    if (submitting || retryingProfile) return;

    const gate = resolveApplicationSubmissionState({
      extractedData,
      candidateProfile,
      profileLoadError,
      submitting,
      retryingProfile,
    });

    if (!gate.hasKnownEligibility) {
      setSubmitError(gate.blockedReason || 'Unable to verify profile eligibility. Please retry before submitting.');
      return;
    }

    if (!extractedData) {
      setSubmitError('A valid uploaded resume is mandatory before applying.');
      return;
    }

    // Client-side verification
    if (candidateProfile?.completeness && !candidateProfile.completeness.is_eligible) {
      setStructuredError(candidateProfile.completeness);
      setSubmitError('Your profile is incomplete. All mandatory requirements must be fulfilled before applying.');
      return;
    }

    setSubmitting(true);
    setSubmitError('');
    setStructuredError(null);

    try {
      const result = await apiFetch(
        '/api/applications',
        {
          method: 'POST',
          body: JSON.stringify({
            jobId: jobId,
            coverLetter: coverLetter || null,
            expectedCtc: expectedCtc || null,
            noticePeriod: noticePeriod || null,
            resumeUrl: extractedData.resumeUrl,
            resumeFilename: extractedData.resumeFilename,
            resumeText: extractedData.rawText,
          }),
        },
        firebaseUser
      );

      if (result && result.data) {
        const score = result.data.ai_score ?? result.data.matchScore ?? 85;
        setAiScore(score);
        setSubmitted(true);
        setSubmitting(false);
        return;
      }
      throw new Error(result?.message || 'Failed to submit application.');
    } catch (err) {
      const detail = err.data?.detail || err.data;
      if (detail && typeof detail === 'object' && (detail.missing_fields || detail.checklist || detail.error_code === 'PROFILE_INCOMPLETE' || detail.error_code === 'RESUME_REQUIRED')) {
        setStructuredError(detail);
        setSubmitError(detail.message || 'Application rejected: Mandatory profile requirements not met.');
      } else if (err.status === 409 || err.message?.includes('already submitted') || err.message?.includes('already applied')) {
        setSubmitError('You have already submitted an application for this position.');
      } else {
        setSubmitError(err.message || 'Failed to submit application. Please check backend connection.');
      }
      setSubmitting(false);
    }
  };

  // ── Success screen ─────────────────────────────────────────
  if (submitted) {
    return (
      <div className="max-w-xl mx-auto py-16 text-center space-y-6 animate-fadeIn">
        <div className="w-20 h-20 bg-emerald-100 text-emerald-600 rounded-full flex items-center justify-center mx-auto shadow-lg">
          <CheckCircle2 className="h-10 w-10" />
        </div>
        <div className="space-y-2">
          <h2 className="text-2xl font-extrabold text-slate-900">Application Submitted!</h2>
          <p className="text-sm text-slate-500 max-w-md mx-auto">
            Your application and parsed resume have been dispatched to{' '}
            <span className="font-bold text-slate-800">{job?.company}</span> for{' '}
            <span className="font-bold text-slate-800">{job?.title}</span>.
          </p>
        </div>
        {aiScore !== null && (
          <Badge variant="teal" size="lg" className="inline-flex items-center gap-1.5">
            <Sparkles className="h-4 w-4" /> AI Screening Match Score: {aiScore}%
          </Badge>
        )}
        <div className="flex gap-3 justify-center pt-2">
          <Button variant="secondary" onClick={() => navigate('/candidate/applications')}>
            View My Applications
          </Button>
          <Button variant="primary" onClick={() => navigate('/candidate/jobs')}>
            Browse More Jobs
          </Button>
        </div>
      </div>
    );
  }

  // ── Loading / error for job fetch ──────────────────────────
  if (jobLoading) {
    return (
      <div className="flex flex-col items-center justify-center py-20 bg-white rounded-3xl border border-slate-200">
        <RefreshCw className="h-8 w-8 animate-spin text-primary-500 mb-3" />
        <span className="text-sm font-semibold text-slate-600">Loading position details…</span>
      </div>
    );
  }

  if (jobError || !job) {
    return (
      <div className="max-w-xl mx-auto my-12">
        <EmptyState
          icon={AlertCircle}
          title="Position Not Found"
          description={jobError || 'This job opening is unavailable or may have closed.'}
          actionLabel="Browse Available Jobs"
          onAction={() => navigate('/candidate/jobs')}
        />
      </div>
    );
  }

  // ── Duplicate Application Warning State ───────────────────
  if (alreadyApplied) {
    return (
      <div className="max-w-xl mx-auto my-12 p-8 bg-white border border-slate-200 rounded-3xl shadow-sm text-center space-y-5">
        <div className="w-16 h-16 rounded-2xl bg-amber-50 text-amber-600 flex items-center justify-center mx-auto font-bold">
          <CheckCircle2 className="h-8 w-8 text-amber-500" />
        </div>
        <div className="space-y-1.5">
          <h2 className="text-xl font-bold text-slate-900">Application Already Received</h2>
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            You have already submitted an application for <strong className="text-slate-800">{job.title}</strong> at{' '}
            <strong className="text-slate-800">{job.company}</strong>. Status:{' '}
            <Badge variant="primary" size="xs">{alreadyApplied.status}</Badge>
          </p>
        </div>
        <div className="flex gap-3 justify-center pt-2">
          <Link to="/candidate/applications">
            <Button variant="primary" size="sm">
              View Application Status
            </Button>
          </Link>
          <Link to="/candidate/jobs">
            <Button variant="outline" size="sm">
              Browse Other Roles
            </Button>
          </Link>
        </div>
      </div>
    );
  }

  const completionPct = candidateProfile?.completeness?.percentage ?? 0;
  const isEligible = Boolean(candidateProfile?.completeness?.is_eligible && completionPct >= 85);
  const submissionGate = resolveApplicationSubmissionState({
    extractedData,
    candidateProfile,
    profileLoadError,
    submitting,
    retryingProfile,
  });
  const missingItems = candidateProfile?.completeness?.missing_mandatory_fields || candidateProfile?.completeness?.missing_fields || structuredError?.missing_fields || [];

  return (
    <div className="max-w-4xl mx-auto space-y-8">
      {/* Back button */}
      <button
        type="button"
        onClick={() => navigate(-1)}
        className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-slate-900 transition-colors cursor-pointer"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to Job Details
      </button>

      {/* Profile eligibility load error (prevent misleading 0% gate and preserve typed form) */}
      {profileLoadError && (
        <div role="alert" className="p-4 rounded-2xl bg-red-50 border border-red-200 text-xs text-red-800 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <AlertCircle className="h-4 w-4 text-red-600 shrink-0" aria-hidden="true" />
            <span>{profileLoadError}</span>
          </div>
          <Button
            type="button"
            size="xs"
            variant="outline"
            icon={RefreshCw}
            loading={retryingProfile}
            disabled={retryingProfile}
            onClick={() => fetchCandidateEligibility({ isRetry: true })}
          >
            {retryingProfile ? 'Retrying…' : 'Retry'}
          </Button>
        </div>
      )}

      {/* Mandatory Onboarding & Profile Incompleteness Alert Banner */}
      {!profileLoadError && !isEligible && (
        <div className="p-5 rounded-2xl bg-amber-50 border-2 border-amber-300 shadow-sm space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex items-start gap-3">
              <div className="w-10 h-10 rounded-xl bg-amber-100 text-amber-700 flex items-center justify-center shrink-0 mt-0.5">
                <AlertTriangle className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-sm font-bold text-amber-950">
                  85% Profile Completion Required Before Applying
                </h3>
                <p className="text-xs text-amber-800 mt-0.5">
                  HiringWala requires reaching at least 85% profile completion with all mandatory fields completed before applying. Freshers can apply without professional experience once mandatory requirements are met.
                </p>
              </div>
            </div>
            <Link to="/candidate/profile" className="shrink-0">
              <Button size="sm" variant="primary" className="bg-amber-600 hover:bg-amber-700 border-none text-white font-bold text-xs">
                Complete Profile ({completionPct}% / 85%) <ArrowRight className="h-3.5 w-3.5 ml-1" />
              </Button>
            </Link>
          </div>

          {/* Progress bar */}
          <div className="space-y-1">
            <div className="flex justify-between text-xs font-semibold text-amber-900">
              <span>Overall Completion</span>
              <span>{completionPct}% Complete (85% Required)</span>
            </div>
            <div className="w-full h-2.5 bg-amber-200/80 rounded-full overflow-hidden">
              <div
                className="h-full bg-amber-600 transition-all duration-500 rounded-full"
                style={{ width: `${Math.min(100, completionPct)}%` }}
              />
            </div>
          </div>

          {/* Missing fields checklist */}
          {missingItems.length > 0 && (
            <div className="pt-2 border-t border-amber-200/70">
              <p className="text-[11px] font-bold text-amber-900 uppercase tracking-wider mb-1.5">
                Missing Required Items:
              </p>
              <ul className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-xs text-amber-900">
                {missingItems.map((item, idx) => (
                  <li key={idx} className="flex items-center gap-1.5">
                    <span className="w-1.5 h-1.5 rounded-full bg-amber-600 shrink-0" />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {/* Job summary header */}
      <Card className="bg-gradient-to-r from-slate-900 via-indigo-950 to-slate-900 text-white p-6 sm:p-8">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-primary-500/20 text-primary-300 text-xs font-semibold border border-primary-500/30 mb-2">
              <Sparkles className="h-3.5 w-3.5" /> Direct Requisition Submission
            </div>
            <h1 className="text-2xl sm:text-3xl font-extrabold text-white">{job.title}</h1>
            <p className="text-slate-300 text-sm flex items-center gap-2 mt-1">
              <Building2 className="h-4 w-4 text-slate-400" />
              {job.company} • {job.location}
            </p>
          </div>
          <div className="text-left sm:text-right shrink-0 space-y-1">
            {job.salaryRange && (
              <p className="text-lg font-mono font-bold text-teal-400">
                {job.salaryRange}
              </p>
            )}
            <Badge variant="purple" size="sm">{job.work_mode}</Badge>
            <Badge variant="indigo" size="sm" className="ml-1">{job.job_type}</Badge>
          </div>
        </div>
      </Card>

      <form onSubmit={handleSubmit} className="space-y-8">
        {/* ── Step 1: Resume Verification / Upload ── */}
        <Card padding="lg" className="space-y-6">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h3 className="text-base font-bold text-slate-900 flex items-center gap-2">
                <FileText className="h-5 w-5 text-primary-600" />
                Step 1 — Verified Resume
              </h3>
              <p className="text-xs text-slate-500 mt-0.5">
                A valid resume in PDF or DOCX format is required. Resumes are stored privately in Supabase Storage.
              </p>
            </div>
            <Badge variant="indigo" size="sm">Mandatory Onboarding</Badge>
          </div>

          {/* Extract error */}
          {extractError && (
            <div role="alert" className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs text-red-700 flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span className="flex-1">{extractError}</span>
              <button type="button" aria-label="Dismiss resume upload error" onClick={() => setExtractError('')} className="cursor-pointer"><X className="h-3.5 w-3.5" aria-hidden="true" /></button>
            </div>
          )}

          {/* Uploading spinner */}
          {isExtracting && (
            <div className="p-8 border-2 border-dashed border-primary-300 bg-primary-50/50 rounded-2xl text-center space-y-3">
              <RefreshCw className="h-9 w-9 text-primary-600 animate-spin mx-auto" />
              <p className="text-sm font-bold text-slate-800">Processing resume file…</p>
              <p className="text-xs text-slate-500">
                Parsing credentials, contact details, and skill tags
              </p>
            </div>
          )}

          {/* Existing Saved Resume Display */}
          {useExistingResume && extractedData && !isExtracting && (
            <div className="bg-emerald-50/70 border border-emerald-200 rounded-2xl p-5 space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 bg-emerald-100 text-emerald-700 rounded-xl flex items-center justify-center">
                    <FileCheck className="h-5 w-5" />
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <p className="text-xs font-bold text-slate-900">{extractedData.resumeFilename}</p>
                      <Badge variant="teal" size="xs">Onboarded Resume</Badge>
                    </div>
                    <p className="text-[11px] text-emerald-700 font-semibold flex items-center gap-1 mt-0.5">
                      <CheckCircle2 className="h-3 w-3" /> Ready for application submission
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setUseExistingResume(false);
                    setExtractedData(null);
                    setFile(null);
                  }}
                  className="text-xs text-primary-600 hover:text-primary-800 font-semibold underline"
                >
                  Upload Updated Resume
                </button>
              </div>

              {/* Text stats (only when extracted text metrics are available) */}
              {(!extractedData.isExisting || extractedData.wordCount > 0 || extractedData.textLength > 0) && (
                <div className="grid grid-cols-3 gap-3">
                  {[
                    { label: 'Pages', value: extractedData.numPages },
                    { label: 'Words', value: extractedData.wordCount?.toLocaleString() },
                    { label: 'Characters', value: extractedData.textLength?.toLocaleString() },
                  ].map(({ label, value }) => (
                    <div key={label} className="p-2.5 bg-white border border-slate-200 rounded-xl text-center">
                      <p className="text-[10px] text-slate-400 font-medium">{label}</p>
                      <p className="text-xs font-extrabold text-slate-900 font-mono">{value ?? '—'}</p>
                    </div>
                  ))}
                </div>
              )}

              {/* Raw text toggle */}
              {extractedData.rawText && (
                <div className="space-y-2">
                  <button
                    type="button"
                    onClick={() => setShowRawText((v) => !v)}
                    className="w-full py-1.5 px-3 bg-white hover:bg-slate-50 border border-slate-200 rounded-xl text-xs font-semibold text-slate-700 flex items-center justify-center gap-1.5 transition-colors"
                  >
                    <Eye className="h-3.5 w-3.5 text-primary-600" />
                    {showRawText ? 'Hide Extracted Text' : 'Preview Extracted Resume Content'}
                  </button>
                  {showRawText && (
                    <div className="p-3 bg-slate-900 text-slate-200 rounded-xl max-h-56 overflow-y-auto text-[11px] font-mono whitespace-pre-wrap leading-relaxed border border-slate-800">
                      {extractedData.rawText}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* No resume or uploading fresh file — drop zone */}
          {!useExistingResume && !file && !isExtracting && (
            <div
              onDragOver={(e) => e.preventDefault()}
              onDrop={handleFileChange}
              className="border-2 border-dashed border-slate-300 hover:border-primary-500 rounded-2xl p-10 text-center bg-slate-50/50 hover:bg-primary-50/30 transition-all cursor-pointer group"
            >
              <input
                type="file"
                id="resume-upload"
                accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                onChange={handleFileChange}
                className="hidden"
              />
              <label htmlFor="resume-upload" className="cursor-pointer block space-y-3">
                <div className="w-14 h-14 bg-white rounded-2xl text-primary-600 flex items-center justify-center mx-auto shadow-sm group-hover:scale-110 transition-transform">
                  <Upload className="h-7 w-7" />
                </div>
                <div>
                  <p className="text-sm font-bold text-slate-800">Click or drag-and-drop your resume here</p>
                  <p className="text-xs text-slate-500 mt-1">PDF or DOCX • Max 10 MB</p>
                </div>
              </label>
              {candidateProfile?.resume && (
                <div className="mt-4 pt-3 border-t border-slate-200">
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      setUseExistingResume(true);
                      const resObj = candidateProfile.resume || {};
                      const ext = resObj.extracted_data || {};
                      setExtractedData({
                        rawText: ext.raw_text || candidateProfile.extracted_text || '',
                        resumeUrl: resObj.download_url || candidateProfile.resumeUrl || `/api/resumes/${resObj.id}/download`,
                        resumeFilename: resObj.filename || candidateProfile.resumeFilename || 'Saved Onboarded Resume',
                        wordCount: ext.word_count || 0,
                        textLength: (ext.raw_text || '').length,
                        numPages: ext.num_pages || 1,
                        isExisting: true,
                        resumeId: resObj.id,
                      });
                    }}
                    className="text-xs text-primary-600 hover:text-primary-800 font-semibold"
                  >
                    ← Keep using my existing resume ({candidateProfile.resume.filename})
                  </button>
                </div>
              )}
            </div>
          )}

          {/* Freshly uploaded file preview */}
          {!useExistingResume && file && !isExtracting && extractedData && (
            <div className="bg-slate-50 border border-slate-200 rounded-2xl p-4 space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 bg-emerald-100 text-emerald-700 rounded-xl flex items-center justify-center">
                    <FileCheck className="h-5 w-5" />
                  </div>
                  <div>
                    <p className="text-xs font-bold text-slate-900">{file.name}</p>
                    <p className="text-[11px] text-emerald-700 font-semibold flex items-center gap-1 mt-0.5">
                      <CheckCircle2 className="h-3 w-3" /> Resume uploaded & parsed successfully
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => { setFile(null); setExtractedData(null); setShowRawText(false); }}
                  className="text-xs text-slate-400 hover:text-slate-600 font-semibold"
                >
                  Change File
                </button>
              </div>

              {/* Text stats */}
              <div className="grid grid-cols-3 gap-3">
                {[
                  { label: 'Pages', value: extractedData.numPages },
                  { label: 'Words', value: extractedData.wordCount?.toLocaleString() },
                  { label: 'Characters', value: extractedData.textLength?.toLocaleString() },
                ].map(({ label, value }) => (
                  <div key={label} className="p-3 bg-white border border-slate-200 rounded-xl text-center">
                    <p className="text-[11px] text-slate-400">{label}</p>
                    <p className="text-sm font-extrabold text-slate-900 font-mono">{value ?? '—'}</p>
                  </div>
                ))}
              </div>

              {/* Raw text toggle */}
              {extractedData.rawText && (
                <div className="space-y-2">
                  <button
                    type="button"
                    onClick={() => setShowRawText((v) => !v)}
                    className="w-full py-1.5 px-3 bg-white hover:bg-slate-100 border border-slate-200 rounded-xl text-xs font-semibold text-slate-700 flex items-center justify-center gap-1.5 transition-colors"
                  >
                    <Eye className="h-3.5 w-3.5 text-primary-600" />
                    {showRawText ? 'Hide Extracted Text' : 'Preview Extracted Resume Text'}
                  </button>
                  {showRawText && (
                    <div className="p-3 bg-slate-900 text-slate-200 rounded-xl max-h-56 overflow-y-auto text-[11px] font-mono whitespace-pre-wrap leading-relaxed border border-slate-800">
                      {extractedData.rawText}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </Card>

        {/* ── Step 2: Additional details ── */}
        <Card padding="lg" className="space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <h3 className="text-base font-bold text-slate-900">Step 2 — Application Details</h3>
            <span className="text-xs text-slate-400 font-medium">All fields optional</span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Input
              label="Expected CTC (optional)"
              value={expectedCtc}
              onChange={(e) => setExpectedCtc(e.target.value)}
              placeholder="e.g. 12 LPA"
            />
            <Input
              label="Notice Period (optional)"
              value={noticePeriod}
              onChange={(e) => setNoticePeriod(e.target.value)}
              placeholder="e.g. 15 Days / Immediate"
            />
          </div>
          <Textarea
            label="Cover Letter / Note to Hiring Team (optional)"
            rows={4}
            value={coverLetter}
            onChange={(e) => setCoverLetter(e.target.value)}
            placeholder="Briefly describe why your skills and background match this role…"
          />
        </Card>

        {/* Structured or general submit error */}
        {submitError && (
          <div role="alert" className="p-4 bg-red-50 border border-red-200 rounded-xl text-sm text-red-700 space-y-2">
            <div className="flex items-center gap-3">
              <AlertCircle className="h-5 w-5 shrink-0 text-red-600" aria-hidden="true" />
              <div className="flex-1 font-semibold">{submitError}</div>
            </div>

            {structuredError?.missing_fields && structuredError.missing_fields.length > 0 && (
              <div className="pl-8 pt-1">
                <p className="text-xs font-bold text-red-800 uppercase tracking-wider mb-1">
                  Required Missing Fields:
                </p>
                <ul className="list-disc list-inside text-xs space-y-0.5 text-red-700">
                  {structuredError.missing_fields.map((mf, i) => (
                    <li key={i}>
                      {String(mf)
                        .replace(/_/g, ' ')
                        .replace(/\b\w/g, (c) => c.toUpperCase())}
                    </li>
                  ))}
                </ul>
                <div className="mt-3">
                  <Link to="/candidate/profile">
                    <Button size="xs" variant="primary" className="bg-red-600 hover:bg-red-700 border-none text-white">
                      Go to Profile Editor to Complete
                    </Button>
                  </Link>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Submit bar */}
        <div className="flex items-center justify-between pt-2">
          <Button type="button" variant="secondary" onClick={() => (window.history.length > 1 ? navigate(-1) : navigate('/candidate/jobs'))}>
            Cancel
          </Button>

          <div className="flex items-center gap-3">
            {!profileLoadError && !isEligible ? (
              <Link to="/candidate/profile">
                <Button
                  type="button"
                  variant="secondary"
                  className="bg-amber-100 border-amber-300 text-amber-900 hover:bg-amber-200 font-bold"
                >
                  <AlertTriangle className="h-4 w-4 mr-1.5 text-amber-600" />
                  Complete Profile to Apply ({completionPct}% / 85% Required)
                </Button>
              </Link>
            ) : (
              <Button
                type="submit"
                variant="primary"
                icon={submitting ? RefreshCw : Send}
                loading={submitting}
                disabled={!submissionGate.canSubmit}
                title={!submissionGate.hasKnownEligibility ? submissionGate.blockedReason : undefined}
              >
                {submitting
                  ? 'Submitting Application…'
                  : !submissionGate.hasKnownEligibility
                  ? 'Verify Eligibility to Submit'
                  : 'Submit Application & Resume'}
              </Button>
            )}
          </div>
        </div>
      </form>
    </div>
  );
}
