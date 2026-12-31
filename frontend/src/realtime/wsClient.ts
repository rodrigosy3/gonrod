import { authApi } from '../api/authApi';
import { ApiError, isMockModeEnabled } from '../api/httpClient';
import type { WsEventEnvelope, WsEventName, WsTicketResponse } from '../api/types';

export type WsConnectionStatus =
  | 'idle'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'disconnected';

type EventListener = (event: WsEventEnvelope) => void;
type StatusListener = (status: WsConnectionStatus) => void;

const BACKOFF_STEPS_MS = [1000, 2000, 4000, 8000, 16000, 30000];
const HEARTBEAT_INTERVAL_MS = 25000;
const JWT_PATTERN = /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;
const KNOWN_EVENTS = new Set<WsEventName>([
  'store.state_changed',
  'stock.updated',
  'order.created',
  'order.updated',
  'cash.updated',
  'resellable.updated',
]);

export function resolveWebSocketBaseUrl(configured?: string): string {
  const raw = (configured ?? import.meta.env.VITE_WS_URL ?? '/ws').trim() || '/ws';
  if (raw.startsWith('ws://') || raw.startsWith('wss://')) {
    return raw;
  }
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const normalizedPath = raw.startsWith('/') ? raw : `/${raw}`;
  return `${protocol}//${window.location.host}${normalizedPath}`;
}

export function computeReconnectDelayMs(attemptIndex: number, randomFn = Math.random): number {
  const clampedIndex = Math.min(Math.max(attemptIndex, 0), BACKOFF_STEPS_MS.length - 1);
  const base = BACKOFF_STEPS_MS[clampedIndex];
  const jitterFactor = 0.8 + randomFn() * 0.4;
  return Math.min(30000, Math.round(base * jitterFactor));
}

function assertSafeTicketUrl(wsUrl: string, ticket: string): void {
  if (JWT_PATTERN.test(ticket)) {
    throw new Error('Prohibido enviar un JWT como ticket WebSocket.');
  }
  const parsed = new URL(wsUrl);
  for (const [key, value] of parsed.searchParams.entries()) {
    const lowerKey = key.toLowerCase();
    if (
      lowerKey === 'token' ||
      lowerKey === 'access_token' ||
      lowerKey === 'jwt' ||
      lowerKey === 'authorization' ||
      JWT_PATTERN.test(value)
    ) {
      throw new Error('Parámetro prohibido detectado en URL WebSocket.');
    }
  }
}

function isWsEventEnvelope(payload: unknown): payload is WsEventEnvelope {
  if (typeof payload !== 'object' || payload === null) {
    return false;
  }
  const candidate = payload as Partial<WsEventEnvelope>;
  return (
    typeof candidate.event === 'string' &&
    KNOWN_EVENTS.has(candidate.event as WsEventName) &&
    typeof candidate.timestamp === 'string' &&
    typeof candidate.business_date === 'string' &&
    typeof candidate.data === 'object' &&
    candidate.data !== null
  );
}

export interface RealtimeWsClientDeps {
  issueTicket?: () => Promise<WsTicketResponse>;
  createSocket?: (url: string) => WebSocket;
  wsBaseUrl?: string;
  randomFn?: () => number;
}

export class RealtimeWsClient {
  private socket: WebSocket | null = null;
  private status: WsConnectionStatus = 'idle';
  private shouldStayConnected = false;
  private reconnectAttempt = 0;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private heartbeatTimer: ReturnType<typeof setInterval> | null = null;
  private readonly eventListeners = new Set<EventListener>();
  private readonly statusListeners = new Set<StatusListener>();
  private readonly deps: RealtimeWsClientDeps;

  constructor(deps: RealtimeWsClientDeps = {}) {
    this.deps = deps;
  }

  getStatus(): WsConnectionStatus {
    return this.status;
  }

  subscribe(listener: EventListener): () => void {
    this.eventListeners.add(listener);
    return () => {
      this.eventListeners.delete(listener);
    };
  }

  subscribeStatus(listener: StatusListener): () => void {
    this.statusListeners.add(listener);
    listener(this.status);
    return () => {
      this.statusListeners.delete(listener);
    };
  }

  // Useful in mock mode and deterministic UI tests to simulate server pushes
  dispatchSyntheticEvent(event: WsEventEnvelope): void {
    this.emitEvent(event);
  }

  connect(): void {
    if (this.shouldStayConnected && (this.status === 'connecting' || this.status === 'connected')) {
      return;
    }
    this.shouldStayConnected = true;
    this.reconnectAttempt = 0;
    this.clearTimers();

    if (isMockModeEnabled() && !this.deps.createSocket) {
      this.setStatus('connected');
      return;
    }

    void this.openWithFreshTicket();
  }

  disconnect(): void {
    this.shouldStayConnected = false;
    this.reconnectAttempt = 0;
    this.clearTimers();
    if (this.socket) {
      const current = this.socket;
      this.socket = null;
      current.onopen = null;
      current.onmessage = null;
      current.onerror = null;
      current.onclose = null;
      try {
        current.close(1000, 'Cliente desconectado');
      } catch (err) {
        console.error('[wsClient] Error closing WebSocket:', err);
      }
    }
    this.setStatus('disconnected');
  }

  private setStatus(next: WsConnectionStatus): void {
    if (this.status === next) {
      return;
    }
    this.status = next;
    for (const listener of this.statusListeners) {
      listener(next);
    }
  }

  private emitEvent(event: WsEventEnvelope): void {
    for (const listener of this.eventListeners) {
      try {
        listener(event);
      } catch (err) {
        console.error('[wsClient] Listener threw an error handling event:', event.event, err);
      }
    }
  }

  private clearTimers(): void {
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.heartbeatTimer !== null) {
      clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
  }

  private startHeartbeat(socket: WebSocket): void {
    if (this.heartbeatTimer !== null) {
      clearInterval(this.heartbeatTimer);
    }
    this.heartbeatTimer = setInterval(() => {
      if (socket.readyState === WebSocket.OPEN) {
        try {
          socket.send(JSON.stringify({ type: 'ping' }));
        } catch (err) {
          console.error('[wsClient] Failed to send heartbeat ping:', err);
        }
      }
    }, HEARTBEAT_INTERVAL_MS);
  }

  private async openWithFreshTicket(): Promise<void> {
    if (!this.shouldStayConnected) {
      return;
    }

    this.setStatus(this.reconnectAttempt > 0 ? 'reconnecting' : 'connecting');

    let ticketResponse: WsTicketResponse;
    try {
      const fetcher = this.deps.issueTicket ?? (() => authApi.issueWsTicket());
      ticketResponse = await fetcher();
    } catch (err) {
      console.error('[wsClient] Failed to obtain ephemeral ws-ticket:', err);
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        this.shouldStayConnected = false;
        this.setStatus('disconnected');
        return;
      }
      this.scheduleReconnect();
      return;
    }

    if (!this.shouldStayConnected) {
      return;
    }

    const baseUrl = resolveWebSocketBaseUrl(this.deps.wsBaseUrl);
    const separator = baseUrl.includes('?') ? '&' : '?';
    const wsUrl = `${baseUrl}${separator}ticket=${encodeURIComponent(ticketResponse.ticket)}`;

    try {
      assertSafeTicketUrl(wsUrl, ticketResponse.ticket);
    } catch (policyErr) {
      console.error('[wsClient] Blocked unsafe WebSocket URL:', policyErr);
      this.shouldStayConnected = false;
      this.setStatus('disconnected');
      return;
    }

    let socket: WebSocket;
    try {
      const factory = this.deps.createSocket ?? ((url: string) => new WebSocket(url));
      socket = factory(wsUrl);
    } catch (err) {
      console.error('[wsClient] Failed to instantiate WebSocket:', err);
      this.scheduleReconnect();
      return;
    }

    this.socket = socket;

    socket.onopen = () => {
      if (this.socket !== socket) {
        return;
      }
      this.reconnectAttempt = 0;
      this.setStatus('connected');
      this.startHeartbeat(socket);
    };

    socket.onmessage = (messageEvent: MessageEvent) => {
      if (this.socket !== socket) {
        return;
      }
      try {
        const parsed: unknown = JSON.parse(String(messageEvent.data));
        if (
          typeof parsed === 'object' &&
          parsed !== null &&
          (parsed as { type?: unknown }).type === 'pong'
        ) {
          return;
        }
        if (isWsEventEnvelope(parsed)) {
          this.emitEvent(parsed);
        }
      } catch (err) {
        console.error('[wsClient] Ignoring malformed WebSocket message:', err);
      }
    };

    socket.onerror = () => {
      console.error('[wsClient] WebSocket transport error detected.');
    };

    socket.onclose = () => {
      if (this.socket !== socket) {
        return;
      }
      this.socket = null;
      this.clearTimers();
      if (this.shouldStayConnected) {
        this.scheduleReconnect();
      } else {
        this.setStatus('disconnected');
      }
    };
  }

  private scheduleReconnect(): void {
    if (!this.shouldStayConnected) {
      return;
    }
    this.setStatus('reconnecting');
    const delayMs = computeReconnectDelayMs(this.reconnectAttempt, this.deps.randomFn);
    this.reconnectAttempt += 1;
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      void this.openWithFreshTicket();
    }, delayMs);
  }
}

export const wsClient = new RealtimeWsClient();
