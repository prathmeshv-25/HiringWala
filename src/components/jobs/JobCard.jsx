import { Link } from 'react-router-dom';
import { MapPin, Briefcase, IndianRupee, DollarSign, Sparkles, Building2, Clock, Calendar, CheckCircle2 } from 'lucide-react';
import Card from '../ui/Card';
import Badge from '../ui/Badge';
import Button from '../ui/Button';
import CompanyLogo from '../ui/CompanyLogo';
import { resolveJobCompanyLogoUrl } from '../../utils/companyBranding';
import { formatDate } from '../../utils/helpers';

export default function JobCard({ job, isCandidate = true, isApplied = false, backSearch = '' }) {
  const getWorkplaceBadgeVariant = (type) => {
    if (type === 'Remote') return 'teal';
    if (type === 'Hybrid') return 'purple';
    return 'default';
  };

  const applied = Boolean(isApplied || job?.isApplied);
  const searchSuffix = backSearch || job?.backSearch || '';
  const companyName = job?.company || job?.company_name || 'Company';
  const logoSrc = resolveJobCompanyLogoUrl(job);
  const salaryStr = job?.salaryRange || 'Competitive';
  const isUsdSalary = salaryStr.includes('$');
  const displaySkills = (job?.requiredSkills || []).slice(0, 4);
  const remainingSkillsCount = Math.max(0, (job?.requiredSkills || []).length - 4);
  const detailHref = searchSuffix ? `/candidate/jobs/${job.id}${searchSuffix}` : `/candidate/jobs/${job.id}`;

  return (
    <Card hover className="flex flex-col justify-between border border-slate-200 shadow-xs hover:border-primary-300 transition-all">
      <div>
        {/* Top Header: Logo, Company & Badges */}
        <div className="flex items-start justify-between gap-3 mb-3">
          <div className="flex items-center gap-3 min-w-0">
            <CompanyLogo
              src={logoSrc}
              name={companyName}
              size="md"
              alt={`${companyName} company logo`}
            />
            <div className="min-w-0">
              <h3 className="font-bold text-slate-900 text-base leading-snug hover:text-primary-600 transition-colors">
                <Link to={isCandidate ? detailHref : '/hr/jobs'}>
                  {job.title}
                </Link>
              </h3>
              <p className="text-xs font-semibold text-slate-500 flex items-center gap-1 mt-0.5 truncate">
                <Building2 className="h-3.5 w-3.5 text-slate-400 shrink-0" aria-hidden="true" />
                <span className="truncate">{companyName}</span>
              </p>
            </div>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            {applied && (
              <Badge variant="success" size="sm">
                Applied
              </Badge>
            )}
            <Badge variant={getWorkplaceBadgeVariant(job.workplaceType)}>
              {job.workplaceType}
            </Badge>
          </div>
        </div>

        {/* Job Metadata Pills */}
        <div className="grid grid-cols-2 gap-2 my-4 p-3 bg-slate-50 rounded-xl border border-slate-100 text-xs">
          <div className="flex items-center gap-1.5 text-slate-700 min-w-0">
            <MapPin className="h-3.5 w-3.5 text-slate-400 shrink-0" aria-hidden="true" />
            <span className="truncate">{job.location}</span>
          </div>
          <div className="flex items-center gap-1.5 font-semibold text-emerald-700 min-w-0">
            {salaryStr && !salaryStr.toLowerCase().includes('competitive') ? (
              <>
                {isUsdSalary ? (
                  <DollarSign className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                ) : (
                  <IndianRupee className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                )}
                <span className="truncate">{salaryStr.replace(/^[₹$]\s*/, '')}</span>
              </>
            ) : (
              <>
                <Sparkles className="h-3.5 w-3.5 text-emerald-600 shrink-0" aria-hidden="true" />
                <span className="truncate">Competitive</span>
              </>
            )}
          </div>
          <div className="flex items-center gap-1.5 text-slate-700 min-w-0">
            <Briefcase className="h-3.5 w-3.5 text-slate-400 shrink-0" aria-hidden="true" />
            <span className="truncate">{job.experienceLevel}</span>
          </div>
          <div className="flex items-center gap-1.5 text-slate-700 min-w-0">
            <Clock className="h-3.5 w-3.5 text-slate-400 shrink-0" aria-hidden="true" />
            <span className="truncate">{job.jobType}</span>
          </div>
        </div>

        {/* Short Job Description snippet */}
        <p className="text-xs text-slate-600 line-clamp-2 mb-4 leading-relaxed">
          {job.description}
        </p>

        {/* Required Skills tags (capped at 4 for clean visual rhythm) */}
        <div className="flex flex-wrap gap-1.5">
          {displaySkills.map((skill) => (
            <span key={skill} className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 text-[11px] font-medium border border-slate-200/60">
              {skill}
            </span>
          ))}
          {remainingSkillsCount > 0 && (
            <span className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-500 text-[11px] font-semibold">
              +{remainingSkillsCount} more
            </span>
          )}
        </div>
      </div>

      {/* Card Footer CTA */}
      <div className="mt-5 pt-4 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2">
        <span className="text-[11px] text-slate-400 font-medium flex items-center gap-1 whitespace-nowrap">
          <Calendar className="h-3 w-3 shrink-0" aria-hidden="true" />
          Posted {job.postedDate && job.postedDate !== 'Recent' ? formatDate(job.postedDate) : 'Recently'}
        </span>
        <div className="flex items-center gap-2 ml-auto">
          {isCandidate ? (
            <>
              <Link to={detailHref}>
                <Button size="sm" variant="secondary">View Details</Button>
              </Link>
              {applied ? (
                <Link to="/candidate/applications">
                  <Button size="sm" variant="outline" icon={CheckCircle2}>Applied</Button>
                </Link>
              ) : (
                <Link to={`/candidate/apply/${job.id}`}>
                  <Button size="sm" variant="primary">Apply Now</Button>
                </Link>
              )}
            </>
          ) : (
            <Link to="/hr/jobs">
              <Button size="sm" variant="outline">Manage Applicants ({job.applicantsCount || 0})</Button>
            </Link>
          )}
        </div>
      </div>
    </Card>
  );
}
