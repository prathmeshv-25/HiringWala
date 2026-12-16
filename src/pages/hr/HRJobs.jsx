import { useState, useEffect, useCallback } from 'react';
import { Link, useOutletContext } from 'react-router-dom';
import { apiFetch } from '../../config/api';
import {
  PlusCircle, Search, Briefcase, Users, CheckCircle, BrainCircuit,
  RefreshCw, AlertCircle, AlertTriangle, CheckCircle2, XCircle
} from 'lucide-react';
import { formatSalaryRange } from '../../utils/helpers';
import Header from '../../components/layout/Header';
import JobTable from '../../components/jobs/JobTable';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';
import Card from '../../components/ui/Card';
import Modal from '../../components/ui/Modal';
import EmptyState from '../../components/ui/EmptyState';

export default function HRJobs() {
  const { onMenuToggle } = useOutletContext() || {};
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [actionSuccess, setActionSuccess] = useState('');
  const [actionLoading, setActionLoading] = useState(false);

  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('All');

  // Confirmation Modals State
  const [jobToClose, setJobToClose] = useState(null);
  const [closeInput, setCloseInput] = useState('');

  const [jobToDelete, setJobToDelete] = useState(null);
  const [deleteInput, setDeleteInput] = useState('');

  const [jobToReopen, setJobToReopen] = useState(null);

  const fetchJobs = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await apiFetch('/api/jobs/my');
      if (res && res.success && Array.isArray(res.data)) {
        const formatted = res.data.map((j) => ({
          id: j.id,
          title: j.title,
          department: j.department || 'Engineering',
          location: j.location || 'Remote',
          workplaceType: j.workplace_type || 'Remote',
          jobType: j.employment_type || 'Full-Time',
          employmentType: j.employment_type || 'Full-time',
          experienceLevel: j.experience_level || 'Mid Level',
          status: j.status || 'Active',
          applicantsCount: j.applicants_count || 0,
          postedDate: j.created_at ? j.created_at.split('T')[0] : 'Recent',
          skillsRequired: j.skills_required ? j.skills_required.split(', ') : [],
          salaryRange: formatSalaryRange(j.salary_min, j.salary_max),
        }));
        setJobs(formatted);
      } else {
        setJobs([]);
      }
    } catch (err) {
      setError(err.message || 'Failed to load organization jobs from backend.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchJobs();
  }, [fetchJobs]);

  // Direct toggle fallback (used when clicking status badge if closed)
  const handleToggleStatus = (job) => {
    const targetJob = typeof job === 'object' ? job : jobs.find((j) => j.id === job);
    if (!targetJob) return;
    const isCurrentlyActive = targetJob.status === 'Active' || targetJob.status === 'active';
    if (isCurrentlyActive) {
      handleOpenCloseModal(targetJob);
    } else {
      handleOpenReopenModal(targetJob);
    }
  };

  // ── 1. Close Job Opening Flow ─────────────────────────────
  const handleOpenCloseModal = (job) => {
    setJobToClose(job);
    setCloseInput('');
  };

  const handleConfirmClose = async () => {
    if (!jobToClose) return;
    if (closeInput.trim().toLowerCase() !== 'close') {
      alert('Please type "close" to confirm.');
      return;
    }

    setActionLoading(true);
    try {
      await apiFetch(`/api/jobs/${jobToClose.id}/status`, {
        method: 'PATCH',
        body: JSON.stringify({ status: 'Closed' }),
      });

      setJobs((prev) =>
        prev.map((j) => (j.id === jobToClose.id ? { ...j, status: 'Closed' } : j))
      );
      setActionSuccess(`Job opening "${jobToClose.title}" has been successfully closed.`);
      setTimeout(() => setActionSuccess(''), 4500);
      setJobToClose(null);
      setCloseInput('');
    } catch (err) {
      alert(`Error closing job opening: ${err.message}`);
    } finally {
      setActionLoading(false);
    }
  };

  // ── 2. Delete Job Opening Flow ────────────────────────────
  const handleOpenDeleteModal = (job) => {
    setJobToDelete(job);
    setDeleteInput('');
  };

  const handleConfirmDelete = async () => {
    if (!jobToDelete) return;
    if (deleteInput.trim().toLowerCase() !== 'delete') {
      alert('Please type "delete" to confirm.');
      return;
    }

    setActionLoading(true);
    try {
      await apiFetch(`/api/jobs/${jobToDelete.id}`, {
        method: 'DELETE',
      });

      setJobs((prev) => prev.filter((j) => j.id !== jobToDelete.id));
      setActionSuccess(`Job opening "${jobToDelete.title}" was permanently deleted.`);
      setTimeout(() => setActionSuccess(''), 4500);
      setJobToDelete(null);
      setDeleteInput('');
    } catch (err) {
      alert(`Error deleting job opening: ${err.message}`);
    } finally {
      setActionLoading(false);
    }
  };

  // ── 3. Reopen Job Opening Flow ────────────────────────────
  const handleOpenReopenModal = (job) => {
    setJobToReopen(job);
  };

  const handleConfirmReopen = async () => {
    if (!jobToReopen) return;
    setActionLoading(true);
    try {
      await apiFetch(`/api/jobs/${jobToReopen.id}/status`, {
        method: 'PATCH',
        body: JSON.stringify({ status: 'Active' }),
      });

      setJobs((prev) =>
        prev.map((j) => (j.id === jobToReopen.id ? { ...j, status: 'Active' } : j))
      );
      setActionSuccess(`Job opening "${jobToReopen.title}" has been reopened and set to Active.`);
      setTimeout(() => setActionSuccess(''), 4500);
      setJobToReopen(null);
    } catch (err) {
      alert(`Error reopening job opening: ${err.message}`);
    } finally {
      setActionLoading(false);
    }
  };

  const filteredJobs = jobs.filter((job) => {
    if (searchQuery) {
      const q = searchQuery.toLowerCase();
      const matchTitle = (job.title || '').toLowerCase().includes(q);
      const matchDept = (job.department || '').toLowerCase().includes(q);
      const matchLocation = (job.location || '').toLowerCase().includes(q);
      if (!matchTitle && !matchDept && !matchLocation) return false;
    }
    if (statusFilter !== 'All' && job.status.toLowerCase() !== statusFilter.toLowerCase()) {
      return false;
    }
    return true;
  });

  const activeJobsCount = jobs.filter((j) => j.status === 'Active' || j.status === 'active').length;
  const totalApplicants = jobs.reduce((sum, j) => sum + (j.applicantsCount || 0), 0);

  return (
    <div className="space-y-6">
      <Header
        title="Job Postings & Requisitions"
        subtitle="Manage open positions, review applicant volumes, and trigger AI candidate matching"
        onMenuToggle={onMenuToggle}
        showSearch={false}
      />

      {/* Action Notification Banner */}
      {actionSuccess && (
        <div className="flex items-center gap-2.5 p-3.5 bg-emerald-50 border border-emerald-200 rounded-2xl text-emerald-800 text-xs font-semibold animate-fadeIn">
          <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
          <span>{actionSuccess}</span>
        </div>
      )}

      {/* Top Metric Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <Card className="flex items-center gap-4">
          <div className="w-12 h-12 rounded-2xl bg-primary-50 text-primary-600 flex items-center justify-center font-bold">
            <Briefcase className="h-6 w-6" />
          </div>
          <div>
            <p className="text-xs font-semibold text-slate-500">Active Job Postings</p>
            <p className="text-2xl font-extrabold text-slate-900 font-mono">{activeJobsCount}</p>
          </div>
        </Card>

        <Card className="flex items-center gap-4">
          <div className="w-12 h-12 rounded-2xl bg-teal-50 text-teal-600 flex items-center justify-center font-bold">
            <Users className="h-6 w-6" />
          </div>
          <div>
            <p className="text-xs font-semibold text-slate-500">Total Applicants Screened</p>
            <p className="text-2xl font-extrabold text-slate-900 font-mono">{totalApplicants}</p>
          </div>
        </Card>

        <Card className="flex items-center gap-4">
          <div className="w-12 h-12 rounded-2xl bg-purple-50 text-purple-600 flex items-center justify-center font-bold">
            <BrainCircuit className="h-6 w-6" />
          </div>
          <div>
            <p className="text-xs font-semibold text-slate-500">AI Match Engine</p>
            <p className="text-2xl font-extrabold text-emerald-600 font-mono">98.4%</p>
          </div>
        </Card>
      </div>

      {/* Controls Bar: Search + Filter + Create Job CTA */}
      <div className="flex flex-col sm:flex-row items-center justify-between gap-4 bg-white p-4 rounded-2xl border border-slate-200 shadow-xs">
        <div className="flex items-center gap-3 w-full sm:w-auto flex-1 max-w-md">
          <Input
            icon={Search}
            placeholder="Filter jobs by title, dept, or location..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </div>

        <div className="flex items-center gap-2 w-full sm:w-auto">
          <div className="flex bg-slate-100 p-1 rounded-xl border border-slate-200">
            {['All', 'Active', 'Closed'].map((st) => (
              <button
                key={st}
                onClick={() => setStatusFilter(st)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
                  statusFilter === st ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-500 hover:text-slate-900'
                }`}
              >
                {st}
              </button>
            ))}
          </div>

          <Link to="/hr/jobs/create">
            <Button variant="primary" icon={PlusCircle}>
              Post New Position
            </Button>
          </Link>
        </div>
      </div>

      {/* Loading State */}
      {loading && (
        <div className="flex flex-col items-center justify-center py-16 bg-white rounded-2xl border border-slate-200">
          <RefreshCw className="h-8 w-8 text-primary-500 animate-spin mb-3" />
          <p className="text-sm font-semibold text-slate-700">Loading organization job postings…</p>
        </div>
      )}

      {/* Error State */}
      {!loading && error && (
        <div className="p-6 bg-red-50 border border-red-200 rounded-2xl text-center space-y-3">
          <AlertCircle className="h-8 w-8 text-red-500 mx-auto" />
          <h3 className="font-bold text-red-900 text-sm">Failed to Load Job Requisitions</h3>
          <p className="text-xs text-red-700 max-w-md mx-auto">{error}</p>
          <Button size="sm" variant="outline" icon={RefreshCw} onClick={fetchJobs}>
            Try Again
          </Button>
        </div>
      )}

      {/* Content State: Table or Empty */}
      {!loading && !error && (
        jobs.length === 0 ? (
          <EmptyState
            icon={Briefcase}
            title="No job openings posted yet"
            description="Create your first job requisition to publish it for candidates and enable automated AI candidate screening."
            action={
              <Link to="/hr/jobs/create">
                <Button variant="primary" icon={PlusCircle}>
                  Post Your First Opening
                </Button>
              </Link>
            }
          />
        ) : (
          <JobTable
            jobs={filteredJobs}
            onCloseJob={handleOpenCloseModal}
            onReopenJob={handleOpenReopenModal}
            onDelete={handleOpenDeleteModal}
            onToggleStatus={handleToggleStatus}
          />
        )
      )}

      {/* ── MODAL 1: Confirm Close Job Opening (requires typing 'close') ── */}
      {jobToClose && (
        <Modal
          isOpen={!!jobToClose}
          onClose={() => {
            setJobToClose(null);
            setCloseInput('');
          }}
          title="Close Job Opening"
          subtitle={jobToClose.title}
          size="md"
        >
          <div className="space-y-4">
            <div className="p-4 bg-amber-50 border border-amber-200 rounded-2xl flex items-start gap-3">
              <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
              <div className="text-xs text-amber-900 space-y-1">
                <p className="font-bold text-sm">Are you sure you want to close this job opening?</p>
                <p className="text-amber-800 leading-relaxed">
                  Closing this job requisition will set its status to <strong className="font-semibold text-amber-950">Closed</strong>. Candidates will no longer be able to apply or submit resumes. All existing candidate applications, scores, and rankings will remain safe and accessible.
                </p>
              </div>
            </div>

            <div className="space-y-2">
              <label className="block text-xs font-semibold text-slate-700">
                To confirm, please type <span className="font-mono font-bold text-amber-600 bg-amber-50 px-1.5 py-0.5 rounded border border-amber-200">close</span> in the box below:
              </label>
              <input
                type="text"
                value={closeInput}
                onChange={(e) => setCloseInput(e.target.value)}
                placeholder='Type "close" to confirm'
                className="w-full px-3.5 py-2.5 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-amber-500 font-mono"
                autoFocus
              />
            </div>

            <div className="flex justify-end gap-2.5 pt-2">
              <Button
                type="button"
                variant="secondary"
                onClick={() => {
                  setJobToClose(null);
                  setCloseInput('');
                }}
              >
                Cancel
              </Button>
              <Button
                type="button"
                disabled={closeInput.trim().toLowerCase() !== 'close' || actionLoading}
                onClick={handleConfirmClose}
                className="bg-amber-600 hover:bg-amber-700 text-white disabled:opacity-50"
              >
                {actionLoading ? 'Closing Opening…' : 'Confirm & Close Opening'}
              </Button>
            </div>
          </div>
        </Modal>
      )}

      {/* ── MODAL 2: Confirm Delete Job Opening (requires typing 'delete') ── */}
      {jobToDelete && (
        <Modal
          isOpen={!!jobToDelete}
          onClose={() => {
            setJobToDelete(null);
            setDeleteInput('');
          }}
          title="Permanently Delete Job Opening"
          subtitle={jobToDelete.title}
          size="md"
        >
          <div className="space-y-4">
            <div className="p-4 bg-red-50 border border-red-200 rounded-2xl flex items-start gap-3">
              <AlertCircle className="w-5 h-5 text-red-600 shrink-0 mt-0.5" />
              <div className="text-xs text-red-900 space-y-1">
                <p className="font-bold text-sm">Permanent Deletion Warning</p>
                <p className="text-red-800 leading-relaxed">
                  This action <strong className="font-semibold text-red-950">CANNOT be undone</strong>. The job requisition <strong className="font-semibold text-red-950">"{jobToDelete.title}"</strong> and all its associated pipeline records will be permanently removed from the database.
                </p>
              </div>
            </div>

            <div className="space-y-2">
              <label className="block text-xs font-semibold text-slate-700">
                To confirm permanent deletion, please type <span className="font-mono font-bold text-red-600 bg-red-50 px-1.5 py-0.5 rounded border border-red-200">delete</span> in the box below:
              </label>
              <input
                type="text"
                value={deleteInput}
                onChange={(e) => setDeleteInput(e.target.value)}
                placeholder='Type "delete" to confirm'
                className="w-full px-3.5 py-2.5 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-red-500 font-mono"
                autoFocus
              />
            </div>

            <div className="flex justify-end gap-2.5 pt-2">
              <Button
                type="button"
                variant="secondary"
                onClick={() => {
                  setJobToDelete(null);
                  setDeleteInput('');
                }}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="danger"
                disabled={deleteInput.trim().toLowerCase() !== 'delete' || actionLoading}
                onClick={handleConfirmDelete}
                className="bg-red-600 hover:bg-red-700 text-white disabled:opacity-50"
              >
                {actionLoading ? 'Deleting Job…' : 'Confirm & Permanently Delete'}
              </Button>
            </div>
          </div>
        </Modal>
      )}

      {/* ── MODAL 3: Reopen Job Opening ── */}
      {jobToReopen && (
        <Modal
          isOpen={!!jobToReopen}
          onClose={() => setJobToReopen(null)}
          title="Reopen Job Opening"
          subtitle={jobToReopen.title}
          size="md"
        >
          <div className="space-y-4">
            <div className="p-4 bg-emerald-50 border border-emerald-200 rounded-2xl flex items-start gap-3">
              <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
              <div className="text-xs text-emerald-900 space-y-1">
                <p className="font-bold text-sm">Reopen this job posting?</p>
                <p className="text-emerald-800 leading-relaxed">
                  Reopening will change the job status back to <strong className="font-semibold text-emerald-950">Active</strong>, making it visible to candidates and allowing new applications to be submitted.
                </p>
              </div>
            </div>

            <div className="flex justify-end gap-2.5 pt-2">
              <Button
                type="button"
                variant="secondary"
                onClick={() => setJobToReopen(null)}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="primary"
                disabled={actionLoading}
                onClick={handleConfirmReopen}
              >
                {actionLoading ? 'Reopening…' : 'Confirm & Reopen Position'}
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
