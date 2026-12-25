import { useMemo } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Bell, Cpu, ShieldCheck, ArrowRight, Sparkles } from 'lucide-react';
import AccountSecuritySection from '../../components/settings/AccountSecuritySection';
import NotificationPreferencesSection from '../../components/settings/NotificationPreferencesSection';
import CandidateAIConsentSection from '../../components/settings/CandidateAIConsentSection';
import { useAuth } from '../../context/AuthContext';

const TABS = [
  { id: 'security', label: 'Account Security', icon: ShieldCheck },
  { id: 'notifications', label: 'Notifications', icon: Bell },
  { id: 'privacy', label: 'AI & Privacy', icon: Cpu },
];

export default function CandidateSettings() {
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const activeTab = useMemo(() => {
    const raw = (searchParams.get('tab') || '').toLowerCase();
    return TABS.some((t) => t.id === raw) ? raw : 'security';
  }, [searchParams]);

  const selectTab = (tabId) => {
    setSearchParams({ tab: tabId }, { replace: true });
  };

  return (
    <div className="max-w-5xl mx-auto space-y-6 pb-12">
      {/* Page Header */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-primary-600">
            <Sparkles className="h-3.5 w-3.5" />
            <span>Candidate Account Settings</span>
          </div>
          <h1 className="text-xl sm:text-2xl font-bold text-slate-900 tracking-tight">
            Security, Notifications &amp; AI Privacy
          </h1>
          <p className="text-xs text-slate-500">
            Signed in as <strong className="text-slate-700">{user?.email || 'Candidate'}</strong>. Manage password security, device sessions, alerts, and Google Gemini AI consent.
          </p>
        </div>

        <Link
          to="/candidate/profile"
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-50 transition-colors shrink-0"
        >
          <span>Edit Resume &amp; Profile</span>
          <ArrowRight className="h-3.5 w-3.5" />
        </Link>
      </div>

      {/* Section Tabs */}
      <div
        role="tablist"
        aria-label="Candidate settings sections"
        className="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-2"
      >
        {TABS.map((tab) => {
          const Icon = tab.icon;
          const isSelected = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isSelected}
              onClick={() => selectTab(tab.id)}
              className={`flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition-all cursor-pointer ${
                isSelected
                  ? 'bg-primary-600 text-white shadow-md shadow-primary-500/20'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* Active Tab Content */}
      {activeTab === 'security' && <AccountSecuritySection portal="candidate" />}
      {activeTab === 'notifications' && <NotificationPreferencesSection />}
      {activeTab === 'privacy' && <CandidateAIConsentSection />}
    </div>
  );
}
