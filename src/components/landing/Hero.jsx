import { Link } from 'react-router-dom';
import { Sparkles, ArrowRight, BrainCircuit, Target, Zap, Mouse, Users, User } from 'lucide-react';
import Button from '../ui/Button';
import HeroTalentVisual from './HeroTalentVisual';

export default function Hero() {
  return (
    <div className="relative overflow-hidden bg-slate-900 text-white pt-8 pb-16 lg:pt-14 lg:pb-24">
      {/* Background gradients & atmospheric lights */}
      <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_top,_var(--tw-gradient-stops))] from-primary-950/40 via-slate-900 to-slate-900 pointer-events-none" />
      <div className="absolute top-1/4 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[650px] h-[650px] bg-primary-500/10 rounded-full blur-3xl pointer-events-none" />
      <div className="absolute top-1/3 right-10 w-96 h-96 bg-cyan-500/10 rounded-full blur-3xl pointer-events-none" />

      <div className="relative max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-10 lg:gap-8 items-center">
          {/* Left Column: Headlines, CTA & Value Props */}
          <div className="lg:col-span-7 space-y-7 text-center lg:text-left z-10">
            {/* Pill Badge */}
            <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-slate-800/80 border border-teal-500/30 text-xs font-semibold text-teal-300 shadow-inner">
              <Sparkles className="h-3.5 w-3.5 text-teal-400" />
              <span className="tracking-wide uppercase font-bold text-[11px]">
                Next-Gen AI Recruitment
              </span>
            </div>

            {/* Main Headline (matching mockup) */}
            <h1 className="text-4xl sm:text-5xl lg:text-6xl font-extrabold tracking-tight text-white leading-tight sm:leading-none">
              Hire the{' '}
              <span className="bg-gradient-to-r from-primary-400 via-teal-300 to-indigo-300 bg-clip-text text-transparent">
                Right Talent.
              </span>
              <br className="hidden sm:inline" /> Faster. Smarter.
              <br className="hidden sm:inline" /> With AI.
            </h1>

            {/* Subheadline */}
            <p className="text-base sm:text-lg text-slate-300 max-w-xl mx-auto lg:mx-0 leading-relaxed font-normal">
              Turn resumes into actionable insights with intelligent candidate matching, explainable ranking, streamlined interviews, and faster hiring decisions.
            </p>

            {/* CTA Buttons */}
            <div className="flex flex-col sm:flex-row items-center justify-center lg:justify-start gap-4 pt-1">
              <Link to="/hr/login" className="w-full sm:w-auto">
                <Button
                  size="xl"
                  className="w-full bg-gradient-to-r from-primary-600 to-indigo-600 hover:from-primary-500 hover:to-indigo-500 text-white font-semibold shadow-lg shadow-primary-600/30"
                >
                  <Users className="h-5 w-5 mr-2" />
                  Recruiter Portal
                  <ArrowRight className="h-5 w-5 ml-2" />
                </Button>
              </Link>
              <Link to="/candidate/login" className="w-full sm:w-auto">
                <Button
                  size="xl"
                  variant="secondary"
                  className="w-full bg-slate-800/90 text-slate-100 border-slate-700 hover:bg-slate-700/90 hover:border-slate-600"
                >
                  <User className="h-5 w-5 mr-2" />
                  Candidate Portal
                  <ArrowRight className="h-5 w-5 ml-2" />
                </Button>
              </Link>
            </div>

            {/* 3 Value Propositions with styled icon boxes (matching mockup) */}
            <div className="pt-3 flex flex-wrap justify-center lg:justify-start gap-4 text-xs text-slate-300">
              <div className="flex items-center gap-2.5 px-3 py-2 rounded-xl bg-slate-800/60 border border-slate-700/60 backdrop-blur-xs">
                <div className="w-7 h-7 rounded-lg bg-teal-500/15 border border-teal-500/30 flex items-center justify-center text-teal-400 shrink-0">
                  <BrainCircuit className="h-4 w-4" />
                </div>
                <div className="text-left">
                  <p className="font-semibold text-white text-[11px] leading-tight">AI-Powered</p>
                  <p className="text-[10px] text-slate-400 leading-tight">Resume Screening</p>
                </div>
              </div>

              <div className="flex items-center gap-2.5 px-3 py-2 rounded-xl bg-slate-800/60 border border-slate-700/60 backdrop-blur-xs">
                <div className="w-7 h-7 rounded-lg bg-cyan-500/15 border border-cyan-500/30 flex items-center justify-center text-cyan-400 shrink-0">
                  <Target className="h-4 w-4" />
                </div>
                <div className="text-left">
                  <p className="font-semibold text-white text-[11px] leading-tight">Explainable</p>
                  <p className="text-[10px] text-slate-400 leading-tight">Candidate Matching</p>
                </div>
              </div>

              <div className="flex items-center gap-2.5 px-3 py-2 rounded-xl bg-slate-800/60 border border-slate-700/60 backdrop-blur-xs">
                <div className="w-7 h-7 rounded-lg bg-indigo-500/15 border border-indigo-500/30 flex items-center justify-center text-indigo-400 shrink-0">
                  <Zap className="h-4 w-4" />
                </div>
                <div className="text-left">
                  <p className="font-semibold text-white text-[11px] leading-tight">Streamlined</p>
                  <p className="text-[10px] text-slate-400 leading-tight">Hiring Workflow</p>
                </div>
              </div>
            </div>
          </div>

          {/* Right Column: 3D Talent Globe with small candidate cards (NO big card) */}
          <div className="lg:col-span-5 relative flex items-center justify-center">
            <HeroTalentVisual />
          </div>
        </div>

        {/* Scroll to explore indicator */}
        <div className="pt-12 hidden lg:flex items-center justify-center gap-2 text-slate-500 text-xs select-none">
          <div className="w-12 h-[1px] bg-gradient-to-r from-transparent to-slate-700" />
          <div className="flex items-center gap-1.5 px-3 py-1 rounded-full border border-slate-800 bg-slate-900/50">
            <Mouse className="w-3.5 h-3.5 text-slate-400 animate-bounce" />
            <span>Scroll to explore</span>
          </div>
          <div className="w-12 h-[1px] bg-gradient-to-l from-transparent to-slate-700" />
        </div>
      </div>
    </div>
  );
}
