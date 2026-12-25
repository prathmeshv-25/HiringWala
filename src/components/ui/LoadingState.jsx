import { Loader2 } from 'lucide-react';

export default function LoadingState({
  message = 'Loading data...',
  fullScreen = false
}) {
  if (fullScreen) {
    return (
      <div role="status" aria-live="polite" className="fixed inset-0 z-50 flex items-center justify-center bg-white/80 backdrop-blur-xs">
        <div className="flex flex-col items-center gap-3 p-6 bg-white rounded-2xl shadow-xl border border-slate-100">
          <Loader2 className="h-8 w-8 text-primary-600 animate-spin" aria-hidden="true" />
          <p className="text-sm font-medium text-slate-600">{message}</p>
        </div>
      </div>
    );
  }

  return (
    <div role="status" aria-live="polite" className="flex flex-col items-center justify-center p-12 text-center">
      <Loader2 className="h-8 w-8 text-primary-600 animate-spin mb-3" aria-hidden="true" />
      <p className="text-sm font-medium text-slate-500">{message}</p>
    </div>
  );
}
