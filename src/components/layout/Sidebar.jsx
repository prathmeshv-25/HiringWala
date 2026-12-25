import { useState, useRef, useEffect } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import {
  LayoutDashboard,
  Briefcase,
  Users,
  CalendarCheck,
  Award,
  Settings,
  LogOut,
  Sparkles,
  PlusCircle,
  Building2,
  ChevronRight,
  ChevronsUpDown,
  Check,
  X
} from 'lucide-react';
import { getFocusableElements, getNextModalFocusTarget } from '../../utils/modalFocus';

export default function Sidebar({ isOpen, onClose }) {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout, userOrganizations, activeOrganizationId, switchOrganization } = useAuth();
  const [orgDropdownOpen, setOrgDropdownOpen] = useState(false);
  const [isMobileViewport, setIsMobileViewport] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth < 1024 : false
  );
  const dropdownRef = useRef(null);
  const asideRef = useRef(null);
  const closeButtonRef = useRef(null);

  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return undefined;
    const mql = window.matchMedia('(max-width: 1023px)');
    const sync = () => setIsMobileViewport(mql.matches);
    sync();
    mql.addEventListener?.('change', sync);
    return () => mql.removeEventListener?.('change', sync);
  }, []);

  useEffect(() => {
    if (!asideRef.current) return;
    asideRef.current.inert = Boolean(isMobileViewport && !isOpen);
  }, [isMobileViewport, isOpen]);

  useEffect(() => {
    if (!isOpen || !isMobileViewport) return undefined;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    closeButtonRef.current?.focus();

    const handleDrawerKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose?.();
        return;
      }
      if (e.key === 'Tab' && asideRef.current) {
        const next = getNextModalFocusTarget({
          container: asideRef.current,
          activeElement: document.activeElement,
          shiftKey: e.shiftKey,
        });
        if (next && typeof next.focus === 'function') {
          e.preventDefault();
          next.focus();
        } else {
          const list = getFocusableElements(asideRef.current);
          if (list[0]) {
            e.preventDefault();
            list[0].focus();
          }
        }
      }
    };
    window.addEventListener('keydown', handleDrawerKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', handleDrawerKeyDown);
    };
  }, [isOpen, isMobileViewport, onClose]);

  useEffect(() => {
    function handleClickOutside(event) {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        setOrgDropdownOpen(false);
      }
    }
    function handleEsc(event) {
      if (event.key === 'Escape') {
        setOrgDropdownOpen(false);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleEsc);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleEsc);
    };
  }, []);

  const navigation = [
    { name: 'Dashboard', href: '/hr/dashboard', icon: LayoutDashboard, section: 'Pipeline' },
    { name: 'Job Management', href: '/hr/jobs', icon: Briefcase, section: 'Pipeline' },
    { name: 'Applications & Candidates', href: '/hr/candidates', icon: Users, section: 'Pipeline' },
    { name: 'AI Screening Rankings', href: '/hr/rankings', icon: Sparkles, badge: 'AI', section: 'Pipeline' },
    { name: 'Interviews & Evaluations', href: '/hr/interviews', icon: CalendarCheck, section: 'Pipeline' },
    { name: 'Final Decision & Offers', href: '/hr/offers', icon: Award, section: 'Pipeline' },
    { name: 'Recruiter & Company Profile', href: '/hr/profile', icon: Building2, section: 'Workspace' },
    { name: 'Settings', href: '/hr/settings', icon: Settings, section: 'Workspace' },
  ];

  const handleLogout = async () => {
    await logout();
    navigate('/');
  };

  return (
    <>
      {/* Mobile backdrop */}
      {isOpen && (
        <div
          aria-hidden="true"
          className="fixed inset-0 z-40 bg-slate-900/50 backdrop-blur-xs lg:hidden"
          onClick={onClose}
        />
      )}

      {/* Sidebar container */}
      <aside
        ref={asideRef}
        role={isMobileViewport && isOpen ? 'dialog' : undefined}
        aria-modal={isMobileViewport && isOpen ? 'true' : undefined}
        aria-label="Recruiter portal navigation"
        className={`fixed top-0 bottom-0 left-0 z-50 lg:z-40 w-64 bg-slate-900 text-slate-300 flex flex-col transition-transform duration-300 ease-in-out lg:translate-x-0 ${
          isOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        {/* Brand header */}
        <div className="h-16 flex items-center justify-between px-5 border-b border-slate-800 shrink-0">
          <Link to="/hr/dashboard" onClick={onClose} className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-primary-600 to-teal-400 flex items-center justify-center text-white shadow-lg shadow-primary-500/20">
              <Sparkles className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <span className="font-bold text-lg text-white tracking-tight">HiringWala</span>
              <span className="text-[10px] uppercase font-bold tracking-widest text-teal-400 block -mt-1">
                Recruiter Portal
              </span>
            </div>
          </Link>
          <button
            ref={closeButtonRef}
            type="button"
            onClick={onClose}
            aria-label="Close navigation menu"
            className="lg:hidden p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-400"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        {/* Quick action button */}
        <div className="p-4 shrink-0">
          <Link
            to="/hr/jobs/create"
            onClick={onClose}
            className="flex items-center justify-center gap-2 w-full py-2.5 px-4 bg-gradient-to-r from-primary-600 to-indigo-600 hover:from-primary-500 hover:to-indigo-500 text-white rounded-xl font-medium text-sm shadow-md shadow-primary-600/20 transition-all hover:scale-[1.02]"
          >
            <PlusCircle className="h-4 w-4" aria-hidden="true" />
            <span>Post New Job</span>
          </Link>
        </div>

        {/* Nav Links */}
        <nav aria-label="Recruiter navigation" className="flex-1 overflow-y-auto px-3 py-2 space-y-1 custom-scrollbar">
          {navigation.map((item, index) => {
            const showGroupHeader = index === 0 || navigation[index - 1].section !== item.section;
            const isActive = location.pathname === item.href || (item.href !== '/hr/dashboard' && location.pathname.startsWith(item.href));
            const Icon = item.icon;

            return (
              <div key={item.name}>
                {showGroupHeader && (
                  <p className={`px-3 text-[10px] font-bold uppercase tracking-wider text-slate-500 ${index === 0 ? 'pb-1' : 'pt-3 pb-1 border-t border-slate-800/80 mt-2'}`}>
                    {item.section === 'Pipeline' ? 'Hiring Pipeline' : 'Workspace & Account'}
                  </p>
                )}
                <Link
                  to={item.href}
                  onClick={onClose}
                  aria-current={isActive ? 'page' : undefined}
                  className={`flex items-center justify-between px-3 py-2.5 rounded-xl text-sm font-medium transition-all group ${
                    isActive
                      ? 'bg-primary-600/20 text-white font-semibold border-l-4 border-primary-500 pl-2'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                  }`}
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <Icon className={`h-4 w-4 shrink-0 transition-colors ${isActive ? 'text-primary-400' : 'text-slate-400 group-hover:text-slate-200'}`} aria-hidden="true" />
                    <span className="truncate">{item.name}</span>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {item.badge && (
                      <span className="px-1.5 py-0.5 text-[10px] font-bold rounded-md bg-gradient-to-r from-primary-500 to-teal-400 text-slate-900 uppercase">
                        {item.badge}
                      </span>
                    )}
                    {item.count && (
                      <span className="px-2 py-0.5 text-xs font-semibold rounded-full bg-slate-800 text-slate-400 group-hover:text-slate-200">
                        {item.count}
                      </span>
                    )}
                  </div>
                </Link>
              </div>
            );
          })}
        </nav>

        {/* Company Card & Multi-Organization Switcher */}
        <div className="p-4 border-t border-slate-800 space-y-3 relative shrink-0" ref={dropdownRef}>
          <button
            type="button"
            onClick={() => setOrgDropdownOpen(!orgDropdownOpen)}
            aria-haspopup="listbox"
            aria-expanded={orgDropdownOpen}
            aria-label="Switch company workspace"
            className="w-full text-left flex items-center justify-between p-2.5 rounded-xl bg-slate-800/60 hover:bg-slate-800 border border-slate-700/60 transition-all cursor-pointer group focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-400"
            title="Click to view or switch company workspace"
          >
            <div className="flex items-center gap-3 min-w-0">
              <div className="w-8 h-8 rounded-lg bg-teal-500/20 text-teal-400 flex items-center justify-center font-bold text-xs shrink-0">
                <Building2 className="h-4 w-4" aria-hidden="true" />
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-xs font-semibold text-white truncate">
                  {user?.companyName || user?.company_name || 'Your Company'}
                </p>
                <div className="flex items-center gap-1.5 mt-0.5">
                  <span className="text-[10px] font-semibold text-teal-400 capitalize px-1.5 py-0.5 rounded bg-teal-500/10 border border-teal-500/20">
                    {user?.org_role || user?.role || 'recruiter'}
                  </span>
                  <span className="text-[10px] text-slate-400 truncate">
                    {user?.jobTitle ? `${user.jobTitle}` : user?.name || ''}
                  </span>
                </div>
              </div>
            </div>
            <ChevronsUpDown className="h-3.5 w-3.5 text-slate-400 group-hover:text-slate-200 shrink-0 ml-1" aria-hidden="true" />
          </button>

          {/* Org Switcher Popover */}
          {orgDropdownOpen && (
            <div
              role="listbox"
              aria-label="Company workspaces"
              className="absolute bottom-full left-4 right-4 mb-2 bg-slate-800 border border-slate-700 rounded-2xl shadow-2xl p-2 z-50 space-y-1 animate-fade-in"
            >
              <div className="px-2.5 py-1.5 border-b border-slate-700/60 flex items-center justify-between">
                <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">
                  Company Workspaces
                </span>
                <span className="text-[10px] text-teal-400 font-medium">
                  {userOrganizations?.length || 1} available
                </span>
              </div>
              <div className="max-h-48 overflow-y-auto space-y-1 py-1 custom-scrollbar">
                {userOrganizations && userOrganizations.length > 0 ? (
                  userOrganizations.map((org) => {
                    const isSelected = activeOrganizationId
                      ? String(org.id) === String(activeOrganizationId)
                      : Boolean(org.is_active);
                    return (
                      <button
                        key={org.id}
                        type="button"
                        role="option"
                        aria-selected={isSelected}
                        onClick={async () => {
                          setOrgDropdownOpen(false);
                          if (!isSelected) {
                            await switchOrganization(org.id);
                          }
                        }}
                        className={`w-full flex items-center justify-between p-2 rounded-xl text-left text-xs transition-colors cursor-pointer ${
                          isSelected
                            ? 'bg-primary-600/20 text-white border border-primary-500/30'
                            : 'text-slate-300 hover:bg-slate-700/60 hover:text-white'
                        }`}
                      >
                        <div className="min-w-0 pr-2">
                          <p className="font-semibold truncate">{org.name}</p>
                          <p className="text-[10px] text-slate-400 capitalize">{org.role}</p>
                        </div>
                        {isSelected && <Check className="h-3.5 w-3.5 text-teal-400 shrink-0" aria-hidden="true" />}
                      </button>
                    );
                  })
                ) : (
                  <div className="p-2 text-center text-xs text-slate-400">
                    <p className="font-medium text-white">{user?.companyName || 'Primary Workspace'}</p>
                    <span className="text-[10px] text-slate-400">Single organization active</span>
                  </div>
                )}
              </div>
            </div>
          )}

          <button
            onClick={handleLogout}
            className="flex items-center justify-between w-full px-3 py-2 text-xs font-medium text-slate-400 hover:text-red-400 hover:bg-slate-800/60 rounded-lg transition-colors cursor-pointer"
          >
            <span className="flex items-center gap-2">
              <LogOut className="h-4 w-4" />
              Sign Out
            </span>
            <ChevronRight className="h-3.5 w-3.5 opacity-50" />
          </button>
        </div>
      </aside>
    </>
  );
}
