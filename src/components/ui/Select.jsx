import { forwardRef, useId } from 'react';
import { cn } from '../../utils/helpers';
import { ChevronDown } from 'lucide-react';

const Select = forwardRef(({
  label,
  options = [],
  error,
  helperText,
  icon: Icon,
  className = '',
  id,
  required = false,
  placeholder = 'Select an option',
  'aria-describedby': ariaDescribedBy,
  ...props
}, ref) => {
  const autoId = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const slug = label ? label.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') : undefined;
  const selectId = id || (slug ? `${slug}-${autoId}` : autoId);
  const errorId = error ? `${selectId}-error` : undefined;
  const helperId = !error && helperText ? `${selectId}-helper` : undefined;
  const describedBy = [ariaDescribedBy, errorId, helperId].filter(Boolean).join(' ') || undefined;

  return (
    <div className="w-full">
      {label && (
        <label htmlFor={selectId} className="block text-sm font-medium text-slate-700 mb-1.5">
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
        <select
          ref={ref}
          id={selectId}
          required={required}
          aria-invalid={error ? 'true' : undefined}
          aria-describedby={describedBy}
          className={cn(
            'w-full rounded-xl border bg-white px-3.5 py-2.5 text-sm text-slate-900 appearance-none pr-10',
            'focus:outline-none focus:ring-2 transition-all duration-150',
            Icon && 'pl-10',
            error
              ? 'border-red-300 focus:border-red-500 focus:ring-red-200'
              : 'border-slate-200 focus:border-primary-500 focus:ring-primary-100',
            className
          )}
          {...props}
        >
          {placeholder && <option value="">{placeholder}</option>}
          {options.map((opt) => {
            const value = typeof opt === 'object' ? opt.value : opt;
            const labelStr = typeof opt === 'object' ? opt.label : opt;
            return (
              <option key={value} value={value}>
                {labelStr}
              </option>
            );
          })}
        </select>
        <div className="absolute inset-y-0 right-0 pr-3.5 flex items-center pointer-events-none text-slate-400" aria-hidden="true">
          <ChevronDown className="h-4 w-4" />
        </div>
      </div>
      {error && <p id={errorId} role="alert" className="mt-1.5 text-xs text-red-600">{error}</p>}
      {!error && helperText && <p id={helperId} className="mt-1.5 text-xs text-slate-500">{helperText}</p>}
    </div>
  );
});

Select.displayName = 'Select';
export default Select;
