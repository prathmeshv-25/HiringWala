import { Search, Filter, X, MapPin, Briefcase, Building2 } from 'lucide-react';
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
  onReset
}) {
  const departments = [
    { value: '', label: 'All Departments' },
    { value: 'Engineering', label: 'Engineering' },
    { value: 'Product', label: 'Product' },
    { value: 'Design', label: 'Design' },
    { value: 'Data Science', label: 'Data Science' },
    { value: 'Marketing', label: 'Marketing' }
  ];

  const jobTypes = [
    { value: '', label: 'All Job Types' },
    { value: 'Full-Time', label: 'Full-Time' },
    { value: 'Internship', label: 'Internship' },
    { value: 'Contract', label: 'Contract' }
  ];

  const experienceLevels = [
    { value: '', label: 'All Experience Levels' },
    { value: 'Entry Level (0-1 yrs)', label: 'Entry Level (0-1 yrs)' },
    { value: 'Mid Level (2-4 yrs)', label: 'Mid Level (2-4 yrs)' },
    { value: 'Senior Level (5+ yrs)', label: 'Senior Level (5+ yrs)' }
  ];

  const workplaceTypes = [
    { value: '', label: 'All Workplace Types' },
    { value: 'Remote', label: 'Remote' },
    { value: 'Hybrid', label: 'Hybrid' },
    { value: 'On-site', label: 'On-site' }
  ];

  const hasActiveFilters = searchQuery || departmentFilter || jobTypeFilter || experienceFilter || workplaceFilter;

  return (
    <div className="bg-white p-4 sm:p-5 rounded-2xl border border-slate-200 shadow-xs mb-8 space-y-4">
      {/* Search Input Bar */}
      <div className="flex flex-col md:flex-row gap-3">
        <div className="flex-1">
          <Input
            icon={Search}
            placeholder="Search by job title, skills (React, Node, Python...), or company..."
            value={searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
            className="bg-slate-50 border-slate-200 focus:bg-white"
          />
        </div>
        {hasActiveFilters && (
          <Button onClick={onReset} variant="ghost" size="md" icon={X} className="text-slate-500">
            Clear Filters
          </Button>
        )}
      </div>

      {/* Filter Select Dropdowns */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 pt-2 border-t border-slate-100">
        <Select
          options={departments}
          value={departmentFilter}
          onChange={(e) => onDepartmentChange(e.target.value)}
          placeholder="Filter Department"
        />
        <Select
          options={jobTypes}
          value={jobTypeFilter}
          onChange={(e) => onJobTypeChange(e.target.value)}
          placeholder="Filter Job Type"
        />
        <Select
          options={experienceLevels}
          value={experienceFilter}
          onChange={(e) => onExperienceChange(e.target.value)}
          placeholder="Experience Level"
        />
        <Select
          options={workplaceTypes}
          value={workplaceFilter}
          onChange={(e) => onWorkplaceChange(e.target.value)}
          placeholder="Workplace Model"
        />
      </div>
    </div>
  );
}
