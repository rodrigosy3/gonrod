import { apiRequest, isMockModeEnabled } from './httpClient';
import { mockGetInventorySummary } from './mocks/mockApi';
import {
  mockCreateWasteLog,
  mockDiscardDoughBatch,
  mockExtendDoughBatch,
  mockListWasteLogs,
  mockReconcileIngredientStock,
  mockRegisterBoxMovement,
  mockRegisterDoughBatch,
  mockRegisterIngredientMolds,
} from './mocks/mockOpsApi';
import type {
  BoxMovementCreateRequest,
  BoxMovementResponse,
  DoughBatchCreateRequest,
  DoughBatchDiscardRequest,
  DoughBatchDiscardResponse,
  DoughBatchExtendRequest,
  DoughBatchResponse,
  IngredientMoldsRequest,
  IngredientMovementResponse,
  IngredientReconcileRequest,
  InventorySummaryResponse,
  WasteLogCreateRequest,
  WasteLogResponse,
} from './types';

export const inventoryApi = {
  async getSummary(signal?: AbortSignal): Promise<InventorySummaryResponse> {
    if (isMockModeEnabled()) {
      return mockGetInventorySummary();
    }
    return apiRequest<InventorySummaryResponse>('/inventory/summary', {
      method: 'GET',
      signal,
    });
  },

  async registerDoughBatch(payload: DoughBatchCreateRequest): Promise<DoughBatchResponse> {
    if (isMockModeEnabled()) {
      return mockRegisterDoughBatch(payload);
    }
    return apiRequest<DoughBatchResponse>('/inventory/dough-batches', {
      method: 'POST',
      body: payload,
    });
  },

  async extendDoughBatch(
    batchId: string,
    payload: DoughBatchExtendRequest,
  ): Promise<DoughBatchResponse> {
    if (isMockModeEnabled()) {
      return mockExtendDoughBatch(batchId, payload);
    }
    return apiRequest<DoughBatchResponse>(
      `/inventory/dough-batches/${encodeURIComponent(batchId)}/extend`,
      {
        method: 'POST',
        body: payload,
      },
    );
  },

  async discardDoughBatch(
    batchId: string,
    payload: DoughBatchDiscardRequest,
  ): Promise<DoughBatchDiscardResponse> {
    if (isMockModeEnabled()) {
      return mockDiscardDoughBatch(batchId, payload);
    }
    return apiRequest<DoughBatchDiscardResponse>(
      `/inventory/dough-batches/${encodeURIComponent(batchId)}/discard`,
      {
        method: 'POST',
        body: payload,
      },
    );
  },

  async registerBoxMovement(payload: BoxMovementCreateRequest): Promise<BoxMovementResponse> {
    if (isMockModeEnabled()) {
      return mockRegisterBoxMovement(payload);
    }
    return apiRequest<BoxMovementResponse>('/inventory/boxes/movements', {
      method: 'POST',
      body: payload,
    });
  },

  async registerIngredientMolds(
    ingredientId: string,
    payload: IngredientMoldsRequest,
  ): Promise<IngredientMovementResponse> {
    if (isMockModeEnabled()) {
      return mockRegisterIngredientMolds(ingredientId, payload);
    }
    return apiRequest<IngredientMovementResponse>(
      `/inventory/ingredients/${encodeURIComponent(ingredientId)}/molds`,
      {
        method: 'POST',
        body: payload,
      },
    );
  },

  async reconcileIngredientStock(
    ingredientId: string,
    payload: IngredientReconcileRequest,
  ): Promise<IngredientMovementResponse> {
    if (isMockModeEnabled()) {
      return mockReconcileIngredientStock(ingredientId, payload);
    }
    return apiRequest<IngredientMovementResponse>(
      `/inventory/ingredients/${encodeURIComponent(ingredientId)}/reconcile`,
      {
        method: 'POST',
        body: payload,
      },
    );
  },

  async listWasteLogs(
    businessDate?: string,
    signal?: AbortSignal,
  ): Promise<WasteLogResponse[]> {
    if (isMockModeEnabled()) {
      return mockListWasteLogs();
    }
    const query = businessDate ? `?business_date=${encodeURIComponent(businessDate)}` : '';
    return apiRequest<WasteLogResponse[]>(`/inventory/waste-logs${query}`, {
      method: 'GET',
      signal,
    });
  },

  async createWasteLog(payload: WasteLogCreateRequest): Promise<WasteLogResponse> {
    if (isMockModeEnabled()) {
      return mockCreateWasteLog(payload);
    }
    return apiRequest<WasteLogResponse>('/inventory/waste-logs', {
      method: 'POST',
      body: payload,
    });
  },
};
