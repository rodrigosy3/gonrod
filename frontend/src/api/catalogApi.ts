import { apiRequest, isMockModeEnabled } from './httpClient';
import { mockGetCatalog } from './mocks/mockPosApi';
import type { CatalogResponse } from './types';

export const catalogApi = {
  async getCatalog(signal?: AbortSignal): Promise<CatalogResponse> {
    if (isMockModeEnabled()) {
      return mockGetCatalog();
    }
    return apiRequest<CatalogResponse>('/catalog', {
      method: 'GET',
      signal,
    });
  },
};
