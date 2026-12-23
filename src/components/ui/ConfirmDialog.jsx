import { AlertCircle, AlertTriangle, CheckCircle2, Info } from 'lucide-react';
import Modal from './Modal';
import Button from './Button';

const VARIANT_STYLES = {
  danger: {
    modalVariant: 'danger',
    boxClass: 'bg-red-50 border-red-200 text-red-900',
    iconClass: 'text-red-600',
    Icon: AlertCircle,
    buttonVariant: 'danger',
    buttonClass: 'bg-red-600 hover:bg-red-700 text-white',
  },
  warning: {
    modalVariant: 'warning',
    boxClass: 'bg-amber-50 border-amber-200 text-amber-900',
    iconClass: 'text-amber-600',
    Icon: AlertTriangle,
    buttonVariant: 'primary',
    buttonClass: 'bg-amber-600 hover:bg-amber-700 text-white',
  },
  success: {
    modalVariant: 'success',
    boxClass: 'bg-emerald-50 border-emerald-200 text-emerald-900',
    iconClass: 'text-emerald-600',
    Icon: CheckCircle2,
    buttonVariant: 'primary',
    buttonClass: 'bg-emerald-600 hover:bg-emerald-700 text-white',
  },
  primary: {
    modalVariant: 'default',
    boxClass: 'bg-primary-50 border-primary-200 text-primary-900',
    iconClass: 'text-primary-600',
    Icon: Info,
    buttonVariant: 'primary',
    buttonClass: '',
  },
};

/**
 * Reusable accessible confirmation dialog built directly on Modal.jsx.
 * Provides consistent consequence callouts, loading state locking, inline error
 * feedback, and duplicate-submission protection.
 */
export default function ConfirmDialog({
  isOpen,
  onClose,
  onConfirm,
  title,
  description,
  consequences,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  variant = 'danger',
  loading = false,
  disabled = false,
  error = '',
  size = 'sm',
  children,
}) {
  const style = VARIANT_STYLES[variant] || VARIANT_STYLES.danger;
  const Icon = style.Icon;
  const consequenceItems = Array.isArray(consequences)
    ? consequences.filter(Boolean)
    : consequences
    ? [consequences]
    : [];

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title={title}
      description={description}
      size={size}
      variant={style.modalVariant}
      loading={loading}
      footer={
        <>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => {
              if (!loading) onClose?.();
            }}
            disabled={loading}
            className="w-full sm:w-auto"
          >
            {cancelLabel}
          </Button>
          <Button
            type="button"
            variant={style.buttonVariant}
            size="sm"
            loading={loading}
            disabled={loading || disabled}
            onClick={() => {
              if (!loading && !disabled) {
                onConfirm?.();
              }
            }}
            className={`w-full sm:w-auto ${style.buttonClass}`}
          >
            {loading ? 'Processing…' : confirmLabel}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {consequenceItems.length > 0 && (
          <div className={`p-3.5 rounded-xl border text-xs leading-relaxed flex items-start gap-2.5 ${style.boxClass}`}>
            <Icon className={`h-4 w-4 shrink-0 mt-0.5 ${style.iconClass}`} />
            <div className="space-y-1">
              {consequenceItems.map((item, idx) => (
                <p key={idx}>{item}</p>
              ))}
            </div>
          </div>
        )}

        {children}

        {error && (
          <div
            role="alert"
            className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs font-medium text-red-800 flex items-start gap-2"
          >
            <AlertCircle className="h-4 w-4 text-red-600 shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}
      </div>
    </Modal>
  );
}
