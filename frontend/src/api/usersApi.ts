import { apiRequest, isMockModeEnabled } from './httpClient';
import {
  mockCreateUser,
  mockDeleteUser,
  mockListUsers,
  mockUpdateUser,
} from './mocks/mockOpsApi';
import type { UserCreateRequest, UserResponse, UserUpdateRequest } from './types';

export const usersApi = {
  async listUsers(signal?: AbortSignal): Promise<UserResponse[]> {
    if (isMockModeEnabled()) {
      return mockListUsers();
    }
    return apiRequest<UserResponse[]>('/users', {
      method: 'GET',
      signal,
    });
  },

  async createUser(payload: UserCreateRequest): Promise<UserResponse> {
    if (isMockModeEnabled()) {
      return mockCreateUser(payload);
    }
    return apiRequest<UserResponse>('/users', {
      method: 'POST',
      body: payload,
    });
  },

  async updateUser(userId: string, payload: UserUpdateRequest): Promise<UserResponse> {
    if (isMockModeEnabled()) {
      return mockUpdateUser(userId, payload);
    }
    return apiRequest<UserResponse>(`/users/${encodeURIComponent(userId)}`, {
      method: 'PATCH',
      body: payload,
    });
  },

  async deleteUser(userId: string): Promise<void> {
    if (isMockModeEnabled()) {
      return mockDeleteUser(userId);
    }
    return apiRequest<void>(`/users/${encodeURIComponent(userId)}`, {
      method: 'DELETE',
    });
  },
};
