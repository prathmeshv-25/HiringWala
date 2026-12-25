import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Sparkles, CheckCircle2, XCircle, AlertCircle, Award, BrainCircuit,
  Calendar, Clock, Check, X, ArrowRight, ShieldCheck, HelpCircle,
  FileText, TrendingUp, Lightbulb, Users, Target, ChevronRight, Briefcase
} from 'lucide-react';
import Modal from '../ui/Modal';
import Badge from '../ui/Badge';
import Button from '../ui/Button';
import { formatDate } from '../../utils/helpers';

export default function TransparencyReportModal({ isOpen, onClose, application }) {
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState('overview'); // 'overview' | 'screening' | 'technical' | 'hr'

  if (!application) return null;

  // Application details
  const app = application;
  const jobTitle = app.job_title || app.jobTitle || 'Software Engineer';
  const companyName = app.company_name || app.company || 'Hiring Company';
  const status = app.status || 'applied';

  // Parse analysis data if stored as JSON string or object
  let analysis = {};
  try {
    analysis = typeof app.analysis_data === 'string'
      ? JSON.parse(app.analysis_data)
      : (app.analysis_data || app.analysisData || {});
  } catch (_) {
    analysis = {};
  }

  // Scores (real API/analysis values only; null = pending)
  const parseScore = (val) => (val !== null && val !== undefined && val !== '' && !isNaN(Number(val)) ? Math.round(Number(val)) : null);
  const skillScore = parseScore(app.skill_match_score ?? app.skillMatchScore ?? app.ai_score ?? analysis?.skillMatchScore);
  const resumeScore = parseScore(app.resume_score ?? app.resumeScore ?? app.semantic_score ?? analysis?.semanticScore);
  const interviewScore = parseScore(app.interview_score ?? app.interviewScore ?? analysis?.interviewScore);
  const explicitFinal = parseScore(app.final_score ?? app.finalScore ?? app.composite_score ?? app.compositeScore);
  const finalScore = explicitFinal !== null
    ? explicitFinal
    : (skillScore !== null && resumeScore !== null && interviewScore !== null
        ? Math.round(skillScore * 0.4 + resumeScore * 0.3 + interviewScore * 0.3)
        : (skillScore ?? resumeScore));

  // Extract skills breakdown (truthful only; never invent unmatched/matched skills)
  const skillsList = Array.isArray(analysis?.skillMatch?.matched)
    ? analysis.skillMatch.matched
    : (Array.isArray(analysis?.matched_skills) ? analysis.matched_skills : []);
  const missingSkills = Array.isArray(analysis?.skillMatch?.missing)
    ? analysis.skillMatch.missing
    : (Array.isArray(analysis?.missing_skills) ? analysis.missing_skills : []);
  const requiredSkillsRaw = app.skills_required || app.required_skills || '';
  const requiredSkills = requiredSkillsRaw
    ? String(requiredSkillsRaw).split(',').map((s) => s.trim()).filter(Boolean)
    : [];
  const technicalReview = analysis?.technicalReview || app.technical_review || null;
  const hrReview = analysis?.hrReview || app.hr_review || null;
  const hrScore = parseScore(hrReview?.score ?? app.hr_score ?? app.hrScore);
  const hrDecisionNotes = app.hr_decision_notes || app.hrDecisionNotes || hrReview?.notes || '';

  // Status mapping
  const statusDetails = {
    applied:              { label: 'Application Submitted', color: 'bg-indigo-50 text-indigo-700 border-indigo-200', step: 1 },
    under_review:         { label: 'Application Under Review', color: 'bg-purple-50 text-purple-700 border-purple-200', step: 2 },
    shortlisted:          { label: 'Shortlisted for Interview', color: 'bg-teal-50 text-teal-700 border-teal-200', step: 3 },
    interview_scheduled:  { label: 'Interview Scheduled', color: 'bg-cyan-50 text-cyan-700 border-cyan-200', step: 4 },
    interview_done:       { label: 'Interview Completed', color: 'bg-amber-50 text-amber-700 border-amber-200', step: 5 },
    offered:              { label: 'Offer Letter Extended 🎉', color: 'bg-emerald-50 text-emerald-700 border-emerald-200', step: 6 },
    hired:                { label: 'Selected & Hired 🎉', color: 'bg-emerald-50 text-emerald-700 border-emerald-200', step: 6 },
    rejected:             { label: 'Not Selected in this Cycle', color: 'bg-rose-50 text-rose-700 border-rose-200', step: 5 },
  }[status] || { label: status, color: 'bg-slate-50 text-slate-700 border-slate-200', step: 1 };

  return (
    <Modal isOpen={isOpen} onClose={onClose} size="xl" title={`Transparency Report — ${app?.job_title || 'Application'}`}>
      <div className="space-y-6 -mt-2">
        
        {/* ── 1. HEADER: Title & Transparency Value Proposition ── */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-100">
          <div>
            <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-cyan-50 border border-cyan-200/60 text-cyan-800 text-[11px] font-bold uppercase tracking-wider mb-2">
              <Sparkles className="w-3.5 h-3.5 text-cyan-600" />
              Candidate Transparency & Growth Report
            </div>
            <h2 className="text-xl sm:text-2xl font-black text-slate-900 tracking-tight">
              {jobTitle}
            </h2>
            <p className="text-xs font-semibold text-slate-500 mt-0.5">
              {companyName} • Application #{app.id} • Submitted {app.applied_at ? formatDate(app.applied_at) : 'Recently'}
            </p>
          </div>

          <div className="shrink-0">
            <span className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-bold border ${statusDetails.color}`}>
              <span className="w-2 h-2 rounded-full bg-current animate-pulse" />
              {statusDetails.label}
            </span>
          </div>
        </div>

        {/* ── 2. ETHICAL / ACADEMIC AI DISCLAIMER ── */}
        <div className="bg-amber-50/80 border border-amber-200/70 rounded-xl p-3.5 flex items-start gap-3 text-amber-900 text-xs">
          <HelpCircle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
          <div className="space-y-0.5">
            <p className="font-bold text-amber-950">AI Transparency Notice</p>
            <p className="text-[11px] text-amber-800 leading-relaxed">
              AI-generated assessment based on the available resume text and job requirements.
              Final hiring decisions are made thoughtfully by recruiters. This feedback is provided to help you understand your strengths and skill growth areas.
            </p>
          </div>
        </div>

        {/* ── 3. EXPLAINABLE SCORE BREAKDOWN (40% + 30% + 30%) ── */}
        <div className="bg-slate-50/80 border border-slate-200/80 rounded-2xl p-4 sm:p-5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-4">
            <div>
              <h3 className="text-xs font-black uppercase tracking-wider text-slate-700">
                Multi-Dimensional Score Breakdown
              </h3>
              <p className="text-[11px] text-slate-500">
                Formula: Skill Match (40%) + Resume AI (30%) + Interview Evaluation (30%)
              </p>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-xs font-bold text-slate-500">Composite Score:</span>
              <span className="text-xl font-black text-cyan-700 bg-white px-3 py-1 rounded-xl border border-slate-200 shadow-2xs">
                {finalScore !== null ? `${finalScore}%` : 'Pending'}
              </span>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            {/* Component 1: Skill Match */}
            <div className="bg-white p-3.5 rounded-xl border border-slate-200 shadow-2xs space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-slate-600">Skill Match</span>
                <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-blue-50 text-blue-700 border border-blue-200">
                  40% Weight
                </span>
              </div>
              <div className="text-2xl font-black text-blue-600">
                {skillScore !== null ? `${skillScore}%` : 'Pending'}
              </div>
              <p className="text-[10px] text-slate-500 leading-tight">
                {skillScore !== null
                  ? `Contributes ${(skillScore * 0.40).toFixed(1)} pts to final ranking`
                  : 'Awaiting AI screening analysis'}
              </p>
              <div className="w-full bg-slate-100 rounded-full h-1.5 overflow-hidden">
                <div className="bg-blue-600 h-1.5 rounded-full" style={{ width: `${skillScore ?? 0}%` }} />
              </div>
            </div>

            {/* Component 2: Resume Relevance */}
            <div className="bg-white p-3.5 rounded-xl border border-slate-200 shadow-2xs space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-slate-600">Resume AI Fit</span>
                <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-purple-50 text-purple-700 border border-purple-200">
                  30% Weight
                </span>
              </div>
              <div className="text-2xl font-black text-purple-600">
                {resumeScore !== null ? `${resumeScore}%` : 'Pending'}
              </div>
              <p className="text-[10px] text-slate-500 leading-tight">
                {resumeScore !== null
                  ? `Contributes ${(resumeScore * 0.30).toFixed(1)} pts to final ranking`
                  : 'Calculated during semantic scoring'}
              </p>
              <div className="w-full bg-slate-100 rounded-full h-1.5 overflow-hidden">
                <div className="bg-purple-600 h-1.5 rounded-full" style={{ width: `${resumeScore ?? 0}%` }} />
              </div>
            </div>

            {/* Component 3: Interview Score */}
            <div className="bg-white p-3.5 rounded-xl border border-slate-200 shadow-2xs space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-slate-600">Interview Score</span>
                <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-teal-50 text-teal-700 border border-teal-200">
                  30% Weight
                </span>
              </div>
              <div className="text-2xl font-black text-teal-600">
                {interviewScore ? `${interviewScore}%` : 'Pending'}
              </div>
              <p className="text-[10px] text-slate-500 leading-tight">
                {interviewScore
                  ? `Contributes ${((interviewScore * 0.30)).toFixed(1)} pts to final ranking`
                  : 'Calculated upon interview evaluation'}
              </p>
              <div className="w-full bg-slate-100 rounded-full h-1.5 overflow-hidden">
                <div className="bg-teal-600 h-1.5 rounded-full" style={{ width: `${interviewScore || 0}%` }} />
              </div>
            </div>
          </div>
        </div>

        {/* ── 4. STAGE-WISE TAB NAVIGATION ── */}
        <div className="border-b border-slate-200 overflow-x-auto">
          <div role="tablist" aria-label="Transparency report stages" className="flex space-x-1 sm:space-x-4 min-w-max">
            {[
              { id: 'overview', label: '1. Resume Screening', icon: FileText },
              { id: 'technical', label: '2. Technical Interview', icon: BrainCircuit },
              { id: 'hr', label: '3. HR & Decision', icon: Award },
            ].map((tab) => {
              const Icon = tab.icon;
              const isActive = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  onClick={() => setActiveTab(tab.id)}
                  className={`flex items-center gap-2 pb-3 px-2 text-xs font-bold border-b-2 transition-all cursor-pointer whitespace-nowrap ${
                    isActive
                      ? 'border-cyan-600 text-cyan-700'
                      : 'border-transparent text-slate-500 hover:text-slate-900'
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  {tab.label}
                </button>
              );
            })}
          </div>
        </div>

        {/* ── 5. TAB 1: RESUME SCREENING & SKILL GAP MATRIX ── */}
        {activeTab === 'overview' && (
          <div className="space-y-6 animate-fade-in">
            {/* Strengths & Improvement Areas 2-column Grid */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              
              {/* ✅ Your Strengths */}
              <div className="bg-emerald-50/50 border border-emerald-200/80 rounded-2xl p-4 space-y-3">
                <div className="flex items-center gap-2 text-emerald-800 font-extrabold text-xs uppercase tracking-wider">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                  Your Key Strengths
                </div>
                <div className="space-y-2 text-xs">
                  {skillsList.length > 0 ? (
                    skillsList.map((skill, idx) => (
                      <div key={idx} className="flex items-center gap-2 bg-white px-3 py-2 rounded-xl border border-emerald-100 text-slate-800 font-semibold shadow-2xs">
                        <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                        <span>{skill}</span>
                        <span className="ml-auto text-[10px] text-emerald-600 font-bold bg-emerald-50 px-2 py-0.5 rounded-md">
                          Strong Match
                        </span>
                      </div>
                    ))
                  ) : (
                    <p className="text-xs text-slate-500 bg-white px-3 py-2.5 rounded-xl border border-emerald-100">
                      Matched skill highlights will appear once AI screening finishes for this role.
                    </p>
                  )}
                </div>
              </div>

              {/* ⚠️ Areas to Improve (Skill Gaps) */}
              <div className="bg-amber-50/50 border border-amber-200/80 rounded-2xl p-4 space-y-3">
                <div className="flex items-center gap-2 text-amber-800 font-extrabold text-xs uppercase tracking-wider">
                  <AlertCircle className="w-4 h-4 text-amber-600" />
                  Areas to Improve / Skill Gaps
                </div>
                <div className="space-y-2 text-xs">
                  {missingSkills.length > 0 ? (
                    <>
                      {missingSkills.map((gap, idx) => (
                        <div key={idx} className="flex items-center gap-2 bg-white px-3 py-2 rounded-xl border border-amber-100 text-slate-800 font-semibold shadow-2xs">
                          <span className="w-1.5 h-1.5 rounded-full bg-amber-500" />
                          <span>{gap}</span>
                          <span className="ml-auto text-[10px] text-amber-600 font-bold bg-amber-50 px-2 py-0.5 rounded-md">
                            Target Skill
                          </span>
                        </div>
                      ))}
                      <p className="text-[11px] text-slate-500 pt-1 leading-relaxed">
                        💡 <strong>Tip:</strong> Adding verifiable project experience with these skills can strengthen future screening matches.
                      </p>
                    </>
                  ) : (
                    <p className="text-xs text-slate-600 bg-white px-3 py-2.5 rounded-xl border border-amber-100">
                      {requiredSkills.length === 0
                        ? 'No explicit skill gap list available until role requirements are screened.'
                        : 'No unmatched required skills were flagged for this application.'}
                    </p>
                  )}
                </div>
              </div>
            </div>

            {/* 📌 Job Requirements Match Matrix */}
            <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden shadow-2xs">
              <div className="bg-slate-50/80 px-4 py-3 border-b border-slate-200 flex items-center justify-between">
                <div>
                  <h4 className="text-xs font-extrabold text-slate-800 uppercase tracking-wider">
                    Job Requirements Match Matrix
                  </h4>
                  <p className="text-[11px] text-slate-500">
                    Transparent comparison against job posting requirements
                  </p>
                </div>
                <Badge variant="default">{requiredSkills.length} Core Requirements</Badge>
              </div>

              <div className="divide-y divide-slate-100">
                {requiredSkills.length > 0 ? requiredSkills.map((reqSkill, idx) => {
                  const isMatched = skillsList.some(s => s.toLowerCase() === reqSkill.toLowerCase());
                  const statusInfo = isMatched
                    ? { text: '✓ Matched', badge: 'bg-emerald-50 text-emerald-700 border-emerald-200', note: 'Explicitly found in resume' }
                    : skillsList.length > 0
                    ? { text: '✗ Missing', badge: 'bg-rose-50 text-rose-700 border-rose-200', note: 'Not detected in resume' }
                    : { text: 'Pending', badge: 'bg-slate-50 text-slate-600 border-slate-200', note: 'Awaiting skill screening comparison' };

                  return (
                    <div key={idx} className="px-4 py-3 flex items-center justify-between text-xs hover:bg-slate-50/50">
                      <div className="space-y-0.5">
                        <span className="font-bold text-slate-800">{reqSkill}</span>
                        <p className="text-[11px] text-slate-500">{statusInfo.note}</p>
                      </div>
                      <span className={`px-2.5 py-1 rounded-full text-[11px] font-bold border ${statusInfo.badge}`}>
                        {statusInfo.text}
                      </span>
                    </div>
                  );
                }) : (
                  <div className="px-4 py-6 text-center text-xs text-slate-500">
                    No explicit required skills were listed on this job posting.
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* ── 6. TAB 2: TECHNICAL INTERVIEW EVALUATION ── */}
        {activeTab === 'technical' && (
          <div className="space-y-4 animate-fade-in">
            {(interviewScore !== null || technicalReview) ? (
              <div className="space-y-4">
                <div className="bg-cyan-50/40 border border-cyan-200 rounded-2xl p-4 flex items-center justify-between gap-3">
                  <div className="space-y-1">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-cyan-800">
                      Interview Evaluation
                    </span>
                    <h4 className="text-sm font-black text-slate-900">
                      Technical Assessment Feedback
                    </h4>
                    {app.interviewerName && (
                      <p className="text-xs text-slate-600">
                        Evaluated by: {app.interviewerName}
                      </p>
                    )}
                  </div>
                  {interviewScore !== null && (
                    <div className="text-right">
                      <div className="text-2xl font-black text-cyan-700">
                        {interviewScore}%
                      </div>
                      <span className="text-[10px] font-bold text-cyan-700">Recorded Score</span>
                    </div>
                  )}
                </div>

                {technicalReview?.feedback && (
                  <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-1">
                    <span className="font-bold text-slate-800">Evaluator Notes:</span>
                    <p className="text-slate-600 leading-relaxed">{technicalReview.feedback}</p>
                  </div>
                )}
              </div>
            ) : (
              <div className="p-8 text-center bg-slate-50 rounded-2xl border border-dashed border-slate-200 space-y-2">
                <Clock className="w-8 h-8 text-slate-400 mx-auto" />
                <h4 className="text-sm font-bold text-slate-800">
                  {statusDetails.step >= 4 ? 'Technical Feedback Pending Entry' : 'Technical Round Pending'}
                </h4>
                <p className="text-xs text-slate-500 max-w-sm mx-auto">
                  Detailed technical scores and evaluator notes will appear here once your recruiter records the interview evaluation.
                </p>
              </div>
            )}
          </div>
        )}

        {/* ── 7. TAB 3: HR & MANAGERIAL ROUND / FINAL DECISION ── */}
        {activeTab === 'hr' && (
          <div className="space-y-4 animate-fade-in">
            {(hrScore !== null || hrDecisionNotes) ? (
              <div className="space-y-4">
                <div className="bg-purple-50/40 border border-purple-200 rounded-2xl p-4 flex items-center justify-between gap-3">
                  <div className="space-y-1">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-purple-800">
                      HR & Hiring Decision
                    </span>
                    <h4 className="text-sm font-black text-slate-900">
                      Hiring Team Review
                    </h4>
                  </div>
                  {hrScore !== null && (
                    <div className="text-right">
                      <div className="text-2xl font-black text-purple-700">{hrScore}%</div>
                      <span className="text-[10px] font-bold text-purple-700">HR Evaluation</span>
                    </div>
                  )}
                </div>

                {hrDecisionNotes && (
                  <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-1">
                    <span className="font-bold text-slate-800">Recruiter Decision Commentary:</span>
                    <p className="text-slate-600 leading-relaxed">{hrDecisionNotes}</p>
                  </div>
                )}
              </div>
            ) : (
              <div className="p-8 text-center bg-slate-50 rounded-2xl border border-dashed border-slate-200 space-y-2">
                <Award className="w-8 h-8 text-slate-400 mx-auto" />
                <h4 className="text-sm font-bold text-slate-800">
                  {statusDetails.step >= 5 ? 'HR Notes Not Yet Published' : 'HR Round Pending'}
                </h4>
                <p className="text-xs text-slate-500 max-w-sm mx-auto">
                  Final HR decision notes and compensation discussion outcomes will unlock once recorded by the hiring team.
                </p>
              </div>
            )}
          </div>
        )}

        {/* ── 8. FOOTER ACTIONS ── */}
        <div className="pt-4 border-t border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <p className="text-[11px] text-slate-500">
            Powered by HiringWala AI-Assisted Transparent Recruitment Engine.
          </p>
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={onClose}>
              Close Report
            </Button>
            {(status === 'offered' || status === 'hired') && (
              <Button
                variant="primary"
                size="sm"
                className="bg-emerald-600 hover:bg-emerald-700 text-white"
                onClick={() => {
                  onClose();
                  navigate('/candidate/offers');
                }}
              >
                View Official Offer Letter →
              </Button>
            )}
          </div>
        </div>

      </div>
    </Modal>
  );
}
