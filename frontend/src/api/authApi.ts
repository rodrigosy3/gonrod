import {
  apiRequest,
  clearAccessToken,
  executeSingleFlightRefresh,
  isMockModeEnabled,
  setAccessToken,
} from './httpClient';
import {
  mockIssueWsTicket,
  mockListSessions,
  mockLogin,
  mockLogout,
  mockRefreshSession,
  mockRevokeSession,
} from './mocks/mockApi';
import type {
  LoginRequest,
  SessionItemResponse,
  TokenResponse,
  WsTicketResponse,
} from './types';

export const authApi = {
  async login(payload: LoginRequest): Promise<TokenResponse> {
    if (isMockModeEnabled()) {
      return mockLogin(payload);
    }
    const result = await apiRequest<TokenResponse>('/auth/login', {
      method: 'POST',
      body: payload,
      auth: false,
      retryOnUnauthorized: false,
    });
    setAccessToken(result.access_token);
    return result;
  },

  async refreshSession(): Promise<TokenResponse> {
    if (isMockModeEnabled()) {
      return mockRefreshSession();
    }
    return executeSingleFlightRefresh();
  },

  async logout(): Promise<void> {
    if (isMockModeEnabled()) {
      await mockLogout();
      return;
    }
    try {
      await apiRequest<void>('/auth/logout', {
        method: 'POST',
        auth: false,
        retryOnUnauthorized: false,
      });
    } finally {
      clearAccessToken();
    }
  },

  async listSessions(): Promise<SessionItemResponse[]> {
    if (isMockModeEnabled()) {
      return mockListSessions();
    }
    return apiRequest<SessionItemResponse[]>('/auth/sessions', {
      method: 'GET',
    });
  },

  async revokeSession(sessionId: string): Promise<void> {
    if (isMockModeEnabled()) {
      return mockRevokeSession(sessionId);
    }
    return apiRequest<void>(`/auth/sessions/${encodeURIComponent(sessionId)}`, {
      method: 'DELETE',
    });
  },

  async issueWsTicket(): Promise<WsTicketResponse> {
    if (isMockModeEnabled()) {
      return mockIssueWsTicket();
    }
    return apiRequest<WsTicketResponse>('/auth/ws-ticket', {
      method: 'POST',
    });
  },
};
