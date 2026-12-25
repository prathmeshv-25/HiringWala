import { Menu, Search } from 'lucide-react';
import { useInRouterContext, useLocation, useOutletContext } from 'react-router-dom';
import NotificationPopover from '../notifications/NotificationPopover';

function HeaderContent({
  title,
  subtitle,
  onMenuToggle,
  sidebarOpen = false,
  showSearch = false,
  showNotifications,
  searchValue,
  onSearchChange,
  searchPlaceholder = 'Search jobs, candidates, resume skills...',
  actions,
  children,
  isCandidate = false,
}) {
  // In candidate view, notification bell is already in CandidateNav topbar.
  // In HR view, notifications default to true because there is no other topbar notification bell.
  const hasNotifications = showNotifications !== undefined ? showNotifications : !isCandidate;
  const hasSearch = Boolean(showSearch);

  return (
    <header className="sticky top-0 z-30 bg-white/95 backdrop-blur-md border-b border-slate-200/80 px-4 sm:px-6 py-3.5">
      <div className="flex items-center justify-between gap-4">
        {/* Left side: Menu toggle + Page title */}
        <div className="flex items-center gap-3 min-w-0">
          {onMenuToggle && (
            <button
              type="button"
              onClick={onMenuToggle}
              aria-label="Open navigation menu"
              aria-expanded={Boolean(sidebarOpen)}
              className="lg:hidden p-2 rounded-xl text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition-colors cursor-pointer shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
            >
              <Menu className="h-5 w-5" aria-hidden="true" />
            </button>
          )}
          <div className="min-w-0">
            {title && <h1 className="text-xl font-bold text-slate-900 tracking-tight truncate">{title}</h1>}
            {subtitle && <p className="text-xs text-slate-500 truncate hidden sm:block">{subtitle}</p>}
          </div>
        </div>

        {/* Center/Right: Quick Search + Live Notifications + Actions / Children */}
        {(hasSearch || hasNotifications || actions || children) && (
          <div className="flex items-center gap-3">
            {hasSearch && (
              <div className="hidden md:flex flex-1 max-w-xs lg:max-w-md">
                <div className="relative w-full">
                  <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
                  <input
                    type="text"
                    value={searchValue !== undefined ? searchValue : undefined}
                    onChange={onSearchChange}
                    placeholder={searchPlaceholder}
                    className="w-full pl-10 pr-4 py-2 text-sm bg-slate-100/70 border border-transparent rounded-xl focus:bg-white focus:border-primary-300 focus:ring-2 focus:ring-primary-100 focus:outline-none transition-all placeholder:text-slate-400"
                  />
                </div>
              </div>
            )}

            {actions}
            {children}

            {hasNotifications && <NotificationPopover />}
          </div>
        )}
      </div>
    </header>
  );
}

function RouterHeader(props) {
  const location = useLocation();
  const outletContext = useOutletContext() || {};
  const isCandidate = location?.pathname ? location.pathname.startsWith('/candidate') : false;
  return (
    <HeaderContent
      {...props}
      onMenuToggle={props.onMenuToggle || (!isCandidate ? outletContext.onMenuToggle : undefined)}
      sidebarOpen={props.sidebarOpen ?? outletContext.sidebarOpen}
      isCandidate={isCandidate}
    />
  );
}

export default function Header(props) {
  const inRouter = useInRouterContext();
  return inRouter ? <RouterHeader {...props} /> : <HeaderContent {...props} isCandidate={false} />;
}
