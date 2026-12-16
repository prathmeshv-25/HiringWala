import { useState } from 'react';
import { Link, useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { Sparkles, Mail, Lock, ArrowRight, AlertCircle, Eye, EyeOff, CheckCircle2, User, Building2, ShieldCheck, Zap } from 'lucide-react';
import Button from '../components/ui/Button';
import Input from '../components/ui/Input';

function friendlyError(code, message) {
  if (code === 'ERR_BACKEND_OFFLINE') {
    return 'Cannot connect to backend server (http://localhost:5000). Please ensure FastAPI backend is running.';
  }
  return message || 'Sign-in failed. Please check your credentials and try again.';
}

export default function CandidateLogin() {
  const navigate  = useNavigate();
  const location  = useLocation();
  const { login } = useAuth();

  const [email,        setEmail]        = useState('');
  const [password,     setPassword]     = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error,        setError]        = useState('');
  const [loading,      setLoading]      = useState(false);

  // Redirect back to where the user was trying to go, or default dashboard
  const from = location.state?.from?.pathname || '/candidate/dashboard';

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');

    if (!email || !password) {
      setError('Please fill in both email and password.');
      return;
    }

    setLoading(true);
    try {
      const user = await login(email.trim(), password);
      const isHr = user?.role === 'hr' || user?.role === 'recruiter';
      navigate(isHr ? '/hr/dashboard' : from, { replace: true });
    } catch (err) {
      setError(friendlyError(err.code, err.message));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col lg:flex-row font-sans text-slate-800">
      {/* ── LEFT PANEL: Unstop / LinkedIn Style Hero Branding (Hidden on mobile) ── */}
      <div className="hidden lg:flex lg:w-5/12 bg-gradient-to-br from-primary-950 via-slate-900 to-indigo-950 text-white p-12 flex-col justify-between relative overflow-hidden">
        {/* Background glow effects */}
        <div className="absolute top-0 right-0 w-96 h-96 bg-primary-600/20 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 left-0 w-80 h-80 bg-teal-500/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute inset-0 bg-[linear-gradient(to_right,#ffffff08_1px,transparent_1px),linear-gradient(to_bottom,#ffffff08_1px,transparent_1px)] bg-[size:24px_24px] pointer-events-none" />

        <div className="relative z-10">
          <Link to="/" className="inline-flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-gradient-to-tr from-primary-500 to-indigo-500 flex items-center justify-center text-white shadow-lg shadow-primary-500/30">
              <Sparkles className="h-5 w-5" />
            </div>
            <span className="font-extrabold text-2xl tracking-tight text-white">HiringWala</span>
          </Link>

          <div className="inline-flex items-center gap-2 mt-4 px-3 py-1 rounded-full bg-white/10 backdrop-blur-md border border-white/10 text-xs font-medium text-primary-200">
            <User className="w-3.5 h-3.5" /> Candidate Portal
          </div>
        </div>

        <div className="relative z-10 space-y-6 my-auto max-w-md">
          <h1 className="text-3xl xl:text-4xl font-extrabold leading-tight tracking-tight text-white">
            Land your dream role with <span className="text-transparent bg-clip-text bg-gradient-to-r from-primary-400 to-teal-300">AI-Powered</span> matching.
          </h1>
          <p className="text-slate-300 text-sm leading-relaxed">
            Upload your resume once, let our semantic AI rank your skills, and get shortlisted by top tech recruiters instantly.
          </p>

          <div className="space-y-3.5 pt-2">
            {[
              { text: 'AI Semantic Resume Match Scoring', icon: Zap },
              { text: 'Verified Skill & Domain Badges', icon: ShieldCheck },
              { text: 'Direct Recruiter Shortlisting & Invites', icon: CheckCircle2 },
            ].map((item, idx) => (
              <div key={idx} className="flex items-center gap-3 text-sm text-slate-200">
                <div className="w-6 h-6 rounded-lg bg-primary-500/20 text-primary-400 flex items-center justify-center shrink-0 border border-primary-500/30">
                  <item.icon className="w-3.5 h-3.5" />
                </div>
                <span>{item.text}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="relative z-10 pt-6 border-t border-white/10 flex items-center justify-between text-xs text-slate-400">
          <span>© 2026 HiringWala Inc.</span>
          <span className="hover:text-slate-200 cursor-pointer">Privacy & Terms</span>
        </div>
      </div>

      {/* ── RIGHT PANEL: Clean White Form Container ── */}
      <div className="flex-1 flex flex-col justify-center items-center p-6 sm:p-12 lg:p-16 bg-white min-h-screen lg:min-h-0">
        <div className="w-full max-w-md space-y-7">
          
          {/* Mobile Header Logo */}
          <div className="lg:hidden text-center mb-4">
            <Link to="/" className="inline-flex items-center gap-2.5">
              <div className="w-10 h-10 rounded-xl bg-primary-600 flex items-center justify-center text-white shadow-md">
                <Sparkles className="h-5 w-5" />
              </div>
              <span className="font-extrabold text-2xl text-slate-900 tracking-tight">HiringWala</span>
            </Link>
          </div>

          {/* Candidate vs HR Toggle Tabs */}
          <div className="bg-slate-100 p-1 rounded-xl flex text-xs font-semibold text-slate-600">
            <button
              type="button"
              className="flex-1 py-2 rounded-lg bg-white text-primary-600 shadow-sm flex items-center justify-center gap-1.5 transition-all"
            >
              <User className="w-3.5 h-3.5" />
              Candidate Login
            </button>
            <Link
              to="/hr/login"
              className="flex-1 py-2 rounded-lg text-slate-500 hover:text-slate-900 flex items-center justify-center gap-1.5 transition-all"
            >
              <Building2 className="w-3.5 h-3.5" />
              Recruiter / HR Login
            </Link>
          </div>

          {/* Title & Subtitle */}
          <div>
            <h2 className="text-2xl sm:text-3xl font-bold text-slate-900 tracking-tight">Candidate Sign In</h2>
            <p className="text-sm text-slate-500 mt-1.5">Welcome back! Access your profile and job applications.</p>
          </div>

          {/* Form */}
          <form onSubmit={handleSubmit} className="space-y-4" noValidate>
            <div>
              <label htmlFor="candidate-email" className="block text-xs font-semibold text-slate-700 mb-1.5">
                Email Address
              </label>
              <Input
                id="candidate-email"
                icon={Mail}
                type="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                variant="light"
                autoComplete="email"
                required
              />
            </div>

            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label htmlFor="candidate-password" className="block text-xs font-semibold text-slate-700">
                  Password
                </label>
                <a href="#forgot" onClick={(e) => e.preventDefault()} className="text-xs font-semibold text-primary-600 hover:underline">
                  Forgot password?
                </a>
              </div>
              <Input
                id="candidate-password"
                icon={Lock}
                rightIcon={showPassword ? EyeOff : Eye}
                onRightIconClick={() => setShowPassword(!showPassword)}
                type={showPassword ? 'text' : 'password'}
                placeholder="Enter password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                variant="light"
                autoComplete="current-password"
                required
              />
            </div>

            {/* Error banner */}
            {error && (
              <div className="flex items-start gap-2.5 bg-red-50 border border-red-200 rounded-xl p-3.5 animate-fade-in">
                <AlertCircle className="h-4 w-4 text-red-600 mt-0.5 shrink-0" />
                <p className="text-xs text-red-700 font-medium">{error}</p>
              </div>
            )}

            <Button
              id="candidate-sign-in-btn"
              type="submit"
              variant="primary"
              className="w-full justify-center bg-primary-600 hover:bg-primary-700 text-white font-semibold py-3 rounded-xl shadow-md shadow-primary-600/20 transition-all cursor-pointer mt-2"
              disabled={loading}
            >
              {loading ? (
                <span className="flex items-center gap-2">
                  <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                  Signing in…
                </span>
              ) : (
                <>
                  Sign In to Candidate Portal
                  <ArrowRight className="h-4 w-4 ml-2" />
                </>
              )}
            </Button>
          </form>

          {/* Bottom Switch Links */}
          <div className="pt-4 border-t border-slate-100 text-center text-xs text-slate-500 space-y-2">
            <p>
              Don't have a candidate account?{' '}
              <Link to="/candidate/signup" className="text-primary-600 font-bold hover:underline">
                Sign Up Now
              </Link>
            </p>
            <p className="text-slate-400">
              Are you an Employer?{' '}
              <Link to="/hr/login" className="text-slate-600 font-semibold hover:underline">
                Recruiter Portal →
              </Link>
            </p>
          </div>

        </div>
      </div>
    </div>
  );
}

