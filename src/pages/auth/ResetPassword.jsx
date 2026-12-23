import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import {
  AlertCircle,
  ArrowLeft,
  Check,
  CheckCircle2,
  Eye,
  EyeOff,
  Lock,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react';
import { apiFetch } from '../../config/api';
import { evaluatePasswordStrength } from '../../utils/passwordValidation';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';

export default function ResetPassword({ portal = null }) {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const token = (searchParams.get('token') || '').trim();
  const [resolvedPortal, setResolvedPortal] = useState(portal || 'candidate');
  const [checkingToken, setCheckingToken] = useState(true);
  const [tokenError, setTokenError] = useState('');

  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showNew, setShowNew] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const [resetComplete, setResetComplete] = useState(false);

  const strength = evaluatePasswordStrength(newPassword);
  const passwordsMatch = Boolean(newPassword) && newPassword === confirmPassword;
  const loginPath = resolvedPortal === 'hr' ? '/hr/login' : '/candidate/login';
  const forgotPath = resolvedPortal === 'hr' ? '/hr/forgot-password' : '/candidate/forgot-password';

  useEffect(() => {
    let active = true;
    async function verifyToken() {
      if (!token) {
        if (active) {
          setTokenError('Password reset token is missing from this link.');
          setCheckingToken(false);
        }
        return;
      }

      setCheckingToken(true);
      setTokenError('');
      try {
        const portalQuery = portal ? `&portal=${encodeURIComponent(portal)}` : '';
        const res = await apiFetch(
          `/api/auth/reset-password/validate?token=${encodeURIComponent(token)}${portalQuery}`
        );
        if (active) {
          if (res?.portal) {
            setResolvedPortal(res.portal);
          }
          setCheckingToken(false);
        }
      } catch (err) {
        if (active) {
          setTokenError(err.message || 'This password reset link is invalid or has expired.');
          setCheckingToken(false);
        }
      }
    }

    verifyToken();
    return () => {
      active = false;
    };
  }, [token, portal]);

  useEffect(() => {
    if (!resetComplete) return undefined;
    const timer = setTimeout(() => {
      navigate(loginPath, { replace: true });
    }, 2200);
    return () => clearTimeout(timer);
  }, [resetComplete, loginPath, navigate]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitError('');

    if (!strength.isValid) {
      setSubmitError('Please satisfy all password security requirements.');
      return;
    }
    if (!passwordsMatch) {
      setSubmitError('New password and confirmation password do not match.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await apiFetch('/api/auth/reset-password', {
        method: 'POST',
        body: JSON.stringify({
          token,
          new_password: newPassword,
          confirm_password: confirmPassword,
          portal: portal || resolvedPortal || undefined,
        }),
      });
      if (res?.portal) {
        setResolvedPortal(res.portal);
      }
      setResetComplete(true);
    } catch (err) {
      setSubmitError(err.message || 'Unable to reset password. Request a new reset link and try again.');
    } finally {
      setSubmitting(false);
    }
  };

  const requirementItems = [
    { label: 'At least 8 characters', met: strength.requirements.minLength },
    { label: 'One uppercase letter (A-Z)', met: strength.requirements.hasUppercase },
    { label: 'One number (0-9)', met: strength.requirements.hasDigit },
    { label: 'One special character (!@#$%...)', met: strength.requirements.hasSpecial },
    { label: 'Confirmation matches new password', met: passwordsMatch },
  ];

  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4 sm:p-8 font-sans text-slate-800">
      <div className="w-full max-w-md bg-white rounded-2xl border border-slate-200 shadow-xl p-6 sm:p-8 space-y-6">
        <div className="flex items-center justify-between">
          <Link to="/" className="inline-flex items-center gap-2">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-primary-600 to-teal-500 flex items-center justify-center text-white shadow-sm">
              <Sparkles className="h-4 w-4" />
            </div>
            <span className="font-extrabold text-xl text-slate-900">HiringWala</span>
          </Link>
          <span className="px-2.5 py-1 rounded-full bg-slate-100 text-slate-600 text-[11px] font-semibold">
            {resolvedPortal === 'hr' ? 'Recruiter Portal' : 'Candidate Portal'}
          </span>
        </div>

        {checkingToken ? (
          <div className="py-10 text-center space-y-3">
            <RefreshCw className="h-7 w-7 text-primary-600 animate-spin mx-auto" />
            <p className="text-sm font-medium text-slate-600">Verifying reset link…</p>
          </div>
        ) : tokenError ? (
          <div className="space-y-4">
            <div role="alert" className="p-4 bg-red-50 border border-red-200 rounded-xl flex items-start gap-3">
              <AlertCircle className="h-5 w-5 text-red-600 shrink-0 mt-0.5" />
              <div className="space-y-1">
                <h2 className="text-sm font-bold text-red-900">Reset Link Unavailable</h2>
                <p className="text-xs text-red-700 leading-relaxed">{tokenError}</p>
              </div>
            </div>
            <div className="flex flex-col sm:flex-row gap-2.5">
              <Link to={forgotPath} className="flex-1">
                <Button variant="primary" size="sm" fullWidth>
                  Request New Reset Link
                </Button>
              </Link>
              <Link to={loginPath} className="flex-1">
                <Button variant="secondary" size="sm" fullWidth>
                  Back to Login
                </Button>
              </Link>
            </div>
          </div>
        ) : resetComplete ? (
          <div role="status" className="space-y-4">
            <div className="p-5 bg-emerald-50 border border-emerald-200 rounded-xl flex items-start gap-3">
              <CheckCircle2 className="h-5 w-5 text-emerald-600 shrink-0 mt-0.5" />
              <div className="space-y-1">
                <h2 className="text-sm font-bold text-emerald-950">Password Reset Successful</h2>
                <p className="text-xs text-emerald-800 leading-relaxed">
                  Your password has been updated and prior active sessions were signed out. Redirecting you to sign in…
                </p>
              </div>
            </div>
            <Link to={loginPath} className="block">
              <Button variant="primary" fullWidth>
                Continue to {resolvedPortal === 'hr' ? 'Recruiter' : 'Candidate'} Login
              </Button>
            </Link>
          </div>
        ) : (
          <>
            <div>
              <h1 className="text-2xl font-bold text-slate-900 tracking-tight">Set New Password</h1>
              <p className="text-xs text-slate-500 mt-1">
                Choose a strong unique password for your HiringWala account.
              </p>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4" noValidate>
              <div>
                <label htmlFor="reset-new-password" className="block text-xs font-semibold text-slate-700 mb-1.5">
                  New Password
                </label>
                <Input
                  id="reset-new-password"
                  icon={Lock}
                  rightIcon={showNew ? EyeOff : Eye}
                  onRightIconClick={() => setShowNew((v) => !v)}
                  type={showNew ? 'text' : 'password'}
                  placeholder="Enter strong password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  autoComplete="new-password"
                  required
                />

                {/* Strength Bar */}
                <div className="mt-2 space-y-1">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="text-slate-500 font-medium">Password strength</span>
                    <span className={`font-bold ${strength.textClass}`}>{strength.label}</span>
                  </div>
                  <div className="h-1.5 w-full bg-slate-100 rounded-full overflow-hidden">
                    <div
                      className={`h-full transition-all duration-200 ${strength.colorClass}`}
                      style={{ width: `${strength.barPercent}%` }}
                    />
                  </div>
                </div>
              </div>

              <div>
                <label htmlFor="reset-confirm-password" className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Confirm New Password
                </label>
                <Input
                  id="reset-confirm-password"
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

              <div className="p-3.5 bg-slate-50 border border-slate-200 rounded-xl space-y-1.5">
                <p className="text-[11px] font-bold text-slate-700 mb-1">Password Requirements</p>
                {requirementItems.map((item) => (
                  <div key={item.label} className="flex items-center gap-2 text-xs">
                    {item.met ? (
                      <Check className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                    ) : (
                      <X className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                    )}
                    <span className={item.met ? 'text-emerald-800 font-medium' : 'text-slate-500'}>
                      {item.label}
                    </span>
                  </div>
                ))}
              </div>

              {submitError && (
                <div role="alert" className="flex items-start gap-2.5 bg-red-50 border border-red-200 rounded-xl p-3">
                  <AlertCircle className="h-4 w-4 text-red-600 shrink-0 mt-0.5" />
                  <p className="text-xs text-red-700 font-medium">{submitError}</p>
                </div>
              )}

              <Button
                type="submit"
                variant="primary"
                loading={submitting}
                disabled={submitting || !strength.isValid || !passwordsMatch}
                fullWidth
                className="py-2.5 rounded-xl font-semibold"
              >
                {submitting ? 'Updating Password…' : 'Reset Password'}
              </Button>
            </form>

            <div className="pt-2 border-t border-slate-100 text-center">
              <Link
                to={loginPath}
                className="inline-flex items-center gap-1 text-xs font-semibold text-slate-500 hover:text-slate-900"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                Back to Sign In
              </Link>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
