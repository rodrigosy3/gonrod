import { apiRequest, isMockModeEnabled } from './httpClient';
import { mockGetMonthlyReport, mockSendDailyTelegram } from './mocks/mockOpsApi';
import type {
  MonthlyReportDTO,
  SendDailyTelegramRequest,
  TelegramDeliveryResponse,
} from './types';

export const reportsApi = {
  async getMonthlyReport(
    year: number,
    month: number,
    signal?: AbortSignal,
  ): Promise<MonthlyReportDTO> {
    if (isMockModeEnabled()) {
      return mockGetMonthlyReport(year, month);
    }
    const query = `?year=${encodeURIComponent(String(year))}&month=${encodeURIComponent(String(month))}`;
    return apiRequest<MonthlyReportDTO>(`/reports/monthly${query}`, {
      method: 'GET',
      signal,
    });
  },

  async sendDailyTelegram(
    payload?: SendDailyTelegramRequest,
  ): Promise<TelegramDeliveryResponse> {
    if (isMockModeEnabled()) {
      return mockSendDailyTelegram();
    }
    return apiRequest<TelegramDeliveryResponse>('/reports/telegram/send-daily', {
      method: 'POST',
      body: payload ?? {},
    });
  },
};
