import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { AppRoutes } from '@/App';
import { authApi } from '@/api/authApi';
import {
  ApiError,
  apiRequest,
  configureAuthLifecycle,
  getAccessToken,
  resetHttpClientState,
  setAccessToken,
} from '@/api/httpClient';
import { resetMockState } from '@/api/mocks/mockApi';
import { storeApi } from '@/api/storeApi';
import type {
  InventorySummaryResponse,
  SessionItemResponse,
  StoreStatusResponse,
  TokenResponse,
} from '@/api/types';
import { THEME_STORAGE_KEY, ThemeToggle } from '@/components/ui/ThemeToggle';
import { RealtimeWsClient, wsClient } from '@/realtime/wsClient';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: status === 204 ? undefined : { 'Content-Type': 'application/json' },
  });
}

function makeTokenResponse(
  role: 'OWNER' | 'ADMIN' | 'CASHIER' | 'WAITER',
  accessToken = 'in-memory-access-token',
): TokenResponse {
  return {
    access_token: accessToken,
    token_type: 'bearer',
    expires_in: 3600,
    user: {
      id: `user-${role.toLowerCase()}`,
      username: role.toLowerCase(),
      full_name: `Usuario ${role}`,
      role,
    },
  };
}

function makeStoreStatus(overrides: Partial<StoreStatusResponse> = {}): StoreStatusResponse {
  return {
    business_date: '2026-12-30',
    is_open: false,
    active_session: null,
    suggested_opening_cash: '50.00',
    is_paused: false,
    active_pause: null,
    is_non_working_day: false,
    mcp_enabled: true,
    ...overrides,
  };
}

function makeInventorySummary(
  badges: Partial<InventorySummaryResponse['badges']> = {},
): InventorySummaryResponse {
  return {
    badges: {
      has_negative_stock: false,
      has_expired_dough_batches: false,
      has_low_stock: false,
      ...badges,
    },
    dough_stocks: [],
    box_stocks: [],
    tracked_ingredients: [],
  };
}

class FakeWebSocket {
  static readonly OPEN = 1;
  static readonly CLOSED = 3;

  readonly url: string;
  readyState = 0;
  onopen: ((ev: Event) => void) | null = null;
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  onclose: ((ev: CloseEvent) => void) | null = null;
  sent: string[] = [];

  constructor(url: string) {
    this.url = url;
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {
    this.readyState = FakeWebSocket.CLOSED;
  }

  triggerOpen(): void {
    this.readyState = FakeWebSocket.OPEN;
    this.onopen?.(new Event('open'));
  }

  triggerMessage(payload: unknown): void {
    this.onmessage?.(new MessageEvent('message', { data: JSON.stringify(payload) }));
  }

  triggerClose(): void {
    this.readyState = FakeWebSocket.CLOSED;
    this.onclose?.(new CloseEvent('close'));
  }
}

describe('Handoff 06 — Auth en memoria, HTTP single-flight, WebSocket por ticket y AppShell', () => {
  beforeEach(() => {
    vi.stubEnv('VITE_USE_MOCKS', 'false');
    vi.stubEnv('VITE_API_BASE_URL', '/api/v1');
    vi.stubEnv('VITE_WS_URL', '/ws');
    resetHttpClientState();
    resetMockState();
    wsClient.disconnect();
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
  });

  afterEach(() => {
    wsClient.disconnect();
    vi.unstubAllEnvs();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('mantiene el JWT solo en memoria tras login sin guardar tokens en localStorage ni sessionStorage', async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/auth/refresh')) {
        return jsonResponse(
          { error: { code: 'UNAUTHORIZED', message: 'Sin sesión', details: null } },
          401,
        );
      }
      if (url.endsWith('/auth/login')) {
        expect(init?.credentials).toBe('include');
        return jsonResponse(makeTokenResponse('OWNER', 'eyJ.fake.jwt'), 200);
      }
      if (url.endsWith('/auth/ws-ticket')) {
        return jsonResponse({ ticket: 'opaque_ticket_1', expires_in: 30 }, 201);
      }
      if (url.endsWith('/store/status')) {
        return jsonResponse(makeStoreStatus({ is_open: true }), 200);
      }
      if (url.endsWith('/inventory/summary')) {
        return jsonResponse(makeInventorySummary(), 200);
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal('fetch', fetchMock);
    vi.stubGlobal('WebSocket', FakeWebSocket as unknown as typeof WebSocket);

    render(
      <MemoryRouter initialEntries={['/login']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    await screen.findByRole('heading', { name: 'Iniciar sesión' });

    await user.type(screen.getByLabelText('Usuario'), 'owner');
    await user.type(screen.getByLabelText('Contraseña'), 'Secret123!');
    await user.click(screen.getByRole('button', { name: 'Ingresar' }));

    await screen.findByRole('heading', { name: 'Pedidos / POS' });

    expect(getAccessToken()).toBe('eyJ.fake.jwt');
    expect(window.localStorage.getItem('access_token')).toBeNull();
    expect(window.localStorage.getItem('refresh_token')).toBeNull();
    expect(window.sessionStorage.length).toBe(0);
    // Only optional theme key could ever exist in localStorage; no token substrings anywhere
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const key = window.localStorage.key(i) ?? '';
      expect(key).toBe(THEME_STORAGE_KEY);
    }
  });

  it('ejecuta refresh single-flight ante múltiples 401 concurrentes y nunca hace fallback silencioso a mocks', async () => {
    setAccessToken('expired-token');
    let refreshCalls = 0;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/auth/refresh')) {
        refreshCalls += 1;
        return jsonResponse(makeTokenResponse('CASHIER', 'rotated-token'), 200);
      }
      const authHeader = (init?.headers as Record<string, string> | undefined)?.Authorization;
      if (authHeader === 'Bearer expired-token') {
        return jsonResponse(
          { error: { code: 'UNAUTHORIZED', message: 'Token expirado', details: null } },
          401,
        );
      }
      if (authHeader === 'Bearer rotated-token') {
        return jsonResponse({ ok: true, path: url }, 200);
      }
      return jsonResponse({}, 500);
    });
    vi.stubGlobal('fetch', fetchMock);

    const [r1, r2] = await Promise.all([
      apiRequest<{ ok: boolean }>('/store/status'),
      apiRequest<{ ok: boolean }>('/inventory/summary'),
    ]);

    expect(refreshCalls).toBe(1);
    expect(r1.ok).toBe(true);
    expect(r2.ok).toBe(true);
    expect(getAccessToken()).toBe('rotated-token');

    // Verify no silent fallback to mocks when real backend fails (VITE_USE_MOCKS=false)
    const onExpired = vi.fn();
    configureAuthLifecycle({ onSessionExpired: onExpired });
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse(
          { error: { code: 'INTERNAL_ERROR', message: 'Base de datos caída', details: null } },
          503,
        ),
      ),
    );

    await expect(storeApi.getStatus()).rejects.toMatchObject({
      status: 503,
      code: 'INTERNAL_ERROR',
    });
  });

  it('usa mocks únicamente cuando VITE_USE_MOCKS=true está activado explícitamente', async () => {
    vi.stubEnv('VITE_USE_MOCKS', 'true');
    const fetchSpy = vi.fn();
    vi.stubGlobal('fetch', fetchSpy);

    const loginRes = await authApi.login({ username: 'owner', password: 'dev' });
    const statusRes = await storeApi.getStatus();

    expect(loginRes.user.role).toBe('OWNER');
    expect(statusRes.suggested_opening_cash).toBe('50.00');
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('conecta WebSocket con ticket efímero sin JWT en URL y solicita un nuevo ticket al reconectar', async () => {
    vi.useFakeTimers();

    const sockets: FakeWebSocket[] = [];
    let ticketNumber = 0;
    const issueTicket = vi.fn(async () => {
      ticketNumber += 1;
      return { ticket: `opaque_single_use_${ticketNumber}`, expires_in: 30 };
    });

    const client = new RealtimeWsClient({
      issueTicket,
      createSocket: (url) => {
        const ws = new FakeWebSocket(url);
        sockets.push(ws);
        return ws as unknown as WebSocket;
      },
      wsBaseUrl: 'wss://gonrod.example.com/ws',
      randomFn: () => 0.5,
    });

    const receivedEvents: string[] = [];
    client.subscribe((event) => receivedEvents.push(event.event));

    client.connect();
    await vi.advanceTimersByTimeAsync(0);

    expect(issueTicket).toHaveBeenCalledTimes(1);
    expect(sockets).toHaveLength(1);
    expect(sockets[0].url).toBe('wss://gonrod.example.com/ws?ticket=opaque_single_use_1');
    expect(sockets[0].url).not.toContain('token=');
    expect(sockets[0].url).not.toContain('jwt');

    sockets[0].triggerOpen();
    sockets[0].triggerMessage({ type: 'pong' });
    sockets[0].triggerMessage({
      event: 'stock.updated',
      timestamp: '2026-12-30T19:00:00-05:00',
      business_date: '2026-12-30',
      data: { scope: 'dough', id: 'd1' },
    });
    expect(receivedEvents).toEqual(['stock.updated']);

    // Simulate drop -> exponential backoff -> must request a brand-new ticket
    sockets[0].triggerClose();
    expect(client.getStatus()).toBe('reconnecting');

    await vi.advanceTimersByTimeAsync(1100);
    expect(issueTicket).toHaveBeenCalledTimes(2);
    expect(sockets).toHaveLength(2);
    expect(sockets[1].url).toBe('wss://gonrod.example.com/ws?ticket=opaque_single_use_2');

    client.disconnect();

    // Verify policy guard blocks JWT-shaped ticket
    const jwtClient = new RealtimeWsClient({
      issueTicket: async () => ({ ticket: 'aaa.bbb.ccc', expires_in: 30 }),
      createSocket: () => {
        throw new Error('Nunca debe instanciar socket con JWT en ticket');
      },
      wsBaseUrl: 'wss://gonrod.example.com/ws',
    });
    jwtClient.connect();
    await vi.advanceTimersByTimeAsync(0);
    expect(jwtClient.getStatus()).toBe('disconnected');
  });

  it('filtra navegación RBAC para WAITER y muestra estado de tienda de solo lectura', async () => {
    vi.stubGlobal('WebSocket', FakeWebSocket as unknown as typeof WebSocket);
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/auth/refresh')) {
          return jsonResponse(makeTokenResponse('WAITER'), 200);
        }
        if (url.endsWith('/auth/ws-ticket')) {
          return jsonResponse({ ticket: 'ticket_waiter', expires_in: 30 }, 201);
        }
        if (url.endsWith('/store/status')) {
          return jsonResponse(makeStoreStatus({ is_open: true }), 200);
        }
        if (url.endsWith('/inventory/summary')) {
          return jsonResponse(makeInventorySummary(), 200);
        }
        return jsonResponse({}, 404);
      }),
    );

    render(
      <MemoryRouter initialEntries={['/pos']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    await screen.findByRole('heading', { name: 'Pedidos / POS' });

    const desktopNav = screen.getByRole('navigation', { name: 'Secciones disponibles' });
    expect(within(desktopNav).getByRole('link', { name: 'Pedidos / POS' })).toBeInTheDocument();
    expect(within(desktopNav).getByRole('link', { name: 'Tablero #Ticket' })).toBeInTheDocument();
    expect(
      within(desktopNav).getByRole('link', { name: 'Sesiones de mi cuenta' }),
    ).toBeInTheDocument();

    expect(within(desktopNav).queryByRole('link', { name: 'Cuadre y Egresos' })).toBeNull();
    expect(within(desktopNav).queryByRole('link', { name: 'Inventario y Mermas' })).toBeNull();
    expect(within(desktopNav).queryByRole('link', { name: 'Reporte Mensual' })).toBeNull();
    expect(within(desktopNav).queryByRole('link', { name: 'Ajustes y Usuarios' })).toBeNull();

    // WAITER cannot open/close store; sees read-only status pill once store status hydrates
    expect(await screen.findByText('Tienda abierta')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Abrir tienda' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Cerrar tienda' })).toBeNull();
  });

  it('bloquea rutas sin permiso RBAC mostrando pantalla de acceso restringido', async () => {
    vi.stubGlobal('WebSocket', FakeWebSocket as unknown as typeof WebSocket);
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/auth/refresh')) {
          return jsonResponse(makeTokenResponse('WAITER'), 200);
        }
        if (url.endsWith('/auth/ws-ticket')) {
          return jsonResponse({ ticket: 'ticket_waiter_rb', expires_in: 30 }, 201);
        }
        if (url.endsWith('/store/status')) {
          return jsonResponse(makeStoreStatus({ is_open: true }), 200);
        }
        if (url.endsWith('/inventory/summary')) {
          return jsonResponse(makeInventorySummary(), 200);
        }
        return jsonResponse({}, 404);
      }),
    );

    render(
      <MemoryRouter initialEntries={['/settings']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    expect(await screen.findByRole('heading', { name: 'Acceso restringido' })).toBeInTheDocument();
  });

  it('permite a CASHIER abrir tienda con fondo sugerido precargado y muestra badges sutiles en vivo por WebSocket', async () => {
    const user = userEvent.setup();
    let storeIsOpen = false;
    let inventoryBadges = {
      has_negative_stock: true,
      has_expired_dough_batches: true,
      has_low_stock: false,
    };
    const openSessionBodies: unknown[] = [];

    vi.stubGlobal('WebSocket', FakeWebSocket as unknown as typeof WebSocket);
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith('/auth/refresh')) {
          return jsonResponse(makeTokenResponse('CASHIER'), 200);
        }
        if (url.endsWith('/auth/ws-ticket')) {
          return jsonResponse({ ticket: 'ticket_cashier', expires_in: 30 }, 201);
        }
        if (url.endsWith('/store/status')) {
          return jsonResponse(
            makeStoreStatus({
              is_open: storeIsOpen,
              is_paused: true,
              active_pause: {
                id: 'pause-1',
                started_at: '2026-12-30T15:00:00Z',
                reason: 'Mantenimiento de horno',
              },
              suggested_opening_cash: '65.00',
              active_session: storeIsOpen
                ? {
                    id: 'sess-1',
                    opened_at: '2026-12-30T18:00:00Z',
                    opening_cash_amount: '65.00',
                  }
                : null,
            }),
            200,
          );
        }
        if (url.endsWith('/store/sessions/open')) {
          openSessionBodies.push(JSON.parse(String(init?.body ?? '{}')));
          storeIsOpen = true;
          return jsonResponse(
            {
              id: 'sess-1',
              business_date: '2026-12-30',
              opening_cash_amount: '65.00',
              opened_at: '2026-12-30T18:00:00Z',
              opened_by: 'user-cashier',
              closed_at: null,
              closed_by: null,
              close_type: null,
              notes: null,
            },
            201,
          );
        }
        if (url.endsWith('/inventory/summary')) {
          return jsonResponse(makeInventorySummary(inventoryBadges), 200);
        }
        return jsonResponse({}, 404);
      }),
    );

    render(
      <MemoryRouter initialEntries={['/pos']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    // Subtle badges visible (no notification bell)
    await screen.findByText('Cerrado temporalmente (Modo Pausa)');
    expect(screen.getByText('Stock negativo')).toBeInTheDocument();
    expect(screen.getByText('Masas vencidas')).toBeInTheDocument();

    // Open store modal pre-filled with suggested_opening_cash
    await user.click(screen.getByRole('button', { name: 'Abrir tienda' }));
    const dialog = await screen.findByRole('dialog');
    const cashInput = within(dialog).getByLabelText('Fondo inicial de caja chica (S/)');
    expect(cashInput).toHaveValue(65);

    await user.click(within(dialog).getByRole('button', { name: 'Confirmar apertura' }));

    await waitFor(() => {
      expect(openSessionBodies).toEqual([{ opening_cash_amount: '65.00', notes: null }]);
    });
    await screen.findByRole('button', { name: 'Cerrar tienda' });

    // Live WebSocket stock.updated clears badges without page reload
    inventoryBadges = {
      has_negative_stock: false,
      has_expired_dough_batches: false,
      has_low_stock: false,
    };
    act(() => {
      wsClient.dispatchSyntheticEvent({
        event: 'stock.updated',
        timestamp: '2026-12-30T19:15:00-05:00',
        business_date: '2026-12-30',
        data: { scope: 'dough', id: null },
      });
    });

    await waitFor(() => {
      expect(screen.queryByText('Stock negativo')).toBeNull();
      expect(screen.queryByText('Masas vencidas')).toBeNull();
    });
  });

  it('implementa los 4 estados obligatorios y revocación en DeviceSessionsPanel', async () => {
    const user = userEvent.setup();
    let sessionsRequestCount = 0;
    let sessionsPayload: SessionItemResponse[] = [
      {
        id: 'sess-current',
        device_label: 'Laptop Caja Windows',
        ip_address: '127.0.0.1',
        created_at: '2026-12-30T15:00:00Z',
        expires_at: '2027-01-29T15:00:00Z',
        is_current: true,
      },
      {
        id: 'sess-phone',
        device_label: 'Samsung S24 FE',
        ip_address: '192.168.1.50',
        created_at: '2026-12-30T14:00:00Z',
        expires_at: '2027-01-29T14:00:00Z',
        is_current: false,
      },
    ];

    vi.stubGlobal('WebSocket', FakeWebSocket as unknown as typeof WebSocket);
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith('/auth/refresh')) {
          return jsonResponse(makeTokenResponse('OWNER'), 200);
        }
        if (url.endsWith('/auth/ws-ticket')) {
          return jsonResponse({ ticket: 'ticket_owner', expires_in: 30 }, 201);
        }
        if (url.endsWith('/store/status')) {
          return jsonResponse(makeStoreStatus({ is_open: true }), 200);
        }
        if (url.endsWith('/inventory/summary')) {
          return jsonResponse(makeInventorySummary(), 200);
        }
        if (url.endsWith('/auth/sessions') && (!init?.method || init.method === 'GET')) {
          sessionsRequestCount += 1;
          if (sessionsRequestCount === 1) {
            return jsonResponse(
              { error: { code: 'INTERNAL_ERROR', message: 'Fallo temporal', details: null } },
              500,
            );
          }
          if (sessionsRequestCount === 2) {
            return jsonResponse([], 200);
          }
          return jsonResponse(sessionsPayload, 200);
        }
        if (url.endsWith('/auth/sessions/sess-phone') && init?.method === 'DELETE') {
          sessionsPayload = sessionsPayload.filter((s) => s.id !== 'sess-phone');
          return jsonResponse(null, 204);
        }
        return jsonResponse({}, 404);
      }),
    );

    render(
      <MemoryRouter initialEntries={['/sessions']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    // 1. Error state + retry button
    await screen.findByText('No se pudieron cargar tus sesiones');
    await user.click(screen.getByRole('button', { name: 'Reintentar' }));

    // 2. Empty state
    await screen.findByText('Sin sesiones activas');
    await user.click(screen.getByRole('button', { name: 'Volver a consultar' }));

    // 3. Success state + revoke non-current device via confirmation modal
    await screen.findByText('Laptop Caja Windows');
    expect(screen.getByText('Sesión actual')).toBeInTheDocument();
    expect(screen.getByText('Samsung S24 FE')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Revocar acceso' }));
    const confirmDialog = await screen.findByRole('dialog');
    await user.click(within(confirmDialog).getByRole('button', { name: 'Confirmar revocación' }));

    await waitFor(() => {
      expect(screen.queryByText('Samsung S24 FE')).toBeNull();
    });
    expect(screen.getByText('Laptop Caja Windows')).toBeInTheDocument();
  });

  it('alterna tema claro por defecto y tema oscuro guardando únicamente gonrod_theme', async () => {
    const user = userEvent.setup();
    render(<ThemeToggle />);

    expect(document.documentElement.classList.contains('dark')).toBe(false);
    const toggleBtn = screen.getByRole('button', { name: 'Cambiar a tema oscuro' });
    await user.click(toggleBtn);

    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark');
    expect(window.localStorage.length).toBe(1);

    await user.click(screen.getByRole('button', { name: 'Cambiar a tema claro' }));
    expect(document.documentElement.classList.contains('dark')).toBe(false);
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('light');
  });

  it('expone ApiError estructurado cuando el servidor rechaza con 409', async () => {
    setAccessToken('valid-token');
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse(
          { error: { code: 'CONFLICT', message: 'Ya existe una sesión abierta.', details: null } },
          409,
        ),
      ),
    );

    await expect(storeApi.openSession({ opening_cash_amount: '50.00' })).rejects.toBeInstanceOf(
      ApiError,
    );
  });
});
