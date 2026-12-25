import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  Bell,
  CheckCircle2,
  Info,
  Mail,
  RefreshCw,
  RotateCcw,
  Save,
} from 'lucide-react';
import { apiFetch } from '../../config/api';
import Badge from '../ui/Badge';
import Button from '../ui/Button';
import Card from '../ui/Card';
import ConfirmDialog from '../ui/ConfirmDialog';

function ToggleSwitch({ checked, disabled, label, onChange }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={Boolean(checked)}
      aria-label={label}
      disabled={disabled}
      onClick={() => !disabled && onChange(!checked)}
      className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border-2 border-transparent transition-colors focus:outline-none focus:ring-2 focus:ring-primary-500/40 ${
        disabled
          ? 'bg-slate-200 cursor-not-allowed opacity-60'
          : checked
          ? 'bg-primary-600 cursor-pointer'
          : 'bg-slate-300 cursor-pointer'
      }`}
    >
      <span
        aria-hidden="true"
        className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${
          checked ? 'translate-x-4' : 'translate-x-0'
        }`}
      />
    </button>
  );
}

export default function NotificationPreferencesSection() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [resetModalOpen, setResetModalOpen] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [error, setError] = useState('');
  const [resetError, setResetError] = useState('');
  const [saveMessage, setSaveMessage] = useState('');

  const [categories, setCategories] = useState([]);
  const [savedPrefs, setSavedPrefs] = useState({});
  const [draftPrefs, setDraftPrefs] = useState({});
  const [channelsSupported, setChannelsSupported] = useState({ in_app: true, email: false });
  const [deliveryNote, setDeliveryNote] = useState('');

  const applyServerPayload = useCallback((payload) => {
    setCategories(Array.isArray(payload?.categories) ? payload.categories : []);
    const p = payload?.preferences || {};
    setSavedPrefs(JSON.parse(JSON.stringify(p)));
    setDraftPrefs(JSON.parse(JSON.stringify(p)));
    setChannelsSupported(payload?.channels_supported || { in_app: true, email: false });
    setDeliveryNote(payload?.email_delivery_note || '');
  }, []);

  const loadPreferences = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await apiFetch('/api/notifications/preferences');
      if (res?.data) {
        applyServerPayload(res.data);
      }
    } catch (err) {
      setError(err.message || 'Unable to load notification preferences.');
    } finally {
      setLoading(false);
    }
  }, [applyServerPayload]);

  useEffect(() => {
    const timer = setTimeout(() => {
      loadPreferences();
    }, 0);
    return () => clearTimeout(timer);
  }, [loadPreferences]);

  const isDirty = useMemo(
    () => JSON.stringify(draftPrefs) !== JSON.stringify(savedPrefs),
    [draftPrefs, savedPrefs]
  );

  const groupedCategories = useMemo(() => {
    const groups = new Map();
    categories.forEach((cat) => {
      const groupName = cat.group || 'General';
      if (!groups.has(groupName)) {
        groups.set(groupName, []);
      }
      groups.get(groupName).push(cat);
    });
    return Array.from(groups.entries());
  }, [categories]);

  const handleToggle = (key, channel, value) => {
    setSaveMessage('');
    setDraftPrefs((prev) => ({
      ...prev,
      [key]: {
        in_app: prev[key]?.in_app ?? true,
        email: prev[key]?.email ?? false,
        [channel]: value,
      },
    }));
  };

  const handleSave = async () => {
    setSaving(true);
    setError('');
    setSaveMessage('');
    try {
      const res = await apiFetch('/api/notifications/preferences', {
        method: 'PUT',
        body: JSON.stringify({ preferences: draftPrefs }),
      });
      if (res?.data) {
        applyServerPayload(res.data);
      }
      setSaveMessage('Notification preferences saved successfully.');
    } catch (err) {
      setError(err.message || 'Failed to save notification preferences.');
    } finally {
      setSaving(false);
    }
  };

  const handleReset = async () => {
    setResetting(true);
    setResetError('');
    try {
      const res = await apiFetch('/api/notifications/preferences/reset', {
        method: 'POST',
      });
      if (res?.data) {
        applyServerPayload(res.data);
      }
      setResetModalOpen(false);
      setSaveMessage('Notification preferences reset to portal defaults.');
    } catch (err) {
      setResetError(err.message || 'Failed to reset notification preferences.');
    } finally {
      setResetting(false);
    }
  };

  if (loading) {
    return (
      <Card padding="lg">
        <div className="py-10 flex items-center justify-center gap-2 text-xs text-slate-500">
          <RefreshCw className="h-4 w-4 animate-spin text-primary-600" />
          <span>Loading notification preferences…</span>
        </div>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <Card padding="lg" className="space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-100 pb-4">
          <div className="flex items-center gap-2.5">
            <Bell className="h-4 w-4 text-primary-600" />
            <div>
              <h3 className="font-bold text-slate-900 text-sm">Notification Delivery Channels</h3>
              <p className="text-xs text-slate-500">Control real-time in-app alerts and transactional email notifications.</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              icon={RotateCcw}
              onClick={() => {
                setResetError('');
                setResetModalOpen(true);
              }}
              disabled={saving}
            >
              Reset Defaults
            </Button>
            <Button
              type="button"
              size="sm"
              variant="primary"
              icon={Save}
              loading={saving}
              disabled={saving || !isDirty}
              onClick={handleSave}
            >
              {saving ? 'Saving…' : 'Save Changes'}
            </Button>
          </div>
        </div>

        <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 flex items-start gap-2.5 text-xs text-slate-700">
          <Info className="h-4 w-4 text-primary-600 shrink-0 mt-0.5" />
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="success" size="sm">In-App &amp; WebSocket: Active</Badge>
              <Badge variant={channelsSupported.email ? 'success' : 'neutral'} size="sm">
                Email Delivery: {channelsSupported.email ? 'SMTP Active' : 'Unavailable (SMTP Not Configured)'}
              </Badge>
            </div>
            {deliveryNote && <p className="text-[11px] text-slate-500">{deliveryNote}</p>}
          </div>
        </div>

        {error && (
          <div role="alert" className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs font-medium text-red-800 flex items-center justify-between gap-2">
            <span className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 text-red-600 shrink-0" />
              {error}
            </span>
            <Button size="xs" variant="outline" onClick={loadPreferences}>Retry</Button>
          </div>
        )}

        {saveMessage && (
          <div role="status" className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-xs font-semibold text-emerald-800 flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
            <span>{saveMessage}</span>
          </div>
        )}

        <div className="space-y-5">
          {groupedCategories.map(([groupName, items]) => (
            <div key={groupName} className="rounded-xl border border-slate-200 overflow-hidden">
              <div className="bg-slate-50 px-4 py-2.5 border-b border-slate-200 flex items-center justify-between">
                <h4 className="text-xs font-bold text-slate-800 uppercase tracking-wider">{groupName}</h4>
                <div className="flex items-center gap-6 text-[11px] font-semibold text-slate-500">
                  <span className="flex items-center gap-1">
                    <Bell className="h-3 w-3" /> In-App
                  </span>
                  <span className="flex items-center gap-1">
                    <Mail className="h-3 w-3" /> Email
                  </span>
                </div>
              </div>

              <div className="divide-y divide-slate-100 bg-white">
                {items.map((cat) => {
                  const pref = draftPrefs[cat.key] || {
                    in_app: Boolean(cat.default_in_app),
                    email: Boolean(cat.default_email),
                  };
                  return (
                    <div key={cat.key} className="px-4 py-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <div className="space-y-0.5 pr-4">
                        <p className="text-xs font-bold text-slate-900">{cat.label}</p>
                        <p className="text-[11px] text-slate-500 leading-relaxed">{cat.description}</p>
                      </div>

                      <div className="flex items-center gap-8 self-end sm:self-center shrink-0">
                        <div className="flex items-center gap-2">
                          <span className="sm:hidden text-[11px] text-slate-500">In-App</span>
                          <ToggleSwitch
                            checked={pref.in_app}
                            disabled={saving}
                            label={`${cat.label} in-app notifications`}
                            onChange={(val) => handleToggle(cat.key, 'in_app', val)}
                          />
                        </div>

                        <div className="flex items-center gap-2" title={channelsSupported.email ? '' : 'SMTP email delivery is not configured on this server'}>
                          <span className="sm:hidden text-[11px] text-slate-500">Email</span>
                          <ToggleSwitch
                            checked={channelsSupported.email ? pref.email : false}
                            disabled={saving || !channelsSupported.email}
                            label={`${cat.label} email notifications`}
                            onChange={(val) => handleToggle(cat.key, 'email', val)}
                          />
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </Card>

      <ConfirmDialog
        isOpen={resetModalOpen}
        onClose={() => setResetModalOpen(false)}
        onConfirm={handleReset}
        title="Reset Notification Preferences?"
        consequences="All customized notification toggles will return to your portal's default settings."
        confirmLabel="Reset to Defaults"
        variant="warning"
        loading={resetting}
        error={resetError}
      />
    </div>
  );
}
