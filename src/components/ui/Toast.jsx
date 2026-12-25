import { useEffect } from 'react';
import { CheckCircle2, AlertCircle, Info, AlertTriangle, X } from 'lucide-react';

export default function Toast({
  message,
  type = 'info', // 'success' | 'error' | 'warning' | 'info'
  onClose,
  duration = 4000
}) {
  useEffect(() => {
    if (!duration || duration <= 0 || !onClose) return undefined;
    const timer = setTimeout(() => {
      onClose();
    }, duration);
    return () => clearTimeout(timer);
  }, [duration, onClose, message]);

  if (!message) return null;

  const icons = {
    success: <CheckCircle2 className="h-5 w-5 text-emerald-500 flex-shrink-0" aria-hidden="true" />,
    error: <AlertCircle className="h-5 w-5 text-red-500 flex-shrink-0" aria-hidden="true" />,
    warning: <AlertTriangle className="h-5 w-5 text-amber-500 flex-shrink-0" aria-hidden="true" />,
    info: <Info className="h-5 w-5 text-blue-500 flex-shrink-0" aria-hidden="true" />
  };

  const borders = {
    success: 'border-emerald-200 bg-emerald-50/95 text-emerald-900',
    error: 'border-red-200 bg-red-50/95 text-red-900',
    warning: 'border-amber-200 bg-amber-50/95 text-amber-900',
    info: 'border-blue-200 bg-blue-50/95 text-blue-900'
  };

  return (
    <div
      role={type === 'error' ? 'alert' : 'status'}
      aria-live={type === 'error' ? 'assertive' : 'polite'}
      className={`fixed bottom-20 md:bottom-5 right-4 sm:right-5 max-w-sm z-50 flex items-center gap-3 px-4 py-3 rounded-xl border shadow-xl backdrop-blur-md ${borders[type] || borders.info} animate-toast-in`}
    >
      {icons[type] || icons.info}
      <p className="text-sm font-medium pr-2">{message}</p>
      {onClose && (
        <button
          type="button"
          onClick={onClose}
          aria-label="Dismiss notification"
          className="p-1 rounded-lg opacity-60 hover:opacity-100 transition-opacity cursor-pointer"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      )}
    </div>
  );
}
