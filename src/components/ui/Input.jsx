import { forwardRef, useId } from 'react';
import { cn } from '../../utils/helpers';

const Input = forwardRef(({
  label,
  error,
  helperText,
  icon: Icon,
  rightIcon: RightIcon,
  rightIconLabel,
  onRightIconClick,
  variant = 'light', // 'light' | 'dark'
  className = '',
  id,
  type = 'text',
  required = false,
  'aria-describedby': ariaDescribedBy,
  ...props
}, ref) => {
  const autoId = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const slug = label ? label.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') : undefined;
  const inputId = id || (slug ? `${slug}-${autoId}` : autoId);
  const errorId = error ? `${inputId}-error` : undefined;
  const helperId = !error && helperText ? `${inputId}-helper` : undefined;
  const describedBy = [ariaDescribedBy, errorId, helperId].filter(Boolean).join(' ') || undefined;

  const isDark = variant === 'dark';

  const baseClasses =
    isDark
      ? 'w-full rounded-xl border px-3.5 py-2.5 text-sm bg-slate-900 text-white placeholder:text-slate-400 border-slate-700 focus:border-primary-400 focus:ring-primary-500/25'
      : 'w-full rounded-xl border bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 border-slate-200 focus:border-primary-500 focus:ring-primary-100';

  return (
    <div className="w-full">
      {label && (
        <label
          htmlFor={inputId}
          className={cn(
            'block text-sm font-medium mb-1.5',
            isDark ? 'text-slate-200' : 'text-slate-700'
          )}
        >
          {label}
          {required && <span className="text-red-500 ml-1" aria-hidden="true">*</span>}
        </label>
      )}
      <div className="relative">
        {Icon && (
          <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400" aria-hidden="true">
            <Icon className="h-4 w-4" />
          </div>
        )}
        <input
          ref={ref}
          id={inputId}
          type={type}
          required={required}
          aria-invalid={error ? 'true' : undefined}
          aria-describedby={describedBy}
          className={cn(
            baseClasses,
            'focus:outline-none focus:ring-2 transition-all duration-150',
            Icon && 'pl-10',
            RightIcon && 'pr-10',
            error && 'border-red-400 focus:border-red-500 focus:ring-red-200',
            className
          )}
          {...props}
        />
        {RightIcon && (
          onRightIconClick ? (
            <button
              type="button"
              onClick={onRightIconClick}
              aria-label={rightIconLabel || (type === 'password' ? 'Show password' : type === 'text' && props.autoComplete?.includes('password') ? 'Hide password' : 'Toggle input action')}
              className="absolute inset-y-0 right-0 pr-3 flex items-center text-slate-400 hover:text-slate-600 focus:outline-none focus-visible:text-primary-600 cursor-pointer"
            >
              <RightIcon className="h-4 w-4" aria-hidden="true" />
            </button>
          ) : (
            <span className="absolute inset-y-0 right-0 pr-3.5 flex items-center text-slate-400 pointer-events-none" aria-hidden="true">
              <RightIcon className="h-4 w-4" />
            </span>
          )
        )}
      </div>
      {error && (
        <p id={errorId} role="alert" className={cn('mt-1.5 text-xs', isDark ? 'text-red-400' : 'text-red-600')}>
          {error}
        </p>
      )}
      {!error && helperText && (
        <p id={helperId} className={cn('mt-1.5 text-xs', isDark ? 'text-slate-400' : 'text-slate-500')}>
          {helperText}
        </p>
      )}
    </div>
  );
});

Input.displayName = 'Input';
export default Input;
