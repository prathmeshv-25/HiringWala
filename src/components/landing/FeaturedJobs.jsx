import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { apiFetch } from '../../config/api';
import { MapPin, Briefcase, IndianRupee, DollarSign, Sparkles, ArrowRight, Building2 } from 'lucide-react';
import Card from '../ui/Card';
import Badge from '../ui/Badge';
import Button from '../ui/Button';
import CompanyLogo from '../ui/CompanyLogo';
import { resolveJobCompanyLogoUrl } from '../../utils/companyBranding';
import { formatSalaryRange } from '../../utils/helpers';

export default function FeaturedJobs() {
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let isMounted = true;
    async function loadJobs() {
      try {
        const res = await apiFetch('/api/jobs?limit=4');
        if (isMounted && res && res.success && Array.isArray(res.data)) {
          setJobs(res.data.slice(0, 4));
        }
      } catch (err) {
        console.warn('Featured jobs fetch notice:', err.message);
      } finally {
        if (isMounted) setLoading(false);
      }
    }
    loadJobs();
    return () => { isMounted = false; };
  }, []);

  const featured = jobs;

  return (
    <section className="py-20 bg-slate-50 border-b border-slate-200">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        {/* Header */}
        <div className="flex flex-col md:flex-row md:items-end justify-between mb-12">
          <div>
            <span className="text-xs font-bold uppercase tracking-wider text-primary-600 bg-primary-50 px-3 py-1 rounded-full border border-primary-100">
              Hot Career Opportunities
            </span>
            <h2 className="text-3xl font-extrabold text-slate-900 tracking-tight mt-3">
              Explore Featured Openings
            </h2>
            <p className="text-slate-500 text-sm mt-1 max-w-xl">
              Discover verified roles at top tech companies with transparent salary ranges and instant AI profile matching.
            </p>
          </div>
          <Link to="/candidate/jobs" className="mt-4 md:mt-0">
            <Button variant="outline" icon={ArrowRight}>
              View All Open Positions
            </Button>
          </Link>
        </div>

        {/* Job Cards Grid */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
          {featured.map((job) => {
            const companyName = job.company || job.company_name || 'Company';
            const logoSrc = resolveJobCompanyLogoUrl(job);
            return (
              <Card key={job.id} hover className="flex flex-col justify-between border border-slate-200/80">
                <div>
                  {/* Header info */}
                  <div className="flex items-start justify-between gap-2 mb-3">
                    <CompanyLogo
                      src={logoSrc}
                      name={companyName}
                      size="md"
                      className="h-11 w-11"
                      alt={`${companyName} company logo`}
                    />
                    <Badge variant={job.employment_type || 'Full-Time' === 'Full-Time' ? 'primary' : 'purple'}>
                      {job.employment_type || 'Full-Time'}
                    </Badge>
                  </div>

                  {/* Job Title & Company */}
                  <h3 className="font-bold text-slate-900 text-base line-clamp-1 hover:text-primary-600 transition-colors">
                    {job.title}
                  </h3>
                  <p className="text-xs font-medium text-slate-500 flex items-center gap-1 mt-1">
                    <Building2 className="h-3.5 w-3.5 text-slate-400" />
                    {companyName}
                  </p>

                {/* Location & Salary */}
                <div className="mt-4 space-y-1.5 text-xs text-slate-600">
                  <div className="flex items-center gap-1.5">
                    <MapPin className="h-3.5 w-3.5 text-slate-400" />
                    <span>{job.location} ({job.workplace_type || job.workplaceType || 'Hybrid'})</span>
                  </div>
                  <div className="flex items-center gap-1.5 text-emerald-700 font-semibold">
                    {(() => {
                      const salaryText = job.salaryRange || formatSalaryRange(job.salary_min, job.salary_max, job.salary_currency || 'INR');
                      if (salaryText && !salaryText.toLowerCase().includes('competitive')) {
                        return (
                          <>
                            {salaryText.includes('$') ? (
                              <DollarSign className="h-3.5 w-3.5" />
                            ) : (
                              <IndianRupee className="h-3.5 w-3.5" />
                            )}
                            <span>{salaryText.replace(/^[₹$]\s*/, '')}</span>
                          </>
                        );
                      }
                      return (
                        <>
                          <Sparkles className="h-3.5 w-3.5 text-emerald-600" />
                          <span>Competitive</span>
                        </>
                      );
                    })()}
                  </div>
                </div>

                {/* Required Skills */}
                {(() => {
                  const skills = Array.isArray(job.requiredSkills)
                    ? job.requiredSkills
                    : (typeof job.skills_required === 'string' && job.skills_required.trim()
                        ? job.skills_required.split(',').map((s) => s.trim()).filter(Boolean)
                        : (typeof job.skills === 'string'
                            ? job.skills.split(',').map((s) => s.trim()).filter(Boolean)
                            : (typeof job.skillsRequired === 'string' ? job.skillsRequired.split(',').map((s) => s.trim()).filter(Boolean) : [])));
                  return (
                    <div className="mt-4 flex flex-wrap gap-1.5">
                      {skills.slice(0, 3).map((skill) => (
                        <span key={skill} className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-600 text-[11px] font-medium">
                          {skill}
                        </span>
                      ))}
                      {skills.length > 3 && (
                        <span className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-500 text-[11px]">
                          +{skills.length - 3}
                        </span>
                      )}
                    </div>
                  );
                })()}
              </div>

              {/* Bottom apply CTA */}
              <div className="mt-6 pt-4 border-t border-slate-100 flex items-center justify-between">
                <span className="text-[11px] text-slate-400 font-medium">
                  {job.applicants_count ?? job.applicantsCount ?? 0} applicants
                </span>
                <Link to={`/candidate/jobs/${job.id}`}>
                  <Button size="xs" variant="primary">
                    Apply Now
                  </Button>
                </Link>
              </div>
            </Card>
            );
          })}
        </div>
      </div>
    </section>
  );
}
