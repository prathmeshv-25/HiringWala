import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  Building2,
  Camera,
  CheckCircle2,
  Crop,
  Image as ImageIcon,
  Lock,
  RefreshCw,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import Card from '../ui/Card';
import Button from '../ui/Button';
import CompanyLogo from '../ui/CompanyLogo';
import CompanyLogoModal from './CompanyLogoModal';
import { deleteCompanyLogo } from '../../config/api';
import {
  formatBrandingApiError,
  validateCompanyLogoFile,
} from '../../utils/companyBranding';
import { invalidateOrganizationLogoMissingCache } from '../../utils/companyLogoCache';
import { resolveLogoModalCloseFocusTarget } from '../../utils/logoCrop';

/**
 * HR Company Branding management section.
 * Displays the current organization logo (with initials fallback and `object-fit: contain`),
 * and restricts upload, crop/zoom framing, replace, and removal controls to Organization Owners and Admins.
 */
export default function CompanyBrandingCard({
  company,
  canManage = false,
  orgRole = null,
  onLogoUpdated,
}) {
  const isMountedRef = useRef(true);
  const activeOrgIdRef = useRef(company?.id || null);
  const requestControllerRef = useRef(null);
  const removeTriggerRef = useRef(null);
  const cancelRemoveRef = useRef(null);
  const uploadTriggerRef = useRef(null);
  const wasConfirmOpenRef = useRef(false);
  const wasModalOpenRef = useRef(false);
  const postModalRemovalRef = useRef(false);

  const [isDragging, setIsDragging] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [modalSession, setModalSession] = useState(0);
  const [modalInitialFile, setModalInitialFile] = useState(null);
  const [modalAdjustCurrent, setModalAdjustCurrent] = useState(false);

  const [removing, setRemoving] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);

  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const orgId = company?.id || null;
  const companyName = company?.name || 'Your Organization';
  const hasLogo = Boolean(company?.hasLogo && company?.logoUrl);
  const currentLogoUrl = hasLogo ? company.logoUrl : null;

  // Abort any in-flight card requests when org switches or component unmounts
  useEffect(() => {
    isMountedRef.current = true;
    activeOrgIdRef.current = orgId;
    return () => {
      isMountedRef.current = false;
      if (requestControllerRef.current) {
        requestControllerRef.current.abort();
        requestControllerRef.current = null;
      }
    };
  }, [orgId]);

  // Manage keyboard focus cleanly across removal confirmation transitions
  useEffect(() => {
    if (confirmRemove) {
      wasConfirmOpenRef.current = true;
      cancelRemoveRef.current?.focus();
    } else if (wasConfirmOpenRef.current) {
      wasConfirmOpenRef.current = false;
      if (removeTriggerRef.current) {
        removeTriggerRef.current.focus();
      } else {
        uploadTriggerRef.current?.focus();
      }
    }
  }, [confirmRemove]);

  // Restore focus to a valid upload trigger when closing the modal removes/unmounts its prior trigger
  useEffect(() => {
    if (modalOpen) {
      wasModalOpenRef.current = true;
      return;
    }
    if (wasModalOpenRef.current) {
      wasModalOpenRef.current = false;
      const wasPostRemoval = postModalRemovalRef.current;
      postModalRemovalRef.current = false;
      const target = resolveLogoModalCloseFocusTarget({
        postRemoval: wasPostRemoval,
        activeElement: typeof document !== 'undefined' ? document.activeElement : null,
        bodyElement: typeof document !== 'undefined' ? document.body : null,
        uploadTriggerEl: uploadTriggerRef.current,
      });
      target?.focus?.();
    }
  }, [modalOpen]);

  const openModalEmpty = () => {
    if (!canManage || removing) return;
    setError('');
    setSuccess('');
    setConfirmRemove(false);
    postModalRemovalRef.current = false;
    setModalInitialFile(null);
    setModalAdjustCurrent(false);
    setModalSession((s) => s + 1);
    setModalOpen(true);
  };

  const openModalWithCurrentLogo = () => {
    if (!canManage || !hasLogo || removing) return;
    setError('');
    setSuccess('');
    setConfirmRemove(false);
    postModalRemovalRef.current = false;
    setModalInitialFile(null);
    setModalAdjustCurrent(true);
    setModalSession((s) => s + 1);
    setModalOpen(true);
  };

  const handleSelectFile = (file) => {
    if (!canManage || removing) return;
    setError('');
    setSuccess('');
    setConfirmRemove(false);

    const validation = validateCompanyLogoFile(file);
    if (!validation.valid) {
      setError(validation.error);
      return;
    }

    postModalRemovalRef.current = false;
    setModalAdjustCurrent(false);
    setModalInitialFile(file);
    setModalSession((s) => s + 1);
    setModalOpen(true);
  };

  const handleModalLogoUpdated = (updated, requestOrgId, message) => {
    if (!isMountedRef.current || activeOrgIdRef.current !== requestOrgId) {
      return;
    }
    if (!updated?.hasLogo) {
      postModalRemovalRef.current = true;
    }
    if (message) {
      setSuccess(message);
    }
    onLogoUpdated?.(updated, requestOrgId);
  };

  const handleRemove = async () => {
    if (!canManage || !hasLogo || removing) return;
    setError('');
    setSuccess('');
    setRemoving(true);

    if (requestControllerRef.current) {
      requestControllerRef.current.abort();
    }
    const controller = new AbortController();
    requestControllerRef.current = controller;
    const requestOrgId = orgId;

    try {
      const res = await deleteCompanyLogo({ signal: controller.signal });
      if (!isMountedRef.current || controller.signal.aborted || activeOrgIdRef.current !== requestOrgId) {
        return;
      }
      const updated = res?.data || { hasLogo: false, logoUrl: null };
      invalidateOrganizationLogoMissingCache(requestOrgId);
      setConfirmRemove(false);
      setSuccess('Company logo removed.');
      onLogoUpdated?.(updated, requestOrgId);
    } catch (err) {
      if (err?.name === 'AbortError' || !isMountedRef.current || activeOrgIdRef.current !== requestOrgId) {
        return;
      }
      setError(formatBrandingApiError(err, 'Failed to remove company logo.'));
    } finally {
      if (requestControllerRef.current === controller) {
        requestControllerRef.current = null;
      }
      if (isMountedRef.current && activeOrgIdRef.current === requestOrgId) {
        setRemoving(false);
      }
    }
  };

  return (
    <Card padding="lg" className="space-y-4">
      <div className="flex items-center justify-between border-b border-slate-100 pb-3">
        <h3 className="font-bold text-slate-900 text-base flex items-center gap-2">
          <ImageIcon className="h-4 w-4 text-primary-600" />
          Company Branding
        </h3>
        {!canManage && (
          <span className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-500 bg-slate-100 px-2 py-0.5 rounded-md">
            <Lock className="h-3 w-3" /> Read-only
          </span>
        )}
      </div>

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2.5 p-3 bg-red-50 border border-red-200 rounded-xl text-xs text-red-700"
        >
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
          <span className="flex-1">{error}</span>
          <button
            type="button"
            aria-label="Dismiss logo error"
            onClick={() => setError('')}
            className="text-red-500 hover:text-red-700"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {success && (
        <div
          role="status"
          className="flex items-start gap-2.5 p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-xs text-emerald-700"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" />
          <span className="flex-1">{success}</span>
          <button
            type="button"
            aria-label="Dismiss logo status"
            onClick={() => setSuccess('')}
            className="text-emerald-600 hover:text-emerald-800"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Current company logo / initials display */}
      <div className="flex flex-col sm:flex-row sm:items-center gap-4 p-3.5 bg-slate-50 rounded-xl border border-slate-100">
        {canManage ? (
          <button
            type="button"
            onClick={openModalEmpty}
            disabled={removing}
            aria-label={hasLogo ? 'Edit or crop company logo' : 'Add company logo'}
            title={hasLogo ? 'Edit, crop, or remove company logo' : 'Upload company logo'}
            className="group relative rounded-2xl focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 cursor-pointer shrink-0 self-start sm:self-center"
          >
            <CompanyLogo
              src={currentLogoUrl}
              name={companyName}
              size="xl"
              alt={`${companyName} company logo`}
            />
            <span className="pointer-events-none absolute inset-0 rounded-2xl bg-slate-950/40 opacity-0 transition-opacity group-hover:opacity-100 flex items-center justify-center">
              <Camera className="h-5 w-5 text-white" />
            </span>
          </button>
        ) : (
          <CompanyLogo
            src={currentLogoUrl}
            name={companyName}
            size="xl"
            alt={`${companyName} company logo`}
          />
        )}
        <div className="min-w-0 flex-1 space-y-1">
          <p className="text-xs font-bold text-slate-900 truncate flex items-center gap-1.5">
            <Building2 className="h-3.5 w-3.5 text-slate-400 shrink-0" />
            {companyName}
          </p>
          <p className="text-[11px] text-slate-500">
            {hasLogo
              ? 'Active organization logo displayed with original aspect ratio.'
              : 'No company logo uploaded yet. Showing organization initials fallback.'}
          </p>
          <p className="text-[11px] text-slate-400">
            JPEG, PNG, or WebP • Max 5 MB
          </p>
        </div>
      </div>

      {/* Upload / crop / replace / remove controls (OWNER & ADMIN only) */}
      {canManage ? (
        <div className="space-y-3">
          <div
            role="button"
            tabIndex={0}
            aria-label={hasLogo ? 'Replace company logo' : 'Upload company logo'}
            onClick={openModalEmpty}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                openModalEmpty();
              }
            }}
            onDragOver={(e) => {
              e.preventDefault();
              if (!removing) setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setIsDragging(false);
              const dropped = e.dataTransfer?.files?.[0];
              if (dropped) handleSelectFile(dropped);
            }}
            className={`p-4 rounded-xl border-2 border-dashed text-center cursor-pointer transition-colors focus:outline-none focus:ring-2 focus:ring-primary-500 ${
              isDragging
                ? 'border-primary-500 bg-primary-50/70'
                : 'border-slate-200 hover:border-primary-300 bg-white'
            }`}
          >
            <Upload className="h-5 w-5 text-primary-600 mx-auto mb-1.5" />
            <p className="text-xs font-semibold text-slate-700">
              {hasLogo ? 'Click or drop an image to replace or crop the company logo' : 'Click or drop an image to upload & frame a company logo'}
            </p>
            <p className="text-[11px] text-slate-400 mt-0.5">
              PNG, JPEG, or WebP up to 5 MB • Supports crop &amp; zoom
            </p>
          </div>

          {confirmRemove ? (
            <div
              role="alertdialog"
              aria-label="Confirm company logo removal"
              onKeyDown={(e) => {
                if (e.key === 'Escape' && !removing) {
                  e.preventDefault();
                  setConfirmRemove(false);
                }
              }}
              className="p-3 bg-red-50 border border-red-200 rounded-xl space-y-2.5"
            >
              <p className="text-xs font-medium text-red-800">
                Remove the company logo for {companyName}? Your workspace will fall back to initials.
              </p>
              <div className="flex justify-end gap-2">
                <Button
                  ref={cancelRemoveRef}
                  size="sm"
                  variant="outline"
                  onClick={() => setConfirmRemove(false)}
                  disabled={removing}
                >
                  Cancel
                </Button>
                <Button
                  size="sm"
                  variant="danger"
                  icon={removing ? RefreshCw : Trash2}
                  onClick={handleRemove}
                  disabled={removing}
                >
                  {removing ? 'Removing…' : 'Confirm Remove'}
                </Button>
              </div>
            </div>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  ref={uploadTriggerRef}
                  size="sm"
                  variant="outline"
                  icon={Upload}
                  onClick={openModalEmpty}
                  disabled={removing}
                >
                  {hasLogo ? 'Replace Logo' : 'Upload Logo'}
                </Button>
                {hasLogo && (
                  <Button
                    size="sm"
                    variant="outline"
                    icon={Crop}
                    onClick={openModalWithCurrentLogo}
                    disabled={removing}
                  >
                    Crop / Zoom
                  </Button>
                )}
              </div>

              {hasLogo && (
                <Button
                  ref={removeTriggerRef}
                  size="sm"
                  variant="ghost"
                  icon={Trash2}
                  onClick={() => {
                    setError('');
                    setSuccess('');
                    setConfirmRemove(true);
                  }}
                  disabled={removing}
                  className="text-red-600 hover:bg-red-50 hover:text-red-700"
                >
                  Remove Logo
                </Button>
              )}
            </div>
          )}

          <CompanyLogoModal
            key={`${orgId || 'no-org'}-${modalSession}`}
            isOpen={modalOpen}
            onClose={() => {
              setModalOpen(false);
              setModalInitialFile(null);
              setModalAdjustCurrent(false);
            }}
            orgId={orgId}
            companyName={companyName}
            currentLogoUrl={currentLogoUrl}
            hasLogo={hasLogo}
            initialFile={modalInitialFile}
            initialAdjustCurrent={modalAdjustCurrent}
            onLogoUpdated={handleModalLogoUpdated}
          />
        </div>
      ) : (
        <p className="text-[11px] text-slate-500 bg-slate-50 px-3 py-2.5 rounded-xl border border-slate-100">
          {orgRole
            ? `Your organization role (${orgRole.replace('_', ' ')}) has read-only access to company branding. Only Organization Owners and Admins can update or remove the logo.`
            : 'Only Organization Owners and Admins can upload, replace, or remove the company logo.'}
        </p>
      )}
    </Card>
  );
}
