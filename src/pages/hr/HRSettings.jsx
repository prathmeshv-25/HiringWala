import { useState, useEffect, useCallback, useRef } from 'react';
import { useAuth } from '../../context/AuthContext';
import { apiFetch } from '../../config/api';
import {
  Sliders, ShieldCheck, Bell, Building2, BrainCircuit,
  Save, RefreshCw, CheckCircle2, AlertCircle, Sparkles,
  Lock, Globe, Mail, Clock, Database, Server,
  Users, UserPlus, Trash2, Edit3, Copy, Check, Shield, UserCheck, Key, ChevronRight
} from 'lucide-react';
import Header from '../../components/layout/Header';
import Card from '../../components/ui/Card';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';
import Badge from '../../components/ui/Badge';
import Modal from '../../components/ui/Modal';
import ConfirmDialog from '../../components/ui/ConfirmDialog';
import AccountSecuritySection from '../../components/settings/AccountSecuritySection';
import NotificationPreferencesSection from '../../components/settings/NotificationPreferencesSection';
import {
  buildDefaultWorkspaceSettings,
  computeDirtySettingsFields,
  getNextSettingsTabOnKeyDown,
  getSettingsTabDomIds,
  normalizeWorkspaceSettings,
  resolveWorkspaceSettingsForDisplay,
  updateDirtyFieldsForEdit,
} from '../../utils/hrSettingsUtils';

export default function HRSettings() {
  const { user, activeOrgRole } = useAuth();

  const [activeTab, setActiveTab] = useState('pipeline'); // 'pipeline' | 'workspace' | 'team' | 'notifications' | 'security'
  const tabButtonRefs = useRef({});
  const handleTabKeyDown = useCallback((event, currentTab) => {
    const nextTab = getNextSettingsTabOnKeyDown(currentTab, event.key);
    if (!nextTab) return;
    event.preventDefault();
    setActiveTab(nextTab);
    tabButtonRefs.current[nextTab]?.focus();
  }, []);
  const [confirmTeamAction, setConfirmTeamAction] = useState(null);
  const [confirmTeamLoading, setConfirmTeamLoading] = useState(false);
  const [confirmTeamError, setConfirmTeamError] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [error, setError] = useState('');

  // Workspace & scoring settings
  const [settings, setSettings] = useState(() => buildDefaultWorkspaceSettings(user));
  const [savedSnapshot, setSavedSnapshot] = useState(() => buildDefaultWorkspaceSettings(user));
  const [hasServerSettings, setHasServerSettings] = useState(false);
  const [dirtyFields, setDirtyFields] = useState(() => new Set());

  // Team & Invitations state
  const [teamMembers, setTeamMembers] = useState([]);
  const [invitations, setInvitations] = useState([]);
  const [loadingTeam, setLoadingTeam] = useState(false);
  const [teamError, setTeamError] = useState('');
  const [teamSuccess, setTeamSuccess] = useState('');

  // Invite Form
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState('recruiter');
  const [inviteDays, setInviteDays] = useState('7');
  const [inviting, setInviting] = useState(false);
  const [lastCreatedInvite, setLastCreatedInvite] = useState(null);
  const [copiedToken, setCopiedToken] = useState(false);

  // Edit Role modal/inline
  const [editingMember, setEditingMember] = useState(null);
  const [editingRole, setEditingRole] = useState('recruiter');
  const [editingJobTitle, setEditingJobTitle] = useState('');
  const [updatingRole, setUpdatingRole] = useState(false);
  const [roleError, setRoleError] = useState('');
  const saveTimerRef = useRef(null);
  const mountedRef = useRef(true);

  const loadSettings = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await apiFetch('/api/recruiter/settings');
      if (res && res.success && res.data) {
        setHasServerSettings(true);
        setSettings((prev) => normalizeWorkspaceSettings(res.data, prev));
        setSavedSnapshot((prev) => normalizeWorkspaceSettings(res.data, prev));
      }
    } catch (err) {
      const cached = localStorage.getItem('hiringwala_workspace_settings');
      if (cached) {
        try {
          const parsedCache = JSON.parse(cached);
          if (parsedCache?.workspaceName && parsedCache.workspaceName !== 'Recruitment Workspace') {
            setHasServerSettings(true);
          }
          setSettings((prev) => normalizeWorkspaceSettings(parsedCache, prev));
          setSavedSnapshot((prev) => normalizeWorkspaceSettings(parsedCache, prev));
        } catch (_) {}
      }
    } finally {
      setLoading(false);
    }
  }, []);

  const loadTeamAndInvitations = useCallback(async () => {
    setLoadingTeam(true);
    setTeamError('');
    try {
      const [compRes, invRes] = await Promise.allSettled([
        apiFetch('/api/recruiter/company'),
        apiFetch('/api/recruiter/invitations'),
      ]);

      if (compRes.status === 'fulfilled' && compRes.value?.data?.team_members) {
        setTeamMembers(compRes.value.data.team_members);
      }
      if (invRes.status === 'fulfilled' && invRes.value?.data) {
        setInvitations(invRes.value.data);
      }
    } catch (err) {
      setTeamError(err.message || 'Failed to load team data.');
    } finally {
      setLoadingTeam(false);
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    loadSettings();
    return () => {
      mountedRef.current = false;
      if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
    };
  }, [loadSettings]);

  const displaySettings = resolveWorkspaceSettingsForDisplay(settings, user, {
    hasServerSettings,
    dirtyFields,
  });

  const effectiveBaseline = resolveWorkspaceSettingsForDisplay(savedSnapshot, user, {
    hasServerSettings,
  });

  const isWorkspaceDirty = computeDirtySettingsFields(displaySettings, effectiveBaseline).size > 0;

  useEffect(() => {
    if (!isWorkspaceDirty || saving) return undefined;
    const handleBeforeUnload = (e) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [isWorkspaceDirty, saving]);

  const handleDiscardSettings = async () => {
    if (saving) return;
    setDirtyFields(new Set());
    setError('');
    await loadSettings();
  };

  useEffect(() => {
    if (activeTab === 'team') {
      loadTeamAndInvitations();
    }
  }, [activeTab, loadTeamAndInvitations]);

  const handleChange = (field, val) => {
    const nextValue =
      val === null || val === undefined
        ? (typeof settings[field] === 'string' ? '' : val)
        : val;
    setDirtyFields((prevDirty) =>
      updateDirtyFieldsForEdit(prevDirty, field, nextValue, effectiveBaseline)
    );
    setSettings((prev) => ({
      ...prev,
      [field]: nextValue,
    }));
  };

  const handleSave = async (e) => {
    if (e) e.preventDefault();
    if (!isWeightValid) {
      setError(`AI ranking weights must sum to 100% (currently ${totalWeights}%).`);
      return;
    }
    setSaving(true);
    setError('');
    setSaveSuccess(false);

    try {
      await apiFetch('/api/recruiter/settings', {
        method: 'PATCH',
        body: JSON.stringify(displaySettings),
      });

      localStorage.setItem('hiringwala_workspace_settings', JSON.stringify(displaySettings));
      if (!mountedRef.current) return;
      setSavedSnapshot(displaySettings);
      setSettings(displaySettings);
      setHasServerSettings(true);
      setDirtyFields(new Set());
      setSaveSuccess(true);
      if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
      saveTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setSaveSuccess(false);
      }, 3500);
    } catch (err) {
      setError(err.message || 'Unable to save workspace settings. Verify Owner/Admin permissions.');
    } finally {
      setSaving(false);
    }
  };

  // Invite Member
  const handleSendInvite = async (e) => {
    e.preventDefault();
    if (!inviteEmail) return;
    setInviting(true);
    setTeamError('');
    setTeamSuccess('');
    setLastCreatedInvite(null);

    try {
      const res = await apiFetch('/api/recruiter/invitations', {
        method: 'POST',
        body: JSON.stringify({
          email: inviteEmail.trim(),
          role: inviteRole,
          expires_in_days: parseInt(inviteDays, 10),
        }),
      });

      if (res?.invitation) {
        setLastCreatedInvite(res.invitation);
        setTeamSuccess(`Single-use invitation generated for ${inviteEmail}!`);
        setInviteEmail('');
        await loadTeamAndInvitations();
      }
    } catch (err) {
      setTeamError(err.message || 'Failed to create invitation.');
    } finally {
      setInviting(false);
    }
  };

  // Copy Invite Link
  const handleCopyInviteLink = (link) => {
    const fullUrl = `${window.location.origin}${link}`;
    navigator.clipboard.writeText(fullUrl);
    setCopiedToken(true);
    setTimeout(() => setCopiedToken(false), 2500);
  };

  // Revoke Invitation
  const handleRevokeInvite = (invId) => {
    setConfirmTeamError('');
    setConfirmTeamAction({
      type: 'revoke-invite',
      id: invId,
      title: 'Revoke Pending Invitation',
      description: 'Are you sure you want to revoke this invitation? The recipient will no longer be able to join the organization using this link.',
      confirmLabel: 'Revoke Invitation',
    });
  };

  // Role update
  const handleStartEditRole = (member) => {
    setRoleError('');
    setEditingMember(member);
    setEditingRole(member.role);
    setEditingJobTitle(member.job_title || '');
  };

  const handleSaveRole = async () => {
    if (!editingMember || updatingRole) return;
    setUpdatingRole(true);
    setTeamError('');
    setRoleError('');
    try {
      await apiFetch(`/api/recruiter/company/members/${editingMember.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          role: editingRole,
          job_title: editingJobTitle,
        }),
      });
      setTeamSuccess(`Updated role for ${editingMember.name || editingMember.email}.`);
      setEditingMember(null);
      await loadTeamAndInvitations();
    } catch (err) {
      setRoleError(err.message || 'Failed to update member role.');
    } finally {
      setUpdatingRole(false);
    }
  };

  // Remove Member
  const handleRemoveMember = (member) => {
    const label = member.name || member.email || 'this team member';
    setConfirmTeamError('');
    setConfirmTeamAction({
      type: 'remove-member',
      member,
      title: 'Remove Team Member',
      description: `Remove ${label} from this organization?`,
      confirmLabel: 'Remove Member',
    });
  };

  const handleConfirmTeamAction = async () => {
    if (!confirmTeamAction || confirmTeamLoading) return;
    setConfirmTeamLoading(true);
    setConfirmTeamError('');
    setTeamError('');
    try {
      if (confirmTeamAction.type === 'revoke-invite') {
        await apiFetch(`/api/recruiter/invitations/${confirmTeamAction.id}`, {
          method: 'DELETE',
        });
        setTeamSuccess('Invitation revoked.');
      } else if (confirmTeamAction.type === 'remove-member' && confirmTeamAction.member) {
        const label = confirmTeamAction.member.name || confirmTeamAction.member.email;
        await apiFetch(`/api/recruiter/company/members/${confirmTeamAction.member.id}`, {
          method: 'DELETE',
        });
        setTeamSuccess(`Removed ${label} from organization.`);
      }
      setConfirmTeamAction(null);
      await loadTeamAndInvitations();
    } catch (err) {
      const msg = err.message || 'Failed to complete requested action.';
      setConfirmTeamError(msg);
      setTeamError(msg);
    } finally {
      setConfirmTeamLoading(false);
    }
  };

  const totalWeights = Number(displaySettings.skillWeight) + Number(displaySettings.resumeWeight) + Number(displaySettings.interviewWeight);
  const isWeightValid = totalWeights === 100;
  const isOwnerOrAdmin = activeOrgRole === 'owner' || activeOrgRole === 'admin' || user?.org_role === 'owner' || user?.org_role === 'admin';

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-[350px]">
        <div className="flex items-center gap-3 text-slate-500 text-sm">
          <RefreshCw className="h-5 w-5 animate-spin text-primary-600" />
          <span>Loading workspace settings…</span>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-5xl mx-auto pb-12">
      <Header
        title="Recruitment Workspace & Team Settings"
        subtitle="Manage company parameters, single-use HR invitations, role permissions, and AI scoring weights"
        showSearch={false}
      />

      {/* Notifications */}
      {saveSuccess && (
        <div className="flex items-center gap-3 p-4 bg-emerald-50 border border-emerald-200 rounded-2xl text-emerald-800 text-xs font-semibold animate-in fade-in">
          <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
          <span>Workspace settings updated and applied successfully!</span>
        </div>
      )}
      {error && (
        <div className="flex items-center gap-3 p-4 bg-rose-50 border border-rose-200 rounded-2xl text-rose-800 text-xs font-semibold">
          <AlertCircle className="h-4 w-4 text-rose-600 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Tab Navigation */}
      <div role="tablist" aria-label="Workspace settings sections" className="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-2">
        <button
          id={getSettingsTabDomIds('pipeline').tabDomId}
          ref={(el) => { tabButtonRefs.current.pipeline = el; }}
          type="button"
          role="tab"
          aria-selected={activeTab === 'pipeline'}
          aria-controls={getSettingsTabDomIds('pipeline').panelDomId}
          tabIndex={activeTab === 'pipeline' ? 0 : -1}
          onClick={() => setActiveTab('pipeline')}
          onKeyDown={(e) => handleTabKeyDown(e, 'pipeline')}
          className={`flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition-all cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 ${
            activeTab === 'pipeline'
              ? 'bg-primary-600 text-white shadow-md shadow-primary-500/20'
              : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100'
          }`}
        >
          <BrainCircuit className="h-3.5 w-3.5" aria-hidden="true" />
          <span>AI Scoring &amp; Pipeline</span>
        </button>

        <button
          id={getSettingsTabDomIds('workspace').tabDomId}
          ref={(el) => { tabButtonRefs.current.workspace = el; }}
          type="button"
          role="tab"
          aria-selected={activeTab === 'workspace'}
          aria-controls={getSettingsTabDomIds('workspace').panelDomId}
          tabIndex={activeTab === 'workspace' ? 0 : -1}
          onClick={() => setActiveTab('workspace')}
          onKeyDown={(e) => handleTabKeyDown(e, 'workspace')}
          className={`flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition-all cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 ${
            activeTab === 'workspace'
              ? 'bg-primary-600 text-white shadow-md shadow-primary-500/20'
              : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100'
          }`}
        >
          <Building2 className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Workspace Profile</span>
        </button>

        <button
          id={getSettingsTabDomIds('team').tabDomId}
          ref={(el) => { tabButtonRefs.current.team = el; }}
          type="button"
          role="tab"
          aria-selected={activeTab === 'team'}
          aria-controls={getSettingsTabDomIds('team').panelDomId}
          tabIndex={activeTab === 'team' ? 0 : -1}
          onClick={() => setActiveTab('team')}
          onKeyDown={(e) => handleTabKeyDown(e, 'team')}
          className={`flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition-all cursor-pointer relative focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 ${
            activeTab === 'team'
              ? 'bg-primary-600 text-white shadow-md shadow-primary-500/20'
              : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100'
          }`}
        >
          <Users className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Team Members &amp; Invitations</span>
        </button>

        <button
          id={getSettingsTabDomIds('notifications').tabDomId}
          ref={(el) => { tabButtonRefs.current.notifications = el; }}
          type="button"
          role="tab"
          aria-selected={activeTab === 'notifications'}
          aria-controls={getSettingsTabDomIds('notifications').panelDomId}
          tabIndex={activeTab === 'notifications' ? 0 : -1}
          onClick={() => setActiveTab('notifications')}
          onKeyDown={(e) => handleTabKeyDown(e, 'notifications')}
          className={`flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition-all cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 ${
            activeTab === 'notifications'
              ? 'bg-primary-600 text-white shadow-md shadow-primary-500/20'
              : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100'
          }`}
        >
          <Bell className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Notifications</span>
        </button>

        <button
          id={getSettingsTabDomIds('security').tabDomId}
          ref={(el) => { tabButtonRefs.current.security = el; }}
          type="button"
          role="tab"
          aria-selected={activeTab === 'security'}
          aria-controls={getSettingsTabDomIds('security').panelDomId}
          tabIndex={activeTab === 'security' ? 0 : -1}
          onClick={() => setActiveTab('security')}
          onKeyDown={(e) => handleTabKeyDown(e, 'security')}
          className={`flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition-all cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 ${
            activeTab === 'security'
              ? 'bg-primary-600 text-white shadow-md shadow-primary-500/20'
              : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100'
          }`}
        >
          <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Security &amp; Sessions</span>
        </button>
      </div>

      {/* ── TAB 1 & 2: PIPELINE & WORKSPACE ────────────────── */}
      {(activeTab === 'pipeline' || activeTab === 'workspace') && (
        <>
          {/* Hero Overview */}
          <Card padding="lg" className="bg-gradient-to-r from-slate-900 via-slate-800 to-indigo-950 text-white shadow-xl">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-6">
              <div className="space-y-2">
                <div className="flex items-center gap-2">
                  <h2 className="text-xl font-bold tracking-tight text-white">{displaySettings.workspaceName}</h2>
                  <Badge variant="teal" size="sm" className="font-mono uppercase">
                    {user?.org_role || 'Enterprise'} Tier
                  </Badge>
                </div>
                <p className="text-xs text-slate-300 max-w-xl leading-relaxed">
                  Customized candidate evaluation criteria, automatic NLP resume parsing, and role-based permissions for your organization.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2.5 shrink-0">
                {isWorkspaceDirty && (
                  <>
                    <Badge variant="warning" size="sm">Unsaved changes</Badge>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={saving}
                      onClick={handleDiscardSettings}
                      className="text-white border-white/25 hover:bg-white/10"
                    >
                      Discard
                    </Button>
                  </>
                )}
                <Button
                  variant="success"
                  icon={saving ? RefreshCw : Save}
                  onClick={handleSave}
                  loading={saving}
                  disabled={saving}
                  className="shadow-lg shadow-emerald-500/20 font-bold"
                >
                  {saving ? 'Saving Changes…' : 'Save Settings'}
                </Button>
              </div>
            </div>
          </Card>

          {activeTab === 'pipeline' && (
            <div
              id={getSettingsTabDomIds('pipeline').panelDomId}
              role="tabpanel"
              aria-labelledby={getSettingsTabDomIds('pipeline').tabDomId}
              tabIndex={0}
              className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start focus:outline-none"
            >
              <div className="lg:col-span-7 space-y-6">
                {/* 1. AI Scoring Engine Weights */}
                <Card padding="lg" className="space-y-5">
                  <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                    <div className="flex items-center gap-2.5">
                      <BrainCircuit className="h-4 w-4 text-primary-600" />
                      <h3 className="font-bold text-slate-900 text-sm">AI Screening & Ranking Weights</h3>
                    </div>
                    <Badge variant={isWeightValid ? 'teal' : 'danger'} size="sm">
                      Total: {totalWeights}% {isWeightValid ? '(Balanced)' : '(Must equal 100%)'}
                    </Badge>
                  </div>

                  <p className="text-xs text-slate-500 leading-relaxed">
                    Tune how the algorithm combines technical skill matching, NLP resume parsing, and interview ratings into final leaderboard ranks.
                  </p>

                  <div className="space-y-4">
                    <div className="space-y-1.5 bg-slate-50 p-3.5 rounded-xl border border-slate-100">
                      <div className="flex justify-between items-center text-xs">
                        <span className="font-bold text-slate-800">1. Required Technical Skill Match</span>
                        <span className="font-black text-primary-600 font-mono">{displaySettings.skillWeight}%</span>
                      </div>
                      <input
                        type="range"
                        min="10"
                        max="70"
                        step="5"
                        value={displaySettings.skillWeight}
                        onChange={(e) => handleChange('skillWeight', Number(e.target.value))}
                        className="w-full accent-primary-600 cursor-pointer"
                      />
                    </div>

                    <div className="space-y-1.5 bg-slate-50 p-3.5 rounded-xl border border-slate-100">
                      <div className="flex justify-between items-center text-xs">
                        <span className="font-bold text-slate-800">2. Resume Relevance & Experience Score</span>
                        <span className="font-black text-indigo-600 font-mono">{displaySettings.resumeWeight}%</span>
                      </div>
                      <input
                        type="range"
                        min="10"
                        max="60"
                        step="5"
                        value={displaySettings.resumeWeight}
                        onChange={(e) => handleChange('resumeWeight', Number(e.target.value))}
                        className="w-full accent-indigo-600 cursor-pointer"
                      />
                    </div>

                    <div className="space-y-1.5 bg-slate-50 p-3.5 rounded-xl border border-slate-100">
                      <div className="flex justify-between items-center text-xs">
                        <span className="font-bold text-slate-800">3. Interview Evaluator Rating</span>
                        <span className="font-black text-emerald-600 font-mono">{displaySettings.interviewWeight}%</span>
                      </div>
                      <input
                        type="range"
                        min="10"
                        max="60"
                        step="5"
                        value={displaySettings.interviewWeight}
                        onChange={(e) => handleChange('interviewWeight', Number(e.target.value))}
                        className="w-full accent-emerald-600 cursor-pointer"
                      />
                    </div>

                    <div className="space-y-1.5 bg-amber-50/60 p-3.5 rounded-xl border border-amber-200/60">
                      <div className="flex justify-between items-center text-xs">
                        <span className="font-bold text-amber-900">Minimum Shortlist Cutoff Threshold</span>
                        <span className="font-black text-amber-700 font-mono">{displaySettings.shortlistCutoff}%</span>
                      </div>
                      <input
                        type="range"
                        min="50"
                        max="90"
                        step="5"
                        value={displaySettings.shortlistCutoff}
                        onChange={(e) => handleChange('shortlistCutoff', Number(e.target.value))}
                        className="w-full accent-amber-600 cursor-pointer"
                      />
                    </div>
                  </div>
                </Card>
              </div>

              <div className="lg:col-span-5 space-y-6">
                {/* Infrastructure Diagnostics */}
                <Card padding="lg" className="bg-slate-900 text-white space-y-4">
                  <div className="flex items-center justify-between border-b border-white/10 pb-3">
                    <div className="flex items-center gap-2">
                      <Server className="h-4 w-4 text-teal-400" />
                      <h4 className="font-bold text-xs text-white">System Engine Status</h4>
                    </div>
                    <Badge variant="teal" size="sm" className="font-mono">LIVE</Badge>
                  </div>
                  <div className="space-y-2.5 text-xs">
                    <div className="p-2.5 rounded-xl bg-white/5 border border-white/10 space-y-1">
                      <span className="text-[10px] text-slate-400 uppercase tracking-wider font-semibold">AI Evaluation Pipeline</span>
                      <p className="font-mono text-[11px] text-teal-300 flex items-center gap-1.5">
                        <Sparkles className="h-3 w-3" />
                        3-Layer Semantic &amp; Skill Matching Active
                      </p>
                    </div>
                    <div className="p-2.5 rounded-xl bg-white/5 border border-white/10 space-y-1">
                      <span className="text-[10px] text-slate-400 uppercase tracking-wider font-semibold">Workspace Governance</span>
                      <p className="font-mono text-[11px] text-teal-300 flex items-center gap-1.5">
                        <Database className="h-3 w-3" />
                        Tenant-Isolated Records &amp; Audit Logging
                      </p>
                    </div>
                  </div>
                </Card>
              </div>
            </div>
          )}

          {activeTab === 'workspace' && (
            <div
              id={getSettingsTabDomIds('workspace').panelDomId}
              role="tabpanel"
              aria-labelledby={getSettingsTabDomIds('workspace').tabDomId}
              tabIndex={0}
              className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start focus:outline-none"
            >
              <div className="lg:col-span-7 space-y-6">
                <Card padding="lg" className="space-y-4">
                  <div className="flex items-center gap-2.5 border-b border-slate-100 pb-3">
                    <Building2 className="h-4 w-4 text-primary-600" />
                    <h3 className="font-bold text-slate-900 text-sm">Organization Workspace Profile</h3>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <Input
                      label="Workspace / Company Name"
                      value={displaySettings.workspaceName ?? ''}
                      onChange={(e) => handleChange('workspaceName', e.target.value)}
                      placeholder="Acme Technologies"
                    />
                    <Input
                      label="Company Website"
                      value={displaySettings.companyWebsite ?? ''}
                      onChange={(e) => handleChange('companyWebsite', e.target.value)}
                      placeholder="https://example.com"
                    />
                  </div>
                </Card>
              </div>

              <div className="lg:col-span-5 space-y-6">
                <Card padding="lg" className="space-y-4">
                  <div className="flex items-center gap-2.5 border-b border-slate-100 pb-3">
                    <Bell className="h-4 w-4 text-primary-600" />
                    <h3 className="font-bold text-slate-900 text-sm">Notification Triggers</h3>
                  </div>
                  <div className="space-y-3">
                    <label className="flex items-start gap-3 p-3 bg-slate-50 hover:bg-slate-100/70 rounded-xl cursor-pointer transition-colors border border-slate-100">
                      <input
                        type="checkbox"
                        checked={displaySettings.autoAcknowledge}
                        onChange={(e) => handleChange('autoAcknowledge', e.target.checked)}
                        className="mt-0.5 rounded text-primary-600 focus:ring-primary-500 h-4 w-4"
                      />
                      <div>
                        <h4 className="text-xs font-bold text-slate-800">Auto-Acknowledge Submissions</h4>
                        <p className="text-[11px] text-slate-500 mt-0.5">Send instant in-app confirmation when candidate applies.</p>
                      </div>
                    </label>
                  </div>
                </Card>
              </div>
            </div>
          )}
        </>
      )}

      {/* ── TAB 3: TEAM MEMBERS & INVITATIONS ──────────────── */}
      {activeTab === 'team' && (
        <div
          id={getSettingsTabDomIds('team').panelDomId}
          role="tabpanel"
          aria-labelledby={getSettingsTabDomIds('team').tabDomId}
          tabIndex={0}
          className="space-y-6 animate-in fade-in focus:outline-none"
        >
          {teamSuccess && (
            <div className="flex items-center gap-3 p-4 bg-emerald-50 border border-emerald-200 rounded-2xl text-emerald-800 text-xs font-semibold">
              <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
              <span>{teamSuccess}</span>
            </div>
          )}
          {teamError && (
            <div className="flex items-center gap-3 p-4 bg-rose-50 border border-rose-200 rounded-2xl text-rose-800 text-xs font-semibold">
              <AlertCircle className="h-4 w-4 text-rose-600 shrink-0" />
              <span>{teamError}</span>
            </div>
          )}

          {/* Invitation Generator Card */}
          {isOwnerOrAdmin && (
            <Card padding="lg" className="bg-gradient-to-r from-slate-900 to-indigo-950 text-white shadow-xl space-y-4">
              <div className="flex items-center justify-between border-b border-white/10 pb-3">
                <div className="flex items-center gap-2.5">
                  <div className="p-2 rounded-xl bg-teal-500/20 text-teal-400">
                    <UserPlus className="h-4 w-4" />
                  </div>
                  <div>
                    <h3 className="font-bold text-sm text-white">Invite HR & Recruiter Team Members</h3>
                    <p className="text-[11px] text-slate-400">Issue expiring, single-use invitation tokens with designated workspace permissions.</p>
                  </div>
                </div>
                <Badge variant="teal" size="sm" className="font-mono">SINGLE-USE</Badge>
              </div>

              <form onSubmit={handleSendInvite} className="grid grid-cols-1 sm:grid-cols-12 gap-3 pt-1 items-end">
                <div className="sm:col-span-5">
                  <label className="block text-[11px] font-semibold text-slate-300 mb-1">Colleague Email Address</label>
                  <input
                    type="email"
                    value={inviteEmail}
                    onChange={(e) => setInviteEmail(e.target.value)}
                    placeholder="sarah.connor@company.com"
                    required
                    className="w-full px-3 py-2 text-xs bg-slate-800 border border-slate-700 rounded-xl text-white placeholder-slate-500 focus:outline-none focus:border-teal-400"
                  />
                </div>

                <div className="sm:col-span-3">
                  <label className="block text-[11px] font-semibold text-slate-300 mb-1">Workspace Role</label>
                  <select
                    value={inviteRole}
                    onChange={(e) => setInviteRole(e.target.value)}
                    className="w-full px-3 py-2 text-xs bg-slate-800 border border-slate-700 rounded-xl text-white focus:outline-none focus:border-teal-400"
                  >
                    <option value="recruiter">Recruiter (Standard)</option>
                    <option value="hiring_manager">Hiring Manager</option>
                    {activeOrgRole === 'owner' && <option value="admin">Administrator</option>}
                  </select>
                </div>

                <div className="sm:col-span-2">
                  <label className="block text-[11px] font-semibold text-slate-300 mb-1">Expires In</label>
                  <select
                    value={inviteDays}
                    onChange={(e) => setInviteDays(e.target.value)}
                    className="w-full px-3 py-2 text-xs bg-slate-800 border border-slate-700 rounded-xl text-white focus:outline-none focus:border-teal-400"
                  >
                    <option value="3">3 Days</option>
                    <option value="7">7 Days</option>
                    <option value="14">14 Days</option>
                    <option value="30">30 Days</option>
                  </select>
                </div>

                <div className="sm:col-span-2">
                  <Button
                    type="submit"
                    variant="teal"
                    className="w-full font-bold shadow-md shadow-teal-500/20 text-xs py-2"
                    icon={inviting ? RefreshCw : UserPlus}
                    disabled={inviting || !inviteEmail}
                  >
                    {inviting ? 'Sending…' : 'Send Invite'}
                  </Button>
                </div>
              </form>

              {/* Just Created Invite Link Box */}
              {lastCreatedInvite && (
                <div className="p-3.5 bg-teal-950/40 border border-teal-500/30 rounded-xl space-y-2 animate-in fade-in">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-teal-300 flex items-center gap-1.5">
                      <Sparkles className="h-3.5 w-3.5" />
                      Invitation Link Created for {lastCreatedInvite.email}:
                    </span>
                    <span className="text-[10px] text-slate-400 font-mono">
                      Expires {new Date(lastCreatedInvite.expires_at).toLocaleDateString()}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="text"
                      readOnly
                      value={`${window.location.origin}${lastCreatedInvite.invite_link}`}
                      className="flex-1 px-3 py-1.5 bg-black/40 border border-slate-700 rounded-lg text-xs font-mono text-teal-200 select-all"
                    />
                    <Button
                      size="sm"
                      variant="teal"
                      icon={copiedToken ? Check : Copy}
                      onClick={() => handleCopyInviteLink(lastCreatedInvite.invite_link)}
                    >
                      {copiedToken ? 'Copied!' : 'Copy Link'}
                    </Button>
                  </div>
                </div>
              )}
            </Card>
          )}

          {/* Active Team Members List */}
          <Card padding="lg" className="space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div className="flex items-center gap-2.5">
                <ShieldCheck className="h-4 w-4 text-primary-600" />
                <h3 className="font-bold text-slate-900 text-sm">Active Organization Members</h3>
              </div>
              <Badge variant="teal" size="sm">
                {teamMembers.length} {teamMembers.length === 1 ? 'Member' : 'Members'}
              </Badge>
            </div>

            {loadingTeam ? (
              <div className="p-8 text-center text-slate-400 text-xs flex items-center justify-center gap-2">
                <RefreshCw className="h-4 w-4 animate-spin text-primary-600" />
                <span>Loading team roster…</span>
              </div>
            ) : teamMembers.length === 0 ? (
              <p className="text-xs text-slate-400 p-4 text-center">No team members loaded.</p>
            ) : (
              <div className="divide-y divide-slate-100">
                {teamMembers.map((member) => {
                  const isCurrent = member.email === user?.email;
                  const isOwner = member.role === 'owner';
                  return (
                    <div key={member.id} className="py-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <div className="flex items-center gap-3">
                        <div className="w-9 h-9 rounded-xl bg-slate-100 border border-slate-200 flex items-center justify-center text-xs font-bold text-slate-700 uppercase">
                          {member.name ? member.name.charAt(0) : member.email.charAt(0)}
                        </div>
                        <div>
                          <div className="flex items-center gap-2">
                            <span className="text-xs font-bold text-slate-900">{member.name || member.email}</span>
                            {isCurrent && (
                              <span className="text-[10px] font-bold text-primary-600 bg-primary-50 px-1.5 py-0.5 rounded-full">
                                You
                              </span>
                            )}
                          </div>
                          <p className="text-[11px] text-slate-400">{member.email}</p>
                        </div>
                      </div>

                      <div className="flex items-center gap-3 self-end sm:self-auto">
                        <div className="text-right">
                          <Badge
                            variant={isOwner ? 'teal' : member.role === 'admin' ? 'purple' : 'neutral'}
                            size="sm"
                            className="capitalize font-semibold text-[11px]"
                          >
                            {member.role}
                          </Badge>
                          {member.job_title && (
                            <p className="text-[10px] text-slate-400 mt-0.5 truncate max-w-[140px]">
                              {member.job_title}
                            </p>
                          )}
                        </div>

                        {isOwnerOrAdmin && !isOwner && !isCurrent && (
                          <div className="flex items-center gap-1">
                            <button
                              onClick={() => handleStartEditRole(member)}
                              className="p-1.5 text-slate-400 hover:text-primary-600 hover:bg-slate-100 rounded-lg transition-colors cursor-pointer"
                              title="Edit Role & Title"
                            >
                              <Edit3 className="h-3.5 w-3.5" />
                            </button>
                            <button
                              onClick={() => handleRemoveMember(member)}
                              className="p-1.5 text-slate-400 hover:text-rose-600 hover:bg-rose-50 rounded-lg transition-colors cursor-pointer"
                              title="Remove from Organization"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          {/* Pending Invitations Card */}
          {isOwnerOrAdmin && (
            <Card padding="lg" className="space-y-4">
              <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                <div className="flex items-center gap-2.5">
                  <Clock className="h-4 w-4 text-primary-600" />
                  <h3 className="font-bold text-slate-900 text-sm">Pending & Recent Invitations</h3>
                </div>
                <Badge variant="neutral" size="sm">
                  {invitations.length} total
                </Badge>
              </div>

              {invitations.length === 0 ? (
                <div className="p-8 text-center text-slate-400 text-xs">
                  <UserPlus className="h-6 w-6 mx-auto mb-2 text-slate-300" />
                  <p className="font-semibold text-slate-600">No active or pending invitations</p>
                  <p className="text-[11px] text-slate-400 mt-0.5">Use the invitation generator above to add recruiters or administrators.</p>
                </div>
              ) : (
                <div className="divide-y divide-slate-100">
                  {invitations.map((inv) => {
                    const isPending = inv.status === 'pending';
                    const isAccepted = inv.status === 'accepted';
                    const isExpired = inv.status === 'expired';
                    return (
                      <div key={inv.id} className="py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
                        <div className="space-y-0.5">
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-slate-800">{inv.email}</span>
                            <Badge
                              variant={
                                isAccepted ? 'teal' : isPending ? 'warning' : isExpired ? 'danger' : 'neutral'
                              }
                              size="sm"
                              className="capitalize text-[10px]"
                            >
                              {inv.status}
                            </Badge>
                          </div>
                          <p className="text-[11px] text-slate-400">
                            Role: <strong className="capitalize text-slate-600">{inv.role?.replace('_', ' ')}</strong> · Expires: {new Date(inv.expires_at).toLocaleDateString()}
                          </p>
                        </div>

                        {isPending && (
                          <div className="flex items-center gap-2 self-end sm:self-auto">
                            <Button
                              size="sm"
                              variant="outline"
                              icon={Copy}
                              onClick={() => handleCopyInviteLink(inv.invite_link)}
                              className="text-xs"
                            >
                              Copy Link
                            </Button>
                            <Button
                              size="sm"
                              variant="danger"
                              icon={Trash2}
                              onClick={() => handleRevokeInvite(inv.id)}
                              className="text-xs"
                            >
                              Revoke
                            </Button>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </Card>
          )}

          {/* Edit Role Modal */}
          <Modal
            isOpen={!!editingMember}
            onClose={() => {
              if (!updatingRole) {
                setEditingMember(null);
                setRoleError('');
              }
            }}
            closeDisabled={updatingRole}
            title={
              editingMember
                ? `Update Role: ${editingMember.name || editingMember.email}`
                : 'Update Role'
            }
            description="Assign an organization role and display title for this member."
            size="sm"
            loading={updatingRole}
            footer={
              <>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={updatingRole}
                  onClick={() => {
                    setEditingMember(null);
                    setRoleError('');
                  }}
                >
                  Cancel
                </Button>
                <Button
                  type="button"
                  variant="primary"
                  size="sm"
                  icon={updatingRole ? RefreshCw : Check}
                  loading={updatingRole}
                  disabled={updatingRole}
                  onClick={handleSaveRole}
                >
                  {updatingRole ? 'Updating…' : 'Save Changes'}
                </Button>
              </>
            }
          >
            <div className="space-y-3">
              {roleError && (
                <div role="alert" className="p-2.5 bg-red-50 border border-red-200 rounded-xl text-xs font-medium text-red-800 flex items-start gap-2">
                  <AlertCircle className="h-4 w-4 text-red-600 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>{roleError}</span>
                </div>
              )}
              <div>
                <label htmlFor="edit-member-role" className="block text-xs font-semibold text-slate-700 mb-1">
                  Organization Role
                </label>
                <select
                  id="edit-member-role"
                  value={editingRole}
                  disabled={updatingRole}
                  onChange={(e) => setEditingRole(e.target.value)}
                  className="w-full px-3 py-2 text-xs bg-white border border-slate-200 rounded-xl focus:outline-none focus:border-primary-500 font-semibold"
                >
                  <option value="recruiter">Recruiter (Screening & Interviews)</option>
                  <option value="hiring_manager">Hiring Manager (Evaluations)</option>
                  <option value="admin">Administrator (Settings & Team)</option>
                  {activeOrgRole === 'owner' && <option value="owner">Transfer Ownership</option>}
                </select>
              </div>

              <div>
                <label htmlFor="edit-member-job-title" className="block text-xs font-semibold text-slate-700 mb-1">
                  Job Title
                </label>
                <input
                  id="edit-member-job-title"
                  type="text"
                  disabled={updatingRole}
                  value={editingJobTitle}
                  onChange={(e) => setEditingJobTitle(e.target.value)}
                  placeholder="e.g. Senior Talent Partner"
                  className="w-full px-3 py-2 text-xs bg-white border border-slate-200 rounded-xl focus:outline-none focus:border-primary-500"
                />
              </div>
            </div>
          </Modal>
        </div>
      )}

      {/* ── TAB 4: NOTIFICATION PREFERENCES ────────────────── */}
      {activeTab === 'notifications' && (
        <div
          id={getSettingsTabDomIds('notifications').panelDomId}
          role="tabpanel"
          aria-labelledby={getSettingsTabDomIds('notifications').tabDomId}
          tabIndex={0}
          className="animate-in fade-in focus:outline-none"
        >
          <NotificationPreferencesSection />
        </div>
      )}

      {/* ── TAB 5: SECURITY & SESSIONS ─────────────────────── */}
      {activeTab === 'security' && (
        <div
          id={getSettingsTabDomIds('security').panelDomId}
          role="tabpanel"
          aria-labelledby={getSettingsTabDomIds('security').tabDomId}
          tabIndex={0}
          className="animate-in fade-in focus:outline-none"
        >
          <AccountSecuritySection portal="hr" />
        </div>
      )}

      <ConfirmDialog
        isOpen={!!confirmTeamAction}
        onClose={() => {
          if (!confirmTeamLoading) {
            setConfirmTeamAction(null);
            setConfirmTeamError('');
          }
        }}
        onConfirm={handleConfirmTeamAction}
        title={confirmTeamAction?.title || 'Confirm Action'}
        description={confirmTeamAction?.description}
        consequences={
          confirmTeamAction?.type === 'remove-member'
            ? 'This member immediately loses access to jobs, candidates, and hiring workflows in this organization.'
            : 'Anyone holding this invite link will be rejected if they attempt to join.'
        }
        confirmLabel={confirmTeamAction?.confirmLabel || 'Confirm'}
        variant="danger"
        loading={confirmTeamLoading}
        error={confirmTeamError}
      />
    </div>
  );
}
