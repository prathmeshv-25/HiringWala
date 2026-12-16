import { useState, useEffect, useCallback, useRef } from 'react';
import { useAuth } from '../../context/AuthContext';
import { apiFetch } from '../../config/api';
import {
  User, Mail, Phone, Building2, Briefcase, Globe, Link2,
  Edit2, Save, CheckCircle2, X, AlertCircle, RefreshCw, Sparkles,
  MapPin, Users, Calendar
} from 'lucide-react';
import Card from '../../components/ui/Card';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';
import Badge from '../../components/ui/Badge';
import ProgressBar from '../../components/ui/ProgressBar';
import Header from '../../components/layout/Header';
import Avatar from '../../components/ui/Avatar';
import CompanyBrandingCard from '../../components/hr/CompanyBrandingCard';
import {
  applyCompanyLogoUpdateToProfile,
  canManageCompanyBranding,
  resolveActiveOrgRole,
  shouldApplyAsyncProfileResult,
} from '../../utils/companyBranding';

function SectionHeader({ icon: Icon, title, action }) {
  return (
    <div className="flex items-center justify-between border-b border-slate-100 pb-3 mb-4">
      <h3 className="font-bold text-slate-900 text-base flex items-center gap-2">
        <Icon className="h-4 w-4 text-primary-600" />
        {title}
      </h3>
      {action}
    </div>
  );
}

const COMPANY_SIZES = ['1–10', '11–50', '51–200', '201–500', '501–1000', '1000+'];
const INDUSTRIES = [
  'Software & Technology', 'Product & AI', 'Cloud Infrastructure',
  'Data & Analytics', 'Fintech', 'E-Commerce', 'Healthcare', 'EdTech',
  'Consulting', 'Manufacturing', 'Other',
];

export default function HRProfile() {
  const {
    firebaseUser,
    user,
    role,
    activeOrganizationId,
    activeOrgRole,
    userOrganizations,
    refreshProfile,
  } = useAuth();

  const isCandidateUser = String(role || '').trim().toLowerCase() === 'candidate';
  const authUid = user?.id || firebaseUser?.uid || null;

  const [profileData, setProfileData] = useState(null);
  const [loading, setLoading]         = useState(true);
  const [saving, setSaving]           = useState(false);
  const [error, setError]             = useState('');
  const [saveSuccess, setSaveSuccess] = useState(false);

  const [editSection, setEditSection] = useState(null); // 'personal' | 'company'
  const [form, setForm]               = useState({});
  const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

  const profileRequestSeqRef = useRef(0);
  const activeOrgIdRef = useRef(activeOrganizationId);
  const loadAbortRef = useRef(null);

  useEffect(() => {
    activeOrgIdRef.current = activeOrganizationId;
  }, [activeOrganizationId]);

  // ── Load ────────────────────────────────────────────────────
  const loadProfile = useCallback(async ({ silent = false } = {}) => {
    if (isCandidateUser) {
      setLoading(false);
      return;
    }
    if (!authUid && !localStorage.getItem('token')) return;

    if (loadAbortRef.current) {
      loadAbortRef.current.abort();
    }
    const controller = new AbortController();
    loadAbortRef.current = controller;
    const requestSeq = ++profileRequestSeqRef.current;
    const requestOrgId = activeOrganizationId || null;

    if (!silent) {
      setLoading(true);
      setError('');
    }
    try {
      const data = await apiFetch('/api/recruiter/profile', { signal: controller.signal }, firebaseUser);
      const responseOrgId = data?.data?.company?.id || null;
      if (
        !shouldApplyAsyncProfileResult({
          requestSeq,
          latestRequestSeq: profileRequestSeqRef.current,
          requestOrgId,
          currentOrgId: activeOrgIdRef.current,
          responseOrgId,
          signal: controller.signal,
        })
      ) {
        return;
      }

      setProfileData(data.data);
      setForm({
        // Personal
        name:        data.data.name        || '',
        email:       data.data.email       || '',
        jobTitle:    data.data.jobTitle    || '',
        department:  data.data.department  || '',
        bio:         data.data.bio         || '',
        phone:       data.data.phone       || '',
        linkedinUrl: data.data.linkedinUrl || '',
        // Company
        companyName:         data.data.company?.name         || '',
        companyEmail:        data.data.company?.email        || '',
        companyIndustry:     data.data.company?.industry     || '',
        companyWebsite:      data.data.company?.website      || '',
        companyDescription:  data.data.company?.description  || '',
        companyHeadquarters: data.data.company?.headquarters || '',
        companyFoundedYear:  data.data.company?.foundedYear  || '',
        companySizeRange:    data.data.company?.sizeRange    || '',
      });
    } catch (err) {
      if (err?.name === 'AbortError' || controller.signal.aborted) {
        return;
      }
      if (!silent && requestSeq === profileRequestSeqRef.current) {
        setError(err.message);
      }
    } finally {
      if (loadAbortRef.current === controller) {
        loadAbortRef.current = null;
      }
      if (!silent && !controller.signal.aborted && requestSeq === profileRequestSeqRef.current) {
        setLoading(false);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [authUid, activeOrganizationId, isCandidateUser]);

  useEffect(() => {
    setEditSection(null);
    loadProfile();
    return () => {
      if (loadAbortRef.current) {
        loadAbortRef.current.abort();
        loadAbortRef.current = null;
      }
    };
  }, [loadProfile]);

  const handleLogoUpdated = useCallback((logoData, sourceOrgId = null) => {
    const expectedOrgId = sourceOrgId || activeOrgIdRef.current || null;
    if (sourceOrgId && activeOrgIdRef.current && String(sourceOrgId) !== String(activeOrgIdRef.current)) {
      return;
    }
    setProfileData((prev) => applyCompanyLogoUpdateToProfile(prev, logoData, expectedOrgId));
    loadProfile({ silent: true });
    refreshProfile?.();
  }, [loadProfile, refreshProfile]);

  // ── Save ────────────────────────────────────────────────────
  const handleSave = async () => {
    setSaving(true);
    setError('');
    try {
      await apiFetch('/api/recruiter/profile', {
        method: 'PATCH',
        body: JSON.stringify(form),
      }, firebaseUser);
      await loadProfile();
      setEditSection(null);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  // ── Completion score ─────────────────────────────────────────
  const completionScore = profileData ? Math.min(100,
    (profileData.name        ? 15 : 0) +
    (profileData.email       ? 15 : 0) +
    (profileData.jobTitle    ? 10 : 0) +
    (profileData.phone       ? 10 : 0) +
    (profileData.company?.name  ? 25 : 0) +
    (profileData.company?.email ? 15 : 0) +
    (profileData.bio            ? 10 : 0)
  ) : 0;

  if (isCandidateUser) {
    return (
      <div className="flex flex-col items-center justify-center h-64 gap-3 text-center">
        <AlertCircle className="h-10 w-10 text-red-400" />
        <p className="text-sm font-semibold text-slate-800">Unauthorized</p>
        <p className="text-xs text-slate-500">Candidate accounts cannot access HR company branding management.</p>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="flex items-center gap-3 text-slate-500">
          <RefreshCw className="h-5 w-5 animate-spin text-primary-500" />
          <span className="text-sm font-medium">Loading profile…</span>
        </div>
      </div>
    );
  }

  if (!profileData) {
    return (
      <div className="flex flex-col items-center justify-center h-64 gap-4">
        <AlertCircle className="h-10 w-10 text-red-400" />
        <p className="text-sm text-slate-600">{error || 'Could not load profile.'}</p>
        <Button size="sm" variant="outline" onClick={loadProfile}>Retry</Button>
      </div>
    );
  }

  const { company = {} } = profileData;
  const effectiveOrgRole = resolveActiveOrgRole({
    activeOrgRole,
    activeOrganizationId,
    userOrganizations,
    profileOrgRole: profileData?.org_role,
  });
  const canManageBranding = canManageCompanyBranding({
    platformRole: role,
    orgRole: effectiveOrgRole,
  });

  return (
    <div className="space-y-6 max-w-5xl mx-auto">
      <Header
        title="Recruiter Profile"
        subtitle="Manage your personal details and company information"
        showSearch={false}
      />

      {/* Error / Success banners */}
      {error && (
        <div className="flex items-center gap-3 p-4 bg-red-50 border border-red-200 rounded-xl text-sm text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />{error}
          <button className="ml-auto" onClick={() => setError('')}><X className="h-4 w-4" /></button>
        </div>
      )}
      {saveSuccess && (
        <div className="flex items-center gap-3 p-4 bg-green-50 border border-green-200 rounded-xl text-sm text-green-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />Profile saved successfully!
        </div>
      )}

      {/* ── Hero card ─────────────────────────────────────────── */}
      <Card padding="lg" className="bg-gradient-to-r from-slate-900 via-teal-950 to-slate-900 text-white shadow-xl overflow-hidden">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div className="flex items-center gap-5">
            <Avatar name={profileData.name} size="xl" status="online" className="ring-4 ring-white/20 shadow-md shrink-0" />
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-2xl font-extrabold text-white">{profileData.name}</h1>
                <Badge variant="teal" size="sm" className="flex items-center gap-1">
                  <Sparkles className="h-3 w-3" /> Recruiter
                </Badge>
              </div>
              <p className="text-xs text-slate-300 flex items-center gap-1.5">
                <Briefcase className="h-4 w-4 text-teal-400" />
                {profileData.jobTitle || 'Job title not set'} {profileData.department ? `• ${profileData.department}` : ''}
              </p>
              {company.name && (
                <p className="text-xs text-slate-400 flex items-center gap-1.5">
                  <Building2 className="h-3.5 w-3.5" /> {company.name}
                  {company.industry && ` • ${company.industry}`}
                </p>
              )}
              {profileData.linkedinUrl && (
                <a href={profileData.linkedinUrl} target="_blank" rel="noreferrer"
                  className="text-blue-400 hover:text-blue-300 transition-colors inline-flex items-center gap-1 text-xs">
                  <Link2 className="h-3.5 w-3.5" /> LinkedIn
                </a>
              )}
            </div>
          </div>

          {/* Completion */}
          <div className="bg-white/10 backdrop-blur-md p-4 rounded-2xl border border-white/15 min-w-[220px] space-y-2">
            <div className="flex justify-between items-center text-xs">
              <span className="text-slate-300 font-semibold">Profile Score</span>
              <span className="font-bold font-mono text-teal-300">{completionScore}%</span>
            </div>
            <ProgressBar value={completionScore} colorScheme="teal" size="md" />
            <p className="text-[11px] text-slate-300">
              {completionScore === 100 ? '✨ Profile complete!' : 'Fill in company details to reach 100%'}
            </p>
          </div>
        </div>
      </Card>

      {/* ── Two column grid ────────────────────────────────────── */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">

        {/* LEFT: Personal info */}
        <div className="lg:col-span-7 space-y-6">
          <Card padding="lg">
            <SectionHeader
              icon={User}
              title="Personal Information"
              action={
                editSection === 'personal' ? (
                  <div className="flex gap-2">
                    <Button size="sm" variant="outline" onClick={() => { setEditSection(null); loadProfile(); }}>Cancel</Button>
                    <Button size="sm" variant="success" icon={saving ? RefreshCw : Save} onClick={handleSave} disabled={saving}>
                      {saving ? 'Saving…' : 'Save'}
                    </Button>
                  </div>
                ) : (
                  <Button size="sm" variant="outline" icon={Edit2} onClick={() => setEditSection('personal')}>Edit</Button>
                )
              }
            />

            {editSection === 'personal' ? (
              <div className="space-y-4">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <Input label="Full Name" value={form.name} onChange={e => set('name', e.target.value)} />
                  <Input label="Email" type="email" value={form.email} disabled />
                  <Input label="Job Title" value={form.jobTitle} onChange={e => set('jobTitle', e.target.value)} placeholder="Senior HR Manager" />
                  <Input label="Department" value={form.department} onChange={e => set('department', e.target.value)} placeholder="Engineering / Talent" />
                  <Input label="Phone" value={form.phone} onChange={e => set('phone', e.target.value)} placeholder="+91 98765 43210" />
                  <Input label="LinkedIn URL" value={form.linkedinUrl} onChange={e => set('linkedinUrl', e.target.value)} />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Bio / About</label>
                  <textarea rows={3} value={form.bio} onChange={e => set('bio', e.target.value)}
                    placeholder="A short professional bio..."
                    className="w-full p-3 text-xs bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:ring-2 focus:ring-primary-100 focus:outline-none resize-none" />
                </div>
              </div>
            ) : (
              <div className="space-y-4 text-xs">
                {profileData.bio ? (
                  <p className="text-slate-600 leading-relaxed bg-slate-50 p-4 rounded-xl border border-slate-100 italic">"{profileData.bio}"</p>
                ) : (
                  <p className="text-slate-400 bg-slate-50 p-4 rounded-xl border border-slate-100 italic">No bio added yet.</p>
                )}
                <div className="grid grid-cols-2 gap-3">
                  {[
                    { label: 'Name',       icon: User,      val: profileData.name },
                    { label: 'Email',      icon: Mail,      val: profileData.email },
                    { label: 'Job Title',  icon: Briefcase, val: profileData.jobTitle  || '—' },
                    { label: 'Department', icon: Users,     val: profileData.department || '—' },
                    { label: 'Phone',      icon: Phone,     val: profileData.phone     || '—' },
                    { label: 'LinkedIn',   icon: Link2,     val: profileData.linkedinUrl ? 'Linked' : '—' },
                  ].map(({ label, icon: Icon, val }) => (
                    <div key={label} className="p-3 bg-slate-50 rounded-xl space-y-0.5">
                      <span className="text-slate-400 text-[11px]">{label}</span>
                      <p className="font-semibold text-slate-800 flex items-center gap-1.5">
                        <Icon className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                        <span className="truncate">{val}</span>
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </Card>
        </div>

        {/* RIGHT: Company branding & info */}
        <div className="lg:col-span-5 space-y-6">
          <CompanyBrandingCard
            key={company?.id || activeOrganizationId || 'no-org'}
            company={company}
            canManage={canManageBranding}
            orgRole={effectiveOrgRole}
            onLogoUpdated={handleLogoUpdated}
          />

          <Card padding="lg">
            <SectionHeader
              icon={Building2}
              title="Company Information"
              action={
                editSection === 'company' ? (
                  <div className="flex gap-2">
                    <Button size="sm" variant="outline" onClick={() => { setEditSection(null); loadProfile(); }}>Cancel</Button>
                    <Button size="sm" variant="success" icon={saving ? RefreshCw : Save} onClick={handleSave} disabled={saving}>
                      {saving ? 'Saving…' : 'Save'}
                    </Button>
                  </div>
                ) : (
                  <Button size="sm" variant="outline" icon={Edit2} onClick={() => setEditSection('company')}>Edit</Button>
                )
              }
            />

            {editSection === 'company' ? (
              <div className="space-y-3">
                <Input label="Company Name" value={form.companyName} onChange={e => set('companyName', e.target.value)} />
                <Input label="Company Email" type="email" value={form.companyEmail} onChange={e => set('companyEmail', e.target.value)} />
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Industry</label>
                  <select value={form.companyIndustry} onChange={e => set('companyIndustry', e.target.value)}
                    className="w-full px-3 py-2 text-xs bg-white border border-slate-200 rounded-xl focus:outline-none focus:border-primary-400">
                    <option value="">Select industry…</option>
                    {INDUSTRIES.map(i => <option key={i} value={i}>{i}</option>)}
                  </select>
                </div>
                <Input label="Website" value={form.companyWebsite} onChange={e => set('companyWebsite', e.target.value)} placeholder="https://company.com" />
                <Input label="Headquarters" value={form.companyHeadquarters} onChange={e => set('companyHeadquarters', e.target.value)} placeholder="Bengaluru, India" />
                <div className="grid grid-cols-2 gap-3">
                  <Input label="Founded Year" type="number" value={form.companyFoundedYear} onChange={e => set('companyFoundedYear', e.target.value)} placeholder="2015" />
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Company Size</label>
                    <select value={form.companySizeRange} onChange={e => set('companySizeRange', e.target.value)}
                      className="w-full px-3 py-2 text-xs bg-white border border-slate-200 rounded-xl focus:outline-none focus:border-primary-400">
                      <option value="">Select size…</option>
                      {COMPANY_SIZES.map(s => <option key={s} value={s}>{s} employees</option>)}
                    </select>
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Company Description</label>
                  <textarea rows={3} value={form.companyDescription} onChange={e => set('companyDescription', e.target.value)}
                    placeholder="Brief description of the company..."
                    className="w-full p-3 text-xs bg-white border border-slate-200 rounded-xl focus:border-primary-400 focus:ring-2 focus:ring-primary-100 focus:outline-none resize-none" />
                </div>
              </div>
            ) : (
              <div className="space-y-3 text-xs">
                {company.description && (
                  <p className="text-slate-600 bg-slate-50 p-3 rounded-xl border border-slate-100 italic text-[11px] leading-relaxed">"{company.description}"</p>
                )}
                <div className="space-y-2">
                  {[
                    { label: 'Company',      icon: Building2, val: company.name     || '—' },
                    { label: 'Email',        icon: Mail,      val: company.email    || '—' },
                    { label: 'Industry',     icon: Briefcase, val: company.industry || '—' },
                    { label: 'Headquarters', icon: MapPin,    val: company.headquarters || '—' },
                    { label: 'Website',      icon: Globe,     val: company.website  || '—' },
                    { label: 'Founded',      icon: Calendar,  val: company.foundedYear || '—' },
                    { label: 'Size',         icon: Users,     val: company.sizeRange ? `${company.sizeRange} employees` : '—' },
                  ].map(({ label, icon: Icon, val }) => (
                    <div key={label} className="flex items-center gap-3 p-2.5 bg-slate-50 rounded-xl">
                      <Icon className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                      <span className="text-slate-400 text-[11px] w-24 shrink-0">{label}</span>
                      <span className="font-semibold text-slate-800 truncate">
                        {label === 'Website' && company.website
                          ? <a href={company.website} target="_blank" rel="noreferrer" className="text-primary-600 hover:underline">{company.website}</a>
                          : val}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
