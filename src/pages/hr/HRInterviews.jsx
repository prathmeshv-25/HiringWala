import { useState, useEffect, useCallback, useRef } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiFetch } from '../../config/api';
import {
  Calendar, Clock, Video, UserCheck, Star, Sparkles, Filter,
  CheckCircle2, XCircle, Plus, RefreshCw, Code2, Users, Building2,
  FileText, Award, AlertCircle, ArrowRight
} from 'lucide-react';
import Header from '../../components/layout/Header';
import Card from '../../components/ui/Card';
import Badge from '../../components/ui/Badge';
import Button from '../../components/ui/Button';
import Modal from '../../components/ui/Modal';
import Input from '../../components/ui/Input';
import Avatar from '../../components/ui/Avatar';
import EmptyState from '../../components/ui/EmptyState';
import { formatDateTime } from '../../utils/helpers';

function toLocalDateTimeInputValue(dateObj) {
  const pad = (n) => String(n).padStart(2, '0');
  return `${dateObj.getFullYear()}-${pad(dateObj.getMonth() + 1)}-${pad(dateObj.getDate())}T${pad(dateObj.getHours())}:${pad(dateObj.getMinutes())}`;
}

export default function HRInterviews() {
  const { firebaseUser, user } = useAuth();
  const [searchParams] = useSearchParams();
  const queryAppId = searchParams.get('applicationId');

  const [jobs, setJobs] = useState([]);
  const [candidates, setCandidates] = useState([]);
  const [selectedJobId, setSelectedJobId] = useState('all');
  const [activeTab, setActiveTab] = useState('all'); // 'all' | 'technical' | 'hr_managerial'
  const [interviews, setInterviews] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [actionSuccess, setActionSuccess] = useState('');

  // Modals
  const [showScheduleModal, setShowScheduleModal] = useState(false);
  const [evaluatingRound, setEvaluatingRound] = useState(null);
  const [scheduleError, setScheduleError] = useState('');
  const [evalError, setEvalError] = useState('');

  // Schedule Form State (localized default: tomorrow 10:00 AM local time)
  const [scheduleAppId, setScheduleAppId] = useState('');
  const [roundType, setRoundType] = useState('technical');
  const [roundName, setRoundName] = useState('Technical Coding & System Assessment');
  const [scheduledAt, setScheduledAt] = useState(() => {
    const d = new Date(Date.now() + 86400000);
    d.setHours(10, 0, 0, 0);
    return toLocalDateTimeInputValue(d);
  });
  const [durationMinutes, setDurationMinutes] = useState('45');
  const [meetingLink, setMeetingLink] = useState('');
  const [interviewerName, setInterviewerName] = useState(user?.name || '');
  const [scheduleNotes, setScheduleNotes] = useState('');
  const [isSubmittingSchedule, setIsSubmittingSchedule] = useState(false);

  // Evaluate Form State
  const [techRating, setTechRating] = useState('85');
  const [commRating, setCommRating] = useState('80');
  const [probRating, setProbRating] = useState('85');
  const [recommendation, setRecommendation] = useState('hire');
  const [evalNotes, setEvalNotes] = useState('');
  const [isSubmittingEval, setIsSubmittingEval] = useState(false);
  const mountedRef = useRef(true);
  const loadSeqRef = useRef(0);
  const successTimerRef = useRef(null);

  // ── Load Requisitions & Candidate Pool ───────────────────────
  const fetchMetadata = useCallback(async () => {
    try {
      const [jobsRes, candsRes] = await Promise.all([
        apiFetch('/api/jobs/my', {}, firebaseUser).catch(() => ({ data: [] })),
        apiFetch('/api/recruiter/candidates', {}, firebaseUser).catch(() => ({ data: [] })),
      ]);

      const loadedJobs = Array.isArray(jobsRes.data) ? jobsRes.data : [];
      setJobs(loadedJobs);

      const loadedCands = Array.isArray(candsRes.data) ? candsRes.data : [];
      setCandidates(loadedCands);
      if (loadedCands.length > 0) {
        if (queryAppId && loadedCands.some((c) => String(c.applicationId || c.id) === String(queryAppId))) {
          setScheduleAppId(String(queryAppId));
        } else if (!scheduleAppId) {
          setScheduleAppId(loadedCands[0].applicationId || loadedCands[0].id);
        }
      }
    } catch (_) {}
  }, [firebaseUser, scheduleAppId, queryAppId]);

  useEffect(() => {
    fetchMetadata();
  }, [fetchMetadata]);

  // ── Load Interviews ─────────────────────────────────────────
  const loadInterviews = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError('');

    try {
      const endpoint = selectedJobId && selectedJobId !== 'all'
        ? `/api/interviews/job/${selectedJobId}`
        : '/api/interviews';

      const result = await apiFetch(endpoint, {}, firebaseUser);
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      if (result && result.success && Array.isArray(result.data)) {
        setInterviews(result.data);
      } else {
        setInterviews([]);
      }
    } catch (err) {
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setError(err.message || 'Failed to load interviews.');
    } finally {
      if (mountedRef.current && seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [selectedJobId, firebaseUser]);

  useEffect(() => {
    mountedRef.current = true;
    loadInterviews();
    return () => {
      mountedRef.current = false;
      if (successTimerRef.current) clearTimeout(successTimerRef.current);
    };
  }, [loadInterviews]);

  // ── Handle Schedule Submission ──────────────────────────────
  const handleScheduleSubmit = async (e) => {
    e.preventDefault();
    setScheduleError('');

    if (!scheduleAppId || !scheduledAt) {
      setScheduleError('Please choose a candidate and interview date/time.');
      return;
    }

    const parsedDate = new Date(scheduledAt);
    if (Number.isNaN(parsedDate.getTime()) || parsedDate.getTime() < Date.now() - 60000) {
      setScheduleError('Interview date & time must be scheduled in the future.');
      return;
    }

    const durNum = parseInt(durationMinutes, 10);
    if (!Number.isFinite(durNum) || durNum < 15 || durNum > 240) {
      setScheduleError('Interview duration must be between 15 and 240 minutes.');
      return;
    }

    const linkTrimmed = (meetingLink || '').trim();
    if (!/^https?:\/\/\S+/i.test(linkTrimmed)) {
      setScheduleError('Please enter a valid video meeting URL starting with https:// or http://.');
      return;
    }

    setIsSubmittingSchedule(true);
    try {
      await apiFetch(
        '/api/interviews/schedule',
        {
          method: 'POST',
          body: JSON.stringify({
            applicationId: scheduleAppId,
            roundType,
            roundName: roundName || (roundType === 'hr_managerial' ? 'HR Culture & Fit Round' : 'Technical System Round'),
            scheduledAt: parsedDate.toISOString(),
            durationMinutes: parseInt(durationMinutes, 10) || 45,
            meetingLink: linkTrimmed,
            interviewerName: interviewerName || user?.name || 'Recruiter Lead',
            notes: scheduleNotes,
          }),
        },
        firebaseUser
      );

      await loadInterviews();
      setShowScheduleModal(false);
      setActionSuccess('Interview round scheduled and candidate notified successfully!');
      if (successTimerRef.current) clearTimeout(successTimerRef.current);
      successTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setActionSuccess('');
      }, 4000);
    } catch (err) {
      setScheduleError(err.message || 'Failed to schedule interview. Please check your inputs.');
    } finally {
      setIsSubmittingSchedule(false);
    }
  };

  // ── Handle Interview Evaluation ────────────────────────────
  const handleEvaluationSubmit = async (e) => {
    e.preventDefault();
    const interviewId = evaluatingRound?.id || evaluatingRound?.interview_id;
    if (!interviewId) return;

    const t = parseFloat(techRating);
    const c = parseFloat(commRating);
    const p = parseFloat(probRating);
    if ([t, c, p].some((n) => Number.isNaN(n) || n < 0 || n > 100)) {
      setEvalError('Scores must be numeric values between 0 and 100.');
      return;
    }
    const overall = roundVal((t + c + p) / 3, 1);

    setIsSubmittingEval(true);
    setEvalError('');
    try {
      await apiFetch(
        `/api/interviews/${interviewId}/evaluate`,
        {
          method: 'POST',
          body: JSON.stringify({
            technicalScore: t,
            communicationScore: c,
            problemSolvingScore: p,
            overallScore: overall,
            recommendation,
            feedback: evalNotes || 'Candidate demonstrated solid problem-solving competence.',
          }),
        },
        firebaseUser
      );

      await loadInterviews();
      setEvaluatingRound(null);
      setActionSuccess('Interview evaluation recorded and candidate score updated!');
      if (successTimerRef.current) clearTimeout(successTimerRef.current);
      successTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setActionSuccess('');
      }, 4000);
    } catch (err) {
      setEvalError(err.message || 'Failed to submit evaluation. Please try again.');
    } finally {
      setIsSubmittingEval(false);
    }
  };

  function roundVal(num, decimals) {
    return Number(Math.round(num + 'e' + decimals) + 'e-' + decimals);
  }

  // Filtered rounds by tab
  const filteredInterviews = interviews.filter((item) => {
    if (activeTab === 'technical') return item.round_type === 'technical';
    if (activeTab === 'hr_managerial') return item.round_type === 'hr_managerial';
    return true;
  });

  return (
    <div className="space-y-6">
      <Header
        title="Interview Scheduling & Evaluation Workspace"
        subtitle="Schedule Technical & HR / Managerial Rounds, input evaluation scores, provide feedback, and advance applicants"
        showSearch={false}
      />

      {/* Success Notification Banner */}
      {actionSuccess && (
        <div role="status" aria-live="polite" className="flex items-center gap-2 p-3.5 bg-emerald-50 border border-emerald-200 rounded-2xl text-emerald-800 text-xs font-semibold animate-fadeIn">
          <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" aria-hidden="true" />
          <span>{actionSuccess}</span>
        </div>
      )}

      {/* Action Bar: Job Filter, Tab Switcher, Schedule CTA */}
      <div className="flex flex-col lg:flex-row items-stretch lg:items-center justify-between gap-4 bg-white p-4 rounded-2xl border border-slate-200 shadow-xs">
        <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3 w-full lg:w-auto min-w-0">
          <select
            aria-label="Filter interviews by job requisition"
            value={selectedJobId}
            onChange={(e) => setSelectedJobId(e.target.value)}
            className="px-3 py-2 text-xs bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none"
          >
            <option value="all">All Jobs ({jobs.length})</option>
            {jobs.map((j) => (
              <option key={j.id} value={j.id}>
                {j.title}
              </option>
            ))}
          </select>

          <div
            role="tablist"
            aria-label="Filter interviews by round category"
            className="flex overflow-x-auto max-w-full bg-slate-100 p-1 rounded-xl border border-slate-200"
          >
            {[
              { id: 'all', label: 'All Rounds' },
              { id: 'technical', label: 'Technical' },
              { id: 'hr_managerial', label: 'HR / Managerial' },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={activeTab === tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all whitespace-nowrap shrink-0 cursor-pointer ${
                  activeTab === tab.id
                    ? 'bg-white text-slate-900 shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        <Button
          variant="primary"
          icon={Plus}
          onClick={() => {
            setScheduleError('');
            setShowScheduleModal(true);
          }}
          disabled={candidates.length === 0}
        >
          Schedule Interview Round
        </Button>
      </div>

      {/* Loading state */}
      {loading && (
        <div className="flex flex-col items-center justify-center py-20 bg-white rounded-2xl border border-slate-200">
          <RefreshCw className="h-8 w-8 text-primary-500 animate-spin mb-3" />
          <p className="text-sm font-semibold text-slate-700">Loading interview schedules…</p>
        </div>
      )}

      {/* Error state */}
      {!loading && error && (
        <div role="alert" className="p-8 bg-red-50 border border-red-200 rounded-2xl text-center space-y-3 max-w-md mx-auto my-6">
          <AlertCircle className="h-8 w-8 text-red-500 mx-auto" aria-hidden="true" />
          <h3 className="font-bold text-red-900 text-sm">Error Loading Interviews</h3>
          <p className="text-xs text-red-700">{error}</p>
          <Button type="button" size="sm" variant="outline" icon={RefreshCw} onClick={loadInterviews}>
            Try Again
          </Button>
        </div>
      )}

      {/* Data List or Empty State */}
      {!loading && !error && (
        filteredInterviews.length === 0 ? (
          (selectedJobId !== 'all' || activeTab !== 'all') ? (
            <EmptyState
              icon={Calendar}
              title="No interviews match these filters"
              description="Reset the job or round-category filters to view all scheduled interview rounds."
              actionLabel="Reset Filters"
              onAction={() => {
                setSelectedJobId('all');
                setActiveTab('all');
              }}
            />
          ) : (
            <EmptyState
              icon={Calendar}
              title="No interview rounds found"
              description={
                candidates.length === 0
                  ? "No candidates have applied yet. Once candidates submit applications, you can schedule technical and HR interview rounds."
                  : "No interviews scheduled yet. Click 'Schedule Interview Round' below to set up the first round."
              }
              action={
                candidates.length > 0 ? (
                  <Button type="button" variant="primary" icon={Plus} onClick={() => { setScheduleError(''); setShowScheduleModal(true); }}>
                    Schedule Interview Round
                  </Button>
                ) : undefined
              }
            />
          )
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {filteredInterviews.map((iv) => {
              const interviewId = iv.id || iv.interview_id;
              const isCompleted = iv.status === 'completed' || iv.interview_status === 'completed';
              const dateStr = iv.scheduled_at
                ? formatDateTime(iv.scheduled_at)
                : 'Pending';

              return (
                <Card key={interviewId} padding="md" className="space-y-4 border border-slate-200">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <Avatar name={iv.candidate_name || 'Candidate'} size="md" />
                      <div>
                        <h4 className="font-bold text-slate-900 text-sm">{iv.candidate_name || 'Candidate'}</h4>
                        <p className="text-xs text-primary-700 font-semibold">{iv.job_title || 'Role'}</p>
                        <p className="text-[11px] text-slate-400">{iv.candidate_email}</p>
                      </div>
                    </div>
                    <Badge variant={isCompleted ? 'success' : 'indigo'} size="sm">
                      {isCompleted ? 'COMPLETED' : 'SCHEDULED'}
                    </Badge>
                  </div>

                  <div className="p-3 bg-slate-50 rounded-xl space-y-2 text-xs">
                    <div className="flex items-center justify-between font-semibold text-slate-800">
                      <span className="flex items-center gap-1.5">
                        {iv.round_type === 'hr_managerial' ? <Users className="h-3.5 w-3.5 text-purple-600" /> : <Code2 className="h-3.5 w-3.5 text-indigo-600" />}
                        {iv.round_name}
                      </span>
                      <span className="text-slate-400 text-[11px]">{iv.duration_minutes || 45} mins</span>
                    </div>

                    <div className="flex items-center gap-4 text-slate-500 text-[11px]">
                      <span className="flex items-center gap-1"><Clock className="h-3 w-3" /> {dateStr}</span>
                      <span className="flex items-center gap-1"><UserCheck className="h-3 w-3" /> {iv.interviewer_name || 'Interviewer'}</span>
                    </div>

                    {iv.meeting_link && (
                      <div className="pt-1">
                        <a
                          href={iv.meeting_link}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1.5 text-primary-600 hover:text-primary-700 font-bold underline text-[11px]"
                        >
                          <Video className="h-3.5 w-3.5" /> Join Meeting Link
                        </a>
                      </div>
                    )}
                  </div>

                  {/* Actions: Evaluate or Show Score */}
                  <div className="flex items-center justify-between pt-2 border-t border-slate-100">
                    <div>
                      {isCompleted && (
                        <span className="text-xs font-bold text-emerald-700 flex items-center gap-1">
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" /> Evaluation Recorded
                        </span>
                      )}
                    </div>
                    <div>
                      {!isCompleted ? (
                        <Button
                          size="xs"
                          variant="primary"
                          icon={Star}
                          onClick={() => {
                            setEvalError('');
                            setEvaluatingRound(iv);
                          }}
                        >
                          Evaluate Round
                        </Button>
                      ) : (
                        <Button
                          size="xs"
                          variant="outline"
                          icon={Star}
                          onClick={() => {
                            setEvalError('');
                            setEvaluatingRound(iv);
                          }}
                        >
                          Update Score
                        </Button>
                      )}
                    </div>
                  </div>
                </Card>
              );
            })}
          </div>
        )
      )}

      {/* ── Modal: Schedule Interview ── */}
      {showScheduleModal && (
        <Modal
          isOpen={showScheduleModal}
          onClose={() => {
            if (!isSubmittingSchedule) {
              setShowScheduleModal(false);
              setScheduleError('');
            }
          }}
          loading={isSubmittingSchedule}
          title="Schedule Live Interview Round"
          size="md"
        >
          <form onSubmit={handleScheduleSubmit} className="space-y-4 text-xs">
            {scheduleError && (
              <div role="alert" className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-medium">
                {scheduleError}
              </div>
            )}

            <div>
              <label htmlFor="interview-candidate-select" className="block font-semibold text-slate-700 mb-1">
                Select Candidate / Application *
              </label>
              <select
                id="interview-candidate-select"
                value={scheduleAppId}
                onChange={(e) => setScheduleAppId(e.target.value)}
                className="w-full p-2.5 bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none"
                required
              >
                {candidates.map((c) => (
                  <option key={c.applicationId} value={c.applicationId}>
                    {c.name} — {c.jobTitle} ({c.email})
                  </option>
                ))}
              </select>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div>
                <label htmlFor="interview-round-type" className="block font-semibold text-slate-700 mb-1">
                  Round Category *
                </label>
                <select
                  id="interview-round-type"
                  value={roundType}
                  onChange={(e) => {
                    const val = e.target.value;
                    setRoundType(val);
                    setRoundName(val === 'hr_managerial' ? 'HR Culture & Salary Fit Round' : 'Technical Coding & System Assessment');
                  }}
                  className="w-full p-2.5 bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none"
                >
                  <option value="technical">Technical Round</option>
                  <option value="hr_managerial">HR / Managerial Round</option>
                </select>
              </div>

              <div>
                <label htmlFor="interview-scheduled-at" className="block font-semibold text-slate-700 mb-1">
                  Date & Time (Local) *
                </label>
                <input
                  id="interview-scheduled-at"
                  type="datetime-local"
                  min={toLocalDateTimeInputValue(new Date())}
                  value={scheduledAt}
                  onChange={(e) => setScheduledAt(e.target.value)}
                  className="w-full p-2 bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none text-xs"
                  required
                />
              </div>

              <div>
                <label htmlFor="interview-duration" className="block font-semibold text-slate-700 mb-1">
                  Duration *
                </label>
                <select
                  id="interview-duration"
                  value={durationMinutes}
                  onChange={(e) => setDurationMinutes(e.target.value)}
                  className="w-full p-2.5 bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none"
                >
                  <option value="30">30 mins</option>
                  <option value="45">45 mins</option>
                  <option value="60">60 mins</option>
                  <option value="90">90 mins</option>
                </select>
              </div>
            </div>

            <Input
              label="Round Name"
              value={roundName}
              onChange={(e) => setRoundName(e.target.value)}
              placeholder="e.g. Technical System & Coding Assessment"
              required
            />

            <Input
              label="Meeting Link"
              type="url"
              value={meetingLink}
              onChange={(e) => setMeetingLink(e.target.value)}
              placeholder="https://meet.google.com/..."
              required
            />

            <Input
              label="Interviewer Name"
              value={interviewerName}
              onChange={(e) => setInterviewerName(e.target.value)}
              placeholder="e.g. Sarah Jenkins (Engineering Lead)"
              required
            />

            <div>
              <label htmlFor="interview-schedule-notes" className="block font-semibold text-slate-700 mb-1">
                Preparation Notes / Focus Areas
              </label>
              <textarea
                id="interview-schedule-notes"
                rows={3}
                value={scheduleNotes}
                onChange={(e) => setScheduleNotes(e.target.value)}
                placeholder="Candidate should be prepared with system architecture diagrams and live code editor…"
                className="w-full p-2.5 bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none resize-none"
              />
            </div>

            <div className="flex gap-2 justify-end pt-3 border-t border-slate-100">
              <Button type="button" variant="outline" size="sm" onClick={() => setShowScheduleModal(false)} disabled={isSubmittingSchedule}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" size="sm" loading={isSubmittingSchedule}>
                {isSubmittingSchedule ? 'Scheduling…' : 'Schedule Round & Notify'}
              </Button>
            </div>
          </form>
        </Modal>
      )}

      {/* ── Modal: Evaluate Interview ── */}
      {evaluatingRound && (
        <Modal
          isOpen={!!evaluatingRound}
          onClose={() => {
            if (!isSubmittingEval) {
              setEvaluatingRound(null);
              setEvalError('');
            }
          }}
          loading={isSubmittingEval}
          title={`Evaluate Interview — ${evaluatingRound.candidate_name || 'Candidate'}`}
          size="md"
        >
          <form onSubmit={handleEvaluationSubmit} className="space-y-4 text-xs">
            <div className="p-3 bg-slate-50 rounded-xl border border-slate-200">
              <p className="font-bold text-slate-900">{evaluatingRound.round_name}</p>
              <p className="text-slate-500 text-[11px]">{evaluatingRound.job_title} • Interviewer: {evaluatingRound.interviewer_name}</p>
            </div>

            {evalError && (
              <div role="alert" className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-medium">
                {evalError}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div>
                <label htmlFor="eval-tech-rating" className="block font-semibold text-slate-700 mb-1">Technical (0-100) *</label>
                <input
                  id="eval-tech-rating"
                  type="number"
                  min="0"
                  max="100"
                  value={techRating}
                  onChange={(e) => setTechRating(e.target.value)}
                  className="w-full p-2 bg-white border border-slate-200 rounded-xl font-mono text-center font-bold"
                  required
                />
              </div>

              <div>
                <label htmlFor="eval-comm-rating" className="block font-semibold text-slate-700 mb-1">Communication (0-100) *</label>
                <input
                  id="eval-comm-rating"
                  type="number"
                  min="0"
                  max="100"
                  value={commRating}
                  onChange={(e) => setCommRating(e.target.value)}
                  className="w-full p-2 bg-white border border-slate-200 rounded-xl font-mono text-center font-bold"
                  required
                />
              </div>

              <div>
                <label htmlFor="eval-prob-rating" className="block font-semibold text-slate-700 mb-1">Problem Solving (0-100) *</label>
                <input
                  id="eval-prob-rating"
                  type="number"
                  min="0"
                  max="100"
                  value={probRating}
                  onChange={(e) => setProbRating(e.target.value)}
                  className="w-full p-2 bg-white border border-slate-200 rounded-xl font-mono text-center font-bold"
                  required
                />
              </div>
            </div>

            <div>
              <label htmlFor="eval-recommendation" className="block font-semibold text-slate-700 mb-1">Recommendation</label>
              <select
                id="eval-recommendation"
                value={recommendation}
                onChange={(e) => setRecommendation(e.target.value)}
                className="w-full p-2.5 bg-white border border-slate-200 rounded-xl"
              >
                <option value="strong_hire">Strong Hire</option>
                <option value="hire">Hire</option>
                <option value="hold">Hold / Under Consideration</option>
                <option value="reject">Reject</option>
              </select>
            </div>

            <div>
              <label htmlFor="eval-notes" className="block font-semibold text-slate-700 mb-1">Evaluator Notes & Feedback</label>
              <textarea
                id="eval-notes"
                rows={3}
                value={evalNotes}
                onChange={(e) => setEvalNotes(e.target.value)}
                placeholder="Candidate exhibited high proficiency with React state management and PostgreSQL query indexing…"
                className="w-full p-2.5 bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none resize-none"
              />
            </div>

            <div className="flex gap-2 justify-end pt-3 border-t border-slate-100">
              <Button type="button" variant="outline" size="sm" onClick={() => setEvaluatingRound(null)} disabled={isSubmittingEval}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" size="sm" loading={isSubmittingEval}>
                {isSubmittingEval ? 'Submitting…' : 'Submit Evaluation & Update Application'}
              </Button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
