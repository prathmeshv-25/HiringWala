export default function ProgressRing({
  value = 0,
  size = 80,
  strokeWidth = 8,
  label,
  sublabel,
  colorScheme = 'auto',
  variant = 'light', // 'light' | 'dark'
  animate = true
}) {
  const percentage = Math.min(Math.max(Math.round(value), 0), 100);
  const radius = (size - strokeWidth) / 2;
  const circumference = radius * 2 * Math.PI;
  const strokeDashoffset = circumference - (percentage / 100) * circumference;

  const getColor = () => {
    if (colorScheme === 'auto') {
      if (percentage >= 85) return '#10b981'; // emerald
      if (percentage >= 70) return '#0d9488'; // teal
      if (percentage >= 50) return '#f59e0b'; // amber
      return '#ef4444'; // red
    }
    const map = {
      primary: '#4f46e5',
      teal: '#0d9488',
      emerald: '#10b981',
      amber: '#f59e0b',
      purple: '#9333ea',
    };
    return map[colorScheme] || '#4f46e5';
  };

  const strokeColor = getColor();
  const isDark = variant === 'dark';

  return (
    <div
      className="inline-flex flex-col items-center justify-center"
      role="progressbar"
      aria-valuenow={percentage}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-label={label || 'Match percentage'}
    >
      <div className="relative inline-flex items-center justify-center">
        <svg width={size} height={size} className="transform -rotate-90" aria-hidden="true">
          {/* Background circle */}
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            stroke={isDark ? 'rgba(255, 255, 255, 0.14)' : '#f1f5f9'}
            strokeWidth={strokeWidth}
            fill="transparent"
          />
          {/* Progress circle */}
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            stroke={strokeColor}
            strokeWidth={strokeWidth}
            strokeDasharray={circumference}
            strokeDashoffset={strokeDashoffset}
            strokeLinecap="round"
            fill="transparent"
            className={animate ? 'transition-all duration-700 ease-out' : ''}
          />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span
            className={`font-bold font-mono ${isDark ? 'text-white' : 'text-slate-900'}`}
            style={{ fontSize: size > 100 ? '1.5rem' : '1.1rem' }}
          >
            {percentage}%
          </span>
          {sublabel && (
            <span className={`text-[10px] uppercase font-medium -mt-1 ${isDark ? 'text-slate-300' : 'text-slate-400'}`}>
              {sublabel}
            </span>
          )}
        </div>
      </div>
      {label && <span className={`mt-2 text-xs font-medium ${isDark ? 'text-slate-300' : 'text-slate-600'}`}>{label}</span>}
    </div>
  );
}
