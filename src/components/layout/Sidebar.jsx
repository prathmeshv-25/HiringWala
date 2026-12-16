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
  Shield
} from 'lucide-react';
import Badge from '../ui/Badge';

export default function Sidebar({ isOpen, onClose }) {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout, userOrganizations, activeOrganizationId, switchOrganization } = useAuth();
  const [orgDropdownOpen, setOrgDropdownOpen] = useState(false);
  const dropdownRef = useRef(null);

  useEffect(() => {
    function handleClickOutside(event) {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        setOrgDropdownOpen(false);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const navigation = [
    { name: 'Dashboard', href: '/hr/dashboard', icon: LayoutDashboard },
    { name: 'Job Management', href: '/hr/jobs', icon: Briefcase },
    { name: 'Applications & Candidates', href: '/hr/candidates', icon: Users },
    { name: 'AI Screening Rankings', href: '/hr/rankings', icon: Sparkles, badge: 'AI' },
    { name: 'Interviews & Evaluations', href: '/hr/interviews', icon: CalendarCheck },
    { name: 'Final Decision & Offers', href: '/hr/offers', icon: Award },
    { name: 'Recruiter & Company Profile', href: '/hr/profile', icon: Building2 },
    { name: 'Settings', href: '/hr/settings', icon: Settings },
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
          className="fixed inset-0 z-40 bg-slate-900/50 backdrop-blur-xs lg:hidden"
          onClick={onClose}
        />
      )}

      {/* Sidebar container */}
      <aside
        className={`fixed top-0 bottom-0 left-0 z-40 w-64 bg-slate-900 text-slate-300 flex flex-col transition-transform duration-300 ease-in-out lg:translate-x-0 ${
          isOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        {/* Brand header */}
        <div className="h-16 flex items-center justify-between px-6 border-b border-slate-800">
          <Link to="/hr/dashboard" className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-primary-600 to-teal-400 flex items-center justify-center text-white shadow-lg shadow-primary-500/20">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <span className="font-bold text-lg text-white tracking-tight">HiringWala</span>
              <span className="text-[10px] uppercase font-bold tracking-widest text-teal-400 block -mt-1">
                Recruiter Portal
              </span>
            </div>
          </Link>
        </div>

        {/* Quick action button */}
        <div className="p-4">
          <Link
            to="/hr/jobs/create"
            className="flex items-center justify-center gap-2 w-full py-2.5 px-4 bg-gradient-to-r from-primary-600 to-indigo-600 hover:from-primary-500 hover:to-indigo-500 text-white rounded-xl font-medium text-sm shadow-md shadow-primary-600/20 transition-all hover:scale-[1.02]"
          >
            <PlusCircle className="h-4 w-4" />
            <span>Post New Job</span>
          </Link>
        </div>

        {/* Nav Links */}
        <nav className="flex-1 overflow-y-auto px-3 py-2 space-y-1 custom-scrollbar">
          {navigation.map((item) => {
            const isActive = location.pathname === item.href || (item.href !== '/hr/dashboard' && location.pathname.startsWith(item.href));
            const Icon = item.icon;

            return (
              <Link
                key={item.name}
                to={item.href}
                onClick={onClose}
                className={`flex items-center justify-between px-3 py-2.5 rounded-xl text-sm font-medium transition-all group ${
                  isActive
                    ? 'bg-primary-600/20 text-white font-semibold border-l-4 border-primary-500 pl-2'
                    : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                }`}
              >
                <div className="flex items-center gap-3">
                  <Icon className={`h-4 w-4 transition-colors ${isActive ? 'text-primary-400' : 'text-slate-400 group-hover:text-slate-200'}`} />
                  <span>{item.name}</span>
                </div>
                <div className="flex items-center gap-1.5">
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
            );
          })}
        </nav>

        {/* Company Card & Multi-Organization Switcher */}
        <div className="p-4 border-t border-slate-800 space-y-3 relative" ref={dropdownRef}>
          <button
            type="button"
            onClick={() => setOrgDropdownOpen(!orgDropdownOpen)}
            className="w-full text-left flex items-center justify-between p-2.5 rounded-xl bg-slate-800/60 hover:bg-slate-800 border border-slate-700/60 transition-all cursor-pointer group"
            title="Click to view or switch company workspace"
          >
            <div className="flex items-center gap-3 min-w-0">
              <div className="w-8 h-8 rounded-lg bg-teal-500/20 text-teal-400 flex items-center justify-center font-bold text-xs shrink-0">
                <Building2 className="h-4 w-4" />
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
            <ChevronsUpDown className="h-3.5 w-3.5 text-slate-400 group-hover:text-slate-200 shrink-0 ml-1" />
          </button>

          {/* Org Switcher Popover */}
          {orgDropdownOpen && (
            <div className="absolute bottom-full left-4 right-4 mb-2 bg-slate-800 border border-slate-700 rounded-2xl shadow-2xl p-2 z-50 space-y-1 animate-in fade-in zoom-in-95 duration-150">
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
                    const isSelected = org.id === activeOrganizationId || org.is_active;
                    return (
                      <button
                        key={org.id}
                        type="button"
                        onClick={async () => {
                          setOrgDropdownOpen(false);
                          if (!isSelected) {
                            await switchOrganization(org.id);
                            window.location.reload();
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
                        {isSelected && <Check className="h-3.5 w-3.5 text-teal-400 shrink-0" />}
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
