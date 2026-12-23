import { useEffect, useId, useRef } from 'react';
import { X } from 'lucide-react';
import { getFocusableElements, getNextModalFocusTarget } from '../../utils/modalFocus';

/**
 * Shared accessible modal dialog used across HR and Candidate portals.
 * Implements WAI-ARIA dialog semantics, keyboard focus trapping, Escape closing,
 * background scroll lock, and trigger focus restoration on close.
 */
export default function Modal({
  isOpen,
  onClose,
  title,
  subtitle,
  description,
  children,
  footer,
  size = 'md',
  variant = 'default',
  loading = false,
  showClose = true,
  closeDisabled = false,
  closeLabel = 'Close dialog',
  ariaLabel,
}) {
  const titleId = useId();
  const descriptionId = useId();
  const dialogRef = useRef(null);
  const previousFocusRef = useRef(null);
  const onCloseRef = useRef(onClose);

  const resolvedDescription = description || subtitle || '';
  const effectiveCloseDisabled = Boolean(closeDisabled || loading);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    if (!isOpen) return undefined;

    previousFocusRef.current = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    // Move focus into the dialog after mount
    const dialogEl = dialogRef.current;
    if (dialogEl) {
      const focusable = getFocusableElements(dialogEl);
      const preferredTarget = focusable[0] || dialogEl;
      if (typeof preferredTarget.focus === 'function') {
        preferredTarget.focus();
      }
    }

    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        if (!effectiveCloseDisabled) {
          e.preventDefault();
          onCloseRef.current?.();
        }
        return;
      }

      if (e.key === 'Tab' && dialogRef.current) {
        const nextTarget = getNextModalFocusTarget({
          container: dialogRef.current,
          activeElement: document.activeElement,
          shiftKey: e.shiftKey,
        });
        if (nextTarget && typeof nextTarget.focus === 'function') {
          e.preventDefault();
          nextTarget.focus();
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', handleKeyDown);

      const triggerEl = previousFocusRef.current;
      if (triggerEl && triggerEl.isConnected !== false && typeof triggerEl.focus === 'function') {
        triggerEl.focus();
      }
      previousFocusRef.current = null;
    };
  }, [isOpen, effectiveCloseDisabled]);

  if (!isOpen) return null;

  const sizes = {
    sm: 'max-w-md',
    md: 'max-w-xl',
    lg: 'max-w-3xl',
    xl: 'max-w-5xl',
    full: 'max-w-full sm:m-4',
  };

  const headerTone = {
    default: 'border-slate-100',
    danger: 'border-red-100 bg-red-50/40',
    warning: 'border-amber-100 bg-amber-50/40',
    success: 'border-emerald-100 bg-emerald-50/40',
  }[variant] || 'border-slate-100';

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto">
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs"
        aria-hidden="true"
        onClick={() => {
          if (!effectiveCloseDisabled) {
            onClose?.();
          }
        }}
      />

      {/* Modal dialog container */}
      <div className="flex min-h-full items-center justify-center p-3 sm:p-4 text-center">
        <div
          ref={dialogRef}
          role="dialog"
          aria-modal="true"
          aria-labelledby={title ? titleId : undefined}
          aria-describedby={resolvedDescription ? descriptionId : undefined}
          aria-label={!title ? (ariaLabel || 'Dialog') : undefined}
          aria-busy={loading ? 'true' : undefined}
          tabIndex={-1}
          className={`relative flex flex-col max-h-[92vh] w-full ${sizes[size] || sizes.md} overflow-hidden rounded-2xl bg-white text-left align-middle shadow-2xl border border-slate-100 focus:outline-none`}
        >
          {/* Header */}
          {(title || resolvedDescription || showClose) && (
            <div className={`flex items-start justify-between gap-3 border-b px-4 sm:px-6 py-4 shrink-0 ${headerTone}`}>
              <div className="min-w-0">
                {title && (
                  <h3 id={titleId} className="text-base sm:text-lg font-semibold text-slate-900 leading-snug">
                    {title}
                  </h3>
                )}
                {resolvedDescription && (
                  <p id={descriptionId} className="text-xs sm:text-sm text-slate-500 mt-1 leading-relaxed">
                    {resolvedDescription}
                  </p>
                )}
              </div>
              {showClose && (
                <button
                  type="button"
                  onClick={() => {
                    if (!effectiveCloseDisabled) {
                      onClose?.();
                    }
                  }}
                  disabled={effectiveCloseDisabled}
                  aria-label={closeLabel}
                  className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors disabled:opacity-40 disabled:cursor-not-allowed shrink-0"
                >
                  <X className="h-5 w-5" />
                </button>
              )}
            </div>
          )}

          {/* Scrollable Content */}
          <div className="px-4 sm:px-6 py-4 sm:py-5 overflow-y-auto flex-1">
            {children}
          </div>

          {/* Footer */}
          {footer && (
            <div className="flex flex-col-reverse sm:flex-row sm:items-center sm:justify-end gap-2.5 sm:gap-3 border-t border-slate-100 bg-slate-50/70 px-4 sm:px-6 py-3.5 sm:py-4 shrink-0">
              {footer}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
