import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { Sparkles } from 'lucide-react';

/**
 * ProtectedRoute
 *
 * Wraps any route that requires authentication.
 *
 * Props:
 *   children    — the page to render when access is granted
 *   requiredRole — 'candidate' | 'hr' | null (null = any authenticated user)
 *   redirectTo   — where to send unauthenticated users (default: '/')
 */
export default function ProtectedRoute({
  children,
  requiredRole = null,
  redirectTo = '/',
}) {
  const { isAuthenticated, role, loading } = useAuth();
  const location = useLocation();

  // While Firebase resolves the initial auth session, show a full-screen loader.
  // This prevents a flash of the login page on hard refresh.
  if (loading) {
    return (
      <div className="min-h-screen bg-slate-900 flex flex-col items-center justify-center gap-4">
        <div className="relative">
          <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-primary-600 to-indigo-600 flex items-center justify-center text-white shadow-xl shadow-primary-500/30">
            <Sparkles className="h-7 w-7" />
          </div>
          <span className="absolute -bottom-1 -right-1 w-5 h-5 border-2 border-slate-900 rounded-full border-t-primary-400 border-r-primary-400 animate-spin block" />
        </div>
        <p className="text-slate-400 text-sm font-medium animate-pulse-soft">
          HiringWala is loading…
        </p>
      </div>
    );
  }

  // Not logged in → redirect to the chosen page, preserving intended destination
  if (!isAuthenticated) {
    return <Navigate to={redirectTo} state={{ from: location }} replace />;
  }

  // Wrong role → send them to their own portal
  if (requiredRole) {
    const isHrUser = role === 'hr' || role === 'recruiter';
    const reqIsHr = requiredRole === 'hr' || requiredRole === 'recruiter';
    if (isHrUser !== reqIsHr) {
      const fallback = isHrUser ? '/hr/dashboard' : '/candidate/dashboard';
      return <Navigate to={fallback} replace />;
    }
  }

  return children;
}
