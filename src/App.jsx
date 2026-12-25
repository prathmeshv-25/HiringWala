import { Routes, Route, Navigate } from 'react-router-dom';
import { useAuth } from './context/AuthContext';

// Auth guard
import ProtectedRoute from './components/auth/ProtectedRoute';

// Layouts
import HRLayout        from './components/layout/HRLayout';
import CandidateLayout from './components/layout/CandidateLayout';

// Landing & Auth
import LandingPage      from './pages/LandingPage';
import CandidateLogin   from './pages/CandidateLogin';
import HRLogin          from './pages/HRLogin';
import CandidateSignup  from './pages/CandidateSignup';
import HRSignup         from './pages/HRSignup';
import AcceptInvitation from './pages/auth/AcceptInvitation';
import ForgotPassword   from './pages/auth/ForgotPassword';
import ResetPassword    from './pages/auth/ResetPassword';

// Candidate Pages
import CandidateDashboard    from './pages/candidate/CandidateDashboard';
import CandidateJobs         from './pages/candidate/CandidateJobs';
import CandidateJobDetail    from './pages/candidate/CandidateJobDetail';
import CandidateApplyJob     from './pages/candidate/CandidateApplyJob';
import CandidateApplications from './pages/candidate/CandidateApplications';
import CandidateInterviews   from './pages/candidate/CandidateInterviews';
import CandidateOffers       from './pages/candidate/CandidateOffers';
import CandidateProfile      from './pages/candidate/CandidateProfile';
import CandidateSettings     from './pages/candidate/CandidateSettings';

// HR Pages
import HRDashboard   from './pages/hr/HRDashboard';
import HRJobs        from './pages/hr/HRJobs';
import HRCreateJob   from './pages/hr/HRCreateJob';
import HRCandidates  from './pages/hr/HRCandidates';
import HRRankings    from './pages/hr/HRRankings';
import HRInterviews  from './pages/hr/HRInterviews';
import HROffers      from './pages/hr/HROffers';
import HRProfile     from './pages/hr/HRProfile';
import HRSettings    from './pages/hr/HRSettings';
import HRCandidateDetail from './pages/hr/HRCandidateDetail';

// Simple placeholder component for future phase pages
const PlaceholderPage = ({ title }) => (
  <div className="p-8 text-center bg-white rounded-2xl border border-slate-200 shadow-xs max-w-xl mx-auto my-12 space-y-4">
    <div className="w-12 h-12 rounded-2xl bg-primary-50 text-primary-600 flex items-center justify-center font-bold mx-auto">
      ✨
    </div>
    <h2 className="text-xl font-bold text-slate-900">{title} Workspace</h2>
    <p className="text-xs text-slate-500">
      This module will be fully populated in upcoming implementation phases. Use sidebar or header tabs to navigate active features.
    </p>
  </div>
);

/**
 * PublicOnlyRoute — redirect already-logged-in users away from auth pages.
 * A logged-in candidate visiting /candidate/login is sent to their dashboard.
 */
function PublicOnlyRoute({ children }) {
  const { isAuthenticated, role, loading } = useAuth();
  if (loading) return null;
  if (isAuthenticated) {
    const isHr = role === 'hr' || role === 'recruiter';
    return <Navigate to={isHr ? '/hr/dashboard' : '/candidate/dashboard'} replace />;
  }
  return children;
}

export default function App() {
  return (
    <Routes>
      {/* ── Public ── */}
      <Route path="/" element={<LandingPage />} />

      {/* Auth pages — redirect away if already logged in */}
      <Route path="/candidate/login"           element={<PublicOnlyRoute><CandidateLogin /></PublicOnlyRoute>} />
      <Route path="/hr/login"                  element={<PublicOnlyRoute><HRLogin /></PublicOnlyRoute>} />
      <Route path="/candidate/signup"          element={<PublicOnlyRoute><CandidateSignup /></PublicOnlyRoute>} />
      <Route path="/hr/signup"                 element={<PublicOnlyRoute><HRSignup /></PublicOnlyRoute>} />
      <Route path="/candidate/forgot-password" element={<PublicOnlyRoute><ForgotPassword portal="candidate" /></PublicOnlyRoute>} />
      <Route path="/hr/forgot-password"        element={<PublicOnlyRoute><ForgotPassword portal="hr" /></PublicOnlyRoute>} />
      <Route path="/candidate/reset-password"  element={<ResetPassword portal="candidate" />} />
      <Route path="/hr/reset-password"         element={<ResetPassword portal="hr" />} />
      <Route path="/reset-password"            element={<ResetPassword />} />
      <Route path="/invite/:token"             element={<AcceptInvitation />} />

      {/* ── Candidate Portal (role = 'candidate' required) ── */}
      <Route
        path="/candidate"
        element={
          <ProtectedRoute requiredRole="candidate" redirectTo="/candidate/login">
            <CandidateLayout />
          </ProtectedRoute>
        }
      >
        <Route index element={<Navigate to="/candidate/dashboard" replace />} />
        <Route path="dashboard"    element={<CandidateDashboard />} />
        <Route path="jobs"         element={<CandidateJobs />} />
        <Route path="jobs/:id"     element={<CandidateJobDetail />} />
        <Route path="apply/:jobId" element={<CandidateApplyJob />} />
        <Route path="applications" element={<CandidateApplications />} />
        <Route path="interviews"   element={<CandidateInterviews />} />
        <Route path="offers"       element={<CandidateOffers />} />
        <Route path="profile"      element={<CandidateProfile />} />
        <Route path="settings"     element={<CandidateSettings />} />
      </Route>

      {/* ── Recruiter / HR Portal (role = 'hr' required) ── */}
      <Route
        path="/hr"
        element={
          <ProtectedRoute requiredRole="hr" redirectTo="/hr/login">
            <HRLayout />
          </ProtectedRoute>
        }
      >
        <Route index element={<Navigate to="/hr/dashboard" replace />} />
        <Route path="dashboard"        element={<HRDashboard />} />

        <Route path="jobs"             element={<HRJobs />} />
        <Route path="jobs/create"      element={<HRCreateJob />} />
        <Route path="jobs/edit/:id"    element={<HRCreateJob />} />
        <Route path="jobs/:id"         element={<HRCreateJob />} />
        <Route path="candidates"       element={<HRCandidates />} />
        <Route path="candidates/:id"   element={<HRCandidateDetail />} />
        <Route path="resume-processing" element={<Navigate to="/hr/candidates" replace />} />
        <Route path="ai-matching"      element={<Navigate to="/hr/rankings" replace />} />
        <Route path="rankings"         element={<HRRankings />} />
        <Route path="interviews"       element={<HRInterviews />} />
        <Route path="offers"           element={<HROffers />} />
        <Route path="analytics"        element={<Navigate to="/hr/dashboard" replace />} />
        <Route path="settings"         element={<HRSettings />} />
        <Route path="profile"          element={<HRProfile />} />
      </Route>

      {/* Fallback */}
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
