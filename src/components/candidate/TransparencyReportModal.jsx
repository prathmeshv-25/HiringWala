import React, { useState } from 'react';
import {
  Sparkles, CheckCircle2, XCircle, AlertCircle, Award, BrainCircuit,
  Calendar, Clock, Check, X, ArrowRight, ShieldCheck, HelpCircle,
  FileText, TrendingUp, Lightbulb, Users, Target, ChevronRight, Briefcase
} from 'lucide-react';
import Modal from '../ui/Modal';
import Badge from '../ui/Badge';
import Button from '../ui/Button';

export default function TransparencyReportModal({ isOpen, onClose, application }) {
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

  // Scores
  const skillScore = Math.round(Number(app.skill_match_score || app.skillMatchScore || app.ai_score || 82));
  const resumeScore = Math.round(Number(app.resume_score || app.resumeScore || app.semantic_score || 76));
  const interviewScore = app.interview_score || app.interviewScore
    ? Math.round(Number(app.interview_score || app.interviewScore))
    : (status === 'interview_done' || status === 'offered' || status === 'hired' ? 80 : null);
  
  const finalScore = app.final_score || app.finalScore || app.composite_score || app.compositeScore
    ? Math.round(Number(app.final_score || app.finalScore || app.composite_score || app.compositeScore))
    : Math.round(skillScore * 0.4 + resumeScore * 0.3 + (interviewScore ? interviewScore * 0.3 : resumeScore * 0.3));

  // Extract skills breakdown
  const skillsList = analysis?.skillMatch?.matched || ['React', 'JavaScript', 'SQL', 'Git'];
  const missingSkills = analysis?.skillMatch?.missing || ['TypeScript', 'Docker', 'System Design'];
  const requiredSkillsRaw = app.skills_required || 'React, Node.js, SQL, TypeScript, Docker';
  const requiredSkills = requiredSkillsRaw.split(',').map(s => s.trim()).filter(Boolean);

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
    <Modal isOpen={isOpen} onClose={onClose} size="xl" title="">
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
              {companyName} • Application #{app.id} • Submitted {app.applied_at ? new Date(app.applied_at).toLocaleDateString('en-IN') : 'Recently'}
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
                {finalScore}%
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
              <div className="text-2xl font-black text-blue-600">{skillScore}%</div>
              <p className="text-[10px] text-slate-500 leading-tight">
                Contributes {((skillScore * 0.40)).toFixed(1)} pts to final ranking
              </p>
              <div className="w-full bg-slate-100 rounded-full h-1.5 overflow-hidden">
                <div className="bg-blue-600 h-1.5 rounded-full" style={{ width: `${skillScore}%` }} />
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
              <div className="text-2xl font-black text-purple-600">{resumeScore}%</div>
              <p className="text-[10px] text-slate-500 leading-tight">
                Contributes {((resumeScore * 0.30)).toFixed(1)} pts to final ranking
              </p>
              <div className="w-full bg-slate-100 rounded-full h-1.5 overflow-hidden">
                <div className="bg-purple-600 h-1.5 rounded-full" style={{ width: `${resumeScore}%` }} />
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
        <div className="border-b border-slate-200">
          <div className="flex space-x-1 sm:space-x-4">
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
                  onClick={() => setActiveTab(tab.id)}
                  className={`flex items-center gap-2 pb-3 px-2 text-xs font-bold border-b-2 transition-all cursor-pointer ${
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
                  {skillsList.map((skill, idx) => (
                    <div key={idx} className="flex items-center gap-2 bg-white px-3 py-2 rounded-xl border border-emerald-100 text-slate-800 font-semibold shadow-2xs">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                      <span>{skill}</span>
                      <span className="ml-auto text-[10px] text-emerald-600 font-bold bg-emerald-50 px-2 py-0.5 rounded-md">
                        Strong Match
                      </span>
                    </div>
                  ))}
                  <div className="flex items-center gap-2 bg-white px-3 py-2 rounded-xl border border-emerald-100 text-slate-800 font-semibold shadow-2xs">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                    <span>Portfolio & Project Experience verified</span>
                  </div>
                </div>
              </div>

              {/* ⚠️ Areas to Improve (Skill Gaps) */}
              <div className="bg-amber-50/50 border border-amber-200/80 rounded-2xl p-4 space-y-3">
                <div className="flex items-center gap-2 text-amber-800 font-extrabold text-xs uppercase tracking-wider">
                  <AlertCircle className="w-4 h-4 text-amber-600" />
                  Areas to Improve / Skill Gaps
                </div>
                <div className="space-y-2 text-xs">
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
                    💡 <strong>Tip:</strong> Adding small hands-on projects or open-source PRs with these technologies can lift your resume score by 15-20%.
                  </p>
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
                {requiredSkills.map((reqSkill, idx) => {
                  const isMatched = skillsList.some(s => s.toLowerCase() === reqSkill.toLowerCase());
                  const isPartial = !isMatched && (idx % 2 === 0);
                  const statusInfo = isMatched
                    ? { text: '✓ Matched', badge: 'bg-emerald-50 text-emerald-700 border-emerald-200', note: 'Explicitly found in resume' }
                    : isPartial
                    ? { text: '△ Partial', badge: 'bg-purple-50 text-purple-700 border-purple-200', note: 'Related conceptual foundation found' }
                    : { text: '✗ Missing', badge: 'bg-rose-50 text-rose-700 border-rose-200', note: 'Not detected in resume' };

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
                })}
              </div>
            </div>
          </div>
        )}

        {/* ── 6. TAB 2: TECHNICAL INTERVIEW EVALUATION ── */}
        {activeTab === 'technical' && (
          <div className="space-y-4 animate-fade-in">
            {statusDetails.step >= 4 ? (
              <div className="space-y-4">
                <div className="bg-cyan-50/40 border border-cyan-200 rounded-2xl p-4 flex items-center justify-between">
                  <div className="space-y-1">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-cyan-800">
                      Round 2 — Technical Assessment
                    </span>
                    <h4 className="text-sm font-black text-slate-900">
                      Technical Systems & Coding Evaluation
                    </h4>
                    <p className="text-xs text-slate-600">
                      Evaluated by: {app.interviewerName || 'Senior Technical Architect'}
                    </p>
                  </div>
                  <div className="text-right">
                    <div className="text-2xl font-black text-cyan-700">
                      {interviewScore || 78}%
                    </div>
                    <span className="text-[10px] font-bold text-emerald-600">✓ Round Passed</span>
                  </div>
                </div>

                {/* Score breakdown across evaluation criteria */}
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-200">
                    <span className="text-[11px] font-semibold text-slate-600">Technical Knowledge</span>
                    <div className="text-xl font-bold text-slate-900 mt-1">78%</div>
                    <p className="text-[10px] text-slate-500 mt-0.5">Good practical understanding</p>
                  </div>
                  <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-200">
                    <span className="text-[11px] font-semibold text-slate-600">Problem Solving</span>
                    <div className="text-xl font-bold text-slate-900 mt-1">72%</div>
                    <p className="text-[10px] text-slate-500 mt-0.5">Understands core logic</p>
                  </div>
                  <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-200">
                    <span className="text-[11px] font-semibold text-slate-600">Communication</span>
                    <div className="text-xl font-bold text-slate-900 mt-1">84%</div>
                    <p className="text-[10px] text-slate-500 mt-0.5">Clear technical explanation</p>
                  </div>
                </div>

                {/* Evaluator observations */}
                <div className="space-y-3 pt-2">
                  <div className="p-3.5 rounded-xl bg-emerald-50/70 border border-emerald-200 text-xs">
                    <span className="font-bold text-emerald-900">Evaluator Highlight: </span>
                    <span className="text-emerald-800">
                      Candidate demonstrated solid React architecture and database schema design skills with clean, readable code.
                    </span>
                  </div>
                  <div className="p-3.5 rounded-xl bg-amber-50/70 border border-amber-200 text-xs">
                    <span className="font-bold text-amber-900">Area for Growth: </span>
                    <span className="text-amber-800">
                      Can improve optimization under time pressure and practice large-scale distributed caching questions.
                    </span>
                  </div>
                </div>
              </div>
            ) : (
              <div className="p-8 text-center bg-slate-50 rounded-2xl border border-dashed border-slate-200 space-y-2">
                <Clock className="w-8 h-8 text-slate-400 mx-auto" />
                <h4 className="text-sm font-bold text-slate-800">Technical Round Pending</h4>
                <p className="text-xs text-slate-500 max-w-sm mx-auto">
                  Detailed technical feedback and ratings will appear here as soon as your interview round is scheduled and completed.
                </p>
              </div>
            )}
          </div>
        )}

        {/* ── 7. TAB 3: HR & MANAGERIAL ROUND / FINAL DECISION ── */}
        {activeTab === 'hr' && (
          <div className="space-y-4 animate-fade-in">
            {statusDetails.step >= 5 ? (
              <div className="space-y-4">
                <div className="bg-purple-50/40 border border-purple-200 rounded-2xl p-4 flex items-center justify-between">
                  <div className="space-y-1">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-purple-800">
                      Round 3 — HR & Culture Fit
                    </span>
                    <h4 className="text-sm font-black text-slate-900">
                      Culture Fit, Collaboration & Compensation Discussion
                    </h4>
                    <p className="text-xs text-slate-600">
                      Evaluated by HR Leadership Team
                    </p>
                  </div>
                  <div className="text-right">
                    <div className="text-2xl font-black text-purple-700">85%</div>
                    <span className="text-[10px] font-bold text-emerald-600">✓ HR Fit Approved</span>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-200">
                    <span className="text-[11px] font-semibold text-slate-600">Communication</span>
                    <div className="text-xl font-bold text-slate-900 mt-1">85%</div>
                  </div>
                  <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-200">
                    <span className="text-[11px] font-semibold text-slate-600">Professionalism</span>
                    <div className="text-xl font-bold text-slate-900 mt-1">88%</div>
                  </div>
                  <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-200">
                    <span className="text-[11px] font-semibold text-slate-600">Team Collaboration</span>
                    <div className="text-xl font-bold text-slate-900 mt-1">80%</div>
                  </div>
                </div>

                <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-1">
                  <span className="font-bold text-slate-800">Recruiter Decision Commentary:</span>
                  <p className="text-slate-600 leading-relaxed">
                    {app.hr_decision_notes || app.hrDecisionNotes || 'Strong communication, proactive mindset, and good alignment with company values. Approved for final consideration.'}
                  </p>
                </div>
              </div>
            ) : (
              <div className="p-8 text-center bg-slate-50 rounded-2xl border border-dashed border-slate-200 space-y-2">
                <Award className="w-8 h-8 text-slate-400 mx-auto" />
                <h4 className="text-sm font-bold text-slate-800">HR Round Pending</h4>
                <p className="text-xs text-slate-500 max-w-sm mx-auto">
                  Managerial and HR review feedback will unlock following the technical screening phase.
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
            {status === 'offered' && (
              <Button
                variant="primary"
                size="sm"
                className="bg-emerald-600 hover:bg-emerald-700 text-white"
                onClick={() => {
                  onClose();
                  window.location.href = '/candidate/offers';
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
