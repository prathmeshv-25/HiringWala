import { forwardRef, useId } from 'react';
import { cn } from '../../utils/helpers';

const Textarea = forwardRef(({
  label,
  error,
  helperText,
  className = '',
  id,
  rows = 4,
  required = false,
  'aria-describedby': ariaDescribedBy,
  ...props
}, ref) => {
  const autoId = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const slug = label ? label.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') : undefined;
  const textareaId = id || (slug ? `${slug}-${autoId}` : autoId);
  const errorId = error ? `${textareaId}-error` : undefined;
  const helperId = !error && helperText ? `${textareaId}-helper` : undefined;
  const describedBy = [ariaDescribedBy, errorId, helperId].filter(Boolean).join(' ') || undefined;

  return (
    <div className="w-full">
      {label && (
        <label htmlFor={textareaId} className="block text-sm font-medium text-slate-700 mb-1.5">
          {label}
          {required && <span className="text-red-500 ml-1" aria-hidden="true">*</span>}
        </label>
      )}
      <textarea
        ref={ref}
        id={textareaId}
        rows={rows}
        required={required}
        aria-invalid={error ? 'true' : undefined}
        aria-describedby={describedBy}
        className={cn(
          'w-full rounded-xl border bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400',
          'focus:outline-none focus:ring-2 transition-all duration-150',
          error
            ? 'border-red-300 focus:border-red-500 focus:ring-red-200'
            : 'border-slate-200 focus:border-primary-500 focus:ring-primary-100',
          className
        )}
        {...props}
      />
      {error && <p id={errorId} role="alert" className="mt-1.5 text-xs text-red-600">{error}</p>}
      {!error && helperText && <p id={helperId} className="mt-1.5 text-xs text-slate-500">{helperText}</p>}
    </div>
  );
});

Textarea.displayName = 'Textarea';
export default Textarea;
