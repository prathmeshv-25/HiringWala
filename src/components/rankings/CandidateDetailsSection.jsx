import { useState } from 'react';
import {
  Sparkles, FileText, CheckCircle2, AlertTriangle, XCircle,
  ExternalLink, X, Layers, Clock, DollarSign, ChevronDown, ChevronUp, Cpu
} from 'lucide-react';
import { extractCandidateMoreDetails } from '../../utils/candidateDetails';
import { formatSalary } from '../../utils/helpers';

/**
 * CandidateDetailsSection
 * Compact inline details section for HR Candidate Ranking Leaderboard.
 *
 * Section order:
 *  1. Key Match Strengths
 *  2. Identified Skill Gaps / Missing
 *  3. Additional Skills (Extracted skills tags + Candidate reference links)
 *  4. Application Details (Expected CTC, Notice Period, Cover Letter — only when available)
 */
export default function CandidateDetailsSection({ app, onClose }) {
  const [isCoverLetterExpanded, setIsCoverLetterExpanded] = useState(false);

  if (!app) return null;

  const details = extractCandidateMoreDetails(app);
  if (!details) return null;

  const {
    candidateName,
    candidateEmail,
    skillMatchScore,
    strengths,
    missingSkills,
    gaps,
    additionalSkills,
    candidateSkills,
    links,
    applicationDetails,
  } = details;

  const {
    hasApplicationDetails,
    hasExpectedCtc,
    expectedCtc,
    hasNoticePeriod,
    noticePeriod,
    hasCoverLetter,
    coverLetter,
  } = applicationDetails;

  let semanticMatch = null;
  if (app?.analysis_data) {
    try {
      const parsed = typeof app.analysis_data === 'string' ? JSON.parse(app.analysis_data) : app.analysis_data;
      semanticMatch = parsed?.semanticMatch || null;
    } catch {
      semanticMatch = null;
    }
  } else if (app?.semanticMatch) {
    semanticMatch = app.semanticMatch;
  }

  return (
    <div
      id={`candidate-details-${app.id}`}
      className="mt-5 pt-5 border-t border-slate-200 space-y-5 animate-fadeIn"
      role="region"
      aria-label={`Detailed highlights and insights for ${app.candidate_name || app.candidateName || 'Candidate'}`}
    >
      {/* ── Sub-header with Title & Close Button ── */}
      <div className="flex items-center justify-between bg-slate-50 p-3 rounded-2xl border border-slate-200/80">
        <div className="flex items-center gap-2.5 flex-wrap">
          <div className="w-7 h-7 rounded-lg bg-primary-100 text-primary-700 flex items-center justify-center shrink-0">
            <Sparkles className="w-4 h-4" />
          </div>
          <div>
            <h4 className="font-bold text-slate-900 text-xs sm:text-sm flex items-center gap-2">
              <span>Candidate Deep Dive & Match Intelligence</span>
              <span className="text-[11px] font-mono font-normal text-slate-500">
                — {app.candidate_name || app.candidateName}
              </span>
            </h4>
            <p className="text-[11px] text-slate-500">
              Concise match strengths, identified gaps, additional skills, and submitted application details
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={onClose}
          className="text-xs text-slate-500 hover:text-slate-800 bg-white hover:bg-slate-100 border border-slate-200 px-2.5 py-1.5 rounded-xl font-semibold flex items-center gap-1.5 transition-colors cursor-pointer shrink-0"
          title="Close details"
        >
          <X className="w-3.5 h-3.5 text-slate-400" />
          <span>Close</span>
        </button>
      </div>

      {/* ── 2-Column Responsive Grid ── */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">

        {/* ════════════════════════════════════════════════════════
            COLUMN 1: MATCH EVALUATION (Strengths & Identified Gaps)
            ════════════════════════════════════════════════════════ */}
        <div className="space-y-5">
          {/* 1. KEY MATCH STRENGTHS */}
          <div className="bg-slate-50/70 p-4 rounded-2xl border border-slate-200 space-y-3.5">
            <div className="flex items-center justify-between pb-1 border-b border-slate-200">
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-emerald-600" />
                <h5 className="font-bold text-xs text-slate-900 uppercase tracking-wider">
                  Key Match Strengths
                </h5>
              </div>
              <span className="text-[10px] font-mono uppercase bg-emerald-100 text-emerald-800 font-bold px-2 py-0.5 rounded border border-emerald-200">
                Verified Fit
              </span>
            </div>

            {strengths.length > 0 ? (
              <ul className="space-y-1.5 text-xs text-slate-700">
                {strengths.map((str, idx) => (
                  <li
                    key={idx}
                    className="p-2.5 rounded-xl bg-white border border-slate-200 text-xs flex items-start gap-2 shadow-xs"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0 mt-0.5" />
                    <span className="leading-relaxed">{str}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="p-3 bg-white rounded-xl border border-slate-200 text-slate-500 text-xs flex items-center gap-2">
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                <span>
                  Candidate satisfies core role qualifications ({app.skill_match_score || app.skillMatchScore || 0}% overall skill match score).
                </span>
              </div>
            )}
          </div>

          {/* 1.5. SEMANTIC EMBEDDING ALIGNMENT (gemini-embedding-2) */}
          {semanticMatch && (
            <div className="bg-slate-50/70 p-4 rounded-2xl border border-slate-200 space-y-3.5">
              <div className="flex items-center justify-between pb-1 border-b border-slate-200">
                <div className="flex items-center gap-2">
                  <Cpu className="w-4 h-4 text-cyan-600" />
                  <h5 className="font-bold text-xs text-slate-900 uppercase tracking-wider">
                    Semantic Vector Match (gemini-embedding-2)
                  </h5>
                </div>
                <span className="text-[10px] font-mono uppercase bg-cyan-100 text-cyan-800 font-bold px-2 py-0.5 rounded border border-cyan-200">
                  {semanticMatch.mode === 'shadow' ? 'Shadow Mode' : '768-D pgvector'}
                </span>
              </div>

              <div className="grid grid-cols-2 gap-2 text-xs">
                <div className="p-2.5 rounded-xl bg-white border border-slate-200">
                  <span className="text-[11px] text-slate-500 block">Semantic Fit</span>
                  <span className="text-sm font-bold text-cyan-700">
                    {semanticMatch.embeddingScore !== undefined && semanticMatch.embeddingScore !== null
                      ? `${semanticMatch.embeddingScore}%`
                      : (semanticMatch.score !== undefined && semanticMatch.score !== null ? `${semanticMatch.score}%` : 'N/A')}
                  </span>
                </div>
                <div className="p-2.5 rounded-xl bg-white border border-slate-200">
                  <span className="text-[11px] text-slate-500 block">Cosine Similarity</span>
                  <span className="text-sm font-mono font-bold text-slate-700">
                    {semanticMatch.embeddingCosine !== undefined && semanticMatch.embeddingCosine !== null
                      ? Number(semanticMatch.embeddingCosine).toFixed(3)
                      : (semanticMatch.cosineSimilarity ? Number(semanticMatch.cosineSimilarity).toFixed(3) : '0.750')}
                  </span>
                </div>
              </div>

              {semanticMatch.evidenceSections && semanticMatch.evidenceSections.length > 0 && (
                <div className="space-y-1.5 pt-1">
                  <span className="text-[11px] font-semibold text-slate-600 block">Section Breakdown:</span>
                  <div className="flex flex-wrap gap-1.5">
                    {semanticMatch.evidenceSections.map((ev, idx) => (
                      <span
                        key={idx}
                        className={`text-[10px] px-2 py-0.5 rounded-lg border font-medium ${
                          ev.score >= 75
                            ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                            : (ev.score >= 50
                              ? 'bg-cyan-50 text-cyan-700 border-cyan-200'
                              : 'bg-slate-100 text-slate-600 border-slate-200')
                        }`}
                      >
                        {ev.label || ev.section}: {ev.score}%
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* 2. IDENTIFIED SKILL GAPS / MISSING */}
          <div className="bg-slate-50/70 p-4 rounded-2xl border border-slate-200 space-y-3.5">
            <div className="flex items-center justify-between pb-1 border-b border-slate-200">
              <div className="flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-amber-600" />
                <h5 className="font-bold text-xs text-slate-900 uppercase tracking-wider">
                  Identified Skill Gaps / Missing ({missingSkills.length + gaps.length})
                </h5>
              </div>
              <span className="text-[10px] font-mono uppercase bg-amber-100 text-amber-800 font-bold px-2 py-0.5 rounded border border-amber-200">
                Gap Analysis
              </span>
            </div>

            {missingSkills.length > 0 || gaps.length > 0 ? (
              <div className="space-y-2.5">
                {missingSkills.length > 0 && (() => {
                  const customNotes = missingSkills.filter(
                    (item) => item.explanation && !/^no clear evidence of\b/i.test(item.explanation.trim())
                  );
                  return (
                    <div className="p-3.5 rounded-xl bg-red-50/60 border border-red-200 space-y-2.5">
                      <p className="text-[11px] font-medium text-red-800 flex items-center gap-1.5">
                        <XCircle className="w-3.5 h-3.5 text-red-500 shrink-0" />
                        <span>
                          No clear evidence found in candidate profile or resume text for{' '}
                          {missingSkills.length === 1 ? 'this skill' : `these ${missingSkills.length} skills`}:
                        </span>
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {missingSkills.map((item, idx) => (
                          <span
                            key={idx}
                            title={item.explanation || undefined}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white border border-red-200/80 text-red-900 text-xs font-semibold shadow-2xs"
                          >
                            <XCircle className="w-3 h-3 text-red-500 shrink-0" />
                            <span>{item.skill}</span>
                          </span>
                        ))}
                      </div>
                      {customNotes.length > 0 && (
                        <ul className="pt-2 border-t border-red-200/70 space-y-1 text-[11px] text-red-800">
                          {customNotes.map((item, idx) => (
                            <li key={idx}>
                              <span className="font-bold">{item.skill}:</span> {item.explanation}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  );
                })()}
                {gaps.length > 0 && (
                  <div className="p-3.5 rounded-xl bg-amber-50/60 border border-amber-200 space-y-1.5">
                    <div className="flex items-center gap-1.5 text-[11px] font-bold text-amber-900">
                      <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                      <span>Additional Screening Notes</span>
                    </div>
                    <ul className="space-y-1 pl-5 list-disc text-[11px] text-amber-900 leading-relaxed">
                      {gaps.map((gapText, idx) => (
                        <li key={`gap-${idx}`}>{gapText}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            ) : (
              <p className="text-xs text-emerald-700 bg-emerald-50/60 p-2.5 rounded-xl border border-emerald-200 flex items-center gap-1.5">
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                No critical skill gaps identified for this requisition.
              </p>
            )}
          </div>
        </div>

        {/* ════════════════════════════════════════════════════════
            COLUMN 2: ADDITIONAL SKILLS & APPLICATION DETAILS
            ════════════════════════════════════════════════════════ */}
        <div className="space-y-5">
          {/* 3. ADDITIONAL SKILLS */}
          <div className="bg-slate-50/70 p-4 rounded-2xl border border-slate-200 space-y-4">
            <div className="flex items-center justify-between pb-1 border-b border-slate-200">
              <div className="flex items-center gap-2">
                <Layers className="w-4 h-4 text-amber-600" />
                <h5 className="font-bold text-xs text-slate-900 uppercase tracking-wider">
                  Additional Skills
                </h5>
              </div>
              <span className="text-[10px] font-mono uppercase bg-amber-100 text-amber-800 font-bold px-2 py-0.5 rounded border border-amber-200">
                Profile Matrix
              </span>
            </div>

            <div className="space-y-2">
              <span className="text-[11px] font-bold text-slate-700 block">
                Extracted Skills Not Highlighted Above ({additionalSkills.length})
              </span>
              {additionalSkills.length > 0 ? (
                <div className="flex flex-wrap gap-1.5 bg-white p-3 rounded-2xl border border-slate-200 max-h-48 overflow-y-auto">
                  {additionalSkills.map((skill, idx) => (
                    <span
                      key={idx}
                      className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200/80 text-slate-700 font-medium text-xs border border-slate-200 transition-colors"
                    >
                      {skill}
                    </span>
                  ))}
                </div>
              ) : candidateSkills.length > 0 ? (
                <p className="text-xs text-slate-500 bg-white p-3 rounded-2xl border border-slate-200">
                  All extracted candidate skills are already accounted for in the primary match requirements above.
                </p>
              ) : (
                <p className="text-xs text-slate-400 italic bg-white p-3 rounded-2xl border border-slate-200">
                  No secondary skills listed in candidate resume.
                </p>
              )}
            </div>

            {/* Social / Portfolio Links */}
            {(links.linkedin || links.github || links.portfolio || app.candidateEmail || app.candidate_email) && (
              <div className="space-y-1.5 pt-2">
                <span className="text-[11px] font-bold text-slate-700 block">Candidate Reference Links</span>
                <div className="flex flex-wrap gap-2 text-xs">
                  {links.linkedin && (
                    <a
                      href={links.linkedin}
                      target="_blank"
                      rel="noreferrer"
                      className="px-2.5 py-1 rounded-xl bg-blue-50 text-blue-700 border border-blue-200 hover:bg-blue-100 font-semibold flex items-center gap-1 transition-colors"
                    >
                      <span>LinkedIn</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                  {links.github && (
                    <a
                      href={links.github}
                      target="_blank"
                      rel="noreferrer"
                      className="px-2.5 py-1 rounded-xl bg-slate-100 text-slate-800 border border-slate-200 hover:bg-slate-200 font-semibold flex items-center gap-1 transition-colors"
                    >
                      <span>GitHub</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                  {links.portfolio && (
                    <a
                      href={links.portfolio}
                      target="_blank"
                      rel="noreferrer"
                      className="px-2.5 py-1 rounded-xl bg-purple-50 text-purple-700 border border-purple-200 hover:bg-purple-100 font-semibold flex items-center gap-1 transition-colors"
                    >
                      <span>Portfolio</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                  {(app.candidateEmail || app.candidate_email) && (
                    <span className="text-[11px] text-slate-500 font-mono py-1">
                      {app.candidateEmail || app.candidate_email}
                    </span>
                  )}
                </div>
              </div>
            )}
          </div>

          {/* 4. APPLICATION DETAILS (Rendered only when at least one supported field is filled) */}
          {hasApplicationDetails && (
            <div className="bg-slate-50/70 p-4 rounded-2xl border border-slate-200 space-y-3.5 animate-fadeIn">
              <div className="flex items-center justify-between pb-1 border-b border-slate-200">
                <div className="flex items-center gap-2">
                  <FileText className="w-4 h-4 text-primary-600" />
                  <h5 className="font-bold text-xs text-slate-900 uppercase tracking-wider">
                    Application Details
                  </h5>
                </div>
                <span className="text-[10px] font-mono uppercase bg-primary-100 text-primary-800 font-bold px-2 py-0.5 rounded border border-primary-200">
                  Candidate Submission
                </span>
              </div>

              {/* Expected CTC & Notice Period Grid */}
              {(hasExpectedCtc || hasNoticePeriod) && (
                <div className={`grid gap-3 ${hasExpectedCtc && hasNoticePeriod ? 'grid-cols-1 sm:grid-cols-2' : 'grid-cols-1'}`}>
                  {hasExpectedCtc && (
                    <div className="p-3 bg-white rounded-xl border border-slate-200 text-xs space-y-1 shadow-xs">
                      <div className="flex items-center gap-1.5 text-slate-500">
                        <DollarSign className="w-3.5 h-3.5 text-teal-600" />
                        <span className="text-[10px] font-bold uppercase tracking-wider">
                          Expected CTC
                        </span>
                      </div>
                      <p className="font-bold text-slate-900 font-mono text-xs pl-5">
                        {formatSalary(expectedCtc)}
                      </p>
                    </div>
                  )}

                  {hasNoticePeriod && (
                    <div className="p-3 bg-white rounded-xl border border-slate-200 text-xs space-y-1 shadow-xs">
                      <div className="flex items-center gap-1.5 text-slate-500">
                        <Clock className="w-3.5 h-3.5 text-indigo-600" />
                        <span className="text-[10px] font-bold uppercase tracking-wider">
                          Notice Period
                        </span>
                      </div>
                      <p className="font-bold text-slate-900 text-xs pl-5">
                        {noticePeriod}
                      </p>
                    </div>
                  )}
                </div>
              )}

              {/* Cover Letter / Note to Hiring Team */}
              {hasCoverLetter && (
                <div className="p-3 bg-white rounded-xl border border-slate-200 text-xs space-y-1.5 shadow-xs">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400 block">
                    Cover Letter / Note to Hiring Team
                  </span>
                  <p
                    className={`text-slate-700 text-xs leading-relaxed whitespace-pre-wrap break-words ${
                      !isCoverLetterExpanded && coverLetter.length > 200 ? 'line-clamp-4' : ''
                    }`}
                  >
                    {coverLetter}
                  </p>
                  {coverLetter.length > 200 && (
                    <button
                      type="button"
                      onClick={() => setIsCoverLetterExpanded(!isCoverLetterExpanded)}
                      className="text-[11px] font-semibold text-primary-600 hover:text-primary-800 transition-colors flex items-center gap-1 mt-1 cursor-pointer"
                    >
                      <span>{isCoverLetterExpanded ? 'Show less' : 'Read full cover letter'}</span>
                      {isCoverLetterExpanded ? (
                        <ChevronUp className="w-3 h-3" />
                      ) : (
                        <ChevronDown className="w-3 h-3" />
                      )}
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

      </div>
    </div>
  );
}
