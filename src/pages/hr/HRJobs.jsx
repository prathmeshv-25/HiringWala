import { useState, useEffect, useCallback, useRef } from 'react';
import { Link, useOutletContext } from 'react-router-dom';
import { apiFetch } from '../../config/api';
import {
  PlusCircle, Search, Briefcase, Users, FileEdit,
  RefreshCw, AlertCircle, AlertTriangle, CheckCircle2, Clock, Sparkles
} from 'lucide-react';
import { formatSalaryRange } from '../../utils/helpers';
import { normalizeExperienceLevel } from '../../utils/jobNormalization';
import Header from '../../components/layout/Header';
import JobTable from '../../components/jobs/JobTable';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';
import Card from '../../components/ui/Card';
import Modal from '../../components/ui/Modal';
import ConfirmDialog from '../../components/ui/ConfirmDialog';
import EmptyState from '../../components/ui/EmptyState';
import Badge from '../../components/ui/Badge';

function formatShortDate(iso) {
  if (!iso) return 'Recent';
  try {
    return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  } catch {
    return iso.split('T')[0];
  }
}

export default function HRJobs() {
  const { onMenuToggle } = useOutletContext() || {};
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [actionSuccess, setActionSuccess] = useState('');
  const [actionLoading, setActionLoading] = useState(false);
  const [modalError, setModalError] = useState('');

  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('All');

  // Confirmation & Preview Modals State
  const [jobToClose, setJobToClose] = useState(null);
  const [closeInput, setCloseInput] = useState('');

  const [jobToDelete, setJobToDelete] = useState(null);
  const [deleteInput, setDeleteInput] = useState('');

  const [jobToReopen, setJobToReopen] = useState(null);
  const [draftToPreview, setDraftToPreview] = useState(null);
  const mountedRef = useRef(true);
  const fetchSeqRef = useRef(0);
  const activeTimersRef = useRef(new Set());

  const fetchJobs = useCallback(async () => {
    const seq = ++fetchSeqRef.current;
    setLoading(true);
    setError('');
    try {
      const res = await apiFetch('/api/jobs/my');
      if (!mountedRef.current || seq !== fetchSeqRef.current) return;
      if (res && res.success && Array.isArray(res.data)) {
        const formatted = res.data.map((j) => ({
          id: j.id,
          title: j.title,
          department: j.department || 'Engineering',
          location: j.location || '',
          workplaceType: j.workplace_type || 'Remote',
          jobType: j.employment_type || 'Full-Time',
          employmentType: j.employment_type || 'Full-time',
          experienceLevel: normalizeExperienceLevel(j.experience_level),
          status: j.status || 'Active',
          description: j.description || '',
          applicantsCount: j.applicants_count || 0,
          postedDate: j.created_at ? j.created_at.split('T')[0] : 'Recent',
          updatedDate: formatShortDate(j.updated_at || j.created_at),
          skillsRequired: j.skills_required ? j.skills_required.split(', ').filter(Boolean) : [],
          salaryCurrency: j.salary_currency || 'INR',
          salaryRange: formatSalaryRange(j.salary_min, j.salary_max, j.salary_currency || 'INR'),
        }));
        setJobs(formatted);
      } else {
        setJobs([]);
      }
    } catch (err) {
      if (!mountedRef.current || seq !== fetchSeqRef.current) return;
      setError(err.message || 'Failed to load organization jobs from backend.');
    } finally {
      if (mountedRef.current && seq === fetchSeqRef.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    const activeTimers = activeTimersRef.current;
    const timer = setTimeout(() => {
      fetchJobs();
    }, 0);
    return () => {
      mountedRef.current = false;
      clearTimeout(timer);
      activeTimers.forEach(clearTimeout);
      activeTimers.clear();
    };
  }, [fetchJobs]);

  const handleToggleStatus = (job) => {
    const targetJob = typeof job === 'object' ? job : jobs.find((j) => j.id === job);
    if (!targetJob) return;
    const norm = (targetJob.status || '').toLowerCase();
    if (norm === 'draft') {
      handlePublishDraft(targetJob);
    } else if (norm === 'active') {
      handleOpenCloseModal(targetJob);
    } else {
      handleOpenReopenModal(targetJob);
    }
  };

  // ── 1. Close Job Opening Flow ─────────────────────────────
  const handleOpenCloseModal = (job) => {
    setModalError('');
    setJobToClose(job);
    setCloseInput('');
  };

  const handleConfirmClose = async () => {
    if (!jobToClose) return;
    if (closeInput.trim().toLowerCase() !== 'close') {
      setModalError('Please type "close" to confirm.');
      return;
    }

    setActionLoading(true);
    setModalError('');
    try {
      await apiFetch(`/api/jobs/${jobToClose.id}/status`, {
        method: 'PATCH',
        body: JSON.stringify({ status: 'Closed' }),
      });

      setJobs((prev) =>
        prev.map((j) => (j.id === jobToClose.id ? { ...j, status: 'Closed' } : j))
      );
      setActionSuccess(`Job opening "${jobToClose.title}" has been successfully closed.`);
      const t = setTimeout(() => { if (mountedRef.current) setActionSuccess(''); }, 4500);
      activeTimersRef.current.add(t);
      setJobToClose(null);
      setCloseInput('');
    } catch (err) {
      setModalError(err.message || 'Error closing job opening.');
    } finally {
      setActionLoading(false);
    }
  };

  // ── 2. Delete Job / Draft Opening Flow ────────────────────
  const handleOpenDeleteModal = (job) => {
    setModalError('');
    setJobToDelete(job);
    setDeleteInput('');
  };

  const handleConfirmDelete = async () => {
    if (!jobToDelete) return;
    const isDraft = (jobToDelete.status || '').toLowerCase() === 'draft';
    if (!isDraft && deleteInput.trim().toLowerCase() !== 'delete') {
      setModalError('Please type "delete" to confirm.');
      return;
    }

    setActionLoading(true);
    setModalError('');
    try {
      await apiFetch(`/api/jobs/${jobToDelete.id}`, {
        method: 'DELETE',
      });

      setJobs((prev) => prev.filter((j) => j.id !== jobToDelete.id));
      setActionSuccess(
        isDraft
          ? `Draft job "${jobToDelete.title}" has been deleted.`
          : `Job opening "${jobToDelete.title}" was permanently deleted.`
      );
      const t = setTimeout(() => { if (mountedRef.current) setActionSuccess(''); }, 4500);
      activeTimersRef.current.add(t);
      setJobToDelete(null);
      setDeleteInput('');
    } catch (err) {
      setModalError(err.message || 'Error deleting job opening.');
    } finally {
      setActionLoading(false);
    }
  };

  // ── 3. Reopen Job Opening Flow ────────────────────────────
  const handleOpenReopenModal = (job) => {
    setModalError('');
    setJobToReopen(job);
  };

  const handleConfirmReopen = async () => {
    if (!jobToReopen) return;
    setActionLoading(true);
    setModalError('');
    try {
      await apiFetch(`/api/jobs/${jobToReopen.id}/status`, {
        method: 'PATCH',
        body: JSON.stringify({ status: 'Active' }),
      });

      setJobs((prev) =>
        prev.map((j) => (j.id === jobToReopen.id ? { ...j, status: 'Active' } : j))
      );
      setActionSuccess(`Job opening "${jobToReopen.title}" has been reopened and set to Active.`);
      const t = setTimeout(() => { if (mountedRef.current) setActionSuccess(''); }, 4500);
      activeTimersRef.current.add(t);
      setJobToReopen(null);
    } catch (err) {
      setModalError(err.message || 'Error reopening job opening.');
    } finally {
      setActionLoading(false);
    }
  };

  // ── 4. Publish Draft Flow ─────────────────────────────────
  const handlePublishDraft = async (job) => {
    if (!job) return;
    setActionLoading(true);
    setModalError('');
    setError('');
    try {
      const res = await apiFetch(`/api/jobs/${job.id}/publish`, {
        method: 'POST',
      });
      const updated = res?.data;
      setJobs((prev) =>
        prev.map((j) =>
          j.id === job.id
            ? {
                ...j,
                status: 'Active',
                location: updated?.location || j.location || 'Remote',
                updatedDate: formatShortDate(updated?.updated_at || new Date().toISOString()),
              }
            : j
        )
      );
      setDraftToPreview(null);
      setActionSuccess(`Draft "${job.title}" is now live and Active for candidates.`);
      const t = setTimeout(() => { if (mountedRef.current) setActionSuccess(''); }, 4500);
      activeTimersRef.current.add(t);
    } catch (err) {
      if (draftToPreview) {
        setModalError(err.message || 'Complete required fields before publishing.');
      } else {
        setError(err.message || 'Unable to publish draft. Edit the draft to complete required fields.');
      }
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

  const draftJobsCount = jobs.filter((j) => j.status.toLowerCase() === 'draft').length;
  const activeJobsCount = jobs.filter((j) => j.status.toLowerCase() === 'active').length;
  const totalApplicants = jobs.reduce((sum, j) => sum + (j.applicantsCount || 0), 0);

  return (
    <div className="space-y-6">
      <Header
        title="Job Postings & Requisitions"
        subtitle="Manage drafts, active open positions, review applicant volumes, and trigger AI candidate matching"
        onMenuToggle={onMenuToggle}
        showSearch={false}
      />

      {/* Action Notification Banner */}
      {actionSuccess && (
        <div role="status" className="flex items-center gap-2.5 p-3.5 bg-emerald-50 border border-emerald-200 rounded-2xl text-emerald-800 text-xs font-semibold">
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
          <div className="w-12 h-12 rounded-2xl bg-amber-50 text-amber-600 flex items-center justify-center font-bold">
            <FileEdit className="h-6 w-6" />
          </div>
          <div>
            <p className="text-xs font-semibold text-slate-500">Saved Drafts</p>
            <p className="text-2xl font-extrabold text-slate-900 font-mono">{draftJobsCount}</p>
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

        <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
          <div role="tablist" aria-label="Filter jobs by status" className="flex bg-slate-100 p-1 rounded-xl border border-slate-200">
            {['All', 'Draft', 'Active', 'Closed'].map((st) => (
              <button
                key={st}
                type="button"
                role="tab"
                aria-selected={statusFilter === st}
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
        <div role="alert" className="p-6 bg-red-50 border border-red-200 rounded-2xl text-center space-y-3">
          <AlertCircle className="h-8 w-8 text-red-500 mx-auto" />
          <h3 className="font-bold text-red-900 text-sm">Action Required on Job Requisition</h3>
          <p className="text-xs text-red-700 max-w-md mx-auto">{error}</p>
          <Button size="sm" variant="outline" icon={RefreshCw} onClick={fetchJobs}>
            Reload Jobs
          </Button>
        </div>
      )}

      {/* Content State: Table, Filtered Empty, or True Empty */}
      {!loading && !error && (
        jobs.length === 0 ? (
          <EmptyState
            icon={Briefcase}
            title="No job openings posted yet"
            description="Create a job requisition or save a draft before publishing it for candidates."
            action={
              <Link to="/hr/jobs/create">
                <Button variant="primary" icon={PlusCircle}>
                  Post Your First Opening
                </Button>
              </Link>
            }
          />
        ) : filteredJobs.length === 0 ? (
          <EmptyState
            icon={Briefcase}
            title="No matching job openings"
            description="No requisitions match your current search or status filter."
            actionLabel="Reset Filters"
            onAction={() => {
              setSearchQuery('');
              setStatusFilter('All');
            }}
          />
        ) : (
          <JobTable
            jobs={filteredJobs}
            onCloseJob={handleOpenCloseModal}
            onReopenJob={handleOpenReopenModal}
            onDelete={handleOpenDeleteModal}
            onToggleStatus={handleToggleStatus}
            onPreviewDraft={(job) => {
              setModalError('');
              setDraftToPreview(job);
            }}
            onPublishDraft={handlePublishDraft}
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
            setModalError('');
          }}
          title="Close Job Opening"
          description={jobToClose.title}
          size="md"
          loading={actionLoading}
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
              />
            </div>

            {modalError && (
              <div role="alert" className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs font-medium text-red-800">
                {modalError}
              </div>
            )}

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

      {/* ── MODAL 2: Delete Job / Draft Confirmation ── */}
      {jobToDelete && (jobToDelete.status || '').toLowerCase() === 'draft' ? (
        <ConfirmDialog
          isOpen={!!jobToDelete}
          onClose={() => {
            setJobToDelete(null);
            setModalError('');
          }}
          onConfirm={handleConfirmDelete}
          title="Delete Draft Job Opening?"
          description={jobToDelete.title}
          consequences={[
            `This draft ("${jobToDelete.title}") has not been published to candidates.`,
            'Deleting it permanently removes this draft requisition.',
          ]}
          confirmLabel="Delete Draft"
          variant="danger"
          loading={actionLoading}
          error={modalError}
        />
      ) : (
        jobToDelete && (
          <Modal
            isOpen={!!jobToDelete}
            onClose={() => {
              setJobToDelete(null);
              setDeleteInput('');
              setModalError('');
            }}
            title="Permanently Delete Job Opening"
            description={jobToDelete.title}
            size="md"
            loading={actionLoading}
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
                />
              </div>

              {modalError && (
                <div role="alert" className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs font-medium text-red-800">
                  {modalError}
                </div>
              )}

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
        )
      )}

      {/* ── MODAL 3: Reopen Job Opening ── */}
      {jobToReopen && (
        <Modal
          isOpen={!!jobToReopen}
          onClose={() => {
            setJobToReopen(null);
            setModalError('');
          }}
          title="Reopen Job Opening"
          description={jobToReopen.title}
          size="md"
          loading={actionLoading}
        >
          <div className="space-y-4">
            <div className="p-4 bg-emerald-50 border border-emerald-200 rounded-2xl flex items-start gap-3">
              <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
              <div className="text-xs text-emerald-900 space-y-1">
                <p className="font-bold text-sm">Make this opening Active again?</p>
                <p className="text-emerald-800 leading-relaxed">
                  Reopening <strong className="font-semibold text-emerald-950">"{jobToReopen.title}"</strong> will restore it to Active status and allow candidates to view and apply for the position again.
                </p>
              </div>
            </div>

            {modalError && (
              <div role="alert" className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs font-medium text-red-800">
                {modalError}
              </div>
            )}

            <div className="flex justify-end gap-2.5 pt-2">
              <Button type="button" variant="secondary" onClick={() => setJobToReopen(null)}>
                Cancel
              </Button>
              <Button
                type="button"
                variant="primary"
                disabled={actionLoading}
                onClick={handleConfirmReopen}
                className="bg-emerald-600 hover:bg-emerald-700 text-white"
              >
                {actionLoading ? 'Reopening…' : 'Confirm & Reopen Opening'}
              </Button>
            </div>
          </div>
        </Modal>
      )}

      {/* ── MODAL 4: Draft Preview & Publish ── */}
      {draftToPreview && (
        <Modal
          isOpen={!!draftToPreview}
          onClose={() => {
            if (!actionLoading) {
              setDraftToPreview(null);
              setModalError('');
            }
          }}
          title={draftToPreview.title}
          description="Unpublished Draft Preview • Candidates cannot see or apply to this draft until published"
          size="lg"
          loading={actionLoading}
          footer={
            <>
              <Button type="button" variant="secondary" size="sm" onClick={() => setDraftToPreview(null)} disabled={actionLoading}>
                Close
              </Button>
              <Link to={`/hr/jobs/edit/${draftToPreview.id}`}>
                <Button type="button" variant="outline" size="sm" icon={FileEdit} disabled={actionLoading}>
                  Edit Draft
                </Button>
              </Link>
              <Button
                type="button"
                variant="primary"
                size="sm"
                icon={Sparkles}
                loading={actionLoading}
                disabled={actionLoading}
                onClick={() => handlePublishDraft(draftToPreview)}
              >
                Publish Job
              </Button>
            </>
          }
        >
          <div className="space-y-4 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="warning" size="sm">Draft</Badge>
              <Badge variant="primary" size="sm">{draftToPreview.department}</Badge>
              <Badge variant="default" size="sm">{draftToPreview.workplaceType}</Badge>
              <Badge variant="default" size="sm">{draftToPreview.jobType}</Badge>
              <Badge variant="teal" size="sm">{draftToPreview.salaryRange}</Badge>
              <span className="inline-flex items-center gap-1 text-[11px] text-slate-400 ml-auto">
                <Clock className="h-3 w-3" />
                Last updated {draftToPreview.updatedDate}
              </span>
            </div>

            <div className="p-3 bg-slate-50 rounded-xl border border-slate-200">
              <span className="font-semibold text-slate-800 block mb-0.5">Location &amp; Experience</span>
              <span className="text-slate-600">
                {draftToPreview.location || 'Location not set yet'} · {draftToPreview.experienceLevel}
              </span>
            </div>

            {draftToPreview.skillsRequired?.length > 0 && (
              <div>
                <p className="font-bold text-slate-900 mb-1.5">Target Skills</p>
                <div className="flex flex-wrap gap-1.5">
                  {draftToPreview.skillsRequired.map((sk) => (
                    <span key={sk} className="px-2.5 py-1 rounded-lg bg-primary-50 text-primary-700 font-semibold border border-primary-100">
                      {sk}
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div>
              <p className="font-bold text-slate-900 mb-1.5">Job Description</p>
              <p className="p-3.5 bg-slate-50 rounded-xl border border-slate-200 text-slate-700 whitespace-pre-wrap leading-relaxed">
                {draftToPreview.description || 'No description provided yet. Edit draft to add at least 10 characters before publishing.'}
              </p>
            </div>

            {modalError && (
              <div role="alert" className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs font-medium text-red-800 flex items-center gap-2">
                <AlertCircle className="h-4 w-4 text-red-600 shrink-0" />
                <span>{modalError}</span>
              </div>
            )}
          </div>
        </Modal>
      )}
    </div>
  );
}
