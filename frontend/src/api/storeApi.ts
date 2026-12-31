import { apiRequest, isMockModeEnabled } from './httpClient';
import {
  mockCloseStoreSession,
  mockGetInventorySummary,
  mockGetStoreStatus,
  mockOpenStoreSession,
  mockResumeStorePause,
  mockStartStorePause,
} from './mocks/mockApi';
import {
  mockGetBusinessSettings,
  mockGetReportSchedules,
  mockUpdateBusinessSettings,
  mockUpdateReportSchedules,
} from './mocks/mockOpsApi';
import type {
  BusinessSettingsResponse,
  BusinessSettingsUpdateRequest,
  CloseStoreSessionRequest,
  InventorySummaryResponse,
  OpenStoreSessionRequest,
  ReportScheduleItemResponse,
  ReportSchedulesUpdateRequest,
  StartStorePauseRequest,
  StorePauseResponse,
  StoreSessionResponse,
  StoreStatusResponse,
} from './types';

export const storeApi = {
  async getStatus(): Promise<StoreStatusResponse> {
    if (isMockModeEnabled()) {
      return mockGetStoreStatus();
    }
    return apiRequest<StoreStatusResponse>('/store/status', {
      method: 'GET',
    });
  },

  async openSession(payload?: OpenStoreSessionRequest): Promise<StoreSessionResponse> {
    if (isMockModeEnabled()) {
      return mockOpenStoreSession(payload);
    }
    return apiRequest<StoreSessionResponse>('/store/sessions/open', {
      method: 'POST',
      body: payload ?? {},
    });
  },

  async closeSession(payload?: CloseStoreSessionRequest): Promise<StoreSessionResponse> {
    if (isMockModeEnabled()) {
      return mockCloseStoreSession(payload);
    }
    return apiRequest<StoreSessionResponse>('/store/sessions/close', {
      method: 'POST',
      body: payload ?? {},
    });
  },

  async startPause(payload?: StartStorePauseRequest): Promise<StorePauseResponse> {
    if (isMockModeEnabled()) {
      return mockStartStorePause(payload);
    }
    return apiRequest<StorePauseResponse>('/store/pauses/start', {
      method: 'POST',
      body: payload ?? {},
    });
  },

  async resumePause(): Promise<StorePauseResponse> {
    if (isMockModeEnabled()) {
      return mockResumeStorePause();
    }
    return apiRequest<StorePauseResponse>('/store/pauses/resume', {
      method: 'POST',
    });
  },

  async getInventorySummary(): Promise<InventorySummaryResponse> {
    if (isMockModeEnabled()) {
      return mockGetInventorySummary();
    }
    return apiRequest<InventorySummaryResponse>('/inventory/summary', {
      method: 'GET',
    });
  },

  async getSettings(signal?: AbortSignal): Promise<BusinessSettingsResponse> {
    if (isMockModeEnabled()) {
      return mockGetBusinessSettings();
    }
    return apiRequest<BusinessSettingsResponse>('/store/settings', {
      method: 'GET',
      signal,
    });
  },

  async updateSettings(
    payload: BusinessSettingsUpdateRequest,
  ): Promise<BusinessSettingsResponse> {
    if (isMockModeEnabled()) {
      return mockUpdateBusinessSettings(payload);
    }
    return apiRequest<BusinessSettingsResponse>('/store/settings', {
      method: 'PUT',
      body: payload,
    });
  },

  async getReportSchedules(signal?: AbortSignal): Promise<ReportScheduleItemResponse[]> {
    if (isMockModeEnabled()) {
      return mockGetReportSchedules();
    }
    return apiRequest<ReportScheduleItemResponse[]>('/store/report-schedules', {
      method: 'GET',
      signal,
    });
  },

  async updateReportSchedules(
    payload: ReportSchedulesUpdateRequest,
  ): Promise<ReportScheduleItemResponse[]> {
    if (isMockModeEnabled()) {
      return mockUpdateReportSchedules(payload);
    }
    return apiRequest<ReportScheduleItemResponse[]>('/store/report-schedules', {
      method: 'PUT',
      body: payload,
    });
  },
};
