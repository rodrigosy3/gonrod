import type {
  AuthUserSummary,
  InventorySummaryResponse,
  SessionItemResponse,
  StoreStatusResponse,
} from '../types';

export const MOCK_USERS: Record<string, AuthUserSummary> = {
  owner: {
    id: '11111111-1111-4111-8111-111111111111',
    username: 'owner',
    full_name: 'Propietaria Gonrod',
    role: 'OWNER',
  },
  admin: {
    id: '22222222-2222-4222-8222-222222222222',
    username: 'admin',
    full_name: 'Administrador Técnico',
    role: 'ADMIN',
  },
  cashier: {
    id: '33333333-3333-4333-8333-333333333333',
    username: 'cashier',
    full_name: 'Caja Mostrador',
    role: 'CASHIER',
  },
  waiter: {
    id: '44444444-4444-4444-8444-444444444444',
    username: 'waiter',
    full_name: 'Mozo Salón',
    role: 'WAITER',
  },
};

export function createInitialMockSessions(): SessionItemResponse[] {
  const now = new Date();
  const expires = new Date(now.getTime() + 30 * 24 * 60 * 60 * 1000);
  const earlier = new Date(now.getTime() - 4 * 60 * 60 * 1000);
  return [
    {
      id: 'aaaa1111-1111-4111-8111-111111111111',
      device_label: 'Laptop Caja Windows — PWA',
      ip_address: '127.0.0.1',
      created_at: now.toISOString(),
      expires_at: expires.toISOString(),
      is_current: true,
    },
    {
      id: 'bbbb2222-2222-4222-8222-222222222222',
      device_label: 'Samsung S24 FE — Android PWA',
      ip_address: '192.168.1.42',
      created_at: earlier.toISOString(),
      expires_at: expires.toISOString(),
      is_current: false,
    },
  ];
}

export function createInitialMockStoreStatus(): StoreStatusResponse {
  return {
    business_date: new Date().toISOString().slice(0, 10),
    is_open: true,
    active_session: {
      id: 'cccc3333-3333-4333-8333-333333333333',
      opened_at: new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString(),
      opening_cash_amount: '50.00',
    },
    suggested_opening_cash: '50.00',
    is_paused: false,
    active_pause: null,
    is_non_working_day: false,
    mcp_enabled: true,
  };
}

export function createInitialMockInventorySummary(): InventorySummaryResponse {
  const today = new Date().toISOString().slice(0, 10);
  const inThreeDays = new Date(Date.now() + 3 * 24 * 60 * 60 * 1000).toISOString().slice(0, 10);
  return {
    badges: {
      has_negative_stock: false,
      has_expired_dough_batches: false,
      has_low_stock: true,
    },
    dough_stocks: [
      {
        id: 'd1111111-1111-4111-8111-111111111111',
        size_code: 'PERSONAL',
        current_stock: 14,
        min_stock_alert: 5,
        active_batches: [
          {
            id: 'b1111111-1111-4111-8111-111111111111',
            produced_date: today,
            original_expires_at: inThreeDays,
            expires_at: inThreeDays,
            initial_qty: 20,
            remaining_qty: 14,
            is_expired_pending_review: false,
          },
        ],
      },
      {
        id: 'd2222222-2222-4222-8222-222222222222',
        size_code: 'MEDIUM',
        current_stock: 12,
        min_stock_alert: 5,
        active_batches: [],
      },
      {
        id: 'd3333333-3333-4333-8333-333333333333',
        size_code: 'FAMILIAR',
        current_stock: 18,
        min_stock_alert: 6,
        active_batches: [],
      },
    ],
    box_stocks: [
      {
        id: 'x1111111-1111-4111-8111-111111111111',
        size_code: 'PERSONAL',
        current_stock: 25,
        min_stock_alert: 10,
      },
      {
        id: 'x2222222-2222-4222-8222-222222222222',
        size_code: 'MEDIUM',
        current_stock: 8,
        min_stock_alert: 10,
      },
      {
        id: 'x3333333-3333-4333-8333-333333333333',
        size_code: 'FAMILIAR',
        current_stock: 30,
        min_stock_alert: 12,
      },
    ],
    tracked_ingredients: [
      {
        id: 'i1111111-1111-4111-8111-111111111111',
        name: 'Queso Mozzarella',
        stock_unit: 'GRAMS',
        current_stock: 2400,
        min_stock_alert: 1500,
      },
    ],
  };
}
