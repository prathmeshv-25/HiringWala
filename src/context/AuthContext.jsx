import { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { apiFetch } from '../config/api';
import { applyAvatarUpdateToProfile } from '../utils/avatarSync';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [profile, setProfile] = useState(null);
  const [loading, setLoading] = useState(true);

  // ── Session Restoration (authoritative FastAPI JWT) ───────
  useEffect(() => {
    let isMounted = true;

    async function initAuth() {
      const savedToken = localStorage.getItem('token');
      if (savedToken) {
        try {
          const res = await apiFetch('/api/users/me');
          if (isMounted && res?.user) {
            setProfile(res.user);
            if (res.user.role) {
              localStorage.setItem('user_role', res.user.role);
            }
            if (res.user.organization_id) {
              localStorage.setItem('active_org_id', res.user.organization_id);
            }
            setLoading(false);
            return;
          }
        } catch (_) {
          // Token expired or invalid on backend
          localStorage.removeItem('token');
          localStorage.removeItem('refresh_token');
          localStorage.removeItem('user_role');
          localStorage.removeItem('active_org_id');
        }
      }

      if (isMounted) {
        setProfile(null);
        setLoading(false);
      }
    }

    initAuth();

    const handleAuthExpired = () => {
      if (isMounted) {
        setProfile(null);
        setLoading(false);
      }
    };
    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('hw:auth-expired', handleAuthExpired);
    }

    return () => {
      isMounted = false;
      if (typeof window !== 'undefined' && typeof window.removeEventListener === 'function') {
        window.removeEventListener('hw:auth-expired', handleAuthExpired);
      }
    };
  }, []);

  // ── Register Candidate ────────────────────────────────────
  const registerCandidate = useCallback(async ({ name, email, password, phone, college }) => {
    localStorage.setItem('user_role', 'candidate');

    const data = await apiFetch('/api/auth/register', {
      method: 'POST',
      body: JSON.stringify({
        name,
        email,
        password,
        phone,
        college,
        role: 'candidate',
      }),
    });

    if (data?.token) {
      localStorage.setItem('token', data.token);
    }
    if (data?.refresh_token) {
      localStorage.setItem('refresh_token', data.refresh_token);
    }
    if (data?.refresh_token) {
      localStorage.setItem('refresh_token', data.refresh_token);
    }
    if (data?.user) {
      setProfile(data.user);
      if (data.user.role) {
        localStorage.setItem('user_role', data.user.role);
      }
    }

    return data?.user;
  }, []);

  // ── Register HR / Recruiter / Invited Member ──────────────
  const registerHR = useCallback(async ({ name, email, password, companyName, companyEmail, jobTitle, inviteToken }) => {
    localStorage.setItem('user_role', 'hr');

    const data = await apiFetch('/api/auth/register', {
      method: 'POST',
      body: JSON.stringify({
        name,
        email,
        password,
        companyName,
        companyEmail,
        jobTitle,
        inviteToken,
        role: 'hr',
      }),
    });

    if (data?.token) {
      localStorage.setItem('token', data.token);
    }
    if (data?.refresh_token) {
      localStorage.setItem('refresh_token', data.refresh_token);
    }
    if (data?.refresh_token) {
      localStorage.setItem('refresh_token', data.refresh_token);
    }
    if (data?.user) {
      setProfile(data.user);
      if (data.user.role) {
        localStorage.setItem('user_role', data.user.role);
      }
      if (data.user.organization_id) {
        localStorage.setItem('active_org_id', data.user.organization_id);
      }
    }

    return data?.user;
  }, []);

  // ── Login ─────────────────────────────────────────────────
  const login = useCallback(async (email, password, intendedRole = null) => {
    const data = await apiFetch('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({
        email: email.trim(),
        password,
        intendedRole,
      }),
    });

    if (data?.token) {
      localStorage.setItem('token', data.token);
    }
    if (data?.refresh_token) {
      localStorage.setItem('refresh_token', data.refresh_token);
    }
    if (data?.refresh_token) {
      localStorage.setItem('refresh_token', data.refresh_token);
    }
    if (data?.user) {
      setProfile(data.user);
      if (data.user.role) {
        localStorage.setItem('user_role', data.user.role);
      }
      if (data.user.organization_id) {
        localStorage.setItem('active_org_id', data.user.organization_id);
      }
      return data.user;
    }

    return null;
  }, []);

  // ── Logout ────────────────────────────────────────────────
  const logout = useCallback(async () => {
    const refreshToken = localStorage.getItem('refresh_token');
    try {
      await apiFetch('/api/auth/logout', {
        method: 'POST',
        body: JSON.stringify({ refresh_token: refreshToken || undefined }),
      });
    } catch (_) {}
    localStorage.removeItem('token');
    localStorage.removeItem('refresh_token');
    localStorage.removeItem('user_role');
    localStorage.removeItem('active_org_id');
    setProfile(null);
  }, []);

  // ── Switch Active Organization Context ────────────────────
  const switchOrganization = useCallback(async (orgId) => {
    try {
      const res = await apiFetch('/api/recruiter/switch-organization', {
        method: 'POST',
        body: JSON.stringify({ organization_id: orgId }),
      });
      if (res?.token) {
        localStorage.setItem('token', res.token);
      }
      if (res?.organization?.id) {
        localStorage.setItem('active_org_id', res.organization.id);
      }
      if (res?.user) {
        setProfile(res.user);
      }
      return res;
    } catch (err) {
      localStorage.setItem('active_org_id', orgId);
      try {
        const refreshed = await apiFetch('/api/users/me');
        if (refreshed?.user) {
          setProfile(refreshed.user);
        }
      } catch (_) {}
      return null;
    }
  }, []);

  // ── Optimistic in-memory avatar sync (never persists signed URLs) ──
  const syncUserAvatar = useCallback((avatarData) => {
    setProfile((prev) => applyAvatarUpdateToProfile(prev, avatarData));
  }, []);

  // ── Refresh profile from backend ──────────────────────────
  const refreshProfile = useCallback(async () => {
    try {
      const data = await apiFetch('/api/users/me');
      if (data?.user) {
        setProfile(data.user);
        if (data.user.role) {
          localStorage.setItem('user_role', data.user.role);
        }
        if (data.user.organization_id) {
          localStorage.setItem('active_org_id', data.user.organization_id);
        }
        return data.user;
      }
      return null;
    } catch {
      // Transient refresh failures keep existing in-memory state intact
      return null;
    }
  }, []);

  // ── Derived state ─────────────────────────────────────────
  const role = profile?.role ?? localStorage.getItem('user_role') ?? null;
  const isAuthenticated = !!profile;
  const isHR = role === 'hr' || role === 'recruiter';
  const isCandidate = role === 'candidate';

  // Backward-compatible user shim object
  const user = profile ? {
    ...profile,
    uid: profile.id,
    id: profile.id,
    name: profile.full_name || profile.name || profile.email?.split('@')[0],
    displayName: profile.full_name || profile.name || profile.email?.split('@')[0],
    companyName: profile.company_name || profile.companyName,
    company_name: profile.company_name || profile.companyName,
    jobTitle: profile.job_title || profile.jobTitle,
    job_title: profile.job_title || profile.jobTitle,
    college: profile.college,
    role: profile.role || role,
  } : null;

  // Backward-compatible firebaseUser shim so components checking firebaseUser don't break
  const firebaseUser = profile ? {
    uid: profile.id,
    email: profile.email,
    displayName: user?.name,
    getIdToken: async () => localStorage.getItem('token'),
  } : null;

  const value = {
    firebaseUser,
    profile,
    user,
    role,
    isAuthenticated,
    isHR,
    isCandidate,
    loading,
    login,
    logout,
    registerCandidate,
    registerHR,
    activeOrganizationId: profile?.organization_id || localStorage.getItem('active_org_id') || null,
    userOrganizations: profile?.organizations || [],
    activeOrgRole: profile?.org_role || null,
    switchOrganization,
    refreshProfile,
    syncUserAvatar,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
