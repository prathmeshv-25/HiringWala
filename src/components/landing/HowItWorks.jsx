import { FileSearch, BrainCircuit, CalendarCheck, FileCheck, UserCheck, Sparkles, Send } from 'lucide-react';

export default function HowItWorks() {
  const steps = [
    {
      step: '01',
      title: 'Post Position & Define Criteria',
      description: 'Recruiters define job roles, required technical skills, experience levels, and evaluation weights.',
      icon: FileSearch,
      role: 'Recruiter'
    },
    {
      step: '02',
      title: 'NLP Resume Extraction',
      description: 'Candidates apply with one click. HiringWala automatically parses PDF resumes, skills, and projects.',
      icon: BrainCircuit,
      role: 'AI Engine'
    },
    {
      step: '03',
      title: 'Multi-Factor AI Scoring',
      description: 'Algorithms score skill match, semantic relevance, experience, and calculate an overall candidate fit percentage.',
      icon: Sparkles,
      role: 'AI Engine'
    },
    {
      step: '04',
      title: 'Structured Interview Rounds',
      description: 'Schedule technical, HR, and managerial rounds. Capture interviewer evaluations with standardized metrics.',
      icon: CalendarCheck,
      role: 'Recruiter'
    },
    {
      step: '05',
      title: 'Instant Decision & Offer Letter',
      description: 'Finalize top candidates, generate customized offer letters, and send directly to candidates for digital signing.',
      icon: FileCheck,
      role: 'Recruiter'
    }
  ];

  return (
    <section className="py-20 bg-white">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="text-center max-w-3xl mx-auto mb-16">
          <span className="text-xs font-bold uppercase tracking-wider text-teal-700 bg-teal-50 px-3 py-1 rounded-full border border-teal-200">
            End-to-End Recruitment Workflow
          </span>
          <h2 className="text-3xl sm:text-4xl font-extrabold text-slate-900 tracking-tight mt-3">
            How HiringWala Powers Modern Hiring
          </h2>
          <p className="text-slate-500 text-sm sm:text-base mt-2">
            From job posting to offer release — automated, transparent, and driven by intelligent algorithms.
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-5 gap-6 relative">
          {steps.map((item, idx) => {
            const Icon = item.icon;
            return (
              <div key={item.step} className="relative bg-slate-50 rounded-2xl p-6 border border-slate-200 hover:border-primary-300 transition-all hover:shadow-lg flex flex-col justify-between">
                <div>
                  <div className="flex items-center justify-between mb-4">
                    <span className="text-xs font-bold font-mono text-primary-600 bg-primary-100 px-2.5 py-1 rounded-lg">
                      {item.step}
                    </span>
                    <span className="text-[10px] uppercase font-bold text-slate-400">
                      {item.role}
                    </span>
                  </div>

                  <div className="w-12 h-12 rounded-xl bg-white text-primary-600 flex items-center justify-center shadow-xs border border-slate-200 mb-4">
                    <Icon className="h-6 w-6" />
                  </div>

                  <h3 className="font-bold text-slate-900 text-base mb-2">{item.title}</h3>
                  <p className="text-slate-500 text-xs leading-relaxed">{item.description}</p>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
