import { useState, useEffect, useCallback, useRef } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiFetch } from '../../config/api';
import {
  Award, Send, FileText, CheckCircle2, Clock, Sparkles, Building2,
  Users, RefreshCw, Plus, Eye, DollarSign, Calendar, AlertCircle, Check, X
} from 'lucide-react';
import Header from '../../components/layout/Header';
import Card from '../../components/ui/Card';
import Badge from '../../components/ui/Badge';
import Button from '../../components/ui/Button';
import Modal from '../../components/ui/Modal';
import ConfirmDialog from '../../components/ui/ConfirmDialog';
import Input from '../../components/ui/Input';
import Avatar from '../../components/ui/Avatar';
import EmptyState from '../../components/ui/EmptyState';
import { formatDate, formatSalary } from '../../utils/helpers';

function getLocalDateInputValue(offsetDays = 0) {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

export default function HROffers() {
  const { firebaseUser } = useAuth();
  const [searchParams] = useSearchParams();
  const queryAppId = searchParams.get('applicationId');

  const [jobs, setJobs] = useState([]);
  const [candidates, setCandidates] = useState([]);
  const [selectedJobId, setSelectedJobId] = useState('all');
  const [offers, setOffers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [actionSuccess, setActionSuccess] = useState('');
  const [releaseTarget, setReleaseTarget] = useState(null);
  const [releasingOffer, setReleasingOffer] = useState(false);
  const [releaseError, setReleaseError] = useState('');

  // Issue Offer Modal
  const [showDraftModal, setShowDraftModal] = useState(false);
  const [draftError, setDraftError] = useState('');
  const [draftAppId, setDraftAppId] = useState('');
  const [offeredSalary, setOfferedSalary] = useState('₹16 LPA');
  const [joiningDate, setJoiningDate] = useState(() => getLocalDateInputValue(14));
  const [expiryDate, setExpiryDate] = useState(() => getLocalDateInputValue(7));
  const [designation, setDesignation] = useState('Senior Software Engineer');
  const [offerText, setOfferText] = useState('');
  const [isSubmittingDraft, setIsSubmittingDraft] = useState(false);

  // Letter Preview Modal
  const [previewOffer, setPreviewOffer] = useState(null);
  const mountedRef = useRef(true);
  const loadSeqRef = useRef(0);
  const successTimerRef = useRef(null);

  // ── Load Metadata: Requisitions & Candidates ────────────────
  const fetchMetadata = useCallback(async () => {
    try {
      const [jobsRes, candsRes] = await Promise.all([
        apiFetch('/api/jobs/my', {}, firebaseUser).catch(() => ({ data: [] })),
        apiFetch('/api/recruiter/candidates', {}, firebaseUser).catch(() => ({ data: [] })),
      ]);

      const loadedJobs = Array.isArray(jobsRes.data) ? jobsRes.data : [];
      setJobs(loadedJobs);

      const loadedCands = Array.isArray(candsRes.data) ? candsRes.data : [];
      setCandidates(loadedCands);
      if (loadedCands.length > 0) {
        const preselected = queryAppId
          ? loadedCands.find((c) => String(c.applicationId || c.id) === String(queryAppId))
          : null;
        if (preselected) {
          setDraftAppId(preselected.applicationId || preselected.id);
          setDesignation(preselected.jobTitle || 'Software Engineer');
        } else if (!draftAppId) {
          setDraftAppId(loadedCands[0].applicationId || loadedCands[0].id);
          setDesignation(loadedCands[0].jobTitle || 'Software Engineer');
        }
      }
    } catch (_) {}
  }, [firebaseUser, draftAppId, queryAppId]);

  useEffect(() => {
    fetchMetadata();
  }, [fetchMetadata]);

  // ── Load Offers ─────────────────────────────────────────────
  const loadOffers = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError('');

    try {
      const endpoint = selectedJobId && selectedJobId !== 'all'
        ? `/api/offers/job/${selectedJobId}`
        : '/api/offers';

      const result = await apiFetch(endpoint, {}, firebaseUser);
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      if (result && result.success && Array.isArray(result.data)) {
        setOffers(result.data);
      } else {
        setOffers([]);
      }
    } catch (err) {
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setError(err.message || 'Failed to load offers.');
    } finally {
      if (mountedRef.current && seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [selectedJobId, firebaseUser]);

  useEffect(() => {
    mountedRef.current = true;
    loadOffers();
    return () => {
      mountedRef.current = false;
      if (successTimerRef.current) clearTimeout(successTimerRef.current);
    };
  }, [loadOffers]);

  // ── Submit Offer Letter ─────────────────────────────────────
  const handleDraftSubmit = async (e) => {
    e.preventDefault();
    setDraftError('');

    if (!draftAppId || !offeredSalary.trim() || !joiningDate || !designation.trim()) {
      setDraftError('Please select a candidate and enter designation, compensation, and joining date.');
      return;
    }

    const salaryTrimmed = offeredSalary.trim();
    if (/-\s*\d/.test(salaryTrimmed)) {
      setDraftError('Offered compensation must be a positive amount.');
      return;
    }
    const salaryNums = (salaryTrimmed.match(/\d[\d,]*(?:\.\d+)?/g) || []).map((n) => parseFloat(n.replace(/,/g, '')));
    if (salaryNums.length === 0 || Math.max(...salaryNums) <= 0) {
      setDraftError('Please include a positive numeric compensation amount (e.g. ₹16 LPA or $120,000).');
      return;
    }

    const todayStr = getLocalDateInputValue(0);
    if (joiningDate < todayStr) {
      setDraftError('Target start date cannot be in the past.');
      return;
    }
    if (expiryDate && (expiryDate < todayStr || expiryDate > joiningDate)) {
      setDraftError('Offer acceptance deadline must be today or later and on or before the joining date.');
      return;
    }

    setIsSubmittingDraft(true);
    try {
      await apiFetch(
        '/api/offers',
        {
          method: 'POST',
          body: JSON.stringify({
            applicationId: draftAppId,
            offeredSalary: offeredSalary.trim(),
            joiningDate,
            expiryDate: expiryDate || undefined,
            designation: designation.trim(),
            offerText: offerText.trim() || undefined,
          }),
        },
        firebaseUser
      );

      await loadOffers();
      setShowDraftModal(false);
      setActionSuccess('Official digital offer letter issued and dispatched to candidate successfully!');
      if (successTimerRef.current) clearTimeout(successTimerRef.current);
      successTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setActionSuccess('');
      }, 4000);
    } catch (err) {
      setDraftError(err.message || 'Failed to issue offer letter. Please try again.');
    } finally {
      setIsSubmittingDraft(false);
    }
  };

  // ── Release Offer ───────────────────────────────────────────
  const handleReleaseOffer = (offer) => {
    const id = typeof offer === 'object' ? (offer.id || offer.offer_id) : offer;
    setReleaseError('');
    setReleaseTarget(
      typeof offer === 'object'
        ? {
            id,
            candidateName: offer.candidate_name || 'the candidate',
            position: offer.designation || offer.job_title || 'this role',
            salary: offer.offered_salary,
            salaryCurrency: offer.salary_currency || 'INR',
          }
        : { id, candidateName: 'the candidate', position: 'this role', salaryCurrency: 'INR' }
    );
  };

  const handleConfirmReleaseOffer = async () => {
    if (!releaseTarget || releasingOffer) return;
    setReleasingOffer(true);
    setReleaseError('');
    try {
      await apiFetch(
        `/api/offers/${releaseTarget.id}/release`,
        {
          method: 'POST',
        },
        firebaseUser
      );

      setReleaseTarget(null);
      await loadOffers();
      setActionSuccess('Offer letter released and dispatched to candidate!');
      if (successTimerRef.current) clearTimeout(successTimerRef.current);
      successTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setActionSuccess('');
      }, 4000);
    } catch (err) {
      setReleaseError(err.message || 'Failed to release offer.');
    } finally {
      setReleasingOffer(false);
    }
  };

  return (
    <div className="space-y-6">
      <Header
        title="Employment Decision & Digital Offer Letters"
        subtitle="Draft official employment offer letters, set compensation packages & start dates, and dispatch offers to candidates"
        showSearch={false}
      />

      {/* Action Success Alert */}
      {actionSuccess && (
        <div role="status" aria-live="polite" className="flex items-center gap-2 p-3.5 bg-emerald-50 border border-emerald-200 rounded-2xl text-emerald-800 text-xs font-semibold animate-fadeIn">
          <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" aria-hidden="true" />
          <span>{actionSuccess}</span>
        </div>
      )}

      {/* Action Bar */}
      <div className="flex flex-col sm:flex-row items-center justify-between gap-4 bg-white p-4 rounded-2xl border border-slate-200 shadow-xs">
        <div className="flex items-center gap-3 w-full sm:w-auto">
          <select
            aria-label="Filter offers by job requisition"
            value={selectedJobId}
            onChange={(e) => setSelectedJobId(e.target.value)}
            className="px-3 py-2 text-xs bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none"
          >
            <option value="all">All Requisitions ({jobs.length})</option>
            {jobs.map((j) => (
              <option key={j.id} value={j.id}>
                {j.title}
              </option>
            ))}
          </select>
        </div>

        <Button
          variant="primary"
          icon={Plus}
          onClick={() => {
            setDraftError('');
            setShowDraftModal(true);
          }}
          disabled={candidates.length === 0}
        >
          Issue New Offer Letter
        </Button>
      </div>

      {/* Loading state */}
      {loading && (
        <div className="flex flex-col items-center justify-center py-20 bg-white rounded-2xl border border-slate-200">
          <RefreshCw className="h-8 w-8 text-primary-500 animate-spin mb-3" />
          <p className="text-sm font-semibold text-slate-700">Loading offer letters…</p>
        </div>
      )}

      {/* Error state */}
      {!loading && error && (
        <div role="alert" className="p-8 bg-red-50 border border-red-200 rounded-2xl text-center space-y-3 max-w-md mx-auto my-6">
          <AlertCircle className="h-8 w-8 text-red-500 mx-auto" aria-hidden="true" />
          <h3 className="font-bold text-red-900 text-sm">Error Loading Offers</h3>
          <p className="text-xs text-red-700">{error}</p>
          <Button type="button" size="sm" variant="outline" icon={RefreshCw} onClick={loadOffers}>
            Try Again
          </Button>
        </div>
      )}

      {/* Offer Cards List or Empty State */}
      {!loading && !error && (
        offers.length === 0 ? (
          selectedJobId !== 'all' ? (
            <EmptyState
              icon={Award}
              title="No offer letters for this requisition"
              description="No offers have been issued for the selected job opening yet."
              actionLabel="Show All Requisitions"
              onAction={() => setSelectedJobId('all')}
            />
          ) : (
            <EmptyState
              icon={Award}
              title="No offer letters issued yet"
              description={
                candidates.length === 0
                  ? "No candidates have applied yet. Once applicants pass interview screening, you can issue official offer letters."
                  : "No offer letters issued yet. Click 'Issue New Offer Letter' to generate an employment offer."
              }
              action={
                candidates.length > 0 ? (
                  <Button type="button" variant="primary" icon={Plus} onClick={() => { setDraftError(''); setShowDraftModal(true); }}>
                    Issue New Offer Letter
                  </Button>
                ) : undefined
              }
            />
          )
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {offers.map((offer) => {
              const offerId = offer.id || offer.offer_id;
              const statusNorm = String(offer.status || offer.offer_status || 'sent').toLowerCase();
              const isAccepted = statusNorm === 'accepted';
              const isDeclined = statusNorm === 'declined' || statusNorm === 'rejected';
              const isDraft = statusNorm === 'draft';
              const isExpired = statusNorm === 'expired';
              const isRevoked = statusNorm === 'revoked' || statusNorm === 'withdrawn';
              const isSent = statusNorm === 'sent' || statusNorm === 'released' || statusNorm === 'pending';
              const statusBadgeText = isAccepted
                ? 'ACCEPTED'
                : isDeclined
                ? 'DECLINED'
                : isDraft
                ? 'DRAFT'
                : isExpired
                ? 'EXPIRED'
                : isRevoked
                ? 'WITHDRAWN'
                : 'OFFER SENT';

              return (
                <Card key={offerId} padding="md" className="space-y-4 border border-slate-200">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <Avatar name={offer.candidate_name || 'Candidate'} size="md" />
                      <div>
                        <h4 className="font-bold text-slate-900 text-sm">{offer.candidate_name || 'Candidate'}</h4>
                        <p className="text-xs text-primary-700 font-semibold">{offer.designation || offer.job_title}</p>
                        <p className="text-[11px] text-slate-400">{offer.candidate_email}</p>
                      </div>
                    </div>
                    <Badge
                      variant={isAccepted ? 'success' : (isDeclined || isRevoked) ? 'danger' : isSent ? 'indigo' : 'default'}
                      size="sm"
                    >
                      {statusBadgeText}
                    </Badge>
                  </div>

                  <div className="p-3 bg-slate-50 rounded-xl space-y-2 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="text-slate-500 font-medium">Annual Compensation:</span>
                      <span className="font-mono font-bold text-emerald-700">{formatSalary(offer.offered_salary, offer.salary_currency || 'INR') || 'Competitive'}</span>
                    </div>

                    <div className="flex items-center justify-between">
                      <span className="text-slate-500 font-medium">Target Start Date:</span>
                      <span className="font-mono text-slate-800">{offer.joining_date ? formatDate(offer.joining_date) : 'TBD'}</span>
                    </div>

                    {offer.expiry_date && (
                      <div className="flex items-center justify-between">
                        <span className="text-slate-500 font-medium">Offer Expiry:</span>
                        <span className="font-mono text-slate-800">{formatDate(offer.expiry_date)}</span>
                      </div>
                    )}
                  </div>

                  {/* Actions Bar */}
                  <div className="flex items-center justify-between pt-2 border-t border-slate-100">
                    <Button
                      size="xs"
                      variant="outline"
                      icon={Eye}
                      onClick={() => setPreviewOffer(offer)}
                    >
                      Preview Letter
                    </Button>

                    <div className="flex items-center gap-2">
                      {isDraft && (
                        <Button
                          size="xs"
                          variant="primary"
                          icon={Send}
                          onClick={() => handleReleaseOffer(offer)}
                        >
                          Release Offer
                        </Button>
                      )}
                      {isAccepted && (
                        <span className="text-xs font-bold text-emerald-700 flex items-center gap-1">
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" /> Candidate Hired
                        </span>
                      )}
                    </div>
                  </div>
                </Card>
              );
            })}
          </div>
        )
      )}

      {/* ── Modal: Issue Offer Letter ── */}
      {showDraftModal && (
        <Modal
          isOpen={showDraftModal}
          onClose={() => {
            if (!isSubmittingDraft) {
              setShowDraftModal(false);
              setDraftError('');
            }
          }}
          loading={isSubmittingDraft}
          title="Issue Official Employment Offer Letter"
          size="md"
        >
          <form onSubmit={handleDraftSubmit} className="space-y-4 text-xs">
            {draftError && (
              <div role="alert" className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-medium">
                {draftError}
              </div>
            )}

            <div>
              <label htmlFor="offer-candidate-select" className="block font-semibold text-slate-700 mb-1">
                Select Candidate / Application *
              </label>
              <select
                id="offer-candidate-select"
                value={draftAppId}
                onChange={(e) => {
                  const val = e.target.value;
                  setDraftAppId(val);
                  const selectedCand = candidates.find((c) => (c.applicationId || c.id) === val);
                  if (selectedCand) setDesignation(selectedCand.jobTitle || 'Software Engineer');
                }}
                className="w-full p-2.5 bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none"
                required
              >
                {candidates.map((c) => (
                  <option key={c.applicationId} value={c.applicationId}>
                    {c.name} — {c.jobTitle} ({c.email})
                  </option>
                ))}
              </select>
            </div>

            <Input
              label="Official Role Designation"
              value={designation}
              onChange={(e) => setDesignation(e.target.value)}
              placeholder="e.g. Senior Software Engineer"
              required
            />

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <Input
                label="Annual Compensation (CTC)"
                value={offeredSalary}
                onChange={(e) => setOfferedSalary(e.target.value)}
                placeholder="e.g. ₹18 LPA or $120,000"
                required
              />

              <div>
                <label htmlFor="offer-joining-date" className="block font-semibold text-slate-700 mb-1">Target Start Date *</label>
                <input
                  id="offer-joining-date"
                  type="date"
                  min={new Date().toISOString().slice(0, 10)}
                  value={joiningDate}
                  onChange={(e) => setJoiningDate(e.target.value)}
                  className="w-full p-2 bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none text-xs"
                  required
                />
              </div>
            </div>

            <div>
              <label htmlFor="offer-expiry-date" className="block font-semibold text-slate-700 mb-1">Offer Acceptance Deadline</label>
              <input
                id="offer-expiry-date"
                type="date"
                min={new Date().toISOString().slice(0, 10)}
                value={expiryDate}
                onChange={(e) => setExpiryDate(e.target.value)}
                className="w-full p-2 bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none text-xs"
              />
            </div>

            <div>
              <label htmlFor="offer-custom-text" className="block font-semibold text-slate-700 mb-1">Custom Letterhead Content (optional)</label>
              <textarea
                id="offer-custom-text"
                rows={4}
                value={offerText}
                onChange={(e) => setOfferText(e.target.value)}
                placeholder="Leave blank to use official corporate employment template…"
                className="w-full p-2.5 bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none resize-none"
              />
            </div>

            <div className="flex gap-2 justify-end pt-3 border-t border-slate-100">
              <Button type="button" variant="outline" size="sm" onClick={() => setShowDraftModal(false)} disabled={isSubmittingDraft}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" size="sm" loading={isSubmittingDraft}>
                {isSubmittingDraft ? 'Sending Offer…' : 'Send & Issue Offer'}
              </Button>
            </div>
          </form>
        </Modal>
      )}

      {/* ── Modal: Offer Letter Preview ── */}
      {previewOffer && (
        <Modal
          isOpen={!!previewOffer}
          onClose={() => setPreviewOffer(null)}
          title="Digital Offer Letter"
          size="lg"
        >
          <div className="space-y-4 p-4 bg-slate-50 rounded-2xl border border-slate-200 text-xs">
            <div className="border-b border-slate-200 pb-4 flex items-center justify-between">
              <div>
                <h3 className="font-extrabold text-slate-900 text-base">HiringWala Corporate Offer Letter</h3>
                <p className="text-slate-500">Official Employment Documentation</p>
              </div>
              <Badge variant={previewOffer.status === 'accepted' ? 'success' : 'indigo'}>
                {(previewOffer.status || 'SENT').toUpperCase()}
              </Badge>
            </div>

            <div className="space-y-1">
              <p><strong>To:</strong> {previewOffer.candidate_name}</p>
              <p><strong>Email:</strong> {previewOffer.candidate_email}</p>
              <p><strong>Position:</strong> {previewOffer.designation || previewOffer.job_title}</p>
              <p><strong>Offered Compensation:</strong> <span className="font-bold text-emerald-700">{formatSalary(previewOffer.offered_salary, previewOffer.salary_currency || 'INR')}</span></p>
              <p><strong>Joining Date:</strong> {formatDate(previewOffer.joining_date)}</p>
            </div>

            <div className="p-4 bg-white rounded-xl border border-slate-200 whitespace-pre-wrap leading-relaxed font-serif text-slate-800">
              {previewOffer.offer_letter_text ||
                `OFFICIAL OFFER OF EMPLOYMENT\n\nDear ${previewOffer.candidate_name},\n\nWe are delighted to extend an offer of employment for the position of ${previewOffer.designation || previewOffer.job_title}. Your compensation package will be ${formatSalary(previewOffer.offered_salary, previewOffer.salary_currency || 'INR')}, with an anticipated joining date of ${formatDate(previewOffer.joining_date)}.\n\nWelcome to the team!`}
            </div>

            <div className="flex justify-end pt-2">
              <Button size="sm" variant="outline" onClick={() => setPreviewOffer(null)}>
                Close Preview
              </Button>
            </div>
          </div>
        </Modal>
      )}

      <ConfirmDialog
        isOpen={!!releaseTarget}
        onClose={() => {
          if (!releasingOffer) {
            setReleaseTarget(null);
            setReleaseError('');
          }
        }}
        onConfirm={handleConfirmReleaseOffer}
        title="Release Official Offer Letter"
        description={
          releaseTarget
            ? `Dispatch offer for ${releaseTarget.position} to ${releaseTarget.candidateName}${
                releaseTarget.salary ? ` (${formatSalary(releaseTarget.salary, releaseTarget.salaryCurrency || 'INR')})` : ''
              }?`
            : ''
        }
        consequences={[
          'The candidate will immediately receive an offer notification and be able to accept or decline.',
          'Application status moves to Offer Extended in your hiring pipeline.',
        ]}
        confirmLabel="Release Offer"
        variant="primary"
        loading={releasingOffer}
        error={releaseError}
      />
    </div>
  );
}
