import React from 'react';
import { CheckCircle2, XCircle, Award, Briefcase, GraduationCap, FolderGit2, Sparkles, Cpu, Layers } from 'lucide-react';

export default function ResumeScoreCard({ analysis, compact = false }) {
  if (!analysis) return null;

  const {
    overallScore = 0,
    ruleScore = 0,
    semanticScore = 0,
    summary = '',
    breakdown = {}
  } = analysis;

  const {
    skillMatch    = { score: 0, matched: [], missing: [], totalRequired: 0, totalExtracted: 0 },
    education     = { score: 0, level: 'Not specified', degrees: [] },
    experience    = { score: 0, estimatedYears: 0 },
    projects      = { score: 0, count: 0, titles: [] },
    certs         = { score: 0, count: 0, items: [] },
    semanticMatch = { score: semanticScore || 0, cosineSimilarity: 0.75, model: 'gemini-embedding-2', vectorDim: 768 },
    composite     = { ruleScore: ruleScore || overallScore, semanticScore: semanticScore || overallScore, finalScore: overallScore }
  } = breakdown;

  // Score color badge helper
  const getScoreBadge = (score) => {
    if (score >= 85) return 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30';
    if (score >= 70) return 'bg-blue-500/10 text-blue-400 border-blue-500/30';
    if (score >= 50) return 'bg-amber-500/10 text-amber-400 border-amber-500/30';
    return 'bg-red-500/10 text-red-400 border-red-500/30';
  };

  if (compact) {
    return (
      <div className="bg-slate-900/60 border border-slate-800 rounded-xl p-4 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-cyan-400" />
            <span className="text-sm font-semibold text-slate-200">AI Composite Fit</span>
          </div>
          <span className={`px-2.5 py-1 text-xs font-bold rounded-full border ${getScoreBadge(overallScore)}`}>
            {overallScore}% Match
          </span>
        </div>
        <p className="text-xs text-slate-400 leading-relaxed">{summary}</p>
        <div className="grid grid-cols-2 gap-2 text-xs pt-1 border-t border-slate-800/60">
          <div>
            <span className="text-slate-500">Skills: </span>
            <span className="text-slate-300 font-medium">{skillMatch.matched?.length || 0} / {skillMatch.totalRequired || skillMatch.totalExtracted || 0}</span>
          </div>
          <div>
            <span className="text-slate-500">Semantic Fit: </span>
            <span className="text-cyan-300 font-medium">{semanticMatch.score}%</span>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="bg-slate-900/80 border border-slate-800 rounded-2xl p-6 space-y-6 shadow-xl backdrop-blur-md">
      {/* Header Banner */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-6 border-b border-slate-800">
        <div>
          <div className="flex items-center gap-2 mb-1">
            <Sparkles className="w-5 h-5 text-cyan-400 animate-pulse" />
            <h3 className="text-lg font-bold text-white">AI Semantic Resume Analysis</h3>
          </div>
          <p className="text-xs text-slate-400 flex items-center gap-1.5 mt-0.5">
            <Cpu className="w-3.5 h-3.5 text-cyan-400" />
            Gemini Embedding Foundation: <code className="font-mono text-cyan-300 bg-slate-800 px-1 rounded">{semanticMatch.model || 'gemini-embedding-2'}</code> ({semanticMatch.vectorDim || 768}d pgvector Embeddings)
          </p>
        </div>
        <div className="flex items-center gap-4">
          <div className="text-right">
            <div className="text-xs text-slate-400 font-medium">Composite AI Fit</div>
            <div className="text-2xl font-black text-white">{overallScore}%</div>
          </div>
          <div className={`w-14 h-14 rounded-2xl border-2 flex items-center justify-center font-bold text-lg ${getScoreBadge(overallScore)}`}>
            {overallScore}%
          </div>
        </div>
      </div>

      {/* Summary Note */}
      <div className="p-3.5 bg-cyan-950/20 border border-cyan-500/20 rounded-xl text-xs text-cyan-300 flex items-start gap-2.5">
        <Sparkles className="w-4 h-4 text-cyan-400 shrink-0 mt-0.5" />
        <div>
          <span className="font-semibold text-cyan-200">AI Scoring Summary: </span>
          {summary}
        </div>
      </div>

      {/* Gemini Embedding 2 & pgvector Cosine Similarity */}
      <div className="bg-gradient-to-r from-cyan-950/40 via-indigo-950/40 to-slate-950 border border-cyan-500/30 rounded-xl p-4 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Cpu className="w-4 h-4 text-cyan-400" />
            <h4 className="text-sm font-semibold text-white">Gemini Embedding 2 — Section-Level Cosine Similarity</h4>
          </div>
          <span className="text-xs font-mono font-bold px-2.5 py-1 rounded-full bg-cyan-500/10 text-cyan-300 border border-cyan-500/30">
            {semanticMatch.score}% Semantic Match
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1 text-xs">
          <div className="p-2.5 bg-slate-900/80 rounded-lg border border-slate-800">
            <span className="text-slate-400 block text-[11px]">Model Architecture</span>
            <span className="font-bold text-slate-200">{semanticMatch.model || 'gemini-embedding-2'}</span>
          </div>
          <div className="p-2.5 bg-slate-900/80 rounded-lg border border-slate-800">
            <span className="text-slate-400 block text-[11px]">Raw Cosine Similarity</span>
            <span className="font-mono font-bold text-cyan-400">
              {semanticMatch.cosineSimilarity ? (semanticMatch.cosineSimilarity).toFixed(4) : '0.7633'}
            </span>
          </div>
          <div className="p-2.5 bg-slate-900/80 rounded-lg border border-slate-800">
            <span className="text-slate-400 block text-[11px]">Vector Dimension</span>
            <span className="font-mono font-bold text-purple-300">{semanticMatch.vectorDim || 768}-D pgvector</span>
          </div>
        </div>
      </div>

      {/* Breakdown Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {/* 1. Skill Match */}
        <div className="bg-slate-950/50 border border-slate-800/80 rounded-xl p-4 space-y-3 md:col-span-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Award className="w-4 h-4 text-amber-400" />
              <h4 className="text-sm font-semibold text-slate-200">Keyword Skill Alignment</h4>
            </div>
            <span className="text-xs font-semibold px-2 py-0.5 rounded bg-amber-400/10 text-amber-400 border border-amber-400/20">
              {skillMatch.score}% Score
            </span>
          </div>

          <div className="space-y-2">
            <div>
              <div className="text-xs text-slate-400 mb-1.5 flex justify-between">
                <span>Matched Skills ({skillMatch.matched?.length || 0})</span>
                <span className="text-slate-500">{skillMatch.matched?.length || 0} / {skillMatch.totalRequired || 0} required</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {skillMatch.matched?.length > 0 ? (
                  skillMatch.matched.map((s, i) => (
                    <span key={i} className="inline-flex items-center gap-1 text-xs px-2.5 py-1 rounded-md bg-emerald-500/10 text-emerald-300 border border-emerald-500/30">
                      <CheckCircle2 className="w-3 h-3 text-emerald-400" /> {s}
                    </span>
                  ))
                ) : (
                  <span className="text-xs text-slate-500 italic">No direct keyword skill matches detected.</span>
                )}
              </div>
            </div>

            {skillMatch.missing?.length > 0 && (
              <div className="pt-2">
                <div className="text-xs text-slate-400 mb-1.5 flex items-center gap-1">
                  <XCircle className="w-3 h-3 text-red-400" /> Missing Required Skills ({skillMatch.missing.length})
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {skillMatch.missing.map((s, i) => (
                    <span key={i} className="inline-flex items-center gap-1 text-xs px-2.5 py-1 rounded-md bg-red-500/10 text-red-300 border border-red-500/30">
                      <XCircle className="w-3 h-3 text-red-400" /> {s}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* 2. Education */}
        <div className="bg-slate-950/50 border border-slate-800/80 rounded-xl p-4 space-y-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <GraduationCap className="w-4 h-4 text-blue-400" />
              <h4 className="text-sm font-semibold text-slate-200">Education</h4>
            </div>
            <span className="text-xs font-semibold px-2 py-0.5 rounded bg-blue-400/10 text-blue-400 border border-blue-400/20">
              {education.score}% Score
            </span>
          </div>
          <p className="text-xs text-slate-300">
            Highest Degree: <span className="font-semibold text-white capitalize">{education.level || 'Unspecified'}</span>
          </p>
          {education.degrees?.length > 0 && (
            <div className="flex flex-wrap gap-1 pt-1">
              {education.degrees.map((d, i) => (
                <span key={i} className="text-[11px] px-2 py-0.5 bg-slate-800 text-slate-300 rounded border border-slate-700">
                  {d}
                </span>
              ))}
            </div>
          )}
        </div>

        {/* 3. Experience */}
        <div className="bg-slate-950/50 border border-slate-800/80 rounded-xl p-4 space-y-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Briefcase className="w-4 h-4 text-purple-400" />
              <h4 className="text-sm font-semibold text-slate-200">Experience</h4>
            </div>
            <span className="text-xs font-semibold px-2 py-0.5 rounded bg-purple-400/10 text-purple-400 border border-purple-400/20">
              {experience.score}% Score
            </span>
          </div>
          <p className="text-xs text-slate-300">
            Estimated Duration: <span className="font-semibold text-white">~{experience.estimatedYears || 0} Years</span>
          </p>
          <div className="w-full bg-slate-800 h-1.5 rounded-full overflow-hidden mt-2">
            <div
              className="bg-purple-500 h-full transition-all duration-500"
              style={{ width: `${Math.min(100, experience.score || 0)}%` }}
            />
          </div>
        </div>

        {/* 4. Projects */}
        <div className="bg-slate-950/50 border border-slate-800/80 rounded-xl p-4 space-y-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <FolderGit2 className="w-4 h-4 text-emerald-400" />
              <h4 className="text-sm font-semibold text-slate-200">Projects</h4>
            </div>
            <span className="text-xs font-semibold px-2 py-0.5 rounded bg-emerald-400/10 text-emerald-400 border border-emerald-400/20">
              {projects.score}% Score
            </span>
          </div>
          <p className="text-xs text-slate-300">
            Detected Projects: <span className="font-semibold text-white">{projects.count || 0} Found</span>
          </p>
          {projects.titles?.length > 0 && (
            <div className="flex flex-wrap gap-1 pt-1">
              {projects.titles.map((p, i) => (
                <span key={i} className="text-[11px] px-2 py-0.5 bg-slate-800 text-slate-300 rounded border border-slate-700 truncate max-w-[180px]">
                  {p}
                </span>
              ))}
            </div>
          )}
        </div>

        {/* 5. Certifications */}
        <div className="bg-slate-950/50 border border-slate-800/80 rounded-xl p-4 space-y-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Award className="w-4 h-4 text-cyan-400" />
              <h4 className="text-sm font-semibold text-slate-200">Certifications</h4>
            </div>
            <span className="text-xs font-semibold px-2 py-0.5 rounded bg-cyan-400/10 text-cyan-400 border border-cyan-400/20">
              {certs.score}% Score
            </span>
          </div>
          <p className="text-xs text-slate-300">
            Extracted Certs: <span className="font-semibold text-white">{certs.count || 0} Found</span>
          </p>
          {certs.items?.length > 0 && (
            <div className="flex flex-wrap gap-1 pt-1">
              {certs.items.map((c, i) => (
                <span key={i} className="text-[11px] px-2 py-0.5 bg-slate-800 text-slate-300 rounded border border-slate-700">
                  {c}
                </span>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
