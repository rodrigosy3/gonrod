import { apiRequest, isMockModeEnabled } from './httpClient';
import { mockListAuditLogs } from './mocks/mockOpsApi';
import type { AuditLogListResponse } from './types';

export interface ListAuditLogsParams {
  limit?: number;
  offset?: number;
  action?: string;
}

export const auditApi = {
  async listAuditLogs(
    params?: ListAuditLogsParams,
    signal?: AbortSignal,
  ): Promise<AuditLogListResponse> {
    if (isMockModeEnabled()) {
      return mockListAuditLogs();
    }
    const search = new URLSearchParams();
    if (params?.limit !== undefined) {
      search.set('limit', String(params.limit));
    }
    if (params?.offset !== undefined) {
      search.set('offset', String(params.offset));
    }
    if (params?.action && params.action.trim().length > 0) {
      search.set('action', params.action.trim());
    }
    const qs = search.toString();
    return apiRequest<AuditLogListResponse>(`/audit-logs${qs ? `?${qs}` : ''}`, {
      method: 'GET',
      signal,
    });
  },
};
