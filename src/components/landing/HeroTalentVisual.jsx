import { useState, useRef } from 'react';
import TalentGlobe from './TalentGlobe';

const CANDIDATES = [
  {
    id: 'aarav',
    name: 'Aarav Sharma',
    role: 'Senior Frontend',
    matchBadge: '98%',
    skillPercent: 96,
    expPercent: 92,
    avatar: '/avatars/candidate_aarav.jpg',
    dotColor: 'bg-cyan-400',
    // Top-Left positioning
    position: 'top-4 sm:top-8 left-1 sm:left-4',
    floatClass: 'animate-float-1',
  },
  {
    id: 'priya',
    name: 'Priya Nair',
    role: 'AI / ML Engineer',
    matchBadge: '97%',
    skillPercent: 98,
    expPercent: 95,
    avatar: '/avatars/candidate_priya.jpg',
    dotColor: 'bg-teal-400',
    // Top-Right positioning
    position: 'top-8 sm:top-12 right-1 sm:right-4',
    floatClass: 'animate-float-2',
  },
  {
    id: 'rahul',
    name: 'Rahul Verma',
    role: 'Full Stack AI',
    matchBadge: '95%',
    skillPercent: 94,
    expPercent: 90,
    avatar: '/avatars/candidate_rahul.jpg',
    dotColor: 'bg-indigo-400',
    // Bottom-Left positioning
    position: 'bottom-8 sm:bottom-14 left-0 sm:left-3',
    floatClass: 'animate-float-3',
  },
  {
    id: 'ananya',
    name: 'Ananya Sen',
    role: 'NLP Specialist',
    matchBadge: '96%',
    skillPercent: 97,
    expPercent: 93,
    avatar: '/avatars/candidate_ananya.jpg',
    dotColor: 'bg-purple-400',
    // Bottom-Right positioning
    position: 'bottom-10 sm:bottom-16 right-0 sm:right-3',
    floatClass: 'animate-float-4',
  },
];

export default function HeroTalentVisual() {
  const pulseRef = useRef(null);
  const [activeCandidate, setActiveCandidate] = useState(null);

  const handleCardClick = (id) => {
    setActiveCandidate(id);
    if (pulseRef.current) {
      pulseRef.current();
    }
  };

  return (
    <div className="relative w-full aspect-square max-w-[500px] sm:max-w-[560px] lg:max-w-[600px] flex items-center justify-center select-none">
      {/* 1. Celestial Ambient Glow behind Globe */}
      <div className="absolute inset-8 rounded-full bg-gradient-to-tr from-cyan-500/15 via-indigo-600/20 to-purple-600/15 blur-3xl pointer-events-none" />
      <div className="absolute inset-16 rounded-full bg-teal-400/10 blur-2xl pointer-events-none" />

      {/* 2. Interactive Three.js 3D Talent Network Globe from code.html */}
      <div className="absolute inset-0 w-full h-full pointer-events-auto">
        <TalentGlobe onPulseRef={pulseRef} className="w-full h-full" />
      </div>

      {/* 3. Small Floating Candidate Profile Cards on the Globe (matching reference image) */}
      <div className="absolute inset-0 pointer-events-none z-20">
        {CANDIDATES.map((c) => {
          const isActive = activeCandidate === c.id;

          return (
            <div
              key={c.id}
              onClick={() => handleCardClick(c.id)}
              className={`absolute ${c.position} ${c.floatClass} pointer-events-auto cursor-pointer transition-all duration-300 transform`}
            >
              <div
                className={`flex items-center gap-2.5 sm:gap-3 px-2.5 sm:px-3 py-2 rounded-xl backdrop-blur-md transition-all duration-300 shadow-xl ${
                  isActive
                    ? 'bg-slate-900/95 border border-cyan-400 shadow-[0_0_20px_rgba(34,211,238,0.4)] scale-105 ring-2 ring-cyan-500/40'
                    : 'bg-slate-900/80 border border-cyan-500/30 hover:border-cyan-400 hover:bg-slate-800/90 hover:scale-105 shadow-cyan-950/40'
                }`}
              >
                {/* Avatar with status indicator */}
                <div className="relative shrink-0">
                  <img
                    src={c.avatar}
                    alt={c.name}
                    className="w-9 h-9 sm:w-10 sm:h-10 rounded-lg object-cover ring-1 ring-cyan-500/30"
                    loading="eager"
                  />
                  <span
                    className={`absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full ${c.dotColor} ring-2 ring-slate-900 animate-pulse`}
                  />
                </div>

                {/* Candidate details & mini stat lines (matching image mockup) */}
                <div className="text-left space-y-1">
                  <div className="flex items-center gap-1.5">
                    <p className="text-xs font-semibold text-white tracking-tight leading-none">
                      {c.name}
                    </p>
                    <span className="text-[9px] font-mono px-1 py-0.2 rounded font-bold bg-cyan-950/70 border border-cyan-500/40 text-cyan-300">
                      {c.matchBadge}
                    </span>
                  </div>

                  {/* Two indicator lines matching the image */}
                  <div className="space-y-1 pt-0.5">
                    <div className="h-1 w-12 sm:w-16 bg-slate-700/80 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-gradient-to-r from-teal-400 to-cyan-400 rounded-full shadow-[0_0_8px_rgba(39,224,195,0.7)]"
                        style={{ width: `${c.skillPercent}%` }}
                      />
                    </div>
                    <div className="h-1 w-8 sm:w-11 bg-slate-700/80 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-indigo-400 rounded-full shadow-[0_0_8px_rgba(112,101,245,0.7)]"
                        style={{ width: `${c.expPercent}%` }}
                      />
                    </div>
                  </div>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
