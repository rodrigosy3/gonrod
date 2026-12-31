import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { authApi } from '../../api/authApi';
import {
  ApiError,
  clearAccessToken,
  configureAuthLifecycle,
} from '../../api/httpClient';
import type { AuthUserSummary, LoginRequest, StaffRole } from '../../api/types';
import { wsClient } from '../../realtime/wsClient';

export type AuthStatus = 'bootstrapping' | 'authenticated' | 'unauthenticated';

const STAFF_ROLES: ReadonlySet<string> = new Set<StaffRole>([
  'OWNER',
  'ADMIN',
  'CASHIER',
  'WAITER',
]);

export function isStaffRole(role: string): role is StaffRole {
  return STAFF_ROLES.has(role);
}

export interface AuthContextValue {
  user: AuthUserSummary | null;
  status: AuthStatus;
  login: (payload: LoginRequest) => Promise<AuthUserSummary>;
  logout: () => Promise<void>;
  hasRole: (allowedRoles: readonly StaffRole[]) => boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export interface AuthProviderProps {
  children: ReactNode;
}

export function AuthProvider({ children }: AuthProviderProps) {
  const [user, setUser] = useState<AuthUserSummary | null>(null);
  const [status, setStatus] = useState<AuthStatus>('bootstrapping');

  useEffect(() => {
    configureAuthLifecycle({
      onTokenRefreshed: (tokenResponse) => {
        if (isStaffRole(tokenResponse.user.role)) {
          setUser(tokenResponse.user);
          setStatus('authenticated');
        }
      },
      onSessionExpired: () => {
        wsClient.disconnect();
        setUser(null);
        setStatus('unauthenticated');
      },
    });

    return () => {
      configureAuthLifecycle({});
    };
  }, []);

  // Silent session restoration via HttpOnly refresh cookie on PWA boot/reload
  useEffect(() => {
    let active = true;

    const bootstrapSession = async () => {
      try {
        const tokenResponse = await authApi.refreshSession();
        if (!active) {
          return;
        }
        if (!isStaffRole(tokenResponse.user.role)) {
          clearAccessToken();
          setUser(null);
          setStatus('unauthenticated');
          return;
        }
        setUser(tokenResponse.user);
        setStatus('authenticated');
      } catch (err) {
        if (!active) {
          return;
        }
        if (!(err instanceof ApiError && (err.status === 401 || err.status === 403))) {
          console.error('[AuthProvider] Bootstrap refresh error:', err);
        }
        clearAccessToken();
        setUser(null);
        setStatus('unauthenticated');
      }
    };

    void bootstrapSession();

    return () => {
      active = false;
    };
  }, []);

  // Bind WebSocket lifecycle strictly to authenticated sessions
  useEffect(() => {
    if (status === 'authenticated' && user) {
      wsClient.connect();
      return () => {
        wsClient.disconnect();
      };
    }
    wsClient.disconnect();
    return undefined;
  }, [status, user]);

  const login = useCallback(async (payload: LoginRequest): Promise<AuthUserSummary> => {
    const tokenResponse = await authApi.login(payload);
    if (!isStaffRole(tokenResponse.user.role)) {
      clearAccessToken();
      throw new ApiError(403, 'FORBIDDEN', 'Tu cuenta no tiene acceso al panel operativo.');
    }
    setUser(tokenResponse.user);
    setStatus('authenticated');
    return tokenResponse.user;
  }, []);

  const logout = useCallback(async (): Promise<void> => {
    wsClient.disconnect();
    try {
      await authApi.logout();
    } catch (err) {
      console.error('[AuthProvider] Logout request failed; clearing local state anyway:', err);
    } finally {
      clearAccessToken();
      setUser(null);
      setStatus('unauthenticated');
    }
  }, []);

  const hasRole = useCallback(
    (allowedRoles: readonly StaffRole[]): boolean => {
      if (!user || !isStaffRole(user.role)) {
        return false;
      }
      return allowedRoles.includes(user.role);
    },
    [user],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      status,
      login,
      logout,
      hasRole,
    }),
    [user, status, login, logout, hasRole],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth debe utilizarse dentro de AuthProvider.');
  }
  return ctx;
}
