import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Check,
  Image as ImageIcon,
  Move,
  RotateCcw,
  Trash2,
  Upload,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import Modal from '../ui/Modal';
import Button from '../ui/Button';
import CompanyLogo from '../ui/CompanyLogo';
import { deleteCompanyLogo, uploadCompanyLogo } from '../../config/api';
import {
  ALLOWED_COMPANY_LOGO_MIME_TYPES,
  formatBrandingApiError,
  resolvePublicCompanyLogoUrl,
  validateCompanyLogoFile,
} from '../../utils/companyBranding';
import {
  fetchPublicOrgLogo,
  invalidateOrganizationLogoMissingCache,
} from '../../utils/companyLogoCache';
import {
  LOGO_MAX_ZOOM,
  LOGO_MIN_ZOOM,
  computeKeyboardPanOffset,
  computeLogoCropLayout,
  exportCroppedLogoCanvas,
  getDefaultLogoFrameMode,
  getLogoViewportDimensions,
  isAlphaCapableLogoFile,
  prepareCroppedLogoPayload,
} from '../../utils/logoCrop';

function exportCroppedLogoBlob(imageEl, layout, options = {}) {
  return exportCroppedLogoCanvas({
    imageEl,
    layout,
    preserveAlpha: options.preserveAlpha !== false,
  });
}

export default function CompanyLogoModal({
  isOpen,
  onClose,
  orgId,
  companyName,
  currentLogoUrl,
  hasLogo,
  initialFile = null,
  initialAdjustCurrent = false,
  onLogoUpdated,
}) {
  const cropHelpId = useId();
  const fileInputRef = useRef(null);
  const imageRef = useRef(null);
  const dragStateRef = useRef(null);
  const requestControllerRef = useRef(null);
  const removeBtnRef = useRef(null);
  const keepRemoveBtnRef = useRef(null);
  const wasConfirmRemoveOpenRef = useRef(false);
  const isMountedRef = useRef(true);
  const activeOrgIdRef = useRef(orgId || null);

  const initialValidFile = useMemo(() => {
    if (!initialFile) return null;
    return validateCompanyLogoFile(initialFile).valid ? initialFile : null;
  }, [initialFile]);

  const [selectedFile, setSelectedFile] = useState(() => initialValidFile);
  const [previewObjectUrl, setPreviewObjectUrl] = useState(() =>
    initialValidFile ? URL.createObjectURL(initialValidFile) : null
  );
  const [naturalSize, setNaturalSize] = useState({ width: 0, height: 0 });
  const [frameMode, setFrameMode] = useState('square');
  const [framingMode, setFramingMode] = useState('fit');
  const [zoom, setZoom] = useState(LOGO_MIN_ZOOM);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [isDraggingFile, setIsDraggingFile] = useState(false);

  const [loadingCurrentLogo, setLoadingCurrentLogo] = useState(
    () => Boolean(isOpen && !initialValidFile && initialAdjustCurrent && hasLogo && currentLogoUrl)
  );
  const [error, setError] = useState(() =>
    initialFile && !initialValidFile ? (validateCompanyLogoFile(initialFile).error || '') : ''
  );
  const [submitting, setSubmitting] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);

  const revokePreview = useCallback(() => {
    setPreviewObjectUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return null;
    });
  }, []);

  const resetTransientState = useCallback(() => {
    if (requestControllerRef.current) {
      requestControllerRef.current.abort();
      requestControllerRef.current = null;
    }
    dragStateRef.current = null;
    setSelectedFile(null);
    setNaturalSize({ width: 0, height: 0 });
    setFrameMode('square');
    setFramingMode('fit');
    setZoom(LOGO_MIN_ZOOM);
    setOffset({ x: 0, y: 0 });
    setError('');
    setConfirmRemove(false);
    setIsDraggingFile(false);
    setLoadingCurrentLogo(false);
    revokePreview();
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  }, [revokePreview]);

  useEffect(() => {
    return () => {
      if (previewObjectUrl) {
        URL.revokeObjectURL(previewObjectUrl);
      }
    };
  }, [previewObjectUrl]);

  useEffect(() => {
    if (!isOpen) {
      wasConfirmRemoveOpenRef.current = false;
      return;
    }
    if (confirmRemove) {
      wasConfirmRemoveOpenRef.current = true;
      keepRemoveBtnRef.current?.focus();
    } else if (wasConfirmRemoveOpenRef.current) {
      wasConfirmRemoveOpenRef.current = false;
      removeBtnRef.current?.focus();
    }
  }, [confirmRemove, isOpen]);

  useEffect(() => {
    isMountedRef.current = true;
    activeOrgIdRef.current = orgId || null;
    return () => {
      isMountedRef.current = false;
      if (requestControllerRef.current) {
        requestControllerRef.current.abort();
        requestControllerRef.current = null;
      }
    };
  }, [orgId]);

  const applySelectedFile = useCallback((file) => {
    setError('');
    setConfirmRemove(false);

    const validation = validateCompanyLogoFile(file);
    if (!validation.valid) {
      setError(validation.error);
      return;
    }

    dragStateRef.current = null;
    const nextUrl = URL.createObjectURL(file);
    setSelectedFile(file);
    setNaturalSize({ width: 0, height: 0 });
    setFrameMode('square');
    setFramingMode('fit');
    setZoom(LOGO_MIN_ZOOM);
    setOffset({ x: 0, y: 0 });
    setPreviewObjectUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return nextUrl;
    });
  }, []);

  // Load active logo asynchronously when opened via "Crop / Zoom"
  useEffect(() => {
    if (!isOpen || initialValidFile || !initialAdjustCurrent || !hasLogo || !currentLogoUrl) {
      return undefined;
    }
    const resolvedUrl = resolvePublicCompanyLogoUrl(currentLogoUrl);
    if (!resolvedUrl) return undefined;

    const controller = new AbortController();
    requestControllerRef.current = controller;
    const requestOrgId = orgId;

    fetchPublicOrgLogo(resolvedUrl, { signal: controller.signal })
      .then((result) => {
        if (!isMountedRef.current || controller.signal.aborted || activeOrgIdRef.current !== requestOrgId) {
          return;
        }
        if (result.status !== 'ok' || !result.blob) {
          setError('Could not load the active company logo for framing. Please choose an image file.');
          return;
        }
        const rawMime = String(result.blob.type || '').trim().toLowerCase();
        if (rawMime && !ALLOWED_COMPANY_LOGO_MIME_TYPES.includes(rawMime)) {
          setError('Loaded company logo has an unsupported image format. Please choose a JPEG, PNG, or WebP file.');
          return;
        }
        const mime = rawMime || 'image/webp';
        const ext = mime === 'image/png' ? 'png' : mime === 'image/jpeg' ? 'jpg' : 'webp';
        const currentFile =
          typeof File === 'function'
            ? new File([result.blob], `company-logo.${ext}`, { type: mime })
            : result.blob;
        applySelectedFile(currentFile);
      })
      .catch((err) => {
        if (err?.name === 'AbortError' || !isMountedRef.current || activeOrgIdRef.current !== requestOrgId) {
          return;
        }
        setError('Could not load the active company logo for framing. Please try again.');
      })
      .finally(() => {
        if (requestControllerRef.current === controller) {
          requestControllerRef.current = null;
        }
        if (isMountedRef.current && activeOrgIdRef.current === requestOrgId) {
          setLoadingCurrentLogo(false);
        }
      });

    return () => {
      controller.abort();
      if (requestControllerRef.current === controller) {
        requestControllerRef.current = null;
      }
    };
  }, [
    isOpen,
    initialValidFile,
    initialAdjustCurrent,
    hasLogo,
    currentLogoUrl,
    orgId,
    applySelectedFile,
  ]);

  const viewportDims = useMemo(
    () => getLogoViewportDimensions(frameMode, naturalSize.width, naturalSize.height),
    [frameMode, naturalSize.width, naturalSize.height]
  );

  const layout = useMemo(
    () =>
      computeLogoCropLayout({
        naturalWidth: naturalSize.width,
        naturalHeight: naturalSize.height,
        viewportWidth: viewportDims.viewportWidth,
        viewportHeight: viewportDims.viewportHeight,
        outputWidth: viewportDims.outputWidth,
        outputHeight: viewportDims.outputHeight,
        framingMode,
        zoom,
        offsetX: offset.x,
        offsetY: offset.y,
      }),
    [
      naturalSize.width,
      naturalSize.height,
      viewportDims.viewportWidth,
      viewportDims.viewportHeight,
      viewportDims.outputWidth,
      viewportDims.outputHeight,
      framingMode,
      zoom,
      offset.x,
      offset.y,
    ]
  );

  const preserveAlpha = useMemo(
    () => isAlphaCapableLogoFile(selectedFile),
    [selectedFile]
  );

  const isPannable = Boolean(
    previewObjectUrl &&
      naturalSize.width > 0 &&
      (layout.maxOffsetX > 0 || layout.maxOffsetY > 0)
  );

  const handleCloseModal = () => {
    if (submitting || removing) return;
    resetTransientState();
    onClose();
  };

  const handleFileInputChange = (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (file) {
      applySelectedFile(file);
    }
  };

  const handleDropFile = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDraggingFile(false);
    if (submitting || removing || loadingCurrentLogo) return;
    const file = e.dataTransfer?.files?.[0];
    if (file) {
      applySelectedFile(file);
    }
  };

  const handleZoomChange = (nextZoom, nextFrameMode = frameMode, nextFramingMode = framingMode) => {
    const clampedZoom = Math.min(LOGO_MAX_ZOOM, Math.max(LOGO_MIN_ZOOM, Number(nextZoom) || LOGO_MIN_ZOOM));
    const dims = getLogoViewportDimensions(nextFrameMode, naturalSize.width, naturalSize.height);
    const nextLayout = computeLogoCropLayout({
      naturalWidth: naturalSize.width,
      naturalHeight: naturalSize.height,
      viewportWidth: dims.viewportWidth,
      viewportHeight: dims.viewportHeight,
      outputWidth: dims.outputWidth,
      outputHeight: dims.outputHeight,
      framingMode: nextFramingMode,
      zoom: clampedZoom,
      offsetX: offset.x,
      offsetY: offset.y,
    });
    setZoom(clampedZoom);
    setOffset({ x: nextLayout.offsetX, y: nextLayout.offsetY });
  };

  const handleFrameModeChange = (nextMode) => {
    if (submitting || removing) return;
    setFrameMode(nextMode);
    const dims = getLogoViewportDimensions(nextMode, naturalSize.width, naturalSize.height);
    const nextLayout = computeLogoCropLayout({
      naturalWidth: naturalSize.width,
      naturalHeight: naturalSize.height,
      viewportWidth: dims.viewportWidth,
      viewportHeight: dims.viewportHeight,
      outputWidth: dims.outputWidth,
      outputHeight: dims.outputHeight,
      framingMode,
      zoom,
      offsetX: offset.x,
      offsetY: offset.y,
    });
    setOffset({ x: nextLayout.offsetX, y: nextLayout.offsetY });
  };

  const handleFramingModeChange = (nextFramingMode) => {
    if (submitting || removing) return;
    setFramingMode(nextFramingMode);
    setZoom(LOGO_MIN_ZOOM);
    setOffset({ x: 0, y: 0 });
  };

  const handlePointerDown = (e) => {
    if (!previewObjectUrl || !naturalSize.width || submitting || removing) return;
    if (layout.maxOffsetX <= 0 && layout.maxOffsetY <= 0) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture?.(e.pointerId);
    dragStateRef.current = {
      startX: e.clientX,
      startY: e.clientY,
      originX: layout.offsetX,
      originY: layout.offsetY,
    };
  };

  const handlePointerMove = (e) => {
    if (!dragStateRef.current) return;
    const dx = e.clientX - dragStateRef.current.startX;
    const dy = e.clientY - dragStateRef.current.startY;
    const nextLayout = computeLogoCropLayout({
      naturalWidth: naturalSize.width,
      naturalHeight: naturalSize.height,
      viewportWidth: viewportDims.viewportWidth,
      viewportHeight: viewportDims.viewportHeight,
      outputWidth: viewportDims.outputWidth,
      outputHeight: viewportDims.outputHeight,
      framingMode,
      zoom,
      offsetX: dragStateRef.current.originX + dx,
      offsetY: dragStateRef.current.originY + dy,
    });
    setOffset({ x: nextLayout.offsetX, y: nextLayout.offsetY });
  };

  const handlePointerUp = (e) => {
    if (!dragStateRef.current) return;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    dragStateRef.current = null;
  };

  const handleStageKeyDown = (e) => {
    if (!isPannable || submitting || removing) return;
    const nextOffset = computeKeyboardPanOffset({
      key: e.key,
      shiftKey: e.shiftKey,
      layout,
    });
    if (nextOffset) {
      e.preventDefault();
      setOffset(nextOffset);
    }
  };

  const handleSaveLogo = async () => {
    if (!selectedFile || submitting || removing || !naturalSize.width) return;
    setSubmitting(true);
    setError('');

    if (requestControllerRef.current) {
      requestControllerRef.current.abort();
    }
    const controller = new AbortController();
    requestControllerRef.current = controller;
    const requestOrgId = orgId;

    try {
      const { blob, filename } = await prepareCroppedLogoPayload({
        selectedFile,
        imageEl: imageRef.current,
        naturalSize,
        layout,
        exportBlobFn: exportCroppedLogoBlob,
      });

      const res = await uploadCompanyLogo(blob, { filename, signal: controller.signal });
      if (!isMountedRef.current || controller.signal.aborted || activeOrgIdRef.current !== requestOrgId) {
        return;
      }
      const updated = res?.data || null;
      invalidateOrganizationLogoMissingCache(requestOrgId);
      const msg = hasLogo ? 'Company logo replaced successfully.' : 'Company logo uploaded successfully.';
      resetTransientState();
      onLogoUpdated?.(updated, requestOrgId, msg);
      onClose();
    } catch (err) {
      if (err?.name === 'AbortError' || !isMountedRef.current || activeOrgIdRef.current !== requestOrgId) {
        return;
      }
      setError(formatBrandingApiError(err, err?.message || 'Failed to upload company logo.'));
    } finally {
      if (requestControllerRef.current === controller) {
        requestControllerRef.current = null;
      }
      if (isMountedRef.current && activeOrgIdRef.current === requestOrgId) {
        setSubmitting(false);
      }
    }
  };

  const handleRemoveLogo = async () => {
    if (!hasLogo || removing || submitting) return;
    setRemoving(true);
    setError('');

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
      resetTransientState();
      onLogoUpdated?.(updated, requestOrgId, 'Company logo removed.');
      onClose();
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
        setConfirmRemove(false);
      }
    }
  };

  const busy = submitting || removing || loadingCurrentLogo;

  return (
    <Modal
      isOpen={isOpen}
      onClose={handleCloseModal}
      closeDisabled={submitting || removing}
      title="Company Logo"
      subtitle="Upload and frame your organization logo so candidates recognize your company across job listings."
      size="sm"
      footer={
        <div className="flex w-full items-center justify-between gap-3">
          <div>
            {hasLogo && !selectedFile && !confirmRemove && (
              <Button
                ref={removeBtnRef}
                variant="ghost"
                size="sm"
                icon={Trash2}
                disabled={busy}
                className="text-red-600 hover:bg-red-50 hover:text-red-700"
                onClick={() => setConfirmRemove(true)}
              >
                Remove Logo
              </Button>
            )}
            {confirmRemove && (
              <div className="flex items-center gap-2">
                <Button
                  variant="danger"
                  size="sm"
                  icon={Trash2}
                  loading={removing}
                  disabled={submitting}
                  onClick={handleRemoveLogo}
                >
                  Confirm Remove
                </Button>
                <Button
                  ref={keepRemoveBtnRef}
                  variant="ghost"
                  size="sm"
                  disabled={submitting || removing}
                  onClick={() => setConfirmRemove(false)}
                >
                  Keep
                </Button>
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 ml-auto">
            <Button variant="outline" size="sm" disabled={submitting || removing} onClick={handleCloseModal}>
              Cancel
            </Button>
            {selectedFile && (
              <Button
                variant="primary"
                size="sm"
                icon={Check}
                loading={submitting}
                disabled={removing || !naturalSize.width}
                onClick={handleSaveLogo}
              >
                Save Logo
              </Button>
            )}
          </div>
        </div>
      }
    >
      <div className="space-y-5">
        {error && (
          <div role="alert" className="flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-700">
            <AlertCircle className="h-4 w-4 shrink-0 text-red-600 mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        <input
          ref={fileInputRef}
          type="file"
          accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp"
          className="hidden"
          onChange={handleFileInputChange}
          aria-label="Choose company logo file"
        />

        {previewObjectUrl && selectedFile ? (
          <div className="flex flex-col items-center gap-4">
            {/* Aspect preset & Fit/Fill controls */}
            <div className="w-full space-y-2">
              <div className="flex w-full items-center justify-between gap-2">
                <span className="text-xs font-medium text-slate-600">Frame</span>
                <div
                  role="group"
                  aria-label="Logo frame preset"
                  className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5"
                >
                  {[
                    { id: 'square', label: 'Square (1:1)' },
                    { id: 'wide', label: 'Wide (2:1)' },
                    { id: 'original', label: 'Original' },
                  ].map((preset) => (
                    <button
                      key={preset.id}
                      type="button"
                      aria-pressed={frameMode === preset.id}
                      disabled={submitting || !naturalSize.width}
                      onClick={() => handleFrameModeChange(preset.id)}
                      className={`px-2.5 py-1 text-[11px] font-medium rounded-md transition-colors cursor-pointer disabled:opacity-50 ${
                        frameMode === preset.id
                          ? 'bg-primary-600 text-white shadow-xs'
                          : 'text-slate-600 hover:bg-white'
                      }`}
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>
              </div>

              {frameMode !== 'original' && (
                <div className="flex w-full items-center justify-between gap-2">
                  <span className="text-xs font-medium text-slate-600">Sizing</span>
                  <div
                    role="group"
                    aria-label="Logo framing mode"
                    className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5"
                  >
                    {[
                      { id: 'fit', label: 'Fit Entire Logo' },
                      { id: 'fill', label: 'Fill Frame' },
                    ].map((mode) => (
                      <button
                        key={mode.id}
                        type="button"
                        aria-pressed={framingMode === mode.id}
                        disabled={submitting || !naturalSize.width}
                        onClick={() => handleFramingModeChange(mode.id)}
                        className={`px-2.5 py-1 text-[11px] font-medium rounded-md transition-colors cursor-pointer disabled:opacity-50 ${
                          framingMode === mode.id
                            ? 'bg-primary-600 text-white shadow-xs'
                            : 'text-slate-600 hover:bg-white'
                        }`}
                      >
                        {mode.label}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Crop viewport */}
            <div className="relative flex flex-col items-center">
              <div className="flex min-h-[168px] items-center justify-center">
                <div
                  tabIndex={isPannable ? 0 : undefined}
                  role={isPannable ? 'region' : undefined}
                  aria-label={isPannable ? 'Company logo crop frame' : undefined}
                  aria-describedby={cropHelpId}
                  onKeyDown={handleStageKeyDown}
                  onPointerDown={handlePointerDown}
                  onPointerMove={handlePointerMove}
                  onPointerUp={handlePointerUp}
                  onPointerCancel={handlePointerUp}
                  style={{
                    width: `${viewportDims.viewportWidth}px`,
                    height: `${viewportDims.viewportHeight}px`,
                  }}
                  className={`relative overflow-hidden rounded-2xl ring-4 ring-primary-100 shadow-lg select-none touch-none focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-600 ${
                    preserveAlpha
                      ? 'bg-[radial-gradient(#cbd5e1_1px,transparent_1px)] [background-size:12px_12px] bg-slate-50'
                      : 'bg-white'
                  } ${isPannable ? 'cursor-grab active:cursor-grabbing' : 'cursor-default'}`}
                  title={
                    isPannable
                      ? 'Drag or use arrow keys to adjust framing'
                      : 'Zoom in or select Fill Frame to crop margins'
                  }
                >
                  <img
                    ref={imageRef}
                    src={previewObjectUrl}
                    alt="Company logo crop preview"
                    draggable={false}
                    onLoad={(e) => {
                      const img = e.currentTarget;
                      const w = img.naturalWidth || 0;
                      const h = img.naturalHeight || 0;
                      setNaturalSize({ width: w, height: h });
                      setFrameMode(getDefaultLogoFrameMode(w, h));
                    }}
                    onError={() => {
                      resetTransientState();
                      setError('Could not decode this image file. Please select another JPEG, PNG, or WebP logo.');
                    }}
                    style={
                      naturalSize.width > 0
                        ? {
                            width: `${layout.drawnWidth}px`,
                            height: `${layout.drawnHeight}px`,
                            maxWidth: 'none',
                            position: 'absolute',
                            left: `${layout.leftInViewport}px`,
                            top: `${layout.topInViewport}px`,
                          }
                        : { width: '100%', height: '100%', objectFit: 'contain' }
                    }
                  />
                  <div className="pointer-events-none absolute inset-0 rounded-2xl ring-1 ring-inset ring-slate-900/10" />
                </div>
              </div>

              <p id={cropHelpId} className="mt-2.5 inline-flex items-center gap-1.5 text-[11px] text-slate-500 text-center">
                <Move className="h-3 w-3 shrink-0" />
                <span>
                  {isPannable
                    ? 'Drag or use arrow keys (Shift for larger steps) to adjust framing'
                    : 'Zoom in or choose Fill Frame to crop surrounding padding'}
                </span>
              </p>
            </div>

            {/* Zoom & framing controls */}
            <div className="w-full space-y-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
              <div className="flex items-center justify-between text-xs font-medium text-slate-700">
                <span>Zoom</span>
                <span className="font-mono text-[11px] text-slate-500">{zoom.toFixed(1)}x</span>
              </div>
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => handleZoomChange(zoom - 0.15)}
                  disabled={zoom <= LOGO_MIN_ZOOM || submitting || !naturalSize.width}
                  className="rounded-lg p-1.5 text-slate-500 hover:bg-white hover:text-slate-800 disabled:opacity-40 cursor-pointer"
                  aria-label="Zoom out logo"
                >
                  <ZoomOut className="h-4 w-4" />
                </button>
                <input
                  type="range"
                  min={LOGO_MIN_ZOOM}
                  max={LOGO_MAX_ZOOM}
                  step="0.05"
                  value={zoom}
                  onChange={(e) => handleZoomChange(parseFloat(e.target.value))}
                  disabled={submitting || !naturalSize.width}
                  className="w-full accent-primary-600 cursor-pointer"
                  aria-label="Logo zoom level"
                  aria-valuetext={`${zoom.toFixed(1)}x`}
                />
                <button
                  type="button"
                  onClick={() => handleZoomChange(zoom + 0.15)}
                  disabled={zoom >= LOGO_MAX_ZOOM || submitting || !naturalSize.width}
                  className="rounded-lg p-1.5 text-slate-500 hover:bg-white hover:text-slate-800 disabled:opacity-40 cursor-pointer"
                  aria-label="Zoom in logo"
                >
                  <ZoomIn className="h-4 w-4" />
                </button>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <button
                  type="button"
                  disabled={submitting || !naturalSize.width}
                  onClick={() => {
                    setFramingMode('fit');
                    setZoom(LOGO_MIN_ZOOM);
                    setOffset({ x: 0, y: 0 });
                  }}
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-600 hover:text-primary-600 disabled:opacity-40 cursor-pointer"
                >
                  <RotateCcw className="h-3 w-3" /> Reset framing
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => fileInputRef.current?.click()}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-primary-600 hover:text-primary-700 disabled:opacity-40 cursor-pointer"
                >
                  <Upload className="h-3 w-3" /> Choose another logo
                </button>
              </div>
            </div>

            {submitting && (
              <div
                role="progressbar"
                aria-label="Uploading company logo"
                aria-valuetext="Uploading and optimizing company logo"
                className="w-full space-y-1.5"
              >
                <div className="flex items-center justify-between text-xs font-medium text-primary-700">
                  <span>Uploading and optimizing logo…</span>
                </div>
                <div className="w-full h-1.5 bg-primary-100 rounded-full overflow-hidden">
                  <div className="h-full w-1/2 bg-primary-600 rounded-full animate-pulse" />
                </div>
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex flex-col items-center gap-2 py-2">
              <CompanyLogo
                src={hasLogo ? currentLogoUrl : null}
                name={companyName}
                size="xl"
                alt={`${companyName} company logo`}
                className="ring-4 ring-slate-100 shadow-md"
              />
              <p className="text-xs text-slate-500">
                {loadingCurrentLogo
                  ? 'Loading logo for framing…'
                  : hasLogo
                    ? 'Current organization logo'
                    : 'No company logo uploaded yet'}
              </p>
            </div>

            <div
              onDragOver={(e) => {
                e.preventDefault();
                if (!busy) setIsDraggingFile(true);
              }}
              onDragLeave={(e) => {
                e.preventDefault();
                setIsDraggingFile(false);
              }}
              onDrop={handleDropFile}
              onClick={() => !busy && fileInputRef.current?.click()}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if ((e.key === 'Enter' || e.key === ' ') && !busy) {
                  e.preventDefault();
                  fileInputRef.current?.click();
                }
              }}
              className={`flex flex-col items-center justify-center rounded-2xl border-2 border-dashed p-6 text-center transition-colors cursor-pointer ${
                isDraggingFile
                  ? 'border-primary-500 bg-primary-50/70'
                  : 'border-slate-200 bg-slate-50/60 hover:border-primary-400 hover:bg-primary-50/30'
              }`}
            >
              <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-primary-100 text-primary-600">
                <ImageIcon className="h-5 w-5" />
              </div>
              <p className="text-sm font-semibold text-slate-800">
                {hasLogo ? 'Upload a new logo' : 'Add a company logo'}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Drag and drop here, or click to browse
              </p>
              <p className="mt-2 text-[11px] font-medium text-slate-400">
                JPEG, PNG, or WebP • Max 5 MB
              </p>
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
