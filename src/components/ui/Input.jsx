import { forwardRef } from 'react';
import { cn } from '../../utils/helpers';

const Input = forwardRef(({
  label,
  error,
  helperText,
  icon: Icon,
  rightIcon: RightIcon,
  onRightIconClick,
  variant = 'light', // 'light' | 'dark'
  className = '',
  id,
  type = 'text',
  required = false,
  ...props
}, ref) => {
  const inputId = id || (label ? label.toLowerCase().replace(/\s+/g, '-') : undefined);

  const baseClasses =
    variant === 'dark'
      ? 'w-full rounded-xl border px-3.5 py-2.5 text-sm bg-slate-900 text-white placeholder:text-slate-500 border-slate-700 focus:border-primary-500 focus:ring-primary-500/20'
      : 'w-full rounded-xl border bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 border-slate-200 focus:border-primary-500 focus:ring-primary-100';

  return (
    <div className="w-full">
      {label && (
        <label htmlFor={inputId} className="block text-sm font-medium text-slate-700 mb-1.5">
          {label}
          {required && <span className="text-red-500 ml-1">*</span>}
        </label>
      )}
      <div className="relative">
        {Icon && (
          <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
            <Icon className="h-4 w-4" />
          </div>
        )}
        <input
          ref={ref}
          id={inputId}
          type={type}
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
          <div 
            onClick={onRightIconClick} 
            className={cn(
              "absolute inset-y-0 right-0 pr-3.5 flex items-center text-slate-400",
              onRightIconClick && "cursor-pointer hover:text-slate-600"
            )}
          >
            <RightIcon className="h-4 w-4" />
          </div>
        )}
      </div>
      {error && <p className="mt-1.5 text-xs text-red-600">{error}</p>}
      {!error && helperText && <p className="mt-1.5 text-xs text-slate-500">{helperText}</p>}
    </div>
  );
});

Input.displayName = 'Input';
export default Input;
