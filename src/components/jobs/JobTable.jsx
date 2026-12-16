import { Link } from 'react-router-dom';
import { Edit, Trash2, Users, BrainCircuit, XCircle, CheckCircle2 } from 'lucide-react';
import Table from '../ui/Table';
import Badge from '../ui/Badge';
import Button from '../ui/Button';

export default function JobTable({ jobs, onToggleStatus, onCloseJob, onReopenJob, onDelete }) {
  const columns = [
    {
      header: 'Job Position & Dept',
      key: 'title',
      render: (val, row) => (
        <div>
          <Link to={`/hr/jobs/${row.id}`} className="font-bold text-slate-900 hover:text-primary-600 transition-colors block">
            {row.title}
          </Link>
          <div className="flex items-center gap-2 text-xs text-slate-500 mt-0.5">
            <span>{row.department}</span>
            <span>•</span>
            <span>{row.location}</span>
          </div>
        </div>
      )
    },
    {
      header: 'Type & Experience',
      key: 'jobType',
      render: (val, row) => (
        <div>
          <Badge variant={row.jobType === 'Full-Time' ? 'primary' : 'purple'} size="sm">
            {row.jobType}
          </Badge>
          <p className="text-xs text-slate-500 mt-1">{row.experienceLevel}</p>
        </div>
      )
    },
    {
      header: 'Applicants & AI Match',
      key: 'applicantsCount',
      render: (val, row) => (
        <div className="flex items-center gap-2">
          <div className="px-2.5 py-1 rounded-xl bg-primary-50 text-primary-700 font-bold text-xs flex items-center gap-1 border border-primary-100">
            <Users className="h-3.5 w-3.5" />
            <span>{val || 0}</span>
          </div>
          <Link to={`/hr/ai-matching?jobId=${row.id}`}>
            <Button size="xs" variant="ai" icon={BrainCircuit}>
              Screening
            </Button>
          </Link>
        </div>
      )
    },
    {
      header: 'Salary Range',
      key: 'salaryRange',
      render: (val) => <span className="font-mono text-xs font-semibold text-emerald-700">{val}</span>
    },
    {
      header: 'Status',
      key: 'status',
      render: (val, row) => {
        const isActive = val === 'Active' || val === 'active';
        return (
          <button
            onClick={() => {
              if (isActive && onCloseJob) {
                onCloseJob(row);
              } else if (!isActive && onReopenJob) {
                onReopenJob(row);
              } else if (onToggleStatus) {
                onToggleStatus(row);
              }
            }}
            className="flex items-center gap-1.5 focus:outline-none cursor-pointer group"
            title={isActive ? 'Click to close job opening' : 'Click to reopen job opening'}
          >
            <Badge variant={isActive ? 'success' : 'default'} size="sm" dot>
              {val}
            </Badge>
          </button>
        );
      }
    },
    {
      header: 'Actions',
      key: 'actions',
      align: 'right',
      render: (val, row) => {
        const isActive = row.status === 'Active' || row.status === 'active';
        return (
          <div className="flex items-center justify-end gap-1.5">
            {isActive ? (
              <button
                onClick={() => onCloseJob ? onCloseJob(row) : (onToggleStatus && onToggleStatus(row))}
                className="px-2 py-1 rounded-lg text-slate-600 hover:text-amber-700 hover:bg-amber-50 transition-colors flex items-center gap-1 border border-slate-200 hover:border-amber-300"
                title="Close Job Opening"
              >
                <XCircle className="h-3.5 w-3.5 text-amber-600" />
                <span className="text-xs font-semibold">Close</span>
              </button>
            ) : (
              <button
                onClick={() => onReopenJob ? onReopenJob(row) : (onToggleStatus && onToggleStatus(row))}
                className="px-2 py-1 rounded-lg text-slate-600 hover:text-emerald-700 hover:bg-emerald-50 transition-colors flex items-center gap-1 border border-slate-200 hover:border-emerald-300"
                title="Reopen Job Opening"
              >
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                <span className="text-xs font-semibold">Reopen</span>
              </button>
            )}

            <Link to={`/hr/jobs/edit/${row.id}`}>
              <button className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors" title="Edit Job">
                <Edit className="h-4 w-4" />
              </button>
            </Link>

            <button
              onClick={() => onDelete && onDelete(row)}
              className="p-1.5 rounded-lg text-slate-400 hover:text-red-600 hover:bg-red-50 transition-colors"
              title="Delete Job"
            >
              <Trash2 className="h-4 w-4" />
            </button>
          </div>
        );
      }
    }
  ];

  return <Table columns={columns} data={jobs} keyField="id" emptyMessage="No jobs found matching filters." />;
}
