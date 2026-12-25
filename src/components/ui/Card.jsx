import { cn } from '../../utils/helpers';

export default function Card({
  children,
  className = '',
  padding = 'md',
  variant = 'default', // 'default' | 'dark' | 'muted'
  hover = false,
  onClick,
  ...props
}) {
  const paddings = {
    none: '',
    sm: 'p-4',
    md: 'p-5',
    lg: 'p-6',
    xl: 'p-8',
  };

  const hasCustomBg = /(?:^|\s)(?:!)?bg-/.test(className);
  const hasCustomBorder = /(?:^|\s)(?:!)?border-(?!0\b|t\b|r\b|b\b|l\b|x\b|y\b)/.test(className);

  const variantDefaults = {
    default: `${hasCustomBg ? '' : 'bg-white'} ${hasCustomBorder ? '' : 'border-slate-200'}`,
    dark: `${hasCustomBg ? '' : 'bg-slate-900'} text-white ${hasCustomBorder ? '' : 'border-slate-800'}`,
    muted: `${hasCustomBg ? '' : 'bg-slate-50'} ${hasCustomBorder ? '' : 'border-slate-200'}`,
  };

  return (
    <div
      className={cn(
        'border rounded-xl shadow-card transition-all duration-200',
        variantDefaults[variant] || variantDefaults.default,
        hover && 'hover:shadow-card-hover hover:-translate-y-0.5 cursor-pointer',
        onClick && 'cursor-pointer',
        paddings[padding],
        className
      )}
      onClick={onClick}
      {...props}
    >
      {children}
    </div>
  );
}

export function CardHeader({ children, className = '' }) {
  return (
    <div className={cn('flex items-center justify-between mb-4', className)}>
      {children}
    </div>
  );
}

export function CardTitle({ children, className = '', icon: Icon }) {
  return (
    <h3 className={cn('text-lg font-semibold text-slate-800 flex items-center gap-2', className)}>
      {Icon && <Icon size={20} className="text-primary-500" />}
      {children}
    </h3>
  );
}

export function CardDescription({ children, className = '' }) {
  return (
    <p className={cn('text-sm text-slate-500 mt-1', className)}>
      {children}
    </p>
  );
}
