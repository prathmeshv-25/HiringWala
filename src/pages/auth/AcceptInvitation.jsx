import { useState, useEffect } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { apiFetch } from '../../config/api';
import {
  Building2,
  Sparkles,
  ShieldCheck,
  CheckCircle2,
  AlertCircle,
  Clock,
  ArrowRight,
  UserCheck,
  RefreshCw,
  Lock,
  UserPlus
} from 'lucide-react';
import Card from '../../components/ui/Card';
import Button from '../../components/ui/Button';
import Badge from '../../components/ui/Badge';
import Input from '../../components/ui/Input';

export default function AcceptInvitation() {
  const { token } = useParams();
  const navigate = useNavigate();
  const { isAuthenticated, user, registerHR, refreshProfile } = useAuth();

  const [loading, setLoading] = useState(true);
  const [invitation, setInvitation] = useState(null);
  const [error, setError] = useState('');
  const [accepting, setAccepting] = useState(false);
  const [acceptSuccess, setAcceptSuccess] = useState(false);

  // New account form state if unauthenticated
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [signingUp, setSigningUp] = useState(false);

  useEffect(() => {
    async function fetchInvitation() {
      if (!token) {
        setError('Missing invitation token.');
        setLoading(false);
        return;
      }
      try {
        const data = await apiFetch(`/api/invitations/${token.trim()}`);
        setInvitation(data);
        if (!data.valid) {
          setError(data.detail || 'This invitation is no longer active.');
        }
      } catch (err) {
        setError(err.message || 'Failed to inspect invitation.');
      } finally {
        setLoading(false);
      }
    }
    fetchInvitation();
  }, [token]);

  // Authenticated direct acceptance
  const handleAcceptLoggedIn = async () => {
    setAccepting(true);
    setError('');
    try {
      const res = await apiFetch(`/api/invitations/${token.trim()}/accept`, {
        method: 'POST',
      });
      if (res?.token) {
        localStorage.setItem('token', res.token);
      }
      if (res?.organization?.id) {
        localStorage.setItem('active_org_id', res.organization.id);
      }
      setAcceptSuccess(true);
      await refreshProfile();
      setTimeout(() => {
        navigate('/hr/dashboard');
      }, 1500);
    } catch (err) {
      setError(err.message || 'Failed to accept invitation.');
    } finally {
      setAccepting(false);
    }
  };

  // Unauthenticated sign-up + accept
  const handleSignUpAndAccept = async (e) => {
    e.preventDefault();
    if (!fullName || !password) {
      setError('Please provide your full name and a secure password.');
      return;
    }
    setSigningUp(true);
    setError('');
    try {
      await registerHR({
        name: fullName,
        email: invitation.email,
        password,
        inviteToken: token.trim(),
      });
      setAcceptSuccess(true);
      setTimeout(() => {
        navigate('/hr/dashboard');
      }, 1500);
    } catch (err) {
      setError(err.message || 'Failed to register and accept invitation.');
    } finally {
      setSigningUp(false);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-slate-900 flex items-center justify-center p-4">
        <div className="flex items-center gap-3 text-slate-300 text-sm">
          <RefreshCw className="h-5 w-5 animate-spin text-primary-400" />
          <span>Verifying recruitment workspace invitation…</span>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-950 via-slate-900 to-indigo-950 flex flex-col justify-center items-center p-4 sm:p-6 text-white">
      {/* Brand Header */}
      <div className="text-center mb-8 space-y-2">
        <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-teal-500/10 border border-teal-500/20 text-teal-300 text-xs font-semibold tracking-wide uppercase">
          <Sparkles className="h-3.5 w-3.5 text-teal-400" />
          <span>HiringWala Organization Invitation</span>
        </div>
        <h1 className="text-3xl font-black tracking-tight text-white sm:text-4xl">
          Join Recruitment Team
        </h1>
        <p className="text-xs text-slate-400 max-w-md mx-auto">
          You have been extended an official invitation to collaborate on recruitment workflows and candidate evaluation.
        </p>
      </div>

      <div className="w-full max-w-lg">
        {/* Error State */}
        {(!invitation?.valid || error) && !acceptSuccess && (
          <Card variant="dark" padding="lg" className="bg-slate-900/90 border-rose-500/30 text-slate-200 shadow-2xl backdrop-blur-md space-y-5">
            <div className="flex items-start gap-4">
              <div className="p-3 bg-rose-500/10 text-rose-400 rounded-2xl border border-rose-500/20 shrink-0">
                <AlertCircle className="h-6 w-6" />
              </div>
              <div className="space-y-1">
                <h3 className="text-sm font-bold text-white">Invitation Inactive or Expired</h3>
                <p className="text-xs text-rose-300/90 leading-relaxed">
                  {error || invitation?.detail || 'This invitation link has either expired, been revoked, or already consumed.'}
                </p>
              </div>
            </div>

            <div className="pt-2 border-t border-slate-800 flex items-center justify-between">
              <Link
                to="/"
                className="text-xs font-semibold text-slate-400 hover:text-white transition-colors"
              >
                Return to Home
              </Link>
              <Link
                to="/hr/login"
                className="text-xs font-semibold text-primary-400 hover:text-primary-300 transition-colors"
              >
                Go to HR Login →
              </Link>
            </div>
          </Card>
        )}

        {/* Success State */}
        {acceptSuccess && (
          <Card variant="dark" padding="lg" className="bg-slate-900/90 border-emerald-500/30 text-white shadow-2xl backdrop-blur-md text-center space-y-4 animate-in fade-in">
            <div className="w-14 h-14 bg-emerald-500/20 text-emerald-400 rounded-2xl flex items-center justify-center mx-auto border border-emerald-500/30 shadow-lg shadow-emerald-500/10">
              <CheckCircle2 className="h-8 w-8" />
            </div>
            <div className="space-y-1">
              <h3 className="text-lg font-bold text-white">Welcome Aboard!</h3>
              <p className="text-xs text-slate-300">
                You are now an active team member of <strong className="text-white">{invitation?.organization?.name}</strong>. Redirecting to workspace…
              </p>
            </div>
            <div className="flex items-center justify-center gap-2 text-xs text-teal-400 pt-2 font-medium">
              <RefreshCw className="h-4 w-4 animate-spin" />
              <span>Launching Recruiter Portal…</span>
            </div>
          </Card>
        )}

        {/* Active Valid Invitation */}
        {invitation?.valid && !acceptSuccess && (
          <Card variant="dark" padding="lg" className="bg-slate-900/90 border-slate-700/80 shadow-2xl backdrop-blur-md space-y-6">
            {/* Organization Info Card */}
            <div className="flex items-center gap-4 p-4 rounded-2xl bg-gradient-to-r from-slate-800/80 to-indigo-950/40 border border-slate-700/60">
              <div className="w-12 h-12 rounded-xl bg-teal-500/20 border border-teal-500/30 text-teal-300 flex items-center justify-center shrink-0">
                <Building2 className="h-6 w-6" />
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <h2 className="text-base font-bold text-white truncate">
                    {invitation.organization?.name}
                  </h2>
                  <Badge variant="teal" size="sm" className="capitalize text-[10px]">
                    {invitation.role?.replace('_', ' ')}
                  </Badge>
                </div>
                <p className="text-xs text-slate-400 mt-0.5">
                  Invited by <span className="text-slate-200 font-medium">{invitation.inviter?.name || 'Administrator'}</span>
                </p>
              </div>
            </div>

            {/* Invitation Details Overview */}
            <div className="space-y-2 text-xs bg-slate-800/50 p-4 rounded-xl border border-slate-800">
              <div className="flex items-center justify-between text-slate-400">
                <span>Authorized Recipient:</span>
                <span className="font-mono text-slate-200">{invitation.email}</span>
              </div>
              <div className="flex items-center justify-between text-slate-400">
                <span>Assigned Workspace Role:</span>
                <span className="font-bold text-teal-300 capitalize">{invitation.role?.replace('_', ' ')}</span>
              </div>
              <div className="flex items-center justify-between text-slate-400">
                <span>Single-Use Security:</span>
                <span className="flex items-center gap-1 text-emerald-400 font-medium">
                  <ShieldCheck className="h-3.5 w-3.5" /> Enforced
                </span>
              </div>
            </div>

            {/* Action depending on user authentication status */}
            {isAuthenticated ? (
              <div className="space-y-4">
                <div className="p-3 bg-indigo-950/60 border border-indigo-800/50 rounded-xl text-xs text-indigo-200 flex items-center gap-2.5">
                  <UserCheck className="h-4 w-4 text-indigo-400 shrink-0" />
                  <span>
                    Logged in as <strong>{user?.email}</strong>. Accepting will bind this company to your account.
                  </span>
                </div>

                <Button
                  variant="primary"
                  size="lg"
                  className="w-full shadow-lg shadow-primary-500/20 font-bold"
                  icon={accepting ? RefreshCw : ArrowRight}
                  onClick={handleAcceptLoggedIn}
                  disabled={accepting}
                >
                  {accepting ? 'Joining Organization…' : `Accept & Join ${invitation.organization?.name}`}
                </Button>
              </div>
            ) : (
              <form onSubmit={handleSignUpAndAccept} className="space-y-4">
                <div className="border-t border-slate-800 pt-4">
                  <h4 className="text-xs font-bold text-slate-200 uppercase tracking-wider mb-3">
                    Create Your Account to Join
                  </h4>
                  <div className="space-y-3">
                    <Input
                  variant="dark"
                      label="Full Name"
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      placeholder="e.g. Alex Mercer"
                      required
                    />
                    <Input
                  variant="dark"
                      label="Account Password"
                      type="password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Min 8 chars, 1 uppercase, 1 digit, 1 special char"
                      required
                    />
                  </div>
                </div>

                <Button
                  type="submit"
                  variant="primary"
                  size="lg"
                  className="w-full shadow-lg shadow-primary-500/20 font-bold"
                  icon={signingUp ? RefreshCw : UserPlus}
                  disabled={signingUp}
                >
                  {signingUp ? 'Creating Account & Joining…' : `Create Account & Join`}
                </Button>

                <p className="text-center text-xs text-slate-400 pt-2">
                  Already have an account?{' '}
                  <Link to={`/hr/login`} className="text-primary-400 hover:text-primary-300 font-semibold underline">
                    Log in first
                  </Link>
                </p>
              </form>
            )}
          </Card>
        )}
      </div>
    </div>
  );
}
