import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Camera,
  Check,
  Image as ImageIcon,
  Move,
  RotateCcw,
  Trash2,
  Upload,
  ZoomIn,
  ZoomOut,
  AlertCircle,
} from 'lucide-react';
import Modal from '../ui/Modal';
import Button from '../ui/Button';
import Avatar from '../ui/Avatar';
import { deleteCandidateAvatar, uploadCandidateAvatar } from '../../config/api';
import {
  AVATAR_OUTPUT_SIZE,
  computeAvatarPreviewLayout,
  prepareCroppedAvatarPayload,
  validateAvatarFile,
} from '../../utils/avatarCrop';

const CROP_VIEWPORT_PX = 224;

function exportCroppedAvatarBlob(imageEl, layout, outputSize = AVATAR_OUTPUT_SIZE) {
  return new Promise((resolve, reject) => {
    const canvas = document.createElement('canvas');
    canvas.width = outputSize;
    canvas.height = outputSize;
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      reject(new Error('Could not initialize image processor.'));
      return;
    }

    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(
      imageEl,
      layout.sourceX,
      layout.sourceY,
      layout.sourceSize,
      layout.sourceSize,
      0,
      0,
      outputSize,
      outputSize
    );

    canvas.toBlob(
      (webpBlob) => {
        if (webpBlob && webpBlob.size > 0) {
          resolve({ blob: webpBlob, filename: 'avatar.webp' });
          return;
        }
        canvas.toBlob(
          (pngBlob) => {
            if (pngBlob && pngBlob.size > 0) {
              resolve({ blob: pngBlob, filename: 'avatar.png' });
              return;
            }
            reject(new Error('Could not encode cropped image.'));
          },
          'image/png'
        );
      },
      'image/webp',
      0.9
    );
  });
}

export default function CandidateAvatarModal({
  isOpen,
  onClose,
  currentAvatarUrl,
  hasAvatar,
  candidateName,
  onSaved,
  onRemoved,
}) {
  const fileInputRef = useRef(null);
  const imageRef = useRef(null);
  const dragStateRef = useRef(null);

  const [selectedFile, setSelectedFile] = useState(null);
  const [previewObjectUrl, setPreviewObjectUrl] = useState(null);
  const [naturalSize, setNaturalSize] = useState({ width: 0, height: 0 });
  const [zoom, setZoom] = useState(1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [isDraggingFile, setIsDraggingFile] = useState(false);

  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);

  const resetTransientState = () => {
    setSelectedFile(null);
    setNaturalSize({ width: 0, height: 0 });
    setZoom(1);
    setOffset({ x: 0, y: 0 });
    setError('');
    setConfirmRemove(false);
    setIsDraggingFile(false);
    setPreviewObjectUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return null;
    });
  };

  const handleCloseModal = () => {
    if (submitting || removing) return;
    resetTransientState();
    onClose();
  };

  // Revoke preview object URL on change/unmount
  useEffect(() => {
    return () => {
      if (previewObjectUrl) {
        URL.revokeObjectURL(previewObjectUrl);
      }
    };
  }, [previewObjectUrl]);

  const layout = useMemo(
    () =>
      computeAvatarPreviewLayout({
        naturalWidth: naturalSize.width,
        naturalHeight: naturalSize.height,
        viewportSize: CROP_VIEWPORT_PX,
        zoom,
        offsetX: offset.x,
        offsetY: offset.y,
      }),
    [naturalSize.width, naturalSize.height, zoom, offset.x, offset.y]
  );

  const handleSelectFile = (file) => {
    setError('');
    setConfirmRemove(false);

    const validation = validateAvatarFile(file);
    if (!validation.valid) {
      setError(validation.error);
      return;
    }

    const nextUrl = URL.createObjectURL(file);
    setSelectedFile(file);
    setNaturalSize({ width: 0, height: 0 });
    setZoom(1);
    setOffset({ x: 0, y: 0 });
    setPreviewObjectUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return nextUrl;
    });
  };

  const handleFileInputChange = (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (file) {
      handleSelectFile(file);
    }
  };

  const handleDropFile = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDraggingFile(false);
    const file = e.dataTransfer?.files?.[0];
    if (file) {
      handleSelectFile(file);
    }
  };

  const handlePointerDown = (e) => {
    if (!previewObjectUrl || !naturalSize.width) return;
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
    const nextLayout = computeAvatarPreviewLayout({
      naturalWidth: naturalSize.width,
      naturalHeight: naturalSize.height,
      viewportSize: CROP_VIEWPORT_PX,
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

  const handleZoomChange = (nextZoom) => {
    const clampedZoom = Math.min(3, Math.max(1, Number(nextZoom) || 1));
    const nextLayout = computeAvatarPreviewLayout({
      naturalWidth: naturalSize.width,
      naturalHeight: naturalSize.height,
      viewportSize: CROP_VIEWPORT_PX,
      zoom: clampedZoom,
      offsetX: offset.x,
      offsetY: offset.y,
    });
    setZoom(clampedZoom);
    setOffset({ x: nextLayout.offsetX, y: nextLayout.offsetY });
  };

  const handleSavePhoto = async () => {
    if (!selectedFile) return;
    setSubmitting(true);
    setError('');

    try {
      const { blob, filename } = await prepareCroppedAvatarPayload({
        selectedFile,
        imageEl: imageRef.current,
        naturalSize,
        layout,
        exportBlobFn: exportCroppedAvatarBlob,
      });

      const res = await uploadCandidateAvatar(blob, filename);
      if (onSaved) {
        await onSaved(res?.data || null);
      }
      resetTransientState();
      onClose();
    } catch (err) {
      setError(err?.message || 'Failed to upload profile photo. Please try again.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRemovePhoto = async () => {
    setRemoving(true);
    setError('');
    try {
      const res = await deleteCandidateAvatar();
      if (onRemoved) {
        await onRemoved(res?.data || null);
      }
      resetTransientState();
      onClose();
    } catch (err) {
      setError(err?.message || 'Failed to remove profile photo.');
    } finally {
      setRemoving(false);
      setConfirmRemove(false);
    }
  };

  const busy = submitting || removing;

  return (
    <Modal
      isOpen={isOpen}
      onClose={handleCloseModal}
      closeDisabled={busy}
      title="Profile Photo"
      subtitle="Upload a clear headshot so recruiters recognize your profile in applications."
      size="sm"
      footer={
        <div className="flex w-full items-center justify-between gap-3">
          <div>
            {hasAvatar && !selectedFile && !confirmRemove && (
              <Button
                variant="ghost"
                size="sm"
                icon={Trash2}
                disabled={busy}
                className="text-red-600 hover:bg-red-50 hover:text-red-700"
                onClick={() => setConfirmRemove(true)}
              >
                Remove Photo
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
                  onClick={handleRemovePhoto}
                >
                  Confirm Remove
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={busy}
                  onClick={() => setConfirmRemove(false)}
                >
                  Keep
                </Button>
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 ml-auto">
            <Button variant="outline" size="sm" disabled={busy} onClick={handleCloseModal}>
              Cancel
            </Button>
            {selectedFile && (
              <Button
                variant="primary"
                size="sm"
                icon={Check}
                loading={submitting}
                disabled={removing || !naturalSize.width}
                onClick={handleSavePhoto}
              >
                Save Photo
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

        {/* Hidden file input */}
        <input
          ref={fileInputRef}
          type="file"
          accept="image/jpeg,image/png,image/webp"
          className="hidden"
          onChange={handleFileInputChange}
          data-testid="avatar-file-input"
        />

        {/* Crop / Preview stage */}
        {previewObjectUrl ? (
          <div className="flex flex-col items-center gap-4">
            <div className="relative flex flex-col items-center">
              <div
                onPointerDown={handlePointerDown}
                onPointerMove={handlePointerMove}
                onPointerUp={handlePointerUp}
                onPointerCancel={handlePointerUp}
                style={{ width: CROP_VIEWPORT_PX, height: CROP_VIEWPORT_PX }}
                className="relative overflow-hidden rounded-full bg-slate-900 ring-4 ring-primary-100 shadow-lg cursor-grab active:cursor-grabbing select-none touch-none"
                title="Drag to reposition photo"
              >
                <img
                  ref={imageRef}
                  src={previewObjectUrl}
                  alt="Avatar crop preview"
                  draggable={false}
                  onLoad={(e) => {
                    const img = e.currentTarget;
                    setNaturalSize({
                      width: img.naturalWidth || 0,
                      height: img.naturalHeight || 0,
                    });
                  }}
                  onError={() => {
                    setError('Could not decode this image file. Please select another JPEG, PNG, or WebP photo.');
                    setSelectedFile(null);
                    setPreviewObjectUrl((prev) => {
                      if (prev) URL.revokeObjectURL(prev);
                      return null;
                    });
                  }}
                  style={
                    naturalSize.width > 0
                      ? {
                          width: `${layout.drawnWidth}px`,
                          height: `${layout.drawnHeight}px`,
                          maxWidth: 'none',
                          position: 'absolute',
                          left: `${(CROP_VIEWPORT_PX - layout.drawnWidth) / 2 + layout.offsetX}px`,
                          top: `${(CROP_VIEWPORT_PX - layout.drawnHeight) / 2 + layout.offsetY}px`,
                        }
                      : { width: '100%', height: '100%', objectFit: 'cover' }
                  }
                />
                <div className="pointer-events-none absolute inset-0 rounded-full ring-1 ring-inset ring-white/30" />
              </div>

              <span className="mt-2 inline-flex items-center gap-1.5 text-[11px] text-slate-500">
                <Move className="h-3 w-3" /> Drag image to adjust framing
              </span>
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
                  disabled={zoom <= 1 || busy}
                  className="rounded-lg p-1.5 text-slate-500 hover:bg-white hover:text-slate-800 disabled:opacity-40"
                  aria-label="Zoom out"
                >
                  <ZoomOut className="h-4 w-4" />
                </button>
                <input
                  type="range"
                  min="1"
                  max="3"
                  step="0.05"
                  value={zoom}
                  onChange={(e) => handleZoomChange(parseFloat(e.target.value))}
                  disabled={busy}
                  className="w-full accent-primary-600 cursor-pointer"
                  aria-label="Zoom level"
                />
                <button
                  type="button"
                  onClick={() => handleZoomChange(zoom + 0.15)}
                  disabled={zoom >= 3 || busy}
                  className="rounded-lg p-1.5 text-slate-500 hover:bg-white hover:text-slate-800 disabled:opacity-40"
                  aria-label="Zoom in"
                >
                  <ZoomIn className="h-4 w-4" />
                </button>
              </div>
              <div className="flex items-center justify-between pt-1">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setZoom(1);
                    setOffset({ x: 0, y: 0 });
                  }}
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-600 hover:text-primary-600"
                >
                  <RotateCcw className="h-3 w-3" /> Reset framing
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => fileInputRef.current?.click()}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-primary-600 hover:text-primary-700"
                >
                  <Upload className="h-3 w-3" /> Choose another photo
                </button>
              </div>
            </div>
          </div>
        ) : (
          <div className="space-y-4">
            {/* Current photo preview */}
            <div className="flex flex-col items-center gap-2 py-2">
              <Avatar
                src={currentAvatarUrl}
                refreshEndpoint="/api/candidate/avatar-url"
                name={candidateName}
                size="2xl"
                className="ring-4 ring-slate-100 shadow-md"
              />
              <p className="text-xs text-slate-500">
                {hasAvatar ? 'Current profile photo' : 'No profile photo uploaded yet'}
              </p>
            </div>

            {/* Drag-and-drop / upload button */}
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setIsDraggingFile(true);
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
                {hasAvatar ? <Camera className="h-5 w-5" /> : <ImageIcon className="h-5 w-5" />}
              </div>
              <p className="text-sm font-semibold text-slate-800">
                {hasAvatar ? 'Upload a new photo' : 'Add a profile photo'}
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
