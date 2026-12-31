import { useCallback, useEffect, useState } from 'react';
import { ApiError } from '../api/httpClient';
import { ordersApi } from '../api/ordersApi';
import type { MoneyString, OrderCreateRequest, OrderDetailResponse } from '../api/types';
import { indexedDbStore, type StoredOrderDraft } from './indexedDbStore';

export function generateClientOperationId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  // RFC 4122 v4 fallback
  const bytes = new Uint8Array(16);
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function isNetworkFailure(err: unknown): boolean {
  if (err instanceof TypeError) {
    return true;
  }
  if (err instanceof ApiError && (err.status === 0 || err.code === 'NETWORK_ERROR')) {
    return true;
  }
  return false;
}

export type DraftSubmitResult =
  | {
      ok: true;
      order: OrderDetailResponse;
    }
  | {
      ok: false;
      offlineSaved: true;
      clientOperationId: string;
      errorMessage: string;
    }
  | {
      ok: false;
      offlineSaved: false;
      errorMessage: string;
    };

export interface UseOrderDraftQueueResult {
  pendingDrafts: StoredOrderDraft[];
  retryingId: string | null;
  submitOrder: (
    payload: OrderCreateRequest,
    meta: { summaryLabel: string; estimatedTotal: MoneyString },
  ) => Promise<DraftSubmitResult>;
  retryDraft: (clientOperationId: string) => Promise<DraftSubmitResult>;
  discardDraft: (clientOperationId: string) => Promise<void>;
  refreshDrafts: () => Promise<void>;
}

export function useOrderDraftQueue(): UseOrderDraftQueueResult {
  const [pendingDrafts, setPendingDrafts] = useState<StoredOrderDraft[]>([]);
  const [retryingId, setRetryingId] = useState<string | null>(null);

  const refreshDrafts = useCallback(async () => {
    const drafts = await indexedDbStore.listOrderDrafts();
    setPendingDrafts(drafts);
  }, []);

  useEffect(() => {
    void refreshDrafts();
  }, [refreshDrafts]);

  const submitOrder = useCallback(
    async (
      payload: OrderCreateRequest,
      meta: { summaryLabel: string; estimatedTotal: MoneyString },
    ): Promise<DraftSubmitResult> => {
      const clientOperationId = payload.client_operation_id || generateClientOperationId();
      const payloadWithId: OrderCreateRequest = {
        ...payload,
        client_operation_id: clientOperationId,
      };

      const draftRecord: StoredOrderDraft = {
        client_operation_id: clientOperationId,
        payload: payloadWithId,
        summaryLabel: meta.summaryLabel,
        estimatedTotal: meta.estimatedTotal,
        createdAt: new Date().toISOString(),
        lastError: null,
        retryCount: 0,
      };

      // Persist before transmission so micro-outages preserve client_operation_id
      await indexedDbStore.saveOrderDraft(draftRecord);

      try {
        const order = await ordersApi.createOrder(payloadWithId);
        await indexedDbStore.deleteOrderDraft(clientOperationId);
        await refreshDrafts();
        return { ok: true, order };
      } catch (err) {
        console.error('[useOrderDraftQueue] Order submission failed:', err);
        if (isNetworkFailure(err)) {
          const message =
            'Sin conexión con el servidor. El borrador se guardó localmente para reintentar sin duplicar.';
          await indexedDbStore.saveOrderDraft({
            ...draftRecord,
            lastError: message,
          });
          await refreshDrafts();
          return {
            ok: false,
            offlineSaved: true,
            clientOperationId,
            errorMessage: message,
          };
        }

        // Validation / business conflict: remove draft to avoid replaying invalid payload
        await indexedDbStore.deleteOrderDraft(clientOperationId);
        await refreshDrafts();
        return {
          ok: false,
          offlineSaved: false,
          errorMessage:
            err instanceof ApiError
              ? err.message
              : 'No se pudo registrar el pedido. Intenta nuevamente.',
        };
      }
    },
    [refreshDrafts],
  );

  const retryDraft = useCallback(
    async (clientOperationId: string): Promise<DraftSubmitResult> => {
      const existing = await indexedDbStore.getOrderDraft(clientOperationId);
      if (!existing) {
        await refreshDrafts();
        return {
          ok: false,
          offlineSaved: false,
          errorMessage: 'El borrador seleccionado ya no existe.',
        };
      }

      setRetryingId(clientOperationId);
      try {
        // Re-submit using the exact persisted client_operation_id for backend idempotency
        const order = await ordersApi.createOrder(existing.payload);
        await indexedDbStore.deleteOrderDraft(clientOperationId);
        await refreshDrafts();
        return { ok: true, order };
      } catch (err) {
        console.error('[useOrderDraftQueue] Draft retry failed:', err);
        if (isNetworkFailure(err)) {
          const message =
            'Aún sin conexión. El borrador sigue guardado con el mismo identificador de operación.';
          await indexedDbStore.saveOrderDraft({
            ...existing,
            retryCount: existing.retryCount + 1,
            lastError: message,
          });
          await refreshDrafts();
          return {
            ok: false,
            offlineSaved: true,
            clientOperationId,
            errorMessage: message,
          };
        }

        await indexedDbStore.deleteOrderDraft(clientOperationId);
        await refreshDrafts();
        return {
          ok: false,
          offlineSaved: false,
          errorMessage:
            err instanceof ApiError
              ? err.message
              : 'El servidor rechazó el borrador al reintentarlo.',
        };
      } finally {
        setRetryingId(null);
      }
    },
    [refreshDrafts],
  );

  const discardDraft = useCallback(
    async (clientOperationId: string) => {
      await indexedDbStore.deleteOrderDraft(clientOperationId);
      await refreshDrafts();
    },
    [refreshDrafts],
  );

  return {
    pendingDrafts,
    retryingId,
    submitOrder,
    retryDraft,
    discardDraft,
    refreshDrafts,
  };
}
