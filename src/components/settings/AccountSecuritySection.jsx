import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Clock,
  Eye,
  EyeOff,
  KeyRound,
  Laptop,
  Lock,
  LogOut,
  RefreshCw,
  ShieldCheck,
  Trash2,
  X,
} from 'lucide-react';
import { apiFetch } from '../../config/api';
import { useAuth } from '../../context/AuthContext';
import { evaluatePasswordStrength } from '../../utils/passwordValidation';
import Badge from '../ui/Badge';
import Button from '../ui/Button';
import Card from '../ui/Card';
import ConfirmDialog from '../ui/ConfirmDialog';
import Input from '../ui/Input';

function formatTimestamp(iso) {
  if (!iso) return 'Unavailable';
  try {
    return new Date(iso).toLocaleString(undefined, {
      dateStyle: 'medium',
      timeStyle: 'short',
    });
  } catch {
    return iso;
  }
}

export default function AccountSecuritySection({ portal = 'candidate' }) {
  const { logout } = useAuth();
  const navigate = useNavigate();

  // Password Change State
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [revokeOthersOnPasswordChange, setRevokeOthersOnPasswordChange] = useState(true);
  const [showCurrent, setShowCurrent] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [changingPassword, setChangingPassword] = useState(false);
  const [passwordError, setPasswordError] = useState('');
  const [passwordSuccess, setPasswordSuccess] = useState('');

  // Sessions State
  const [sessionsLoading, setSessionsLoading] = useState(true);
  const [sessionsError, setSessionsError] = useState('');
  const [sessionMeta, setSessionMeta] = useState({
    current_session_id: null,
    last_login_at: null,
    last_login_ip: null,
    last_login_device: null,
    password_updated_at: null,
    sessions: [],
  });

  // Confirmation Dialog State
  const [sessionToRevoke, setSessionToRevoke] = useState(null);
  const [revokingOtherModal, setRevokingOtherModal] = useState(false);
  const [sessionActionLoading, setSessionActionLoading] = useState(false);
  const [sessionActionError, setSessionActionError] = useState('');
  const [sessionBanner, setSessionBanner] = useState('');

  const strength = evaluatePasswordStrength(newPassword);
  const passwordsMatch = Boolean(newPassword) && newPassword === confirmPassword;

  const loadSessions = useCallback(async () => {
    setSessionsLoading(true);
    setSessionsError('');
    try {
      const res = await apiFetch('/api/auth/sessions');
      if (res?.data) {
        setSessionMeta(res.data);
      }
    } catch (err) {
      setSessionsError(err.message || 'Unable to load active sessions.');
    } finally {
      setSessionsLoading(false);
    }
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => {
      loadSessions();
    }, 0);
    return () => clearTimeout(timer);
  }, [loadSessions]);

  const handlePasswordChange = async (e) => {
    e.preventDefault();
    setPasswordError('');
    setPasswordSuccess('');

    if (!currentPassword) {
      setPasswordError('Please enter your current password.');
      return;
    }
    if (!strength.isValid) {
      setPasswordError('New password must satisfy all password security requirements.');
      return;
    }
    if (!passwordsMatch) {
      setPasswordError('New password and confirmation password do not match.');
      return;
    }

    setChangingPassword(true);
    try {
      const res = await apiFetch('/api/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
          confirm_password: confirmPassword,
          revoke_other_sessions: revokeOthersOnPasswordChange,
        }),
      });
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      const revokedCount = res?.revoked_other_sessions_count || 0;
      setPasswordSuccess(
        revokedCount > 0
          ? `Password updated successfully and signed out ${revokedCount} other session(s).`
          : 'Password updated successfully.'
      );
      await loadSessions();
    } catch (err) {
      setPasswordError(err.message || 'Failed to update password.');
    } finally {
      setChangingPassword(false);
    }
  };

  const handleConfirmRevokeSingle = async () => {
    if (!sessionToRevoke) return;
    setSessionActionLoading(true);
    setSessionActionError('');
    try {
      const res = await apiFetch(`/api/auth/sessions/${sessionToRevoke.id}`, {
        method: 'DELETE',
      });
      const revokedCurrent = Boolean(res?.revoked_current || sessionToRevoke.is_current);
      setSessionToRevoke(null);
      if (revokedCurrent) {
        await logout();
        navigate(portal === 'hr' ? '/hr/login' : '/candidate/login', { replace: true });
        return;
      }
      setSessionBanner('Selected device session has been signed out.');
      await loadSessions();
    } catch (err) {
      setSessionActionError(err.message || 'Unable to revoke session.');
    } finally {
      setSessionActionLoading(false);
    }
  };

  const handleConfirmRevokeOthers = async () => {
    setSessionActionLoading(true);
    setSessionActionError('');
    try {
      const res = await apiFetch('/api/auth/sessions/revoke-others', {
        method: 'POST',
      });
      setRevokingOtherModal(false);
      setSessionBanner(res?.message || 'Signed out from all other active devices.');
      await loadSessions();
    } catch (err) {
      setSessionActionError(err.message || 'Unable to revoke other sessions.');
    } finally {
      setSessionActionLoading(false);
    }
  };

  const sessionsList = sessionMeta.sessions || [];
  const otherSessionsCount = sessionsList.filter((s) => !s.is_current).length;

  return (
    <div className="space-y-6">
      {/* Last Login & Security Overview */}
      <Card padding="lg" className="space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-slate-100 pb-3">
          <div className="flex items-center gap-2.5">
            <ShieldCheck className="h-4 w-4 text-primary-600" />
            <h3 className="font-bold text-slate-900 text-sm">Account Security Activity</h3>
          </div>
          <Badge variant="teal" size="sm">JWT + Session Enforcement Active</Badge>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
          <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-1">
            <span className="text-[11px] font-semibold text-slate-500">Last Successful Sign In</span>
            <p className="font-bold text-slate-900">{formatTimestamp(sessionMeta.last_login_at)}</p>
            {sessionMeta.last_login_device && (
              <p className="text-[11px] text-slate-500">{sessionMeta.last_login_device}</p>
            )}
          </div>
          <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-1">
            <span className="text-[11px] font-semibold text-slate-500">Last Login IP</span>
            <p className="font-mono font-bold text-slate-900">{sessionMeta.last_login_ip || 'Unavailable'}</p>
          </div>
          <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-1">
            <span className="text-[11px] font-semibold text-slate-500">Password Last Changed</span>
            <p className="font-bold text-slate-900">{formatTimestamp(sessionMeta.password_updated_at)}</p>
          </div>
        </div>
      </Card>

      {/* Change Password Card */}
      <Card padding="lg" className="space-y-4">
        <div className="flex items-center gap-2.5 border-b border-slate-100 pb-3">
          <KeyRound className="h-4 w-4 text-primary-600" />
          <div>
            <h3 className="font-bold text-slate-900 text-sm">Change Password</h3>
            <p className="text-xs text-slate-500">Verify your current password before setting a strong replacement.</p>
          </div>
        </div>

        <form onSubmit={handlePasswordChange} className="space-y-4 max-w-xl" noValidate>
          <div>
            <label htmlFor="sec-current-pwd" className="block text-xs font-semibold text-slate-700 mb-1">
              Current Password
            </label>
            <Input
              id="sec-current-pwd"
              icon={Lock}
              rightIcon={showCurrent ? EyeOff : Eye}
              onRightIconClick={() => setShowCurrent((v) => !v)}
              type={showCurrent ? 'text' : 'password'}
              placeholder="Enter current password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label htmlFor="sec-new-pwd" className="block text-xs font-semibold text-slate-700 mb-1">
                New Password
              </label>
              <Input
                id="sec-new-pwd"
                icon={Lock}
                rightIcon={showNew ? EyeOff : Eye}
                onRightIconClick={() => setShowNew((v) => !v)}
                type={showNew ? 'text' : 'password'}
                placeholder="Min 8 characters"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                autoComplete="new-password"
                required
              />
            </div>
            <div>
              <label htmlFor="sec-confirm-pwd" className="block text-xs font-semibold text-slate-700 mb-1">
                Confirm New Password
              </label>
              <Input
                id="sec-confirm-pwd"
                icon={ShieldCheck}
                rightIcon={showConfirm ? EyeOff : Eye}
                onRightIconClick={() => setShowConfirm((v) => !v)}
                type={showConfirm ? 'text' : 'password'}
                placeholder="Re-enter new password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                autoComplete="new-password"
                required
              />
            </div>
          </div>

          {/* Strength Bar & Rules */}
          <div className="space-y-2 p-3 bg-slate-50 border border-slate-200 rounded-xl">
            <div className="flex items-center justify-between text-[11px]">
              <span className="font-semibold text-slate-600">Password Strength</span>
              <span className={`font-bold ${strength.textClass}`}>{strength.label}</span>
            </div>
            <div className="h-1.5 bg-slate-200 rounded-full overflow-hidden">
              <div
                className={`h-full transition-all duration-200 ${strength.colorClass}`}
                style={{ width: `${strength.barPercent}%` }}
              />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-1 pt-1 text-[11px]">
              {[
                ['8+ characters', strength.requirements.minLength],
                ['Uppercase letter (A-Z)', strength.requirements.hasUppercase],
                ['At least one digit (0-9)', strength.requirements.hasDigit],
                ['Special character (!@#$...)', strength.requirements.hasSpecial],
              ].map(([label, ok]) => (
                <div key={label} className="flex items-center gap-1.5">
                  {ok ? (
                    <Check className="h-3 w-3 text-emerald-600 shrink-0" />
                  ) : (
                    <X className="h-3 w-3 text-slate-400 shrink-0" />
                  )}
                  <span className={ok ? 'text-emerald-800 font-medium' : 'text-slate-500'}>{label}</span>
                </div>
              ))}
            </div>
          </div>

          <label className="flex items-start gap-2.5 text-xs text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              checked={revokeOthersOnPasswordChange}
              onChange={(e) => setRevokeOthersOnPasswordChange(e.target.checked)}
              className="mt-0.5 h-4 w-4 accent-primary-600 rounded"
            />
            <span>Sign out all other active devices immediately after updating password</span>
          </label>

          {passwordError && (
            <div role="alert" className="p-3 bg-red-50 border border-red-200 rounded-xl text-xs font-medium text-red-800 flex items-start gap-2">
              <AlertCircle className="h-4 w-4 text-red-600 shrink-0 mt-0.5" />
              <span>{passwordError}</span>
            </div>
          )}

          {passwordSuccess && (
            <div role="status" className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-xs font-semibold text-emerald-800 flex items-start gap-2">
              <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
              <span>{passwordSuccess}</span>
            </div>
          )}

          <Button
            type="submit"
            variant="primary"
            size="sm"
            loading={changingPassword}
            disabled={changingPassword}
          >
            {changingPassword ? 'Updating Password…' : 'Update Password'}
          </Button>
        </form>
      </Card>

      {/* Active Sessions & Revocation Card */}
      <Card padding="lg" className="space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-100 pb-3">
          <div className="flex items-center gap-2.5">
            <Laptop className="h-4 w-4 text-primary-600" />
            <div>
              <h3 className="font-bold text-slate-900 text-sm">Active Sessions & Devices</h3>
              <p className="text-xs text-slate-500">Review active browser sessions and revoke unrecognized access immediately.</p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Button
              type="button"
              size="xs"
              variant="outline"
              icon={RefreshCw}
              onClick={loadSessions}
              disabled={sessionsLoading}
            >
              Refresh
            </Button>
            {otherSessionsCount > 0 && (
              <Button
                type="button"
                size="xs"
                variant="danger"
                icon={LogOut}
                onClick={() => {
                  setSessionActionError('');
                  setRevokingOtherModal(true);
                }}
              >
                Sign Out Other Devices ({otherSessionsCount})
              </Button>
            )}
          </div>
        </div>

        {sessionBanner && (
          <div role="status" className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-xs font-semibold text-emerald-800 flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
            <span>{sessionBanner}</span>
          </div>
        )}

        {sessionsLoading ? (
          <div className="py-8 flex items-center justify-center gap-2 text-xs text-slate-500">
            <RefreshCw className="h-4 w-4 animate-spin text-primary-600" />
            <span>Loading active device sessions…</span>
          </div>
        ) : sessionsError ? (
          <div role="alert" className="p-4 bg-red-50 border border-red-200 rounded-xl text-xs text-red-800 flex items-center justify-between gap-2">
            <span>{sessionsError}</span>
            <Button size="xs" variant="outline" onClick={loadSessions}>Retry</Button>
          </div>
        ) : sessionsList.length === 0 ? (
          <div className="p-6 text-center bg-slate-50 rounded-xl border border-dashed border-slate-200 text-xs text-slate-500">
            No tracked device sessions found. Sign in again to register this device session.
          </div>
        ) : (
          <div className="divide-y divide-slate-100">
            {sessionsList.map((sess) => (
              <div key={sess.id} className="py-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="space-y-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-bold text-slate-900">{sess.device_label}</span>
                    {sess.is_current && (
                      <Badge variant="success" size="sm">Current Session</Badge>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-500">
                    <span>IP: <strong className="font-mono text-slate-700">{sess.ip_address}</strong></span>
                    <span className="flex items-center gap-1">
                      <Clock className="h-3 w-3" />
                      Last active: {formatTimestamp(sess.last_active_at)}
                    </span>
                    <span>Signed in: {formatTimestamp(sess.created_at)}</span>
                  </div>
                </div>

                <Button
                  type="button"
                  size="xs"
                  variant={sess.is_current ? 'outline' : 'danger'}
                  icon={Trash2}
                  onClick={() => {
                    setSessionActionError('');
                    setSessionToRevoke(sess);
                  }}
                >
                  {sess.is_current ? 'Sign Out This Session' : 'Revoke Session'}
                </Button>
              </div>
            ))}
          </div>
        )}
      </Card>

      {/* Single Session Revoke Confirmation */}
      <ConfirmDialog
        isOpen={!!sessionToRevoke}
        onClose={() => setSessionToRevoke(null)}
        onConfirm={handleConfirmRevokeSingle}
        title={sessionToRevoke?.is_current ? 'Sign Out Current Session?' : 'Revoke Device Session?'}
        description={sessionToRevoke ? `${sessionToRevoke.device_label} (${sessionToRevoke.ip_address})` : ''}
        consequences={
          sessionToRevoke?.is_current
            ? 'Revoking your current session will immediately sign you out of this browser and require logging back in.'
            : 'The selected device session will immediately lose API access and be forced to sign in again.'
        }
        confirmLabel={sessionToRevoke?.is_current ? 'Sign Out Now' : 'Revoke Session'}
        variant="danger"
        loading={sessionActionLoading}
        error={sessionActionError}
      />

      {/* Revoke All Other Devices Confirmation */}
      <ConfirmDialog
        isOpen={revokingOtherModal}
        onClose={() => setRevokingOtherModal(false)}
        onConfirm={handleConfirmRevokeOthers}
        title="Sign Out All Other Devices?"
        consequences={[
          `This will immediately revoke ${otherSessionsCount} other active session(s) across all other browsers and devices.`,
          'Your current session on this browser will remain signed in.',
        ]}
        confirmLabel="Sign Out Other Devices"
        variant="warning"
        loading={sessionActionLoading}
        error={sessionActionError}
      />
    </div>
  );
}
