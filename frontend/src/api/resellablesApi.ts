import { apiRequest, isMockModeEnabled } from './httpClient';
import { mockDiscardResellable, mockListResellables } from './mocks/mockPosApi';
import type {
  ResellableDiscardRequest,
  ResellableDiscardResponse,
  ResellableItemResponse,
  ResellableStatus,
} from './types';

export const resellablesApi = {
  async listResellables(
    status?: ResellableStatus,
    signal?: AbortSignal,
  ): Promise<ResellableItemResponse[]> {
    if (isMockModeEnabled()) {
      return mockListResellables(status);
    }
    const query = status ? `?status=${encodeURIComponent(status)}` : '';
    return apiRequest<ResellableItemResponse[]>(`/resellables${query}`, {
      method: 'GET',
      signal,
    });
  },

  async discardResellable(
    resellableId: string,
    payload: ResellableDiscardRequest,
  ): Promise<ResellableDiscardResponse> {
    if (isMockModeEnabled()) {
      return mockDiscardResellable(resellableId, payload);
    }
    return apiRequest<ResellableDiscardResponse>(
      `/resellables/${encodeURIComponent(resellableId)}/discard`,
      {
        method: 'POST',
        body: payload,
      },
    );
  },
};
