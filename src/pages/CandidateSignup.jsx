import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { Sparkles, Mail, Lock, User, GraduationCap, Phone, ArrowRight, AlertCircle, CheckCircle2, ShieldCheck, Zap, Building2, Eye, EyeOff } from 'lucide-react';
import Button from '../components/ui/Button';
import Input from '../components/ui/Input';

function friendlyError(code, message) {
  if (code === 'ERR_BACKEND_OFFLINE') {
    return 'Cannot connect to backend server (http://localhost:5000). Please ensure FastAPI backend is running.';
  }
  return message || 'Registration failed. Please check your details and try again.';
}

export default function CandidateSignup() {
  const navigate             = useNavigate();
  const { registerCandidate } = useAuth();

  const [formData, setFormData] = useState({
    name:     '',
    email:    '',
    phone:    '',
    college:  '',
    password: '',
    confirmPassword: '',
  });
  const [showPassword, setShowPassword] = useState(false);
  const [error,        setError]        = useState('');
  const [loading,      setLoading]      = useState(false);
  const [success,      setSuccess]      = useState(false);

  const set = (field) => (e) => setFormData((prev) => ({ ...prev, [field]: e.target.value }));

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');

    // Validation
    if (!formData.name.trim())  return setError('Full name is required.');
    if (!formData.email.trim()) return setError('Email is required.');
    if (formData.password.length < 8) return setError('Password must be at least 8 characters (including 1 uppercase, 1 digit, and 1 special symbol, e.g. Password@123).');
    if (formData.password !== formData.confirmPassword) return setError('Passwords do not match.');

    setLoading(true);
    try {
      await registerCandidate({
        name:    formData.name.trim(),
        email:   formData.email.trim(),
        phone:   formData.phone.trim() || null,
        college: formData.college.trim() || null,
        password: formData.password,
      });
      setSuccess(true);
      setTimeout(() => navigate('/candidate/dashboard'), 1200);
    } catch (err) {
      setError(friendlyError(err.code, err.message));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col lg:flex-row font-sans text-slate-800">
      {/* ── LEFT PANEL: Hero Branding ── */}
      <div className="hidden lg:flex lg:w-5/12 bg-gradient-to-br from-primary-950 via-slate-900 to-indigo-950 text-white p-12 flex-col justify-between relative overflow-hidden">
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
            <User className="w-3.5 h-3.5" /> Candidate Registration
          </div>
        </div>

        <div className="relative z-10 space-y-6 my-auto max-w-md">
          <h1 className="text-3xl xl:text-4xl font-extrabold leading-tight tracking-tight text-white">
            Build your professional candidate profile today.
          </h1>
          <p className="text-slate-300 text-sm leading-relaxed">
            Create an account in less than a minute. Let AI evaluate your resume and showcase your talent to top recruiters.
          </p>

          <div className="space-y-3.5 pt-2">
            {[
              { text: '1-Click Smart Resume Parser', icon: Zap },
              { text: 'Real-time AI Match Ranking', icon: ShieldCheck },
              { text: 'Direct Recruiter Visibility', icon: CheckCircle2 },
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
          <span className="hover:text-slate-200 cursor-pointer">Terms & Privacy</span>
        </div>
      </div>

      {/* ── RIGHT PANEL: Form Container ── */}
      <div className="flex-1 flex flex-col justify-center items-center p-6 sm:p-12 lg:p-16 bg-white min-h-screen lg:min-h-0">
        <div className="w-full max-w-md space-y-6">
          
          {/* Mobile Header Logo */}
          <div className="lg:hidden text-center mb-2">
            <Link to="/" className="inline-flex items-center gap-2.5">
              <div className="w-10 h-10 rounded-xl bg-primary-600 flex items-center justify-center text-white shadow-md">
                <Sparkles className="h-5 w-5" />
              </div>
              <span className="font-extrabold text-2xl text-slate-900 tracking-tight">HiringWala</span>
            </Link>
          </div>

          {/* Toggle Tab */}
          <div className="bg-slate-100 p-1 rounded-xl flex text-xs font-semibold text-slate-600">
            <button
              type="button"
              className="flex-1 py-2 rounded-lg bg-white text-primary-600 shadow-sm flex items-center justify-center gap-1.5 transition-all"
            >
              <User className="w-3.5 h-3.5" />
              Candidate Signup
            </button>
            <Link
              to="/hr/signup"
              className="flex-1 py-2 rounded-lg text-slate-500 hover:text-slate-900 flex items-center justify-center gap-1.5 transition-all"
            >
              <Building2 className="w-3.5 h-3.5" />
              Recruiter / HR Signup
            </Link>
          </div>

          {/* Title */}
          <div>
            <h2 className="text-2xl sm:text-3xl font-bold text-slate-900 tracking-tight">Create Candidate Account</h2>
            <p className="text-sm text-slate-500 mt-1">Join HiringWala to discover & apply for top roles.</p>
          </div>

          {success ? (
            <div className="text-center py-8 space-y-4 bg-emerald-50 border border-emerald-200 rounded-2xl p-6 animate-scale-in">
              <div className="w-14 h-14 rounded-full bg-emerald-100 flex items-center justify-center mx-auto text-emerald-600">
                <CheckCircle2 className="h-8 w-8" />
              </div>
              <h3 className="text-slate-900 font-bold text-xl">Account Created Successfully!</h3>
              <p className="text-slate-600 text-sm">Redirecting to your dashboard…</p>
            </div>
          ) : (
            <form onSubmit={handleSubmit} className="space-y-3.5" noValidate>

              <div>
                <label htmlFor="c-name" className="block text-xs font-semibold text-slate-700 mb-1">Full Name *</label>
                <Input
                  id="c-name"
                  icon={User}
                  placeholder="e.g. Aarav Sharma"
                  value={formData.name}
                  onChange={set('name')}
                  variant="light"
                  autoComplete="name"
                  required
                />
              </div>

              <div>
                <label htmlFor="c-email" className="block text-xs font-semibold text-slate-700 mb-1">Email Address *</label>
                <Input
                  id="c-email"
                  icon={Mail}
                  type="email"
                  placeholder="aarav@example.com"
                  value={formData.email}
                  onChange={set('email')}
                  variant="light"
                  autoComplete="email"
                  required
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="c-phone" className="block text-xs font-semibold text-slate-700 mb-1">Phone Number</label>
                  <Input
                    id="c-phone"
                    icon={Phone}
                    placeholder="+91 98765 43210"
                    value={formData.phone}
                    onChange={set('phone')}
                    variant="light"
                    autoComplete="tel"
                  />
                </div>
                <div>
                  <label htmlFor="c-college" className="block text-xs font-semibold text-slate-700 mb-1">University / College</label>
                  <Input
                    id="c-college"
                    icon={GraduationCap}
                    placeholder="IIT Bombay"
                    value={formData.college}
                    onChange={set('college')}
                    variant="light"
                  />
                </div>
              </div>

              <div>
                <label htmlFor="c-password" className="block text-xs font-semibold text-slate-700 mb-1">Password * (min. 8 chars, upper, number & symbol)</label>
                <Input
                  id="c-password"
                  icon={Lock}
                  rightIcon={showPassword ? EyeOff : Eye}
                  rightIconLabel={showPassword ? 'Hide password' : 'Show password'}
                  onRightIconClick={() => setShowPassword(!showPassword)}
                  type={showPassword ? 'text' : 'password'}
                  placeholder="••••••••"
                  value={formData.password}
                  onChange={set('password')}
                  variant="light"
                  autoComplete="new-password"
                  required
                />
              </div>

              <div>
                <label htmlFor="c-confirm" className="block text-xs font-semibold text-slate-700 mb-1">Confirm Password *</label>
                <Input
                  id="c-confirm"
                  icon={Lock}
                  type={showPassword ? 'text' : 'password'}
                  placeholder="••••••••"
                  value={formData.confirmPassword}
                  onChange={set('confirmPassword')}
                  variant="light"
                  autoComplete="new-password"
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
                id="candidate-register-btn"
                type="submit"
                variant="primary"
                className="w-full justify-center bg-primary-600 hover:bg-primary-700 text-white font-semibold py-3 rounded-xl shadow-md shadow-primary-600/20 transition-all cursor-pointer mt-2"
                disabled={loading}
              >
                {loading ? (
                  <span className="flex items-center gap-2">
                    <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    Creating account…
                  </span>
                ) : (
                  <>
                    Create Candidate Account
                    <ArrowRight className="h-4 w-4 ml-2" />
                  </>
                )}
              </Button>
            </form>
          )}

          <div className="pt-3 border-t border-slate-100 text-center text-xs text-slate-500">
            Already have an account?{' '}
            <Link to="/candidate/login" className="text-primary-600 font-bold hover:underline">
              Sign In here
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}

