import { Link } from 'react-router-dom';
import { Sparkles, Heart } from 'lucide-react';

export default function Footer() {
  return (
    <footer className="bg-slate-900 text-slate-400 py-12 border-t border-slate-800 text-sm">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="grid grid-cols-1 md:grid-cols-4 gap-8 pb-10 border-b border-slate-800">
          {/* Brand Info */}
          <div className="space-y-4 md:col-span-1">
            <Link to="/" className="flex items-center gap-2.5">
              <img src="/favicon.svg" alt="HiringWala" className="w-8 h-8 object-contain" />
              <span className="font-bold text-xl text-white tracking-tight">HiringWala</span>
            </Link>
            <p className="text-xs text-slate-400 leading-relaxed">
              AI-powered recruitment and candidate evaluation platform modeled for commercial efficiency and candidate discovery.
            </p>
          </div>

          {/* Recruiters */}
          <div>
            <h4 className="text-xs font-bold text-white uppercase tracking-wider mb-3">For Employers</h4>
            <ul className="space-y-2 text-xs">
              <li><Link to="/hr/jobs/create" className="hover:text-white transition-colors">Post a Job</Link></li>
              <li><Link to="/hr/ai-matching" className="hover:text-white transition-colors">AI Candidate Screening</Link></li>
              <li><Link to="/hr/interviews" className="hover:text-white transition-colors">Schedule Interviews</Link></li>
              <li><Link to="/hr/analytics" className="hover:text-white transition-colors">Recruitment Analytics</Link></li>
            </ul>
          </div>

          {/* Candidates */}
          <div>
            <h4 className="text-xs font-bold text-white uppercase tracking-wider mb-3">For Candidates</h4>
            <ul className="space-y-2 text-xs">
              <li><Link to="/candidate/jobs" className="hover:text-white transition-colors">Browse Job Openings</Link></li>
              <li><Link to="/candidate/applications" className="hover:text-white transition-colors">Track Applications</Link></li>
              <li><Link to="/candidate/profile" className="hover:text-white transition-colors">Build AI Profile</Link></li>
              <li><Link to="/candidate/offers" className="hover:text-white transition-colors">View Offer Letters</Link></li>
            </ul>
          </div>

          {/* Quick Portal Links */}
          <div>
            <h4 className="text-xs font-bold text-white uppercase tracking-wider mb-3">Portals</h4>
            <div className="space-y-2">
              <Link to="/hr/login" className="block px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-white text-xs font-medium transition-colors border border-slate-700">
                Log in as Recruiter / HR →
              </Link>
              <Link to="/candidate/login" className="block px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-teal-300 text-xs font-medium transition-colors border border-slate-700">
                Log in as Candidate →
              </Link>
            </div>
          </div>
        </div>

        {/* Bottom copyright */}
        <div className="pt-8 flex flex-col sm:flex-row items-center justify-between gap-4 text-xs">
          <p>© {new Date().getFullYear()} HiringWala Inc. All rights reserved.</p>
          <p className="flex items-center gap-1 text-slate-500">
            Engineered with <Heart className="h-3.5 w-3.5 text-red-500 fill-red-500" /> for Next-Gen Hiring
          </p>
        </div>
      </div>
    </footer>
  );
}
