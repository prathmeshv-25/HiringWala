import { useState, useEffect, useCallback, useRef } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiFetch } from '../../config/api';
import {
  Trophy, Award, Sparkles, ShieldCheck, CheckCircle2, XCircle, Clock,
  BrainCircuit, Users, Filter, ChevronRight, Check, AlertTriangle, AlertCircle, FileText,
  UserCheck, RefreshCw, Send, Star, UserX, Building2, ChevronDown, ChevronUp, Info, X
} from 'lucide-react';
import Header from '../../components/layout/Header';
import Card from '../../components/ui/Card';
import Badge from '../../components/ui/Badge';
import Button from '../../components/ui/Button';
import Modal from '../../components/ui/Modal';
import Input from '../../components/ui/Input';
import Avatar from '../../components/ui/Avatar';
import { assignDenseRanks, getRankBadgeStyle, formatScore } from '../../utils/ranking';
import CandidateDetailsSection from '../../components/rankings/CandidateDetailsSection';

export default function HRRankings() {
  const { firebaseUser, user } = useAuth();
  const [searchParams] = useSearchParams();
  const queryJobId = searchParams.get('jobId');

  const [companyJobs, setCompanyJobs]     = useState([]);
  const [selectedJobId, setSelectedJobId] = useState('');
  const [stageFilter, setStageFilter]     = useState('all'); // 'all' | 'pre_interview' | 'post_interview'
  const [leaderboard, setLeaderboard]     = useState([]);
  const [loading, setLoading]             = useState(false);
  const [jobsLoading, setJobsLoading]     = useState(true);
  const [leaderboardError, setLeaderboardError] = useState('');
  const [expandedCardIds, setExpandedCardIds] = useState(new Set());
  const mountedRef                        = useRef(true);
  const loadSeqRef                        = useRef(0);
  const successTimerRef                   = useRef(null);

  const toggleCardExpanded = (appId) => {
    setExpandedCardIds((prev) => {
      const next = new Set(prev);
      if (next.has(appId)) {
        next.delete(appId);
      } else {
        next.add(appId);
      }
      return next;
    });
  };

  // Modal states
  const [evaluatingApp, setEvaluatingApp] = useState(null); // Application object being interviewed
  const [techRating, setTechRating]       = useState('85');
  const [commRating, setCommRating]       = useState('80');
  const [probRating, setProbRating]       = useState('88');
  const [evalNotes, setEvalNotes]         = useState('');
  const [isSubmittingEval, setIsSubmittingEval] = useState(false);
  const [evalError, setEvalError]         = useState('');

  // Decision Modal
  const [decisionApp, setDecisionApp]     = useState(null);
  const [decisionType, setDecisionType]   = useState('hired'); // 'shortlisted' | 'hired' | 'rejected'
  const [decisionNotes, setDecisionNotes] = useState('');
  const [isSavingDecision, setIsSavingDecision] = useState(false);
  const [decisionError, setDecisionError] = useState('');
  const [actionSuccess, setActionSuccess] = useState('');

  // ── Load Company-Specific Jobs ───────────────────────────
  useEffect(() => {
    let isMounted = true;
    async function fetchOrgJobs() {
      setJobsLoading(true);
      try {
        let res = await apiFetch('/api/jobs/my', {}, firebaseUser).catch(() => null);
        if (!res || !res.success || !Array.isArray(res.data) || res.data.length === 0) {
          res = await apiFetch('/api/jobs', {}, firebaseUser).catch(() => null);
        }

        if (isMounted && res && res.success && Array.isArray(res.data)) {
          const fetchedJobs = res.data.map(j => ({
            id: String(j.id),
            title: j.title,
            company: j.company || j.company_name || user?.companyName || user?.company_name || 'Your Company',
            company_name: j.company_name || j.company || user?.companyName || user?.company_name || 'Your Company',
            department: j.department || 'Engineering',
            applicantsCount: j.applicants_count || j.applicantsCount || 0,
          }));
          setCompanyJobs(fetchedJobs);
          if (fetchedJobs.length > 0) {
            setSelectedJobId(prev => {
              if (queryJobId && fetchedJobs.some(fj => fj.id === queryJobId)) {
                return queryJobId;
              }
              const stillExists = fetchedJobs.some(fj => fj.id === prev);
              return stillExists ? prev : fetchedJobs[0].id;
            });
          } else {
            setSelectedJobId('');
          }
          setJobsLoading(false);
          return;
        }
      } catch (err) {
        console.warn('Backend jobs fetch notice:', err.message);
      }

      if (isMounted) {
        setCompanyJobs([]);
        setSelectedJobId('');
        setJobsLoading(false);
      }
    }

    fetchOrgJobs();
    return () => { isMounted = false; };
  }, [firebaseUser, user, queryJobId]);

  useEffect(() => {
    if (queryJobId && companyJobs.some(j => j.id === queryJobId)) {
      setSelectedJobId(queryJobId);
    }
  }, [queryJobId, companyJobs]);

  // ── Load rankings ─────────────────────────────────────────
  const loadLeaderboard = useCallback(async () => {
    if (!selectedJobId) {
      setLeaderboard([]);
      setLeaderboardError('');
      return;
    }
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setLeaderboardError('');

    try {
      const result = await apiFetch(`/api/rankings/job/${selectedJobId}?stage=${stageFilter}`, {}, firebaseUser);
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      const list = result?.leaderboard || result?.data;
      if (Array.isArray(list)) {
        const ranked = assignDenseRanks(list, { stage: stageFilter });
        setLeaderboard(ranked);
      } else {
        setLeaderboard([]);
      }
    } catch (err) {
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setLeaderboard([]);
      setLeaderboardError(err.message || 'Failed to load candidate rankings for this requisition.');
    } finally {
      if (mountedRef.current && seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [selectedJobId, stageFilter, firebaseUser]);

  useEffect(() => {
    mountedRef.current = true;
    loadLeaderboard();
    return () => {
      mountedRef.current = false;
      if (successTimerRef.current) clearTimeout(successTimerRef.current);
    };
  }, [loadLeaderboard]);

  // ── Handle Interview Evaluation Submit ──────────────────────
  const handleSaveEvaluation = async (e) => {
    e.preventDefault();
    if (!evaluatingApp) return;
    const t = parseFloat(techRating);
    const c = parseFloat(commRating);
    const p = parseFloat(probRating);
    if ([t, c, p].some((n) => Number.isNaN(n) || n < 0 || n > 100)) {
      setEvalError('Ratings must be numeric values between 0 and 100.');
      return;
    }

    setIsSubmittingEval(true);
    setEvalError('');
    try {
      await apiFetch('/api/rankings/evaluate', {
        method: 'POST',
        body: JSON.stringify({
          applicationId: evaluatingApp.id,
          technicalRating: t,
          communicationRating: c,
          problemSolvingRating: p,
          notes: evalNotes,
        }),
      }, firebaseUser);

      await loadLeaderboard();
      setEvaluatingApp(null);
      setEvalNotes('');
      setActionSuccess('Interview evaluation recorded and composite ranking updated.');
      if (successTimerRef.current) clearTimeout(successTimerRef.current);
      successTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setActionSuccess('');
      }, 4000);
    } catch (err) {
      setEvalError(err.message || 'Unable to save interview evaluation. Please verify permissions and try again.');
    } finally {
      setIsSubmittingEval(false);
    }
  };

  // ── Handle HR explicit decision submit ──────────────────────
  const handleSaveDecision = async () => {
    if (!decisionApp) return;
    setIsSavingDecision(true);
    setDecisionError('');

    try {
      await apiFetch(`/api/rankings/decision/${decisionApp.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          decision: decisionType,
          notes: decisionNotes,
        }),
      }, firebaseUser);

      await loadLeaderboard();
      const label = decisionType.replace('_', ' ');
      setDecisionApp(null);
      setDecisionNotes('');
      setActionSuccess(`Decision saved: Candidate marked as ${label}.`);
      if (successTimerRef.current) clearTimeout(successTimerRef.current);
      successTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setActionSuccess('');
      }, 4000);
    } catch (err) {
      setDecisionError(err.message || 'Failed to save HR decision. Please try again.');
    } finally {
      setIsSavingDecision(false);
    }
  };


  return (
    <div className="space-y-6">
      <Header
        title="Candidate Ranking & Shortlisting Leaderboard"
        subtitle="Weighted Multi-Stage Ranking: Skill Match, Resume Score, Interview Evaluation"
        showSearch={false}
      />

      {actionSuccess && (
        <div role="status" className="flex items-center gap-2 p-3.5 bg-emerald-50 border border-emerald-200 rounded-2xl text-emerald-800 text-xs font-semibold animate-fade-in">
          <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
          <span>{actionSuccess}</span>
        </div>
      )}

      {/* ── MANDATORY HUMAN RECRUITER DECISION POLICY BANNER ── */}
      <div className="bg-gradient-to-r from-slate-900 via-indigo-950 to-slate-900 border border-indigo-500/30 rounded-2xl p-5 text-white shadow-xl flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="flex items-start gap-3.5">
          <div className="w-10 h-10 rounded-xl bg-indigo-500/20 text-indigo-300 flex items-center justify-center shrink-0 border border-indigo-500/40 mt-0.5">
            <ShieldCheck className="w-5 h-5" />
          </div>
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="font-bold text-sm text-white">Human Recruiter Approval Policy Active</h3>
              <span className="text-[10px] uppercase font-mono px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/30">
                Human-in-the-Loop
              </span>
            </div>
            <p className="text-xs text-slate-300 max-w-2xl leading-relaxed">
              The system computes composite rankings to assist HR. <strong className="text-white font-semibold">The platform does NOT automatically hire candidates.</strong> Recruiter review and explicit approval is required for shortlisting and hiring decisions.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 bg-slate-950/60 px-3 py-2 rounded-xl border border-slate-800 shrink-0 text-xs font-mono">
          <span className="text-slate-400">Formula:</span>
          <span className="text-amber-400 font-bold">40% Skill</span> +
          <span className="text-cyan-400 font-bold">30% Resume</span> +
          <span className="text-purple-400 font-bold">30% Interview</span>
        </div>
      </div>

      {/* Controls Bar: Select Job & Filter Stages */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 bg-white p-4 rounded-2xl border border-slate-200 shadow-xs">
        {/* Job selector */}
        <div className="flex items-center gap-3 w-full md:w-auto">
          <Users className="w-5 h-5 text-primary-600 shrink-0" aria-hidden="true" />
          <div className="flex-1 min-w-[220px]">
            <label htmlFor="rankings-job-select" className="block text-[11px] font-bold text-slate-500 uppercase mb-0.5">
              Select Job Position
            </label>
            <select
              id="rankings-job-select"
              value={selectedJobId}
              onChange={(e) => setSelectedJobId(e.target.value)}
              disabled={jobsLoading || companyJobs.length === 0}
              className="w-full text-xs font-bold bg-slate-50 border border-slate-200 rounded-xl p-2 focus:outline-none focus:ring-2 focus:ring-primary-500 disabled:opacity-60"
            >
              {companyJobs.length === 0 ? (
                <option value="">{jobsLoading ? 'Loading jobs…' : 'No jobs available'}</option>
              ) : (
                companyJobs.map((j) => (
                  <option key={j.id} value={j.id}>
                    {j.title} ({j.company || 'Hiring Company'})
                  </option>
                ))
              )}
            </select>
          </div>
        </div>

        {/* Stage Tabs */}
        <div
          role="tablist"
          aria-label="Ranking stage filter"
          className="bg-slate-100 p-1 rounded-xl flex overflow-x-auto max-w-full text-xs font-semibold text-slate-600 w-full md:w-auto"
        >
          {[
            { key: 'all', label: 'All Candidates' },
            { key: 'pre_interview', label: '1. Pre-Interview Shortlist' },
            { key: 'post_interview', label: '2. Post-Interview Final Rank' },
          ].map((tab) => (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={stageFilter === tab.key}
              onClick={() => setStageFilter(tab.key)}
              className={`px-3 py-1.5 rounded-lg transition-all text-xs whitespace-nowrap shrink-0 cursor-pointer ${
                stageFilter === tab.key
                  ? 'bg-white text-slate-900 shadow-xs font-bold'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* Leaderboard Table / Cards */}
      {loading ? (
        <div className="flex items-center justify-center h-48">
          <RefreshCw className="h-6 w-6 animate-spin text-primary-500 mr-3" />
          <span className="text-sm text-slate-500">Calculating Candidate Leaderboard & Composite Weights…</span>
        </div>
      ) : leaderboardError ? (
        <Card padding="lg" className="text-center py-10 space-y-3 border-red-200 bg-red-50">
          <AlertCircle className="w-9 h-9 text-red-500 mx-auto" aria-hidden="true" />
          <h3 className="text-base font-bold text-red-900">Unable to load candidate rankings</h3>
          <p role="alert" className="text-xs text-red-700 max-w-md mx-auto">{leaderboardError}</p>
          <div className="pt-1">
            <Button type="button" variant="outline" size="sm" icon={RefreshCw} onClick={loadLeaderboard}>
              Retry Rankings
            </Button>
          </div>
        </Card>
      ) : leaderboard.length === 0 ? (
        <Card padding="lg" className="text-center py-12 space-y-3">
          <Trophy className="w-10 h-10 text-slate-300 mx-auto" aria-hidden="true" />
          <h3 className="text-base font-bold text-slate-800">
            {companyJobs.length === 0
              ? 'No job postings found'
              : stageFilter !== 'all'
              ? 'No candidates in this ranking stage'
              : 'No candidate rankings yet for this job'}
          </h3>
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            {companyJobs.length === 0
              ? 'Create a job posting to start receiving applications and calculating candidate rankings.'
              : stageFilter !== 'all'
              ? 'No candidates matched this stage filter. Switch back to All Candidates to view the full pipeline.'
              : 'Candidates will appear in the leaderboard as soon as applications or resumes are screened.'}
          </p>
          {companyJobs.length === 0 ? (
            <div className="pt-2">
              <Link to="/hr/jobs/create">
                <Button variant="primary" size="sm">Create Job Posting</Button>
              </Link>
            </div>
          ) : stageFilter !== 'all' ? (
            <div className="pt-2">
              <Button type="button" variant="secondary" size="sm" onClick={() => setStageFilter('all')}>
                Show All Candidates
              </Button>
            </div>
          ) : null}
        </Card>
      ) : (
        <div className="space-y-4">
          {leaderboard.map((app) => (
            <Card
              key={app.id}
              padding="lg"
              className={`transition-all border ${
                app.rank === 1
                  ? 'border-amber-300/80 bg-gradient-to-r from-amber-50/20 via-white to-white'
                  : 'border-slate-200 hover:border-slate-300'
              }`}
            >
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-center">

                {/* Left: Rank + Avatar + Candidate Details */}
                <div className="lg:col-span-5 flex items-start gap-3.5 min-w-0">
                  {/* Rank Badge */}
                  <div className={`w-11 h-11 rounded-2xl flex flex-col items-center justify-center text-xs shrink-0 ${getRankBadgeStyle(app.rank)}`}>
                    <span className="text-[9px] uppercase font-bold opacity-70">Rank</span>
                    <span className="text-base leading-none font-bold">
                      {app.rank ? `#${app.rank}` : '—'}
                    </span>
                  </div>

                  <Avatar name={app.candidate_name} size="md" />

                  <div className="space-y-1 min-w-0 flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <Link
                        to={`/hr/candidates/${app.id}`}
                        className="font-bold text-slate-900 hover:text-primary-700 text-base transition-colors"
                      >
                        {app.candidate_name}
                      </Link>
                      <Badge variant={app.recommendation_badge} size="sm">
                        {app.ai_recommendation}
                      </Badge>
                    </div>

                    <p className="text-xs text-slate-500 flex items-center gap-2">
                      <span>{app.candidate_college || 'Graduate Candidate'}</span>
                      <span>•</span>
                      <span>~{app.candidate_exp || 0} Yrs Exp</span>
                    </p>

                    <div className="flex items-center gap-2 pt-1 flex-wrap">
                      <span className="text-[11px] font-mono text-slate-400">Status: </span>
                      <span className={`text-[11px] font-bold uppercase px-2 py-0.5 rounded ${
                        app.hr_decision === 'hired'
                          ? 'bg-emerald-100 text-emerald-800'
                          : app.hr_decision === 'shortlisted'
                          ? 'bg-teal-100 text-teal-800'
                          : app.hr_decision === 'rejected'
                          ? 'bg-red-100 text-red-800'
                          : 'bg-slate-100 text-slate-600'
                      }`}>
                        {app.hr_decision || app.status}
                      </span>

                      {app.ranking_stage === 'post_interview' ? (
                        <span className="text-[11px] px-2 py-0.5 rounded bg-purple-100 text-purple-700 font-semibold">
                          Post-Interview Evaluated
                        </span>
                      ) : (
                        <span className="text-[11px] px-2 py-0.5 rounded bg-cyan-100 text-cyan-700 font-semibold">
                          Pre-Interview Screening
                        </span>
                      )}
                    </div>
                  </div>
                </div>

                {/* Center: 3 Score Weight Components */}
                <div className="lg:col-span-4 grid grid-cols-3 gap-2 sm:gap-3 bg-slate-50 p-3 sm:p-3.5 rounded-2xl border border-slate-100 text-center min-w-0">
                  {/* 1. Skill Match */}
                  <div className="min-w-0">
                    <div className="text-[10px] font-bold text-amber-700 uppercase tracking-wider truncate">Skill</div>
                    <div className="text-base font-extrabold text-slate-900 font-mono mt-0.5 truncate">
                      {app.skill_match_score !== null && app.skill_match_score !== undefined
                        ? `${Number(app.skill_match_score).toFixed(1)}%`
                        : '—'}
                    </div>
                    <div className="w-full bg-slate-200 h-1.5 rounded-full mt-1 overflow-hidden">
                      <div className="bg-amber-500 h-full" style={{ width: `${Math.min(100, app.skill_match_score || 0)}%` }} />
                    </div>
                  </div>

                  {/* 2. Resume Score */}
                  <div className="min-w-0">
                    <div className="text-[10px] font-bold text-cyan-700 uppercase tracking-wider truncate">Resume</div>
                    <div className="text-base font-extrabold text-slate-900 font-mono mt-0.5 truncate">
                      {app.resume_score !== null && app.resume_score !== undefined
                        ? `${Number(app.resume_score).toFixed(1)}%`
                        : '—'}
                    </div>
                    <div className="w-full bg-slate-200 h-1.5 rounded-full mt-1 overflow-hidden">
                      <div className="bg-cyan-500 h-full" style={{ width: `${Math.min(100, app.resume_score || 0)}%` }} />
                    </div>
                  </div>

                  {/* 3. Interview Score */}
                  <div className="min-w-0">
                    <div className="text-[10px] font-bold text-purple-700 uppercase tracking-wider truncate">Interview</div>
                    <div className="text-base font-extrabold text-slate-900 font-mono mt-0.5 truncate">
                      {app.interview_score !== null && app.interview_score !== undefined
                        ? `${Number(app.interview_score).toFixed(1)}%`
                        : 'Pending'}
                    </div>
                    <div className="w-full bg-slate-200 h-1.5 rounded-full mt-1 overflow-hidden">
                      <div
                        className="bg-purple-500 h-full"
                        style={{ width: `${app.interview_score !== null && app.interview_score !== undefined ? Math.min(100, app.interview_score) : 0}%` }}
                      />
                    </div>
                  </div>
                </div>

                {/* Right: Composite Score + HR Decision Actions */}
                <div className="lg:col-span-3 flex flex-col items-start lg:items-end gap-3 justify-center">
                  <div className="text-left lg:text-right">
                    <span className="text-[11px] text-slate-500 font-medium block">
                      {app.ranking_stage === 'post_interview' ? 'Weighted Final Score' : 'Pre-Interview Fit Score'}
                    </span>
                    <span className="text-2xl font-black text-slate-900 font-mono">
                      {app.calculated_score !== null && app.calculated_score !== undefined
                        ? `${Number(app.calculated_score).toFixed(1)}%`
                        : 'Pending'}
                    </span>
                    {app.ranking_stage !== 'post_interview' && (
                      <span className="text-[10px] text-slate-400 block">Normalized until interview evaluated</span>
                    )}
                  </div>

                  <div className="flex items-center gap-2 flex-wrap">
                    {/* Enter Interview Rating Button */}
                    <button
                      type="button"
                      onClick={() => {
                        setEvalError('');
                        setEvaluatingApp(app);
                      }}
                      className="px-3 py-1.5 rounded-xl bg-purple-50 border border-purple-200 text-purple-700 text-xs font-bold hover:bg-purple-100 transition-colors flex items-center gap-1.5 cursor-pointer"
                    >
                      <Star className="w-3.5 h-3.5" aria-hidden="true" />
                      {app.interview_score !== null && app.interview_score !== undefined ? 'Edit Interview' : 'Evaluate Interview (30%)'}
                    </button>

                    {/* Compact More Button */}
                    <button
                      type="button"
                      id={`more-btn-${app.id}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        toggleCardExpanded(app.id);
                      }}
                      aria-expanded={expandedCardIds.has(app.id)}
                      aria-controls={`candidate-details-${app.id}`}
                      className={`px-3 py-1.5 rounded-xl border text-xs font-bold transition-all flex items-center gap-1.5 cursor-pointer ${
                        expandedCardIds.has(app.id)
                          ? 'bg-primary-50 border-primary-300 text-primary-700 shadow-xs'
                          : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-50 hover:border-slate-300'
                      }`}
                      title={expandedCardIds.has(app.id) ? 'Collapse candidate details' : 'View resume highlights and match insights'}
                    >
                      <Info className="w-3.5 h-3.5 text-primary-600" aria-hidden="true" />
                      <span>More</span>
                      {expandedCardIds.has(app.id) ? (
                        <ChevronUp className="w-3.5 h-3.5 text-slate-400" aria-hidden="true" />
                      ) : (
                        <ChevronDown className="w-3.5 h-3.5 text-slate-400" aria-hidden="true" />
                      )}
                    </button>

                    {/* HR Decision Action Button */}
                    <button
                      type="button"
                      onClick={() => {
                        setDecisionError('');
                        setDecisionApp(app);
                      }}
                      className="px-3 py-1.5 rounded-xl bg-slate-900 text-white text-xs font-bold hover:bg-slate-800 transition-colors flex items-center gap-1.5 cursor-pointer"
                    >
                      <UserCheck className="w-3.5 h-3.5 text-cyan-400" aria-hidden="true" /> HR Decision
                    </button>
                  </div>
                </div>

              </div>

              {/* Inline Expandable Details Section */}
              {expandedCardIds.has(app.id) && (
                <CandidateDetailsSection
                  app={app}
                  onClose={() => toggleCardExpanded(app.id)}
                />
              )}
            </Card>
          ))}
        </div>
      )}

      {/* Modal 1: Interview Evaluation (30% weight) */}
      {evaluatingApp && (
        <Modal
          isOpen={!!evaluatingApp}
          onClose={() => {
            if (!isSubmittingEval) {
              setEvaluatingApp(null);
              setEvalError('');
            }
          }}
          loading={isSubmittingEval}
          title={`Evaluate Interview — ${evaluatingApp.candidate_name}`}
          size="md"
        >
          <form onSubmit={handleSaveEvaluation} className="space-y-4 text-xs">
            <div className="p-3 bg-purple-50 border border-purple-200 rounded-xl text-purple-900 text-xs">
              <strong>Evaluation Weighting:</strong> Rating this candidate adds their 30% interview score weight to recalculate their final composite ranking.
            </div>

            {evalError && (
              <div role="alert" className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-medium">
                {evalError}
              </div>
            )}

            <Input
              label="Technical Proficiency (0 - 100)"
              type="number"
              min="0"
              max="100"
              value={techRating}
              onChange={(e) => setTechRating(e.target.value)}
              required
            />
            <Input
              label="Communication & Soft Skills (0 - 100)"
              type="number"
              min="0"
              max="100"
              value={commRating}
              onChange={(e) => setCommRating(e.target.value)}
              required
            />
            <Input
              label="Problem Solving & Cultural Fit (0 - 100)"
              type="number"
              min="0"
              max="100"
              value={probRating}
              onChange={(e) => setProbRating(e.target.value)}
              required
            />

            <div>
              <label htmlFor="rankings-eval-notes" className="block text-xs font-semibold text-slate-700 mb-1">
                Interviewer Feedback Notes
              </label>
              <textarea
                id="rankings-eval-notes"
                rows={3}
                value={evalNotes}
                onChange={(e) => setEvalNotes(e.target.value)}
                placeholder="Candidate performed exceptionally in system design questions..."
                className="w-full p-2.5 text-xs bg-white border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-purple-500"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="secondary" onClick={() => setEvaluatingApp(null)} disabled={isSubmittingEval}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" loading={isSubmittingEval}>
                {isSubmittingEval ? 'Saving Score…' : 'Submit Interview Score'}
              </Button>
            </div>
          </form>
        </Modal>
      )}

      {/* Modal 2: HR Explicit Decision (No Auto-Hire Policy) */}
      {decisionApp && (
        <Modal
          isOpen={!!decisionApp}
          onClose={() => {
            if (!isSavingDecision) {
              setDecisionApp(null);
              setDecisionError('');
            }
          }}
          loading={isSavingDecision}
          title={`HR Decision Approval — ${decisionApp.candidate_name}`}
          size="md"
        >
          <div className="space-y-4 text-xs">
            <div className="p-3 bg-amber-50 border border-amber-200 rounded-xl text-amber-900 text-xs">
              <strong>Recruiter Decision Authority:</strong> AI computed a fit score of <strong>{decisionApp.calculated_score}%</strong> (Rank #{decisionApp.rank || '—'}). Please select your explicit human decision below.
            </div>

            {decisionError && (
              <div role="alert" className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-medium">
                {decisionError}
              </div>
            )}

            <div>
              <span className="block text-xs font-bold text-slate-800 mb-2">Select Recruiter Decision</span>
              <div className="grid grid-cols-3 gap-2">
                {[
                  { key: 'shortlisted', label: 'Shortlist', icon: CheckCircle2, color: 'text-teal-600 border-teal-300 bg-teal-50' },
                  { key: 'hired', label: 'Extend Hire Offer', icon: Award, color: 'text-emerald-600 border-emerald-300 bg-emerald-50' },
                  { key: 'rejected', label: 'Reject Candidate', icon: UserX, color: 'text-red-600 border-red-300 bg-red-50' },
                ].map((d) => (
                  <button
                    key={d.key}
                    type="button"
                    onClick={() => setDecisionType(d.key)}
                    className={`p-3 rounded-xl border text-center flex flex-col items-center gap-1 font-bold transition-all cursor-pointer ${
                      decisionType === d.key
                        ? `${d.color} ring-2 ring-slate-900`
                        : 'border-slate-200 hover:bg-slate-50 text-slate-600'
                    }`}
                  >
                    <d.icon className="w-5 h-5" aria-hidden="true" />
                    <span>{d.label}</span>
                  </button>
                ))}
              </div>
            </div>

            <div>
              <label htmlFor="rankings-decision-notes" className="block text-xs font-semibold text-slate-700 mb-1">
                HR Decision Rationale / Notes
              </label>
              <textarea
                id="rankings-decision-notes"
                rows={3}
                value={decisionNotes}
                onChange={(e) => setDecisionNotes(e.target.value)}
                placeholder="Approved based on strong technical interview performance and skill alignment..."
                className="w-full p-2.5 text-xs bg-white border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-primary-500"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="secondary" onClick={() => setDecisionApp(null)} disabled={isSavingDecision}>
                Cancel
              </Button>
              <Button type="button" variant="primary" onClick={handleSaveDecision} loading={isSavingDecision}>
                Confirm HR Decision
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
