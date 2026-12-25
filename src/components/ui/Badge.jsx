import { cn, getStatusConfig } from '../../utils/helpers';

export default function Badge({ children, variant = 'default', status, size = 'md', dot = false, className = '' }) {
  const sizeStyles = {
    xs: 'px-2 py-0.5 text-[11px]',
    sm: 'px-2 py-0.5 text-xs',
    md: 'px-2.5 py-1 text-xs',
    lg: 'px-3 py-1 text-sm',
  };
  const resolvedSize = sizeStyles[size] || sizeStyles.md;

  // If status is provided, use status config
  if (status) {
    const config = getStatusConfig(status);
    return (
      <span
        className={cn(
          'inline-flex items-center gap-1.5 font-medium rounded-full',
          resolvedSize,
          config.color,
          className
        )}
      >
        {dot && <span className={cn('w-1.5 h-1.5 rounded-full', config.dot)} />}
        {children || config.label}
      </span>
    );
  }

  const variantStyles = {
    default: 'bg-slate-100 text-slate-700',
    primary: 'bg-primary-50 text-primary-700',
    purple: 'bg-purple-50 text-purple-700',
    teal: 'bg-teal-50 text-teal-700',
    orange: 'bg-orange-50 text-orange-600',
    success: 'bg-emerald-50 text-emerald-700',
    warning: 'bg-amber-50 text-amber-700',
    danger: 'bg-red-50 text-red-700',
    info: 'bg-blue-50 text-blue-700',
    ai: 'bg-gradient-to-r from-primary-50 to-purple-50 text-primary-700',
  };

  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 font-medium rounded-full',
        resolvedSize,
        variantStyles[variant] || variantStyles.default,
        className
      )}
    >
      {dot && <span className={cn('w-1.5 h-1.5 rounded-full', 
        variant === 'success' ? 'bg-emerald-500' : 
        variant === 'danger' ? 'bg-red-500' : 
        variant === 'warning' ? 'bg-amber-500' : 
        variant === 'primary' ? 'bg-primary-500' :
        variant === 'info' ? 'bg-blue-500' :
        'bg-slate-400'
      )} />}
      {children}
    </span>
  );
}
