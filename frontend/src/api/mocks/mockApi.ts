import { ApiError, setAccessToken } from '../httpClient';
import type {
  AuthUserSummary,
  CloseStoreSessionRequest,
  InventorySummaryResponse,
  LoginRequest,
  OpenStoreSessionRequest,
  SessionItemResponse,
  StartStorePauseRequest,
  StorePauseResponse,
  StoreSessionResponse,
  StoreStatusResponse,
  TokenResponse,
  WsTicketResponse,
} from '../types';
import {
  MOCK_USERS,
  createInitialMockInventorySummary,
  createInitialMockSessions,
  createInitialMockStoreStatus,
} from './mockData';
import { resetPosMockState } from './mockPosApi';

// Stateful in-memory development mock store — ONLY invoked when VITE_USE_MOCKS === 'true'
let mockAuthenticatedUser: AuthUserSummary | null = null;
let mockSessions: SessionItemResponse[] = createInitialMockSessions();
let mockStoreStatus: StoreStatusResponse = createInitialMockStoreStatus();
let mockInventorySummary: InventorySummaryResponse = createInitialMockInventorySummary();
let mockTicketCounter = 0;

function formatMoney(input: string | number | null | undefined, fallback: string): string {
  if (input === null || input === undefined || input === '') {
    return fallback;
  }
  const num = Number(input);
  if (Number.isNaN(num) || num < 0) {
    throw new ApiError(422, 'VALIDATION_ERROR', 'El monto ingresado es inválido.');
  }
  return num.toFixed(2);
}

export function resetMockState(): void {
  mockAuthenticatedUser = null;
  mockSessions = createInitialMockSessions();
  mockStoreStatus = createInitialMockStoreStatus();
  mockInventorySummary = createInitialMockInventorySummary();
  mockTicketCounter = 0;
  resetPosMockState();
}

export async function mockLogin(payload: LoginRequest): Promise<TokenResponse> {
  const normalizedUsername = payload.username.trim().toLowerCase();
  const user = MOCK_USERS[normalizedUsername];
  if (!user || !payload.password) {
    throw new ApiError(401, 'UNAUTHORIZED', 'Usuario o contraseña incorrectos.');
  }
  mockAuthenticatedUser = user;
  mockSessions = createInitialMockSessions();
  if (payload.device_label) {
    mockSessions[0] = { ...mockSessions[0], device_label: payload.device_label.trim() };
  }
  const accessToken = `mock-memory-token-${user.username}-${Date.now()}`;
  setAccessToken(accessToken);
  return {
    access_token: accessToken,
    token_type: 'bearer',
    expires_in: 3600,
    user,
  };
}

export async function mockRefreshSession(): Promise<TokenResponse> {
  if (!mockAuthenticatedUser) {
    throw new ApiError(401, 'UNAUTHORIZED', 'Sesión expirada o inexistente.');
  }
  const accessToken = `mock-memory-token-${mockAuthenticatedUser.username}-${Date.now()}`;
  setAccessToken(accessToken);
  return {
    access_token: accessToken,
    token_type: 'bearer',
    expires_in: 3600,
    user: mockAuthenticatedUser,
  };
}

export async function mockLogout(): Promise<void> {
  mockAuthenticatedUser = null;
  setAccessToken(null);
}

export async function mockListSessions(): Promise<SessionItemResponse[]> {
  return [...mockSessions];
}

export async function mockRevokeSession(sessionId: string): Promise<void> {
  const exists = mockSessions.some((s) => s.id === sessionId);
  if (!exists) {
    throw new ApiError(404, 'NOT_FOUND', 'La sesión solicitada no existe.');
  }
  mockSessions = mockSessions.filter((s) => s.id !== sessionId);
}

export async function mockIssueWsTicket(): Promise<WsTicketResponse> {
  mockTicketCounter += 1;
  return {
    ticket: `mock_ephemeral_ticket_${mockTicketCounter}`,
    expires_in: 30,
  };
}

export async function mockGetStoreStatus(): Promise<StoreStatusResponse> {
  return { ...mockStoreStatus };
}

export async function mockOpenStoreSession(
  payload?: OpenStoreSessionRequest,
): Promise<StoreSessionResponse> {
  if (mockStoreStatus.is_open) {
    throw new ApiError(409, 'CONFLICT', 'Ya existe una sesión de tienda abierta.');
  }
  const cash = formatMoney(payload?.opening_cash_amount, mockStoreStatus.suggested_opening_cash);
  const nowIso = new Date().toISOString();
  const id = `mock-session-${Date.now()}`;
  mockStoreStatus = {
    ...mockStoreStatus,
    is_open: true,
    suggested_opening_cash: cash,
    active_session: {
      id,
      opened_at: nowIso,
      opening_cash_amount: cash,
    },
  };
  return {
    id,
    business_date: mockStoreStatus.business_date,
    opening_cash_amount: cash,
    opened_at: nowIso,
    opened_by: mockAuthenticatedUser?.id ?? MOCK_USERS.owner.id,
    closed_at: null,
    closed_by: null,
    close_type: null,
    notes: payload?.notes ?? null,
  };
}

export async function mockCloseStoreSession(
  payload?: CloseStoreSessionRequest,
): Promise<StoreSessionResponse> {
  if (!mockStoreStatus.is_open || !mockStoreStatus.active_session) {
    throw new ApiError(409, 'CONFLICT', 'No existe una sesión de tienda abierta para cerrar.');
  }
  const active = mockStoreStatus.active_session;
  const closedAt = new Date().toISOString();
  mockStoreStatus = {
    ...mockStoreStatus,
    is_open: false,
    active_session: null,
  };
  return {
    id: active.id,
    business_date: mockStoreStatus.business_date,
    opening_cash_amount: active.opening_cash_amount,
    opened_at: active.opened_at,
    opened_by: mockAuthenticatedUser?.id ?? MOCK_USERS.owner.id,
    closed_at: closedAt,
    closed_by: mockAuthenticatedUser?.id ?? MOCK_USERS.owner.id,
    close_type: 'MANUAL',
    notes: payload?.notes ?? null,
  };
}

export async function mockStartStorePause(
  payload?: StartStorePauseRequest,
): Promise<StorePauseResponse> {
  const nowIso = new Date().toISOString();
  const id = `mock-pause-${Date.now()}`;
  mockStoreStatus = {
    ...mockStoreStatus,
    is_paused: true,
    active_pause: {
      id,
      started_at: nowIso,
      reason: payload?.reason ?? null,
    },
  };
  return {
    id,
    started_at: nowIso,
    ended_at: null,
    reason: payload?.reason ?? null,
    started_by: mockAuthenticatedUser?.id ?? MOCK_USERS.owner.id,
    ended_by: null,
  };
}

export async function mockResumeStorePause(): Promise<StorePauseResponse> {
  const previous = mockStoreStatus.active_pause;
  const nowIso = new Date().toISOString();
  mockStoreStatus = {
    ...mockStoreStatus,
    is_paused: false,
    active_pause: null,
  };
  return {
    id: previous?.id ?? `mock-pause-${Date.now()}`,
    started_at: previous?.started_at ?? nowIso,
    ended_at: nowIso,
    reason: previous?.reason ?? null,
    started_by: mockAuthenticatedUser?.id ?? MOCK_USERS.owner.id,
    ended_by: mockAuthenticatedUser?.id ?? MOCK_USERS.owner.id,
  };
}

export async function mockGetInventorySummary(): Promise<InventorySummaryResponse> {
  return {
    ...mockInventorySummary,
    badges: { ...mockInventorySummary.badges },
  };
}
