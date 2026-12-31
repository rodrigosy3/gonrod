import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { AppRoutes } from '@/App';
import { resetHttpClientState } from '@/api/httpClient';
import type {
  BusinessSettingsResponse,
  CatalogResponse,
  DailyCashSummaryResponse,
  InventorySummaryResponse,
  McpTokenCreatedResponse,
  McpTokenItemResponse,
  MonthlyReportDTO,
  StoreStatusResponse,
  TokenResponse,
  UserResponse,
} from '@/api/types';
import { wsClient } from '@/realtime/wsClient';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: status === 204 ? undefined : { 'Content-Type': 'application/json' },
  });
}

function makeTokenResponse(
  role: 'OWNER' | 'ADMIN' | 'CASHIER' | 'WAITER',
): TokenResponse {
  return {
    access_token: `token-${role.toLowerCase()}`,
    token_type: 'bearer',
    expires_in: 3600,
    user: {
      id: `user-${role.toLowerCase()}`,
      username: role.toLowerCase(),
      full_name: `Usuario ${role}`,
      role,
    },
  };
}

function makeStoreStatus(): StoreStatusResponse {
  return {
    business_date: '2026-12-30',
    is_open: true,
    active_session: {
      id: 'sess-1',
      opened_at: '2026-12-30T18:00:00-05:00',
      opening_cash_amount: '50.00',
    },
    suggested_opening_cash: '50.00',
    is_paused: false,
    active_pause: null,
    is_non_working_day: false,
    mcp_enabled: true,
  };
}

function makeInventorySummary(): InventorySummaryResponse {
  return {
    badges: {
      has_negative_stock: true,
      has_expired_dough_batches: true,
      has_low_stock: false,
    },
    dough_stocks: [
      {
        id: 'ds-fam',
        size_code: 'FAMILIAR',
        current_stock: -2,
        min_stock_alert: 5,
        active_batches: [
          {
            id: 'batch-exp-1',
            produced_date: '2026-12-26',
            original_expires_at: '2026-12-29',
            expires_at: '2026-12-29',
            initial_qty: 10,
            remaining_qty: 3,
            is_expired_pending_review: true,
          },
        ],
      },
    ],
    box_stocks: [
      { id: 'box-fam', size_code: 'FAMILIAR', current_stock: 25, min_stock_alert: 10 },
    ],
    tracked_ingredients: [
      {
        id: 'ing-cheese',
        name: 'Queso Mozzarella',
        stock_unit: 'GRAMS',
        current_stock: 1800,
        min_stock_alert: 1500,
      },
    ],
  };
}

function makeBusinessSettings(): BusinessSettingsResponse {
  return {
    id: 1,
    timezone: 'America/Lima',
    business_day_cutoff_time: '04:00:00',
    reference_open_time: '18:00:00',
    reference_close_time: '23:00:00',
    post_close_grace_minutes: 60,
    non_working_days: [1],
    default_opening_cash: '50.00',
    dough_shelf_life_days: 3,
    telegram_reports_enabled: true,
    negative_stock_alert_hours: 4,
    mcp_enabled: true,
    mcp_confirm_cooldown_seconds: 5,
    updated_by: 'user-owner',
    updated_at: '2026-12-30T18:00:00-05:00',
  };
}

function makeMonthlyReport(): MonthlyReportDTO {
  return {
    period: {
      year: 2026,
      month: 12,
      start_date: '2026-12-01',
      end_date: '2026-12-31',
    },
    financials: {
      gross_sales_before_discounts: '9500.00',
      discounts_granted_total: '100.00',
      net_sales_collected: '9400.00',
      sales_by_method: { CASH: '5400.00', YAPE: '4000.00' },
      yape_change_total: '150.00',
      expenses_by_category: { INGREDIENTS: '2100.00' },
      expenses_total: '2100.00',
      net_cashflow: '7300.00',
    },
    operations: {
      total_orders: 210,
      orders_by_type: { DINE_IN: 80, TAKEOUT: 100, PICKUP: 30 },
      top_varieties: [{ name: 'Pepperoni', quantity: 90 }],
      pizzas_by_size: { PERSONAL: 40, MEDIUM: 60, FAMILIAR: 150 },
      half_and_half_count: 25,
      internal_consumption_count: 4,
      cancelled_orders_count: 2,
      resellable_recovered_vs_discarded: {
        recovered_sold_count: 5,
        discarded_count: 1,
        available_count: 0,
        recovered_amount: '160.00',
        recovery_rate_pct: '83.33',
      },
    },
    daily_breakdown: [
      {
        business_date: '2026-12-30',
        net_sales_collected: '540.00',
        expenses_total: '80.00',
        orders_count: 14,
        was_paused: false,
      },
    ],
    real_hours_metrics: {
      manual_sessions_count: 22,
      excluded_auto_timeout_count: 1,
      excluded_paused_sessions_count: 1,
      avg_open_time_local: '18:05',
      avg_close_time_local: '23:10',
      avg_duration_minutes: 305,
    },
    waste_informative_total: {
      count: 3,
      by_type: { DOUGH_EXPIRED: 2, OTHER: 1 },
      estimated_cost_total: '25.00',
    },
  };
}

describe('Handoff 08 — Cuadre diario, Inventario FIFO/Queso, Reporte A4 y Ajustes RBAC/PATs', () => {
  beforeEach(() => {
    resetHttpClientState();
    wsClient.disconnect();
    vi.spyOn(wsClient, 'connect').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
    document.body.classList.remove('printing-report-a4', 'printing-thermal-58mm');
    document.getElementById('gonrod-dynamic-print-page')?.remove();
  });

  it('reclasificar un pago CASH a YAPE actualiza instantáneamente los saldos de efectivo esperado y Yape', async () => {
    let summaryState: DailyCashSummaryResponse = {
      business_date: '2026-12-30',
      has_session_opened: true,
      opening_cash_amount: '50.00',
      default_opening_cash: '50.00',
      cash_sales: '100.00',
      yape_sales_verified: '40.00',
      yape_sales_pending: '0.00',
      yape_sales_total: '40.00',
      bank_transfer_sales: '0.00',
      card_sales: '0.00',
      total_net_sales: '140.00',
      yape_change_out: '0.00',
      cash_expenses: '10.00',
      yape_expenses: '0.00',
      other_expenses: '0.00',
      total_expenses: '10.00',
      expected_physical_cash: '140.00',
      expected_net_yape: '40.00',
      volume_metrics: {
        commercial_orders_count: 4,
        pizzas_sold_count: 5,
        pizzas_by_size: { FAMILIAR: 5 },
        internal_consumption_orders_count: 0,
        internal_consumption_pizzas_count: 0,
      },
      pending_yape_payments: [],
      reclassifiable_cash_payments: [
        {
          payment_id: 'pay-cash-99',
          order_id: 'ord-99',
          order_number: 9,
          created_at: '2026-12-30T20:10:00-05:00',
          amount: '30.00',
          items: ['1x Pepperoni Familiar'],
        },
      ],
      unpaid_orders: [],
    };

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = init?.method ?? 'GET';

      if (url.endsWith('/auth/refresh')) {
        return jsonResponse(makeTokenResponse('CASHIER'));
      }
      if (url.endsWith('/store/status')) {
        return jsonResponse(makeStoreStatus());
      }
      if (url.endsWith('/inventory/summary')) {
        return jsonResponse(makeInventorySummary());
      }
      if (url.includes('/cash/daily-summary')) {
        return jsonResponse(summaryState);
      }
      if (url.includes('/cash/expenses')) {
        return jsonResponse([]);
      }
      if (url.endsWith('/cash/payments/pay-cash-99/verify-yape') && method === 'POST') {
        summaryState = {
          ...summaryState,
          cash_sales: '70.00',
          yape_sales_verified: '70.00',
          yape_sales_total: '70.00',
          expected_physical_cash: '110.00',
          expected_net_yape: '70.00',
          reclassifiable_cash_payments: [],
        };
        return jsonResponse({
          id: 'pay-cash-99',
          order_id: 'ord-99',
          business_date: '2026-12-30',
          payment_method: 'YAPE',
          status: 'ACTIVE',
          amount: '30.00',
          cash_received: null,
          change_via_yape: '0.00',
          verification_status: 'VERIFIED',
          reclassified_from_method: 'CASH',
          verified_by: 'user-cashier',
          verified_at: '2026-12-30T20:15:00-05:00',
          created_at: '2026-12-30T20:10:00-05:00',
        });
      }
      return jsonResponse({}, 404);
    });

    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/cash']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    expect(await screen.findByTestId('expected-physical-cash')).toHaveTextContent('S/ 140.00');
    expect(screen.getByTestId('expected-net-yape')).toHaveTextContent('S/ 40.00');

    await user.click(screen.getByRole('button', { name: /Pasar a Yape verificado/i }));

    await waitFor(() => {
      expect(screen.getByTestId('expected-physical-cash')).toHaveTextContent('S/ 110.00');
      expect(screen.getByTestId('expected-net-yape')).toHaveTextContent('S/ 70.00');
    });
  });

  it('ADMIN no ve eliminación de usuarios, no puede seleccionar OWNER/ADMIN ni conmutar kill switch mcp_enabled', async () => {
    const usersList: UserResponse[] = [
      {
        id: 'user-owner',
        username: 'owner',
        full_name: 'Dueño Principal',
        role: 'OWNER',
        is_active: true,
        created_at: '2026-01-01T10:00:00-05:00',
      },
      {
        id: 'user-admin',
        username: 'admin',
        full_name: 'Admin Local',
        role: 'ADMIN',
        is_active: true,
        created_at: '2026-01-02T10:00:00-05:00',
      },
      {
        id: 'user-cashier',
        username: 'cajero1',
        full_name: 'Cajero Uno',
        role: 'CASHIER',
        is_active: true,
        created_at: '2026-01-03T10:00:00-05:00',
      },
    ];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/refresh')) return jsonResponse(makeTokenResponse('ADMIN'));
      if (url.endsWith('/store/status')) return jsonResponse(makeStoreStatus());
      if (url.endsWith('/inventory/summary')) return jsonResponse(makeInventorySummary());
      if (url.endsWith('/store/settings')) return jsonResponse(makeBusinessSettings());
      if (url.endsWith('/store/report-schedules')) return jsonResponse([]);
      if (url.endsWith('/users')) return jsonResponse(usersList);
      if (url.endsWith('/mcp-tokens')) return jsonResponse([]);
      return jsonResponse({}, 404);
    });

    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/settings']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    // Check MCP kill switch is disabled for ADMIN
    await user.click(await screen.findByRole('tab', { name: /Seguridad MCP/i }));
    const killSwitch = await screen.findByRole('switch', { name: /Habilitar servidor MCP/i });
    expect(killSwitch).toBeDisabled();
    expect(screen.queryByLabelText(/Cuenta destino/i)).not.toBeInTheDocument();

    // Switch to Users RBAC tab
    await user.click(screen.getByRole('tab', { name: /Usuarios RBAC/i }));
    await screen.findByTestId('user-row-cajero1');

    // Role select only contains CASHIER and WAITER
    const roleSelect = screen.getByLabelText(/^Rol$/i) as HTMLSelectElement;
    const optionValues = Array.from(roleSelect.options).map((o) => o.value);
    expect(optionValues).toEqual(['CASHIER', 'WAITER']);

    // Zero delete buttons anywhere
    expect(screen.queryByRole('button', { name: /Eliminar/i })).not.toBeInTheDocument();

    // OWNER and ADMIN rows have no Edit button; CASHIER row has Edit
    const ownerRow = screen.getByTestId('user-row-owner');
    const adminRow = screen.getByTestId('user-row-admin');
    const cashierRow = screen.getByTestId('user-row-cajero1');
    expect(within(ownerRow).queryByRole('button', { name: /Editar/i })).not.toBeInTheDocument();
    expect(within(adminRow).queryByRole('button', { name: /Editar/i })).not.toBeInTheDocument();
    expect(within(cashierRow).getByRole('button', { name: /Editar/i })).toBeInTheDocument();
  });

  it('al crear un PAT MCP, plain_token se muestra una sola vez y desaparece al cerrar el diálogo', async () => {
    let tokensList: McpTokenItemResponse[] = [];
    const createdResponse: McpTokenCreatedResponse = {
      id: 'pat-new-1',
      user_id: 'user-owner',
      label: 'Claude Oficina',
      token_prefix: 'gonrod_pat_f00d',
      plain_token: 'gonrod_pat_f00d_secreto_unico_12345',
      expires_at: null,
      created_at: '2026-12-30T21:00:00-05:00',
    };

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = init?.method ?? 'GET';
      if (url.endsWith('/auth/refresh')) return jsonResponse(makeTokenResponse('OWNER'));
      if (url.endsWith('/store/status')) return jsonResponse(makeStoreStatus());
      if (url.endsWith('/inventory/summary')) return jsonResponse(makeInventorySummary());
      if (url.endsWith('/store/settings')) return jsonResponse(makeBusinessSettings());
      if (url.endsWith('/store/report-schedules')) return jsonResponse([]);
      if (url.endsWith('/users')) return jsonResponse([]);
      if (url.endsWith('/mcp-tokens') && method === 'GET') return jsonResponse(tokensList);
      if (url.endsWith('/mcp-tokens') && method === 'POST') {
        tokensList = [
          {
            id: createdResponse.id,
            user_id: createdResponse.user_id,
            label: createdResponse.label,
            token_prefix: createdResponse.token_prefix,
            last_used_at: null,
            expires_at: null,
            revoked_at: null,
            created_at: createdResponse.created_at,
          },
        ];
        return jsonResponse(createdResponse, 201);
      }
      return jsonResponse({}, 404);
    });

    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/settings']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    await user.click(await screen.findByRole('tab', { name: /Seguridad MCP/i }));
    await user.type(await screen.findByLabelText(/Etiqueta del token/i), 'Claude Oficina');
    await user.click(screen.getByRole('button', { name: /Crear PAT/i }));

    // One-time reveal visible
    expect(await screen.findByTestId('pat-plain-token')).toHaveTextContent(
      'gonrod_pat_f00d_secreto_unico_12345',
    );

    // Close dialog -> plain_token disappears, only token_prefix remains in list
    await user.click(screen.getByRole('button', { name: /Entendido, ya lo guardé/i }));
    await waitFor(() => {
      expect(screen.queryByTestId('pat-plain-token')).not.toBeInTheDocument();
    });
    expect(screen.queryByText('gonrod_pat_f00d_secreto_unico_12345')).not.toBeInTheDocument();
    expect(screen.getByText('gonrod_pat_f00d')).toBeInTheDocument();
  });

  it('Reporte Mensual es inaccesible para CASHIER y activa @page A4 aislado al imprimir para OWNER', async () => {
    // 1. CASHIER blocked from /reports/monthly
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/refresh')) return jsonResponse(makeTokenResponse('CASHIER'));
      if (url.endsWith('/store/status')) return jsonResponse(makeStoreStatus());
      if (url.endsWith('/inventory/summary')) return jsonResponse(makeInventorySummary());
      return jsonResponse({}, 404);
    });

    const { unmount } = render(
      <MemoryRouter initialEntries={['/reports/monthly']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    expect(await screen.findByText(/Acceso restringido/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Imprimir \/ Guardar PDF/i })).not.toBeInTheDocument();
    unmount();

    // 1b. WAITER blocked from /settings (includes AuditLogsViewer)
    resetHttpClientState();
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/refresh')) return jsonResponse(makeTokenResponse('WAITER'));
      if (url.endsWith('/store/status')) return jsonResponse(makeStoreStatus());
      if (url.endsWith('/inventory/summary')) return jsonResponse(makeInventorySummary());
      return jsonResponse({}, 404);
    });

    const waiterRender = render(
      <MemoryRouter initialEntries={['/settings']}>
        <AppRoutes />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/Acceso restringido/i)).toBeInTheDocument();
    waiterRender.unmount();

    // 2. OWNER accesses /reports/monthly and prints with isolated A4 @page
    resetHttpClientState();
    const printSpy = vi.spyOn(window, 'print').mockImplementation(() => {
      expect(document.body.classList.contains('printing-report-a4')).toBe(true);
      expect(document.body.classList.contains('printing-thermal-58mm')).toBe(false);
      const styleEl = document.getElementById('gonrod-dynamic-print-page');
      expect(styleEl?.textContent).toContain('size: A4 portrait');
      window.dispatchEvent(new Event('afterprint'));
    });

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/refresh')) return jsonResponse(makeTokenResponse('OWNER'));
      if (url.endsWith('/store/status')) return jsonResponse(makeStoreStatus());
      if (url.endsWith('/inventory/summary')) return jsonResponse(makeInventorySummary());
      if (url.includes('/reports/monthly')) return jsonResponse(makeMonthlyReport());
      return jsonResponse({}, 404);
    });

    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/reports/monthly']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    expect(await screen.findByText(/S\/ 9400\.00/)).toBeInTheDocument();
    expect(screen.getByText(/83\.33%/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Imprimir \/ Guardar PDF/i }));
    expect(printSpy).toHaveBeenCalledTimes(1);
    expect(document.body.classList.contains('printing-report-a4')).toBe(false);
    expect(document.getElementById('gonrod-dynamic-print-page')).toBeNull();
  });

  it('Inventario suma pesos de moldes de queso automáticamente y muestra aviso de déficit negativo', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/auth/refresh')) return jsonResponse(makeTokenResponse('OWNER'));
      if (url.endsWith('/store/status')) return jsonResponse(makeStoreStatus());
      if (url.endsWith('/inventory/summary')) return jsonResponse(makeInventorySummary());
      if (url.includes('/resellables')) return jsonResponse([]);
      if (url.includes('/inventory/waste-logs')) return jsonResponse([]);
      return jsonResponse({}, 404);
    });

    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/inventory']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    // Deficit absorption warning for FAMILIAR (-2)
    expect(await screen.findByText(/absorberán el déficit pendiente/i)).toBeInTheDocument();

    // Open CheeseMoldsModal and add 2 molds (1200 + 1190 = 2390)
    await user.click(screen.getByRole('button', { name: /Ingresar moldes/i }));
    expect(await screen.findByTestId('molds-total-grams')).toHaveTextContent('1200');
    await user.click(screen.getByRole('button', { name: /Añadir otro molde/i }));
    await user.type(screen.getByLabelText(/Molde #2/i), '1190');
    expect(screen.getByTestId('molds-total-grams')).toHaveTextContent('2390');
  });

  it('Catálogo permite asignar precio y activar Caja Adicional (nace inactiva en 0.00)', async () => {
    const catalogData: CatalogResponse = {
      extra_cheese_price: '5.00',
      ingredients: [],
      products: [
        {
          id: 'prod-box-extra',
          category: 'BOX_EXTRA',
          name: 'Caja Adicional',
          is_customizable: false,
          included_ingredients_limit: 0,
          sort_order: 99,
          is_active: true,
          base_ingredient_ids: [],
          variants: [
            {
              id: 'var-box-fam',
              size_code: 'FAMILIAR',
              price: '0.00',
              is_active: false,
            },
          ],
        },
      ],
    };

    let patchBody: unknown = null;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = init?.method ?? 'GET';
      if (url.endsWith('/auth/refresh')) return jsonResponse(makeTokenResponse('OWNER'));
      if (url.endsWith('/store/status')) return jsonResponse(makeStoreStatus());
      if (url.endsWith('/inventory/summary')) return jsonResponse(makeInventorySummary());
      if (url.endsWith('/store/settings')) return jsonResponse(makeBusinessSettings());
      if (url.endsWith('/store/report-schedules')) return jsonResponse([]);
      if (url.endsWith('/catalog')) return jsonResponse(catalogData);
      if (url.endsWith('/catalog/variants/var-box-fam') && method === 'PATCH') {
        patchBody = init?.body ? JSON.parse(String(init.body)) : null;
        return jsonResponse({
          id: 'var-box-fam',
          size_code: 'FAMILIAR',
          price: '2.50',
          is_active: true,
        });
      }
      return jsonResponse({}, 404);
    });

    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/settings']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    await user.click(await screen.findByRole('tab', { name: /Catálogo e Ingredientes/i }));
    const priceInput = await screen.findByLabelText(/Precio Caja Adicional FAMILIAR/i);
    const activeCheckbox = screen.getByLabelText(/Activa Caja Adicional FAMILIAR/i);

    expect(activeCheckbox).not.toBeChecked();
    await user.clear(priceInput);
    await user.type(priceInput, '2.50');
    await user.click(activeCheckbox);

    const variantContainer = priceInput.closest('div')!;
    const saveBtn = within(variantContainer).getByRole('button');
    await user.click(saveBtn);

    await waitFor(() => {
      expect(patchBody).toEqual({ price: '2.50', is_active: true });
    });
  });
});
