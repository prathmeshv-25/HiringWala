import { Search, X } from 'lucide-react';
import Input from '../ui/Input';
import Select from '../ui/Select';
import Button from '../ui/Button';

export default function JobFilters({
  searchQuery,
  onSearchChange,
  departmentFilter,
  onDepartmentChange,
  jobTypeFilter,
  onJobTypeChange,
  experienceFilter,
  onExperienceChange,
  workplaceFilter,
  onWorkplaceChange,
  locationFilter = '',
  onLocationChange,
  salaryFilter = '',
  onSalaryChange,
  skillFilter = '',
  onSkillChange,
  departmentsList = [],
  locationsList = [],
  skillsList = [],
  onReset
}) {
  const canonicalDepartments = ['Engineering', 'AI Research', 'Product', 'Design', 'Data Science', 'Marketing', 'Sales'];
  const mergedDepartments = Array.from(new Set([...canonicalDepartments, ...departmentsList.filter(Boolean)]));
  const departments = [
    { value: '', label: 'All Departments' },
    ...mergedDepartments.map((d) => ({ value: d, label: d })),
  ];

  const jobTypes = [
    { value: '', label: 'All Job Types' },
    { value: 'Full-Time', label: 'Full-Time' },
    { value: 'Part-Time', label: 'Part-Time' },
    { value: 'Internship', label: 'Internship' },
    { value: 'Contract', label: 'Contract' },
  ];

  const experienceLevels = [
    { value: '', label: 'All Experience Levels' },
    { value: 'Entry', label: 'Entry Level (0-1 yrs)' },
    { value: 'Mid', label: 'Mid Level (2-4 yrs)' },
    { value: 'Senior', label: 'Senior Level (5+ yrs)' },
    { value: 'Lead', label: 'Lead / Manager (8+ yrs)' },
  ];

  const workplaceTypes = [
    { value: '', label: 'All Workplace Types' },
    { value: 'Remote', label: 'Remote' },
    { value: 'Hybrid', label: 'Hybrid' },
    { value: 'On-site', label: 'On-site' },
  ];

  const locations = [
    { value: '', label: 'All Locations' },
    ...Array.from(new Set(locationsList.filter(Boolean))).map((loc) => ({ value: loc, label: loc })),
  ];

  const salaryOptions = [
    { value: '', label: 'All Salaries' },
    { value: 'disclosed', label: 'Disclosed Salary Only' },
    { value: '6', label: '₹6+ LPA / $40k+' },
    { value: '12', label: '₹12+ LPA / $80k+' },
    { value: '20', label: '₹20+ LPA / $120k+' },
  ];

  const skillOptions = [
    { value: '', label: 'All Skills' },
    ...Array.from(new Set(skillsList.filter(Boolean))).map((sk) => ({ value: sk, label: sk })),
  ];

  const salaryLabelMap = {
    disclosed: 'Disclosed Salary',
    '6': '₹6+ LPA / $40k+',
    '12': '₹12+ LPA / $80k+',
    '20': '₹20+ LPA / $120k+',
  };

  const activeChips = [
    searchQuery && { key: 'search', label: `Search: "${searchQuery}"`, onClear: () => onSearchChange('') },
    departmentFilter && { key: 'dept', label: `Dept: ${departmentFilter}`, onClear: () => onDepartmentChange('') },
    jobTypeFilter && { key: 'type', label: `Type: ${jobTypeFilter}`, onClear: () => onJobTypeChange('') },
    experienceFilter && { key: 'exp', label: `Exp: ${experienceFilter}`, onClear: () => onExperienceChange('') },
    workplaceFilter && { key: 'mode', label: `Work: ${workplaceFilter}`, onClear: () => onWorkplaceChange('') },
    locationFilter && onLocationChange && { key: 'loc', label: `Location: ${locationFilter}`, onClear: () => onLocationChange('') },
    salaryFilter && onSalaryChange && { key: 'sal', label: `Salary: ${salaryLabelMap[salaryFilter] || salaryFilter}`, onClear: () => onSalaryChange('') },
    skillFilter && onSkillChange && { key: 'skill', label: `Skill: ${skillFilter}`, onClear: () => onSkillChange('') },
  ].filter(Boolean);

  return (
    <div className="bg-white p-4 sm:p-5 rounded-2xl border border-slate-200 shadow-xs mb-8 space-y-4">
      {/* Search Input Bar */}
      <div className="flex flex-col md:flex-row gap-3">
        <div className="flex-1">
          <Input
            icon={Search}
            aria-label="Search jobs by title, skills, or company"
            placeholder="Search by title, skills (React, Python...), or company..."
            value={searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
            className="bg-slate-50 border-slate-200 focus:bg-white"
          />
        </div>
        {activeChips.length > 0 && (
          <Button onClick={onReset} variant="ghost" size="md" icon={X} className="text-slate-600 shrink-0">
            Clear All
          </Button>
        )}
      </div>

      {/* Filter Select Dropdowns (stacks single column cleanly on mobile) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7 gap-3 pt-2 border-t border-slate-100">
        <Select
          aria-label="Filter by department"
          options={departments}
          value={departmentFilter}
          onChange={(e) => onDepartmentChange(e.target.value)}
          placeholder="Department"
        />
        <Select
          aria-label="Filter by job type"
          options={jobTypes}
          value={jobTypeFilter}
          onChange={(e) => onJobTypeChange(e.target.value)}
          placeholder="Job Type"
        />
        <Select
          aria-label="Filter by experience level"
          options={experienceLevels}
          value={experienceFilter}
          onChange={(e) => onExperienceChange(e.target.value)}
          placeholder="Experience"
        />
        <Select
          aria-label="Filter by workplace model"
          options={workplaceTypes}
          value={workplaceFilter}
          onChange={(e) => onWorkplaceChange(e.target.value)}
          placeholder="Workplace"
        />
        {onLocationChange && (
          <Select
            aria-label="Filter by location"
            options={locations}
            value={locationFilter}
            onChange={(e) => onLocationChange(e.target.value)}
            placeholder="Location"
          />
        )}
        {onSalaryChange && (
          <Select
            aria-label="Filter by minimum salary"
            options={salaryOptions}
            value={salaryFilter}
            onChange={(e) => onSalaryChange(e.target.value)}
            placeholder="Salary"
          />
        )}
        {onSkillChange && (
          <Select
            aria-label="Filter by required skill"
            options={skillOptions}
            value={skillFilter}
            onChange={(e) => onSkillChange(e.target.value)}
            placeholder="Skill"
          />
        )}
      </div>

      {/* Removable Active Filter Chips */}
      {activeChips.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 pt-1">
          <span className="text-[11px] font-semibold text-slate-500">Active:</span>
          {activeChips.map((chip) => (
            <button
              key={chip.key}
              type="button"
              onClick={chip.onClear}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-primary-50 hover:bg-primary-100 text-primary-700 text-xs font-semibold border border-primary-200 transition-colors cursor-pointer"
            >
              <span>{chip.label}</span>
              <X className="h-3 w-3" aria-hidden="true" />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
