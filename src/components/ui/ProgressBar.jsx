import { getScoreColor } from '../../utils/helpers';

export default function ProgressBar({
  value = 0,
  max = 100,
  label,
  showPercentage = true,
  size = 'md',
  colorScheme = 'auto', // 'auto', 'primary', 'teal', 'emerald', 'amber', 'purple'
  className = ''
}) {
  const percentage = Math.min(Math.max(Math.round((value / max) * 100), 0), 100);

  const heights = {
    sm: 'h-1.5',
    md: 'h-2.5',
    lg: 'h-4'
  };

  const getBarColor = () => {
    if (colorScheme === 'auto') {
      if (percentage >= 85) return 'bg-emerald-500';
      if (percentage >= 70) return 'bg-teal-500';
      if (percentage >= 50) return 'bg-amber-500';
      return 'bg-red-500';
    }

    const colors = {
      primary: 'bg-primary-600',
      teal: 'bg-teal-500',
      emerald: 'bg-emerald-500',
      amber: 'bg-amber-500',
      purple: 'bg-purple-600',
      blue: 'bg-blue-600'
    };

    return colors[colorScheme] || 'bg-primary-600';
  };

  return (
    <div className={`w-full ${className}`}>
      {(label || showPercentage) && (
        <div className="flex justify-between items-center mb-1.5 text-xs font-medium">
          {label && <span className="text-slate-700">{label}</span>}
          {showPercentage && <span className="text-slate-500 font-mono ml-auto">{percentage}%</span>}
        </div>
      )}
      <div
        role="progressbar"
        aria-valuenow={percentage}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={label || 'Completion progress'}
        className={`w-full bg-slate-100 rounded-full overflow-hidden ${heights[size]}`}
      >
        <div
          className={`${heights[size]} ${getBarColor()} transition-all duration-500 ease-out rounded-full`}
          style={{ width: `${percentage}%` }}
        />
      </div>
    </div>
  );
}
