import { apiRequest, isMockModeEnabled } from './httpClient';
import { mockResolveDocument } from './mocks/mockPosApi';
import type { DocumentLookupResult, DocumentType } from './types';

export const lookupApi = {
  async resolveDocument(
    documentType: DocumentType,
    documentNumber: string,
    signal?: AbortSignal,
  ): Promise<DocumentLookupResult> {
    if (isMockModeEnabled()) {
      return mockResolveDocument(documentType, documentNumber);
    }
    return apiRequest<DocumentLookupResult>(
      `/lookup/document/${encodeURIComponent(documentType)}/${encodeURIComponent(documentNumber)}`,
      {
        method: 'GET',
        signal,
      },
    );
  },
};
