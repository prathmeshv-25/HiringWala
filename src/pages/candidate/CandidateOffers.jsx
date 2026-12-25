import { useState, useEffect, useCallback, useRef } from 'react';
import { useAuth } from '../../context/AuthContext';
import { apiFetch } from '../../config/api';
import {
  Award, CheckCircle2, XCircle, FileText, Sparkles, RefreshCw,
  Building2, Calendar, DollarSign, ArrowRight, HeartHandshake, AlertCircle
} from 'lucide-react';
import Header from '../../components/layout/Header';
import Card from '../../components/ui/Card';
import Badge from '../../components/ui/Badge';
import Button from '../../components/ui/Button';
import ConfirmDialog from '../../components/ui/ConfirmDialog';
import EmptyState from '../../components/ui/EmptyState';
import { formatSalary, formatDate } from '../../utils/helpers';

export default function CandidateOffers() {
  const { firebaseUser } = useAuth();

  const [offers, setOffers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [respondingId, setRespondingId] = useState(null);
  const [responseSuccess, setResponseSuccess] = useState('');
  const [confirmOfferAction, setConfirmOfferAction] = useState(null);
  const [declineReason, setDeclineReason] = useState('');
  const [respondError, setRespondError] = useState('');
  const mountedRef = useRef(true);
  const loadSeqRef = useRef(0);
  const successTimerRef = useRef(null);

  const loadOffers = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError('');

    try {
      const data = await apiFetch('/api/offers/candidate', {}, firebaseUser);
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      if (data && data.success && Array.isArray(data.data)) {
        setOffers(data.data);
      } else {
        setOffers([]);
      }
    } catch (err) {
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setError(err.message || 'Failed to load your offer letters.');
    } finally {
      if (mountedRef.current && seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [firebaseUser]);

  useEffect(() => {
    mountedRef.current = true;
    loadOffers();
    return () => {
      mountedRef.current = false;
      if (successTimerRef.current) clearTimeout(successTimerRef.current);
    };
  }, [loadOffers]);

  // ── Handle Accept / Decline Respond ───────────────────────
  const openRespondConfirm = (offer, responseType) => {
    const offerId = offer.id || offer.offer_id;
    setRespondError('');
    setDeclineReason('');
    setConfirmOfferAction({
      offerId,
      offerTitle: offer.designation || offer.job_title || 'this position',
      companyName: offer.company_name || 'the employer',
      offeredSalary: offer.offered_salary || offer.salary,
      salaryCurrency: offer.salary_currency || 'INR',
      joiningDate: offer.joining_date,
      responseType,
    });
  };

  const handleConfirmOfferResponse = async () => {
    if (!confirmOfferAction || respondingId) return;
    const { offerId, responseType } = confirmOfferAction;
    const trimmedReason = declineReason.trim();

    setRespondingId(offerId);
    setRespondError('');
    try {
      const payload = { response: responseType };
      if (responseType === 'declined' && trimmedReason) {
        payload.reason = trimmedReason;
        payload.candidateNotes = trimmedReason;
      }

      await apiFetch(
        `/api/offers/${offerId}/respond`,
        {
          method: 'POST',
          body: JSON.stringify(payload),
        },
        firebaseUser
      );

      setOffers((prev) =>
        prev.map((o) =>
          (o.id === offerId || o.offer_id === offerId)
            ? {
                ...o,
                status: responseType,
                offer_status: responseType,
                ...(responseType === 'declined' && trimmedReason ? { candidate_notes: trimmedReason } : {}),
              }
            : o
        )
      );
      setResponseSuccess(
        responseType === 'accepted'
          ? 'Offer ACCEPTED! Congratulations on your new position!'
          : 'Offer declined.'
      );
      setConfirmOfferAction(null);
      setDeclineReason('');
      if (successTimerRef.current) clearTimeout(successTimerRef.current);
      successTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setResponseSuccess('');
      }, 5000);
    } catch (err) {
      setRespondError(err.message || 'Failed to update offer response.');
    } finally {
      setRespondingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <Header
        title="My Official Digital Offer Letters"
        subtitle="Review received job offers, compensation packages, joining dates, and accept your offer"
        showSearch={false}
        showNotifications={false}
      />

      {/* Response Alert Banner */}
      {responseSuccess && (
        <div className="flex items-center gap-2.5 p-3.5 bg-emerald-50 border border-emerald-200 rounded-2xl text-emerald-800 text-xs font-semibold animate-fadeIn">
          <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
          <span>{responseSuccess}</span>
        </div>
      )}

      {/* Loading state */}
      {loading && (
        <div className="flex flex-col items-center justify-center py-20 bg-white rounded-2xl border border-slate-200">
          <RefreshCw className="h-8 w-8 animate-spin text-primary-500 mb-3" />
          <p className="text-sm font-semibold text-slate-700">Loading your digital offer letters…</p>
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

      {/* Data List or Empty State */}
      {!loading && !error && (
        offers.length === 0 ? (
          <EmptyState
            icon={Award}
            title="No offer letters received yet"
            description="Complete your scheduled interviews to receive digital offer letters from employers."
          />
        ) : (
          <div className="space-y-6">
            {offers.map((offer) => {
              const offerId = offer.id || offer.offer_id;
              const offerStatus = String(offer.status || offer.offer_status || '').toLowerCase();
              const isAccepted = offerStatus === 'accepted';
              const isDeclined = offerStatus === 'declined' || offerStatus === 'rejected';
              const isExpired = offerStatus === 'expired';
              const isRevoked = offerStatus === 'revoked' || offerStatus === 'withdrawn';
              const isPending = ['sent', 'released', 'pending'].includes(offerStatus);

              return (
                <Card
                  key={offerId}
                  padding="lg"
                  className={`transition-all border-2 ${
                    isAccepted
                      ? 'border-emerald-400 bg-gradient-to-r from-emerald-50/40 via-white to-white'
                      : isDeclined || isRevoked
                      ? 'border-red-200 bg-slate-50'
                      : isExpired
                      ? 'border-slate-200 bg-slate-50'
                      : 'border-primary-200 shadow-xl'
                  }`}
                >
                  <div className="space-y-6">
                    {/* Top Header */}
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-200">
                      <div className="space-y-1">
                        <div className="flex items-center gap-2">
                          <Award className="w-5 h-5 text-emerald-600" />
                          <h3 className="text-xl font-extrabold text-slate-900">
                            {offer.designation || offer.job_title}
                          </h3>
                        </div>
                        <p className="text-xs font-semibold text-slate-600 flex items-center gap-1.5">
                          <Building2 className="w-4 h-4 text-slate-400" />
                          {offer.company_name}
                        </p>
                      </div>

                      <Badge
                        variant={isAccepted ? 'success' : (isDeclined || isRevoked) ? 'danger' : isExpired ? 'default' : 'purple'}
                        size="lg"
                      >
                        {isAccepted
                          ? 'Offer Accepted — Hired!'
                          : isDeclined
                          ? 'Offer Declined'
                          : isExpired
                          ? 'Offer Expired'
                          : isRevoked
                          ? 'Offer Withdrawn'
                          : 'Action Required — Review Offer'}
                      </Badge>
                    </div>

                    {/* Celebration Banner for Accepted Offer */}
                    {isAccepted && (
                      <div className="p-4 bg-emerald-500/10 border border-emerald-500/30 rounded-2xl flex items-center gap-3 text-emerald-900 text-xs font-bold animate-fadeIn">
                        <HeartHandshake className="w-6 h-6 text-emerald-600 shrink-0" />
                        <div>
                          <p className="text-sm font-extrabold text-emerald-900">
                            Congratulations! You Accepted this Offer
                          </p>
                          <p className="text-emerald-700 font-medium">
                            Your application status is now updated to HIRED. Welcome to the team!
                          </p>
                        </div>
                      </div>
                    )}

                    {/* Compensation Details Card */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 bg-slate-50 p-4 rounded-2xl border border-slate-100 text-xs">
                      <div className="p-3 bg-white rounded-xl border border-slate-200/80">
                        <span className="text-slate-400 text-[10px] uppercase font-bold block">
                          Annual Compensation / CTC
                        </span>
                        <span className="text-lg font-extrabold text-emerald-700 font-mono mt-0.5 block">
                          {formatSalary(offer.offered_salary || offer.salary, offer.salary_currency || 'INR')}
                        </span>
                      </div>

                      <div className="p-3 bg-white rounded-xl border border-slate-200/80">
                        <span className="text-slate-400 text-[10px] uppercase font-bold block">
                          Joining Date
                        </span>
                        <span className="text-lg font-extrabold text-slate-900 font-mono mt-0.5 block">
                          {offer.joining_date ? formatDate(offer.joining_date) : 'TBD'}
                        </span>
                      </div>
                    </div>

                    {/* Official Letter Text Preview */}
                    <div className="p-4 bg-slate-900 text-slate-200 rounded-2xl text-xs font-mono whitespace-pre-wrap leading-relaxed border border-slate-800">
                      {offer.offer_letter_text ||
                        `OFFICIAL OFFER OF EMPLOYMENT\n\nDear Candidate,\n\nWe are delighted to extend an offer for ${offer.designation || offer.job_title} at ${offer.company_name}. Compensation: ${formatSalary(offer.offered_salary || offer.salary, offer.salary_currency || 'INR')}.\n\nWelcome!`}
                    </div>

                    {/* Actions for Pending Offer */}
                    {isPending && (
                      <div className="flex flex-col sm:flex-row items-center justify-end gap-3 pt-2">
                        <Button
                          size="md"
                          variant="outline"
                          icon={XCircle}
                          onClick={() => openRespondConfirm(offer, 'declined')}
                          disabled={respondingId === offerId}
                          className="text-red-600 border-red-200 hover:bg-red-50 w-full sm:w-auto"
                        >
                          Decline Offer
                        </Button>

                        <Button
                          size="md"
                          variant="primary"
                          icon={CheckCircle2}
                          onClick={() => openRespondConfirm(offer, 'accepted')}
                          disabled={respondingId === offerId}
                          className="bg-emerald-600 hover:bg-emerald-700 text-white font-bold w-full sm:w-auto shadow-lg shadow-emerald-600/20"
                        >
                          {respondingId === offerId ? 'Accepting…' : 'Accept Official Offer'}
                        </Button>
                      </div>
                    )}
                  </div>
                </Card>
              );
            })}
          </div>
        )
      )}

      <ConfirmDialog
        isOpen={!!confirmOfferAction}
        onClose={() => {
          if (!respondingId) {
            setConfirmOfferAction(null);
            setDeclineReason('');
            setRespondError('');
          }
        }}
        onConfirm={handleConfirmOfferResponse}
        title={
          confirmOfferAction?.responseType === 'accepted'
            ? `Accept Offer from ${confirmOfferAction.companyName}`
            : `Decline Offer from ${confirmOfferAction?.companyName || 'Employer'}`
        }
        description={
          confirmOfferAction
            ? `${confirmOfferAction.offerTitle} • ${formatSalary(confirmOfferAction.offeredSalary, confirmOfferAction.salaryCurrency || 'INR')}${
                confirmOfferAction.joiningDate ? ` • Joining ${formatDate(confirmOfferAction.joiningDate)}` : ''
              }`
            : ''
        }
        consequences={
          confirmOfferAction?.responseType === 'accepted'
            ? [
                'Accepting this official offer finalizes your compensation and joining date.',
                'Your application status will be updated to Hired and the recruiting team will be notified.',
              ]
            : [
                'Declining this offer is permanent and cannot be undone from your portal.',
                'The recruiting team will be notified that you declined this position.',
              ]
        }
        confirmLabel={
          confirmOfferAction?.responseType === 'accepted' ? 'Accept Official Offer' : 'Decline Offer'
        }
        cancelLabel="Review Later"
        variant={confirmOfferAction?.responseType === 'accepted' ? 'success' : 'danger'}
        loading={Boolean(respondingId)}
        error={respondError}
      >
        {confirmOfferAction?.responseType === 'declined' && (
          <div className="space-y-1.5">
            <label htmlFor="offer-decline-reason" className="block text-xs font-semibold text-slate-700">
              Decline Reason <span className="text-slate-400 font-normal">(optional, shared with HR)</span>
            </label>
            <textarea
              id="offer-decline-reason"
              rows={3}
              maxLength={2000}
              value={declineReason}
              disabled={Boolean(respondingId)}
              onChange={(e) => setDeclineReason(e.target.value)}
              placeholder="e.g. Accepted another opportunity, compensation expectations, or relocation timing."
              className="w-full p-2.5 text-xs bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:ring-2 focus:ring-primary-100 focus:outline-none resize-none"
            />
          </div>
        )}
      </ConfirmDialog>
    </div>
  );
}
