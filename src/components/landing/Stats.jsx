import { Zap, Target, TrendingUp, Users } from 'lucide-react';

export default function Stats() {
  const stats = [
    { label: 'AI Screening Accuracy', value: '98.4%', change: '+14% vs manual', icon: Target },
    { label: 'Time-to-Hire Reduction', value: '4.2x Faster', change: 'Avg 6 days vs 25 days', icon: Zap },
    { label: 'Verified Candidates', value: '50,000+', change: 'From top tier institutions', icon: Users },
    { label: 'Offer Acceptance Rate', value: '91.2%', change: '+22% industry benchmark', icon: TrendingUp },
  ];

  return (
    <section className="py-16 bg-gradient-to-r from-slate-900 via-primary-950 to-slate-900 text-white border-y border-slate-800">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-8">
          {stats.map((stat, idx) => {
            const Icon = stat.icon;
            return (
              <div key={idx} className="text-center sm:text-left space-y-2 p-4 rounded-xl bg-slate-800/40 border border-slate-800">
                <div className="inline-flex p-2.5 rounded-xl bg-primary-500/20 text-primary-400 mb-1">
                  <Icon className="h-5 w-5" />
                </div>
                <h3 className="text-3xl sm:text-4xl font-extrabold tracking-tight font-mono text-white">
                  {stat.value}
                </h3>
                <p className="text-sm font-semibold text-slate-200">{stat.label}</p>
                <p className="text-xs text-teal-400 font-medium">{stat.change}</p>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
