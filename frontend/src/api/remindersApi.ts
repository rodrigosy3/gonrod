import { apiRequest, isMockModeEnabled } from './httpClient';
import {
  mockCreateReminder,
  mockListReminders,
  mockUpdateReminder,
} from './mocks/mockOpsApi';
import type {
  InvoiceReminderCreateRequest,
  InvoiceReminderResponse,
  InvoiceReminderStatus,
  InvoiceReminderUpdateRequest,
} from './types';

export interface ListRemindersParams {
  status?: InvoiceReminderStatus;
  business_date?: string;
}

export const remindersApi = {
  async listReminders(
    params?: ListRemindersParams,
    signal?: AbortSignal,
  ): Promise<InvoiceReminderResponse[]> {
    if (isMockModeEnabled()) {
      return mockListReminders(params?.status);
    }
    const search = new URLSearchParams();
    if (params?.status) {
      search.set('status', params.status);
    }
    if (params?.business_date) {
      search.set('business_date', params.business_date);
    }
    const qs = search.toString();
    return apiRequest<InvoiceReminderResponse[]>(`/billing-reminders${qs ? `?${qs}` : ''}`, {
      method: 'GET',
      signal,
    });
  },

  async createReminder(
    payload: InvoiceReminderCreateRequest,
  ): Promise<InvoiceReminderResponse> {
    if (isMockModeEnabled()) {
      return mockCreateReminder(payload);
    }
    return apiRequest<InvoiceReminderResponse>('/billing-reminders', {
      method: 'POST',
      body: payload,
    });
  },

  async updateReminder(
    reminderId: string,
    payload: InvoiceReminderUpdateRequest,
  ): Promise<InvoiceReminderResponse> {
    if (isMockModeEnabled()) {
      return mockUpdateReminder(reminderId, payload);
    }
    return apiRequest<InvoiceReminderResponse>(
      `/billing-reminders/${encodeURIComponent(reminderId)}`,
      {
        method: 'PATCH',
        body: payload,
      },
    );
  },
};
