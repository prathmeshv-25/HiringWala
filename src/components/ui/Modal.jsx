import { useEffect, useId, useRef } from 'react';
import { X } from 'lucide-react';
import { getFocusableElements, getNextModalFocusTarget } from '../../utils/modalFocus';

export default function Modal({
  isOpen,
  onClose,
  title,
  subtitle,
  children,
  footer,
  size = 'md',
  showClose = true,
  closeDisabled = false,
  closeLabel = 'Close dialog',
  ariaLabel,
}) {
  const titleId = useId();
  const dialogRef = useRef(null);
  const previousFocusRef = useRef(null);
  const onCloseRef = useRef(onClose);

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
        if (!closeDisabled) {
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
  }, [isOpen, closeDisabled]);

  if (!isOpen) return null;

  const sizes = {
    sm: 'max-w-md',
    md: 'max-w-xl',
    lg: 'max-w-3xl',
    xl: 'max-w-5xl',
    full: 'max-w-full m-4'
  };

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto animate-fade-in">
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs transition-opacity"
        onClick={() => {
          if (!closeDisabled) {
            onClose?.();
          }
        }}
      />

      {/* Modal dialog */}
      <div className="flex min-h-full items-center justify-center p-4 text-center">
        <div
          ref={dialogRef}
          role="dialog"
          aria-modal="true"
          aria-labelledby={title ? titleId : undefined}
          aria-label={!title ? (ariaLabel || 'Dialog') : undefined}
          tabIndex={-1}
          className={`relative w-full ${sizes[size]} transform overflow-hidden rounded-2xl bg-white text-left align-middle shadow-2xl transition-all border border-slate-100 focus:outline-none`}
        >
          {/* Header */}
          {(title || showClose) && (
            <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
              <div>
                {title && <h3 id={titleId} className="text-lg font-semibold text-slate-900">{title}</h3>}
                {subtitle && <p className="text-sm text-slate-500 mt-0.5">{subtitle}</p>}
              </div>
              {showClose && (
                <button
                  type="button"
                  onClick={() => {
                    if (!closeDisabled) {
                      onClose?.();
                    }
                  }}
                  disabled={closeDisabled}
                  aria-label={closeLabel}
                  className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  <X className="h-5 w-5" />
                </button>
              )}
            </div>
          )}

          {/* Content */}
          <div className="px-6 py-5 max-h-[75vh] overflow-y-auto">
            {children}
          </div>

          {/* Footer */}
          {footer && (
            <div className="flex items-center justify-end gap-3 border-t border-slate-100 bg-slate-50/50 px-6 py-4">
              {footer}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
