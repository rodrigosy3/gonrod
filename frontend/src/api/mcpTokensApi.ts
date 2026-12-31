import { apiRequest, isMockModeEnabled } from './httpClient';
import {
  mockCreateMcpToken,
  mockListMcpTokens,
  mockRevokeMcpToken,
} from './mocks/mockOpsApi';
import type {
  McpTokenCreatedResponse,
  McpTokenCreateRequest,
  McpTokenItemResponse,
} from './types';

export const mcpTokensApi = {
  async listTokens(signal?: AbortSignal): Promise<McpTokenItemResponse[]> {
    if (isMockModeEnabled()) {
      return mockListMcpTokens();
    }
    return apiRequest<McpTokenItemResponse[]>('/mcp-tokens', {
      method: 'GET',
      signal,
    });
  },

  async createToken(payload: McpTokenCreateRequest): Promise<McpTokenCreatedResponse> {
    if (isMockModeEnabled()) {
      return mockCreateMcpToken(payload);
    }
    return apiRequest<McpTokenCreatedResponse>('/mcp-tokens', {
      method: 'POST',
      body: payload,
    });
  },

  async revokeToken(tokenId: string): Promise<void> {
    if (isMockModeEnabled()) {
      return mockRevokeMcpToken(tokenId);
    }
    return apiRequest<void>(`/mcp-tokens/${encodeURIComponent(tokenId)}`, {
      method: 'DELETE',
    });
  },
};
