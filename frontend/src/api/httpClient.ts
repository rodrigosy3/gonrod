import type { ApiErrorEnvelope, TokenResponse } from './types';

// In-memory JWT access token store: strictly forbidden in localStorage/sessionStorage
let accessTokenInMemory: string | null = null;
let refreshInFlight: Promise<TokenResponse> | null = null;

interface AuthLifecycleHandlers {
  onTokenRefreshed?: (tokenResponse: TokenResponse) => void;
  onSessionExpired?: () => void;
}

let lifecycleHandlers: AuthLifecycleHandlers = {};

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function isMockModeEnabled(): boolean {
  return import.meta.env.VITE_USE_MOCKS === 'true';
}

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL;
  const base = configured && configured.trim().length > 0 ? configured.trim() : '/api/v1';
  return base.endsWith('/') ? base.slice(0, -1) : base;
}

export function buildApiUrl(path: string): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${getApiBaseUrl()}${normalizedPath}`;
}

export function getAccessToken(): string | null {
  return accessTokenInMemory;
}

export function setAccessToken(token: string | null): void {
  accessTokenInMemory = token;
}

export function clearAccessToken(): void {
  accessTokenInMemory = null;
}

export function configureAuthLifecycle(handlers: AuthLifecycleHandlers): void {
  lifecycleHandlers = handlers;
}

export function resetHttpClientState(): void {
  accessTokenInMemory = null;
  refreshInFlight = null;
}

function isApiErrorEnvelope(payload: unknown): payload is ApiErrorEnvelope {
  if (typeof payload !== 'object' || payload === null || !('error' in payload)) {
    return false;
  }
  const errorObj = (payload as { error: unknown }).error;
  return (
    typeof errorObj === 'object' &&
    errorObj !== null &&
    typeof (errorObj as { code?: unknown }).code === 'string' &&
    typeof (errorObj as { message?: unknown }).message === 'string'
  );
}

async function parseErrorResponse(response: Response): Promise<ApiError> {
  try {
    const contentType = response.headers.get('content-type') ?? '';
    if (contentType.includes('application/json')) {
      const payload: unknown = await response.json();
      if (isApiErrorEnvelope(payload)) {
        return new ApiError(
          response.status,
          payload.error.code,
          payload.error.message,
          payload.error.details ?? null,
        );
      }
    }
  } catch (parseErr) {
    console.error('[httpClient] Failed to parse error response body:', parseErr);
  }

  return new ApiError(
    response.status,
    response.status === 401
      ? 'UNAUTHORIZED'
      : response.status === 403
        ? 'FORBIDDEN'
        : 'HTTP_ERROR',
    response.status >= 500
      ? 'Error interno del servidor. Intenta nuevamente.'
      : 'No se pudo completar la solicitud.',
    null,
  );
}

// Single-flight refresh over HttpOnly cookie (POST /api/v1/auth/refresh)
export async function executeSingleFlightRefresh(): Promise<TokenResponse> {
  if (refreshInFlight !== null) {
    return refreshInFlight;
  }

  refreshInFlight = (async () => {
    let response: Response;
    try {
      response = await fetch(buildApiUrl('/auth/refresh'), {
        method: 'POST',
        credentials: 'include',
        headers: {
          Accept: 'application/json',
        },
      });
    } catch (networkErr) {
      console.error('[httpClient] Network error during /auth/refresh:', networkErr);
      throw new ApiError(0, 'NETWORK_ERROR', 'No hay conexión con el servidor.');
    }

    if (!response.ok) {
      const apiError = await parseErrorResponse(response);
      if (response.status === 401 || response.status === 403) {
        clearAccessToken();
        lifecycleHandlers.onSessionExpired?.();
      }
      throw apiError;
    }

    const tokenData = (await response.json()) as TokenResponse;
    setAccessToken(tokenData.access_token);
    lifecycleHandlers.onTokenRefreshed?.(tokenData);
    return tokenData;
  })().finally(() => {
    refreshInFlight = null;
  });

  return refreshInFlight;
}

export interface ApiRequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  auth?: boolean;
  retryOnUnauthorized?: boolean;
  signal?: AbortSignal;
}

export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const {
    method = 'GET',
    body,
    auth = true,
    retryOnUnauthorized = true,
    signal,
  } = options;

  const execute = async (): Promise<Response> => {
    const headers: Record<string, string> = {
      Accept: 'application/json',
    };
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
    }
    if (auth && accessTokenInMemory) {
      headers.Authorization = `Bearer ${accessTokenInMemory}`;
    }

    try {
      return await fetch(buildApiUrl(path), {
        method,
        credentials: 'include',
        headers,
        body: body !== undefined ? JSON.stringify(body) : undefined,
        signal,
      });
    } catch (networkErr) {
      console.error(`[httpClient] Network error on ${method} ${path}:`, networkErr);
      throw new ApiError(0, 'NETWORK_ERROR', 'No se pudo conectar con el servidor.');
    }
  };

  let response = await execute();

  if (response.status === 401 && auth && retryOnUnauthorized) {
    // Queue concurrent 401 calls behind a single refresh round-trip
    await executeSingleFlightRefresh();
    response = await execute();
  }

  if (!response.ok) {
    const apiError = await parseErrorResponse(response);
    console.error(`[httpClient] ${method} ${path} failed (${apiError.status} ${apiError.code})`);
    if (response.status === 401 && auth) {
      clearAccessToken();
      lifecycleHandlers.onSessionExpired?.();
    }
    throw apiError;
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}
