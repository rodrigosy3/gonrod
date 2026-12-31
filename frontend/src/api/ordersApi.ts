import { apiRequest, isMockModeEnabled } from './httpClient';
import {
  mockAddOrderPayment,
  mockCancelOrder,
  mockCreateOrder,
  mockGetOrder,
  mockListOrders,
  mockMarkOrderPrinted,
  mockUpdateOperationalStatus,
} from './mocks/mockPosApi';
import type {
  OperationalStatus,
  OrderCancelRequest,
  OrderCreateRequest,
  OrderDetailResponse,
  OrderOperationalStatusUpdateRequest,
  OrderSummaryResponse,
  PaymentCreateInput,
  PaymentStatus,
} from './types';

export interface ListOrdersParams {
  business_date?: string;
  order_number?: number;
  operational_status?: OperationalStatus;
  payment_status?: PaymentStatus;
  is_printed?: boolean;
}

function buildOrdersQuery(params?: ListOrdersParams): string {
  if (!params) {
    return '';
  }
  const search = new URLSearchParams();
  if (params.business_date) {
    search.set('business_date', params.business_date);
  }
  if (params.order_number !== undefined) {
    search.set('order_number', String(params.order_number));
  }
  if (params.operational_status) {
    search.set('operational_status', params.operational_status);
  }
  if (params.payment_status) {
    search.set('payment_status', params.payment_status);
  }
  if (params.is_printed !== undefined) {
    search.set('is_printed', String(params.is_printed));
  }
  const serialized = search.toString();
  return serialized ? `?${serialized}` : '';
}

export const ordersApi = {
  async createOrder(payload: OrderCreateRequest): Promise<OrderDetailResponse> {
    if (isMockModeEnabled()) {
      return mockCreateOrder(payload);
    }
    return apiRequest<OrderDetailResponse>('/orders', {
      method: 'POST',
      body: payload,
    });
  },

  async listOrders(
    params?: ListOrdersParams,
    signal?: AbortSignal,
  ): Promise<OrderSummaryResponse[]> {
    if (isMockModeEnabled()) {
      return mockListOrders(params);
    }
    return apiRequest<OrderSummaryResponse[]>(`/orders${buildOrdersQuery(params)}`, {
      method: 'GET',
      signal,
    });
  },

  async getOrder(orderId: string, signal?: AbortSignal): Promise<OrderDetailResponse> {
    if (isMockModeEnabled()) {
      return mockGetOrder(orderId);
    }
    return apiRequest<OrderDetailResponse>(`/orders/${encodeURIComponent(orderId)}`, {
      method: 'GET',
      signal,
    });
  },

  async updateOperationalStatus(
    orderId: string,
    payload: OrderOperationalStatusUpdateRequest,
  ): Promise<OrderDetailResponse> {
    if (isMockModeEnabled()) {
      return mockUpdateOperationalStatus(orderId, payload);
    }
    return apiRequest<OrderDetailResponse>(
      `/orders/${encodeURIComponent(orderId)}/operational-status`,
      {
        method: 'PATCH',
        body: payload,
      },
    );
  },

  async markPrinted(orderId: string): Promise<OrderDetailResponse> {
    if (isMockModeEnabled()) {
      return mockMarkOrderPrinted(orderId);
    }
    return apiRequest<OrderDetailResponse>(
      `/orders/${encodeURIComponent(orderId)}/mark-printed`,
      {
        method: 'PATCH',
      },
    );
  },

  async addPayment(orderId: string, payload: PaymentCreateInput): Promise<OrderDetailResponse> {
    if (isMockModeEnabled()) {
      return mockAddOrderPayment(orderId, payload);
    }
    return apiRequest<OrderDetailResponse>(
      `/orders/${encodeURIComponent(orderId)}/payments`,
      {
        method: 'POST',
        body: payload,
      },
    );
  },

  async cancelOrder(orderId: string, payload: OrderCancelRequest): Promise<OrderDetailResponse> {
    if (isMockModeEnabled()) {
      return mockCancelOrder(orderId, payload);
    }
    return apiRequest<OrderDetailResponse>(
      `/orders/${encodeURIComponent(orderId)}/cancel`,
      {
        method: 'POST',
        body: payload,
      },
    );
  },
};
