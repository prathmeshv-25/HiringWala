import { Star, Quote } from 'lucide-react';
import Avatar from '../ui/Avatar';

export default function Testimonials() {
  const testimonials = [
    {
      quote: "HiringWala reduced our shortlisting time from 2 weeks to 2 hours. The AI skill matrix scoring is spot-on for engineering candidates.",
      name: "Priya Sharma",
      role: "Lead Technical Recruiter",
      company: "TechCorp India",
      rating: 5,
      avatar: "https://images.unsplash.com/photo-1573496359142-b8d87734a5a2?w=150&auto=format&fit=crop&q=80"
    },
    {
      quote: "As a student applying for jobs, HiringWala gave me instant score feedback on my resume. I landed 3 interviews within a week!",
      name: "Aarav Sharma",
      role: "Software Engineer Candidate",
      company: "IIT Bombay Alumni",
      rating: 5,
      avatar: "https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=150&auto=format&fit=crop&q=80"
    },
    {
      quote: "The offer generation and digital acceptance flow is smooth. Candidates get clear timelines and automated interview invites.",
      name: "Vikram Malhotra",
      role: "VP of Engineering",
      company: "InnovateLabs",
      rating: 5,
      avatar: "https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?w=150&auto=format&fit=crop&q=80"
    }
  ];

  return (
    <section className="py-20 bg-slate-50 border-b border-slate-200">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="text-center max-w-2xl mx-auto mb-14">
          <span className="text-xs font-bold uppercase tracking-wider text-indigo-600 bg-indigo-50 px-3 py-1 rounded-full border border-indigo-100">
            Trusted by Leaders & Candidates
          </span>
          <h2 className="text-3xl font-extrabold text-slate-900 tracking-tight mt-3">
            What Our Users Say
          </h2>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
          {testimonials.map((t, idx) => (
            <div key={idx} className="bg-white rounded-2xl p-6 border border-slate-200 shadow-xs hover:shadow-md transition-shadow flex flex-col justify-between">
              <div>
                <div className="flex items-center gap-1 mb-4 text-amber-400">
                  {[...Array(t.rating)].map((_, i) => (
                    <Star key={i} className="h-4 w-4 fill-amber-400" />
                  ))}
                </div>
                <p className="text-slate-700 text-sm italic leading-relaxed mb-6">
                  "{t.quote}"
                </p>
              </div>

              <div className="flex items-center gap-3 pt-4 border-t border-slate-100">
                <Avatar src={t.avatar} name={t.name} size="md" />
                <div>
                  <h4 className="text-sm font-bold text-slate-900">{t.name}</h4>
                  <p className="text-xs text-slate-500">{t.role} • <span className="font-semibold text-slate-700">{t.company}</span></p>
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
