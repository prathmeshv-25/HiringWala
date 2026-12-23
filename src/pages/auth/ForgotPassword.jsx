import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertCircle,
  ArrowLeft,
  Building2,
  CheckCircle2,
  Mail,
  Send,
  ShieldCheck,
  Sparkles,
  User,
} from 'lucide-react';
import { apiFetch } from '../../config/api';
import { isValidEmailAddress } from '../../utils/passwordValidation';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';

export default function ForgotPassword({ portal = 'candidate' }) {
  const isHr = portal === 'hr';
  const loginPath = isHr ? '/hr/login' : '/candidate/login';
  const altPath = isHr ? '/candidate/forgot-password' : '/hr/forgot-password';

  const [email, setEmail] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');

    const cleanedEmail = email.trim();
    if (!cleanedEmail) {
      setError('Please enter your registered email address.');
      return;
    }
    if (!isValidEmailAddress(cleanedEmail)) {
      setError('Please enter a valid email address.');
      return;
    }

    setSubmitting(true);
    try {
      await apiFetch('/api/auth/forgot-password', {
        method: 'POST',
        body: JSON.stringify({
          email: cleanedEmail,
          portal: isHr ? 'hr' : 'candidate',
        }),
      });
      setSubmitted(true);
    } catch (err) {
      setError(err.message || 'Unable to process your request right now. Please try again shortly.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col lg:flex-row font-sans text-slate-800">
      {/* Left Portal Branding Panel */}
      <div
        className={`hidden lg:flex lg:w-5/12 text-white p-12 flex-col justify-between relative overflow-hidden ${
          isHr
            ? 'bg-gradient-to-br from-teal-950 via-slate-900 to-indigo-950'
            : 'bg-gradient-to-br from-primary-950 via-slate-900 to-indigo-950'
        }`}
      >
        <div className="relative z-10">
          <Link to="/" className="inline-flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-gradient-to-tr from-primary-500 to-teal-400 flex items-center justify-center text-white shadow-lg">
              <Sparkles className="h-5 w-5" />
            </div>
            <span className="font-extrabold text-2xl tracking-tight text-white">HiringWala</span>
          </Link>

          <div className="inline-flex items-center gap-2 mt-4 px-3 py-1 rounded-full bg-white/10 border border-white/15 text-xs font-medium text-slate-100">
            {isHr ? <Building2 className="w-3.5 h-3.5" /> : <User className="w-3.5 h-3.5" />}
            {isHr ? 'Employer & HR Account Recovery' : 'Candidate Account Recovery'}
          </div>
        </div>

        <div className="relative z-10 space-y-4 my-auto max-w-md">
          <h1 className="text-3xl font-extrabold leading-tight tracking-tight text-white">
            Secure single-use password recovery.
          </h1>
          <p className="text-slate-300 text-sm leading-relaxed">
            For your protection, password reset links are time-limited, single-use, and revoke active sessions once completed.
          </p>
          <div className="flex items-center gap-2.5 text-xs text-slate-300 pt-2">
            <ShieldCheck className="h-4 w-4 text-teal-400 shrink-0" />
            <span>Zero account enumeration protection enabled</span>
          </div>
        </div>

        <div className="relative z-10 pt-6 border-t border-white/10 text-xs text-slate-400">
          © 2026 HiringWala Inc.
        </div>
      </div>

      {/* Right Recovery Form */}
      <div className="flex-1 flex flex-col justify-center items-center p-6 sm:p-12 lg:p-16 bg-white min-h-screen lg:min-h-0">
        <div className="w-full max-w-md space-y-6">
          <Link
            to={loginPath}
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-slate-900 transition-colors"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to {isHr ? 'Recruiter Sign In' : 'Candidate Sign In'}
          </Link>

          <div>
            <h2 className="text-2xl sm:text-3xl font-bold text-slate-900 tracking-tight">
              Forgot Password
            </h2>
            <p className="text-sm text-slate-500 mt-1.5">
              Enter your {isHr ? 'work email address' : 'account email address'} to receive password recovery instructions.
            </p>
          </div>

          {submitted ? (
            <div
              role="status"
              className="p-5 rounded-2xl bg-emerald-50 border border-emerald-200 space-y-3"
            >
              <div className="flex items-start gap-3">
                <CheckCircle2 className="h-5 w-5 text-emerald-600 shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <h3 className="text-sm font-bold text-emerald-950">Check Your Inbox</h3>
                  <p className="text-xs text-emerald-800 leading-relaxed">
                    If an active {isHr ? 'recruiter' : 'candidate'} account matches <strong>{email.trim()}</strong>, password reset instructions have been sent.
                  </p>
                  <p className="text-[11px] text-emerald-700 leading-relaxed pt-1">
                    Reset links expire after 30 minutes and can only be used once.
                  </p>
                </div>
              </div>
              <div className="pt-2 flex flex-wrap gap-2">
                <Link to={loginPath} className="w-full sm:w-auto">
                  <Button variant="primary" size="sm" className="w-full">
                    Return to Sign In
                  </Button>
                </Link>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setSubmitted(false);
                    setError('');
                  }}
                >
                  Try Another Email
                </Button>
              </div>
            </div>
          ) : (
            <form onSubmit={handleSubmit} className="space-y-4" noValidate>
              <div>
                <label htmlFor="forgot-email" className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Email Address
                </label>
                <Input
                  id="forgot-email"
                  icon={Mail}
                  type="email"
                  placeholder={isHr ? 'you@company.com' : 'you@example.com'}
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  autoComplete="email"
                  required
                />
              </div>

              {error && (
                <div role="alert" className="flex items-start gap-2.5 bg-red-50 border border-red-200 rounded-xl p-3.5">
                  <AlertCircle className="h-4 w-4 text-red-600 mt-0.5 shrink-0" />
                  <p className="text-xs text-red-700 font-medium">{error}</p>
                </div>
              )}

              <Button
                type="submit"
                variant="primary"
                loading={submitting}
                disabled={submitting}
                icon={Send}
                className={`w-full justify-center py-3 rounded-xl font-semibold ${
                  isHr ? 'bg-teal-600 hover:bg-teal-700' : ''
                }`}
              >
                {submitting ? 'Sending Instructions…' : 'Send Reset Instructions'}
              </Button>
            </form>
          )}

          <div className="pt-4 border-t border-slate-100 text-center text-xs text-slate-500">
            Need the other portal?{' '}
            <Link to={altPath} className="font-semibold text-primary-600 hover:underline">
              {isHr ? 'Candidate Password Recovery' : 'Recruiter Password Recovery'}
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
