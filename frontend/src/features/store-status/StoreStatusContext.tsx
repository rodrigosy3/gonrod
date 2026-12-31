import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { ApiError } from '../../api/httpClient';
import { storeApi } from '../../api/storeApi';
import type {
  CloseStoreSessionRequest,
  InventorySummaryResponse,
  OpenStoreSessionRequest,
  StartStorePauseRequest,
  StoreStatusResponse,
} from '../../api/types';
import { useRealtimeEvents } from '../../realtime/useRealtimeEvents';
import { useAuth } from '../auth/AuthContext';

export interface StoreStatusContextValue {
  storeStatus: StoreStatusResponse | null;
  storeLoading: boolean;
  storeError: string | null;
  inventorySummary: InventorySummaryResponse | null;
  inventoryLoading: boolean;
  inventoryError: string | null;
  refreshStoreStatus: () => Promise<void>;
  refreshInventorySummary: () => Promise<void>;
  openStore: (payload?: OpenStoreSessionRequest) => Promise<void>;
  closeStore: (payload?: CloseStoreSessionRequest) => Promise<void>;
  startPause: (payload?: StartStorePauseRequest) => Promise<void>;
  resumePause: () => Promise<void>;
}

const StoreStatusContext = createContext<StoreStatusContextValue | null>(null);

export interface StoreStatusProviderProps {
  children: ReactNode;
}

export function StoreStatusProvider({ children }: StoreStatusProviderProps) {
  const { status: authStatus } = useAuth();

  const [storeStatus, setStoreStatus] = useState<StoreStatusResponse | null>(null);
  const [storeLoading, setStoreLoading] = useState(false);
  const [storeError, setStoreError] = useState<string | null>(null);

  const [inventorySummary, setInventorySummary] = useState<InventorySummaryResponse | null>(null);
  const [inventoryLoading, setInventoryLoading] = useState(false);
  const [inventoryError, setInventoryError] = useState<string | null>(null);

  const refreshStoreStatus = useCallback(async () => {
    setStoreLoading(true);
    setStoreError(null);
    try {
      const data = await storeApi.getStatus();
      setStoreStatus(data);
    } catch (err) {
      console.error('[StoreStatusProvider] Failed to fetch /store/status:', err);
      setStoreError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo consultar el estado de la tienda.',
      );
    } finally {
      setStoreLoading(false);
    }
  }, []);

  const refreshInventorySummary = useCallback(async () => {
    setInventoryLoading(true);
    setInventoryError(null);
    try {
      const data = await storeApi.getInventorySummary();
      setInventorySummary(data);
    } catch (err) {
      console.error('[StoreStatusProvider] Failed to fetch /inventory/summary:', err);
      setInventoryError(
        err instanceof ApiError
          ? err.message
          : 'No se pudo consultar el resumen de inventario.',
      );
    } finally {
      setInventoryLoading(false);
    }
  }, []);

  useEffect(() => {
    if (authStatus === 'authenticated') {
      void Promise.all([refreshStoreStatus(), refreshInventorySummary()]);
    } else if (authStatus === 'unauthenticated') {
      setStoreStatus(null);
      setStoreError(null);
      setInventorySummary(null);
      setInventoryError(null);
    }
  }, [authStatus, refreshStoreStatus, refreshInventorySummary]);

  // Live hydration on backend WebSocket push events
  useRealtimeEvents(['store.state_changed'], (event) => {
    if (event.event !== 'store.state_changed') {
      return;
    }
    setStoreStatus((prev) =>
      prev
        ? {
            ...prev,
            business_date: event.business_date,
            is_open: event.data.is_open,
            is_paused: event.data.is_paused,
          }
        : prev,
    );
    void refreshStoreStatus();
  });

  useRealtimeEvents(['stock.updated'], () => {
    void refreshInventorySummary();
  });

  const openStore = useCallback(
    async (payload?: OpenStoreSessionRequest) => {
      await storeApi.openSession(payload);
      await refreshStoreStatus();
    },
    [refreshStoreStatus],
  );

  const closeStore = useCallback(
    async (payload?: CloseStoreSessionRequest) => {
      await storeApi.closeSession(payload);
      await refreshStoreStatus();
    },
    [refreshStoreStatus],
  );

  const startPause = useCallback(
    async (payload?: StartStorePauseRequest) => {
      await storeApi.startPause(payload);
      await refreshStoreStatus();
    },
    [refreshStoreStatus],
  );

  const resumePause = useCallback(async () => {
    await storeApi.resumePause();
    await refreshStoreStatus();
  }, [refreshStoreStatus]);

  const value = useMemo<StoreStatusContextValue>(
    () => ({
      storeStatus,
      storeLoading,
      storeError,
      inventorySummary,
      inventoryLoading,
      inventoryError,
      refreshStoreStatus,
      refreshInventorySummary,
      openStore,
      closeStore,
      startPause,
      resumePause,
    }),
    [
      storeStatus,
      storeLoading,
      storeError,
      inventorySummary,
      inventoryLoading,
      inventoryError,
      refreshStoreStatus,
      refreshInventorySummary,
      openStore,
      closeStore,
      startPause,
      resumePause,
    ],
  );

  return <StoreStatusContext.Provider value={value}>{children}</StoreStatusContext.Provider>;
}

export function useStoreStatus(): StoreStatusContextValue {
  const ctx = useContext(StoreStatusContext);
  if (!ctx) {
    throw new Error('useStoreStatus debe utilizarse dentro de StoreStatusProvider.');
  }
  return ctx;
}
