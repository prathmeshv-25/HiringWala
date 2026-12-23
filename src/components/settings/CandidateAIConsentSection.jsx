import { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Cpu,
  Info,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { apiFetch } from '../../config/api';
import Badge from '../ui/Badge';
import Button from '../ui/Button';
import Card from '../ui/Card';
import ConfirmDialog from '../ui/ConfirmDialog';

function formatDateLabel(iso) {
  if (!iso) return 'Not recorded';
  try {
    return new Date(iso).toLocaleString(undefined, {
      dateStyle: 'medium',
      timeStyle: 'short',
    });
  } catch {
    return iso;
  }
}

export default function CandidateAIConsentSection() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [consent, setConsent] = useState(null);

  // Explicit opt-in checkbox MUST default to false (never preselected)
  const [explicitAgreed, setExplicitAgreed] = useState(false);
  const [granting, setGranting] = useState(false);
  const [actionNotice, setActionNotice] = useState('');

  // Withdrawal modal state
  const [withdrawModalOpen, setWithdrawModalOpen] = useState(false);
  const [withdrawReason, setWithdrawReason] = useState('');
  const [withdrawing, setWithdrawing] = useState(false);
  const [withdrawError, setWithdrawError] = useState('');

  const loadConsent = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await apiFetch('/api/candidate/consent?consent_type=third_party_ai_processing');
      if (res?.data) {
        setConsent(res.data);
        setExplicitAgreed(false);
      }
    } catch (err) {
      setError(err.message || 'Unable to load AI consent settings.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => {
      loadConsent();
    }, 0);
    return () => clearTimeout(timer);
  }, [loadConsent]);

  const handleGrantConsent = async () => {
    if (!explicitAgreed) return;
    setGranting(true);
    setError('');
    setActionNotice('');
    try {
      const policyVersion = consent?.current_policy_version || '2.1';
      const res = await apiFetch('/api/candidate/consent', {
        method: 'POST',
        body: JSON.stringify({
          consent_type: 'third_party_ai_processing',
          agreed: true,
          policy_version: policyVersion,
          provider_scope: 'gemini',
        }),
      });
      if (res?.data) {
        setConsent(res.data);
      }
      setExplicitAgreed(false);
      setActionNotice(
        'Gemini AI processing consent granted (Policy v' + policyVersion + '). Applicable resume extraction and embeddings are enabled.'
      );
    } catch (err) {
      setError(err.message || 'Unable to record consent decision.');
    } finally {
      setGranting(false);
    }
  };

  const handleWithdrawConsent = async () => {
    setWithdrawing(true);
    setWithdrawError('');
    setActionNotice('');
    try {
      const res = await apiFetch('/api/candidate/consent/withdraw', {
        method: 'POST',
        body: JSON.stringify({
          consent_type: 'third_party_ai_processing',
          reason: withdrawReason.trim() || undefined,
        }),
      });
      if (res?.data) {
        setConsent(res.data);
      } else {
        await loadConsent();
      }
      setWithdrawModalOpen(false);
      setWithdrawReason('');
      setActionNotice(
        'Consent withdrawn. Future Google Gemini processing is disabled and stored vector embeddings have been cleared. Historical applications remain intact.'
      );
    } catch (err) {
      setWithdrawError(err.message || 'Failed to withdraw AI consent.');
    } finally {
      setWithdrawing(false);
    }
  };

  if (loading) {
    return (
      <Card padding="lg">
        <div className="py-10 flex items-center justify-center gap-2 text-xs text-slate-500">
          <RefreshCw className="h-4 w-4 animate-spin text-primary-600" />
          <span>Loading Gemini AI consent &amp; privacy settings…</span>
        </div>
      </Card>
    );
  }

  const disclosure = consent?.disclosure || {};
  const isActive = Boolean(consent?.is_active);
  const statusLabelMap = {
    granted: 'Granted & Active',
    withdrawn: 'Withdrawn',
    outdated: 'Policy Update Required',
    not_granted: 'Not Granted',
  };
  const statusText = statusLabelMap[consent?.status] || 'Not Granted';
  const statusBadgeVariant = isActive
    ? 'success'
    : consent?.status === 'withdrawn'
    ? 'warning'
    : 'default';

  const dataProcessedList =
    Array.isArray(disclosure.data_processed) && disclosure.data_processed.length > 0
      ? disclosure.data_processed
      : [
          'Uploaded resume text (PDF/DOCX)',
          'De-identified technical skills, work history, education, and project sections',
          'Private Date of Birth and Gender are excluded from third-party AI processing',
        ];

  const purposesList =
    Array.isArray(disclosure.purposes) && disclosure.purposes.length > 0
      ? disclosure.purposes
      : [
          'Structured resume parsing and profile prefill assistance',
          'Dense vector embedding generation (gemini-embedding-2) for semantic job matching',
        ];

  return (
    <div className="space-y-6">
      {/* Status Overview */}
      <Card padding="lg" className="space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-100 pb-4">
          <div className="flex items-center gap-2.5">
            <Cpu className="h-5 w-5 text-primary-600" />
            <div>
              <h3 className="font-bold text-slate-900 text-sm">
                {disclosure.title || 'Google Gemini AI Processing & Privacy Consent'}
              </h3>
              <p className="text-xs text-slate-500">
                Policy v{consent?.current_policy_version || '2.1'} · Exclusive external provider scope:{' '}
                <strong className="text-slate-700">Google Gemini only</strong>
              </p>
            </div>
          </div>

          <Badge variant={statusBadgeVariant} size="md" dot>
            {statusText}
          </Badge>
        </div>

        {error && (
          <div role="alert" className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs font-medium text-red-800 flex items-center justify-between gap-2">
            <span className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 text-red-600 shrink-0" />
              {error}
            </span>
            <Button size="xs" variant="outline" onClick={loadConsent}>Retry</Button>
          </div>
        )}

        {actionNotice && (
          <div role="status" className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-xs font-semibold text-emerald-800 flex items-start gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
            <span>{actionNotice}</span>
          </div>
        )}

        {/* Audit Timestamps Grid */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
          <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 space-y-1">
            <span className="text-[11px] font-semibold text-slate-500">Current Consent State</span>
            <p className="font-bold text-slate-900">{statusText}</p>
            <p className="text-[11px] text-slate-500">
              Policy Version: {consent?.policy_version || `None (Current v${consent?.current_policy_version || '2.1'})`}
            </p>
          </div>
          <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 space-y-1">
            <span className="text-[11px] font-semibold text-slate-500">Consent Granted Date</span>
            <p className="font-bold text-slate-900">{formatDateLabel(consent?.granted_at)}</p>
          </div>
          <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 space-y-1">
            <span className="text-[11px] font-semibold text-slate-500">
              {consent?.revoked_at ? 'Withdrawn / Last Updated' : 'Last Updated'}
            </span>
            <p className="font-bold text-slate-900">
              {formatDateLabel(consent?.revoked_at || consent?.updated_at || consent?.granted_at)}
            </p>
          </div>
        </div>

        {/* Policy Details & Disclosures */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
            <h4 className="font-bold text-slate-900 flex items-center gap-1.5">
              <Sparkles className="h-3.5 w-3.5 text-primary-600" />
              What Google Gemini Is Used For
            </h4>
            <p className="text-slate-600 leading-relaxed">
              {disclosure.summary ||
                'With your explicit opt-in consent, HiringWala uses Google Gemini to extract structured career details and compute semantic embeddings.'}
            </p>
            <ul className="space-y-1 list-disc pl-4 text-slate-700">
              {purposesList.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          </div>

          <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
            <h4 className="font-bold text-slate-900 flex items-center gap-1.5">
              <ShieldCheck className="h-3.5 w-3.5 text-teal-600" />
              Information Processed &amp; Safeguards
            </h4>
            <ul className="space-y-1 list-disc pl-4 text-slate-700">
              {dataProcessedList.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
            <p className="text-[11px] text-slate-500 pt-1">
              Exclusive Provider: <strong className="text-slate-700">{(disclosure.providers || ['Google Gemini']).join(', ')}</strong>
            </p>
          </div>
        </div>

        <div className="p-3.5 rounded-xl bg-blue-50/70 border border-blue-200 text-xs text-blue-900 flex items-start gap-2.5">
          <Info className="h-4 w-4 text-blue-600 shrink-0 mt-0.5" />
          <div className="space-y-1">
            <p className="font-semibold">Optional AI Consent Guarantee &amp; Non-AI Mode</p>
            <p className="text-blue-800 leading-relaxed">
              {disclosure.non_ai_fallback_note ||
                'Third-party AI consent is strictly optional. Without Gemini consent, resume uploads, job applications, and deterministic screening continue to operate normally without calling external AI providers.'}
            </p>
          </div>
        </div>

        {/* Consent Action Controls (Never Preselected) */}
        {isActive ? (
          <div className="pt-2 border-t border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="text-xs text-slate-600 max-w-xl">
              <p className="font-semibold text-slate-800">Withdraw Third-Party AI Consent</p>
              <p className="text-[11px] text-slate-500 mt-0.5">
                {disclosure.withdrawal_note ||
                  'Withdrawing consent immediately stops future Gemini processing and deletes stored vector embeddings while preserving your historical applications and screening records.'}
              </p>
            </div>
            <Button
              type="button"
              variant="danger"
              size="sm"
              icon={ShieldAlert}
              onClick={() => {
                setWithdrawError('');
                setWithdrawModalOpen(true);
              }}
            >
              Withdraw AI Consent
            </Button>
          </div>
        ) : (
          <div className="pt-3 border-t border-slate-100 space-y-4">
            {consent?.status === 'outdated' && (
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900">
                Your prior consent version ({consent.policy_version}) is outdated. Please review Policy v{consent.current_policy_version} and re-confirm below if you want Gemini AI enabled.
              </div>
            )}

            <label className="flex items-start gap-3 p-3.5 rounded-xl border border-slate-200 bg-white hover:border-primary-300 cursor-pointer text-xs text-slate-700">
              <input
                type="checkbox"
                checked={explicitAgreed}
                onChange={(e) => setExplicitAgreed(e.target.checked)}
                className="mt-0.5 h-4 w-4 accent-primary-600 rounded"
              />
              <span className="leading-relaxed">
                I have read Privacy Policy v{consent?.current_policy_version || '2.1'} and{' '}
                <strong>explicitly agree</strong> to allow HiringWala to process my resume text and
                de-identified career sections using <strong>Google Gemini only</strong> for structured
                resume extraction and semantic matching. I understand I can withdraw consent at any
                time without affecting my submitted job applications.
              </span>
            </label>

            <div className="flex items-center justify-end">
              <Button
                type="button"
                variant="primary"
                size="sm"
                loading={granting}
                disabled={granting || !explicitAgreed}
                onClick={handleGrantConsent}
              >
                {granting ? 'Recording Consent…' : `Grant Gemini AI Consent (v${consent?.current_policy_version || '2.1'})`}
              </Button>
            </div>
          </div>
        )}
      </Card>

      {/* Withdrawal Confirmation Modal */}
      <ConfirmDialog
        isOpen={withdrawModalOpen}
        onClose={() => {
          if (!withdrawing) {
            setWithdrawModalOpen(false);
          }
        }}
        onConfirm={handleWithdrawConsent}
        title="Withdraw Google Gemini AI Consent?"
        description={`Confirm withdrawal from Privacy Policy v${consent?.current_policy_version || '2.1'}`}
        consequences={[
          'Future resume parsing and semantic vector embedding via Google Gemini will be blocked immediately.',
          'Stored resume vector embeddings will be removed and pending embedding jobs cancelled.',
          'Your profile, resumes, submitted applications, and historical screening records will be preserved.',
        ]}
        confirmLabel="Confirm & Withdraw Consent"
        variant="warning"
        loading={withdrawing}
        error={withdrawError}
        size="md"
      >
        <div>
          <label htmlFor="ai-withdraw-reason" className="block text-xs font-semibold text-slate-700 mb-1">
            Reason for withdrawing consent (optional)
          </label>
          <textarea
            id="ai-withdraw-reason"
            rows={2}
            value={withdrawReason}
            onChange={(e) => setWithdrawReason(e.target.value)}
            placeholder="Optional feedback..."
            className="w-full p-2.5 text-xs bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:outline-none resize-none"
          />
        </div>
      </ConfirmDialog>
    </div>
  );
}
