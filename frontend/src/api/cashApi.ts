import { apiRequest, isMockModeEnabled } from './httpClient';
import {
  mockGetDailyCashSummary,
  mockListExpenses,
  mockRegisterExpense,
  mockVerifyOrReclassifyYape,
  mockVoidPayment,
} from './mocks/mockOpsApi';
import type {
  DailyCashSummaryResponse,
  ExpenseCreateRequest,
  ExpenseResponse,
  OrderPaymentResponse,
  PaymentVoidRequest,
} from './types';

export const cashApi = {
  async getDailySummary(
    businessDate?: string,
    signal?: AbortSignal,
  ): Promise<DailyCashSummaryResponse> {
    if (isMockModeEnabled()) {
      return mockGetDailyCashSummary();
    }
    const query = businessDate ? `?business_date=${encodeURIComponent(businessDate)}` : '';
    return apiRequest<DailyCashSummaryResponse>(`/cash/daily-summary${query}`, {
      method: 'GET',
      signal,
    });
  },

  async verifyOrReclassifyYape(paymentId: string): Promise<OrderPaymentResponse> {
    if (isMockModeEnabled()) {
      return mockVerifyOrReclassifyYape(paymentId);
    }
    return apiRequest<OrderPaymentResponse>(
      `/cash/payments/${encodeURIComponent(paymentId)}/verify-yape`,
      {
        method: 'POST',
      },
    );
  },

  async voidPayment(
    paymentId: string,
    payload?: PaymentVoidRequest,
  ): Promise<OrderPaymentResponse> {
    if (isMockModeEnabled()) {
      return mockVoidPayment(paymentId);
    }
    return apiRequest<OrderPaymentResponse>(
      `/cash/payments/${encodeURIComponent(paymentId)}/void`,
      {
        method: 'POST',
        body: payload ?? {},
      },
    );
  },

  async listExpenses(
    businessDate?: string,
    signal?: AbortSignal,
  ): Promise<ExpenseResponse[]> {
    if (isMockModeEnabled()) {
      return mockListExpenses();
    }
    const query = businessDate ? `?business_date=${encodeURIComponent(businessDate)}` : '';
    return apiRequest<ExpenseResponse[]>(`/cash/expenses${query}`, {
      method: 'GET',
      signal,
    });
  },

  async registerExpense(payload: ExpenseCreateRequest): Promise<ExpenseResponse> {
    if (isMockModeEnabled()) {
      return mockRegisterExpense(payload);
    }
    return apiRequest<ExpenseResponse>('/cash/expenses', {
      method: 'POST',
      body: payload,
    });
  },
};
