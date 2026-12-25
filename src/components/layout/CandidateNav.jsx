import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import {
  Sparkles,
  Search,
  Briefcase,
  FileText,
  CalendarCheck,
  Award,
  LogOut,
  Settings,
} from 'lucide-react';
import Avatar from '../ui/Avatar';

import NotificationPopover from '../notifications/NotificationPopover';

export default function CandidateNav() {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout } = useAuth();

  const navLinks = [
    { name: 'Dashboard', href: '/candidate/dashboard', icon: Briefcase },
    { name: 'Explore Jobs', href: '/candidate/jobs', icon: Search },
    { name: 'Applications', href: '/candidate/applications', icon: FileText },
    { name: 'Interviews', href: '/candidate/interviews', icon: CalendarCheck },
    { name: 'Offer Letters', href: '/candidate/offers', icon: Award },
  ];

  const mobileNavLinks = [
    ...navLinks,
    { name: 'Settings', href: '/candidate/settings', icon: Settings },
  ];

  const handleLogout = () => {
    logout();
    navigate('/');
  };

  return (
    <>
      {/* Desktop Header */}
      <header className="sticky top-0 z-50 bg-white/95 backdrop-blur-md border-b border-slate-200">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex items-center justify-between h-16">
            {/* Logo */}
            <Link to="/candidate/dashboard" className="flex items-center gap-2.5">
              <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-primary-600 to-indigo-600 flex items-center justify-center text-white shadow-md shadow-primary-500/20">
                <Sparkles className="h-5 w-5" />
              </div>
              <div className="flex flex-col">
                <span className="font-bold text-lg text-slate-900 tracking-tight leading-none">HiringWala</span>
                <span className="text-[10px] font-semibold text-primary-600 tracking-wider uppercase">Candidate Portal</span>
              </div>
            </Link>

            {/* Nav Links */}
            <nav className="hidden md:flex items-center space-x-1">
              {navLinks.map((link) => {
                const isActive = location.pathname === link.href || (link.href !== '/candidate/dashboard' && location.pathname.startsWith(link.href));
                return (
                  <Link
                    key={link.name}
                    to={link.href}
                    className={`px-4 py-2 rounded-xl text-sm font-medium transition-all ${
                      isActive
                        ? 'bg-primary-50 text-primary-700 font-semibold'
                        : 'text-slate-600 hover:text-slate-900 hover:bg-slate-50'
                    }`}
                  >
                    {link.name}
                  </Link>
                );
              })}
            </nav>

            {/* Profile & Controls */}
            <div className="flex items-center gap-3">
              {/* Live Notifications */}
              <NotificationPopover />

              <div className="h-6 w-px bg-slate-200" />


              {/* Profile button */}
              <Link
                to="/candidate/profile"
                aria-label="Candidate profile"
                className="flex items-center gap-2.5 p-1.5 rounded-xl hover:bg-slate-50 transition-colors"
              >
                <Avatar
                  src={user?.avatarUrl || user?.avatar_url || null}
                  refreshEndpoint={(user?.role === 'candidate' || user?.role === 'admin') ? '/api/candidate/avatar-url' : undefined}
                  name={user?.name || 'Candidate'}
                  size="sm"
                  status="online"
                />
                <div className="hidden sm:block text-left">
                  <p className="text-xs font-semibold text-slate-900 leading-tight">{user?.name || user?.full_name || 'Candidate'}</p>
                  <p className="text-[11px] text-slate-500 leading-tight">{user?.email || ''}</p>
                </div>
              </Link>

              {/* Settings link */}
              <Link
                to="/candidate/settings"
                aria-label="Account Settings"
                title="Settings, Security & AI Privacy"
                className={`p-2 rounded-xl transition-colors ${
                  location.pathname.startsWith('/candidate/settings')
                    ? 'bg-primary-50 text-primary-700'
                    : 'text-slate-500 hover:text-slate-800 hover:bg-slate-100'
                }`}
              >
                <Settings className="h-4 w-4" />
              </Link>

              {/* Logout button */}
              <button
                type="button"
                onClick={handleLogout}
                aria-label="Sign out"
                className="p-2 text-slate-400 hover:text-red-600 hover:bg-red-50 rounded-xl transition-colors cursor-pointer"
                title="Sign Out"
              >
                <LogOut className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          </div>
        </div>
      </header>

      {/* Mobile Bottom Navigation Bar */}
      <nav aria-label="Mobile navigation" className="md:hidden fixed bottom-0 left-0 right-0 z-40 bg-white border-t border-slate-200 px-1 py-1 shadow-lg">
        <div className="grid grid-cols-6 items-center gap-0.5">
          {mobileNavLinks.map((link) => {
            const isActive = location.pathname === link.href || (link.href !== '/candidate/dashboard' && location.pathname.startsWith(link.href));
            const Icon = link.icon;
            const mobileLabel = {
              'Dashboard': 'Home',
              'Explore Jobs': 'Jobs',
              'Applications': 'Apps',
              'Interviews': 'Rounds',
              'Offer Letters': 'Offers',
              'Settings': 'Settings',
            }[link.name] || link.name;
            return (
              <Link
                key={link.name}
                to={link.href}
                aria-label={link.name}
                aria-current={isActive ? 'page' : undefined}
                className={`flex flex-col items-center py-1.5 px-1 rounded-xl transition-all min-w-0 ${
                  isActive ? 'text-primary-600 font-semibold' : 'text-slate-500 hover:text-slate-800'
                }`}
              >
                <Icon className="h-4 w-4 mb-0.5 shrink-0" aria-hidden="true" />
                <span className="text-[10px] leading-tight truncate max-w-full">{mobileLabel}</span>
              </Link>
            );
          })}
        </div>
      </nav>
    </>
  );
}
