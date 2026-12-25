import { useId, useState } from 'react';

export default function Tooltip({
  text,
  children,
  position = 'top' // 'top' | 'bottom' | 'left' | 'right'
}) {
  const [isVisible, setIsVisible] = useState(false);
  const tooltipId = useId();

  const positions = {
    top: 'bottom-full left-1/2 -translate-x-1/2 mb-2',
    bottom: 'top-full left-1/2 -translate-x-1/2 mt-2',
    left: 'right-full top-1/2 -translate-y-1/2 mr-2',
    right: 'left-full top-1/2 -translate-y-1/2 ml-2'
  };

  return (
    <div
      className="relative inline-block"
      onMouseEnter={() => setIsVisible(true)}
      onMouseLeave={() => setIsVisible(false)}
      onFocus={() => setIsVisible(true)}
      onBlur={() => setIsVisible(false)}
      aria-describedby={isVisible && text ? tooltipId : undefined}
    >
      {children}
      {isVisible && text && (
        <div
          id={tooltipId}
          role="tooltip"
          className={`absolute ${positions[position]} z-40 px-2.5 py-1 text-xs font-medium text-white bg-slate-900 rounded-lg shadow-lg whitespace-nowrap pointer-events-none transition-opacity duration-200`}
        >
          {text}
        </div>
      )}
    </div>
  );
}
