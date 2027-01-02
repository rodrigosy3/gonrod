import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { AppRoutes } from '@/App';
import { resetHttpClientState } from '@/api/httpClient';
import { resetMockState } from '@/api/mocks/mockApi';
import { createMockCatalog } from '@/api/mocks/mockPosApi';
import type {
  CustomerTicketDTO,
  InventorySummaryResponse,
  KitchenTicketDTO,
  OrderCreateRequest,
  OrderDetailResponse,
  ResellableItemResponse,
  StoreStatusResponse,
  TokenResponse,
} from '@/api/types';
import { indexedDbStore, resetIndexedDbConnection } from '@/offline/indexedDbStore';
import { CustomerTicket58mm } from '@/printing/CustomerTicket58mm';
import { KitchenTicket58mm } from '@/printing/KitchenTicket58mm';
import { wsClient } from '@/realtime/wsClient';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: status === 204 ? undefined : { 'Content-Type': 'application/json' },
  });
}

function makeToken(role: 'OWNER' | 'ADMIN' | 'CASHIER' | 'WAITER'): TokenResponse {
  return {
    access_token: `token-${role.toLowerCase()}`,
    token_type: 'bearer',
    expires_in: 3600,
    user: {
      id: `user-${role.toLowerCase()}`,
      username: role.toLowerCase(),
      full_name: `Operador ${role}`,
      role,
    },
  };
}

function makeStoreStatus(overrides: Partial<StoreStatusResponse> = {}): StoreStatusResponse {
  return {
    business_date: '2026-12-30',
    is_open: true,
    active_session: {
      id: 'sess-1',
      opened_at: '2026-12-30T15:00:00Z',
      opening_cash_amount: '50.00',
    },
    suggested_opening_cash: '50.00',
    is_paused: false,
    active_pause: null,
    is_non_working_day: false,
    mcp_enabled: true,
    ...overrides,
  };
}

function makeInventorySummary(): InventorySummaryResponse {
  return {
    badges: {
      has_negative_stock: false,
      has_expired_dough_batches: false,
      has_low_stock: false,
    },
    dough_stocks: [],
    box_stocks: [],
    tracked_ingredients: [],
  };
}

function makeOrderDetail(
  overrides: Partial<OrderDetailResponse> = {},
): OrderDetailResponse {
  const orderNumber = overrides.order_number ?? 1;
  const formatted = `#${String(orderNumber).padStart(2, '0')}`;
  const totalAmount = overrides.total_amount ?? '26.00';
  const amountPaid = overrides.amount_paid ?? totalAmount;
  const balanceDue = overrides.balance_due ?? '0.00';
  const paymentStatus = overrides.payment_status ?? 'PAID';

  return {
    id: overrides.id ?? `order-${orderNumber}`,
    order_number: orderNumber,
    client_operation_id: overrides.client_operation_id ?? 'op-default-1',
    business_date: '2026-12-30',
    store_session_id: 'sess-1',
    order_type: overrides.order_type ?? 'DINE_IN',
    operational_status: overrides.operational_status ?? 'PREPARING',
    payment_status: paymentStatus,
    customer_name: overrides.customer_name ?? null,
    customer_dni: overrides.customer_dni ?? null,
    includes_garlic_bread: overrides.includes_garlic_bread ?? false,
    customer_note: overrides.customer_note ?? null,
    subtotal_amount: overrides.subtotal_amount ?? totalAmount,
    discount_amount: overrides.discount_amount ?? '0.00',
    discount_reason: overrides.discount_reason ?? null,
    total_amount: totalAmount,
    amount_paid: amountPaid,
    balance_due: balanceDue,
    is_printed: overrides.is_printed ?? false,
    source_channel: 'PWA',
    created_by: 'user-cashier',
    created_at: '2026-12-30T19:30:00Z',
    items: overrides.items ?? [
      {
        id: 'oi-1',
        product_variant_id: 'var-americana-medium',
        second_product_variant_id: null,
        product_category: 'PIZZA',
        size_code: 'MEDIUM',
        item_name_snapshot: 'Americana (Mediana)',
        unit_price_snapshot: '26.00',
        quantity: 1,
        extra_cheese_qty: 0,
        extra_cheese_unit_price: '5.00',
        deduct_box: false,
        line_total: '26.00',
        resold_from_resellable_id: null,
        resold_prep_state: null,
        ingredients: [],
      },
    ],
    payments: overrides.payments ?? [],
    warnings: overrides.warnings ?? [],
    kitchen_ticket: overrides.kitchen_ticket ?? {
      order_number: orderNumber,
      formatted_order_number: formatted,
      business_date: '2026-12-30',
      created_at: '2026-12-30T19:30:00Z',
      order_type: overrides.order_type ?? 'DINE_IN',
      order_type_label: 'MESA',
      customer_name: overrides.customer_name ?? null,
      includes_garlic_bread: overrides.includes_garlic_bread ?? false,
      garlic_bread_notice: overrides.includes_garlic_bread ? 'INCLUYE PAN AL AJO' : null,
      customer_note: overrides.customer_note ?? null,
      lines: [
        {
          quantity: 1,
          title: 'Americana (Mediana)',
          size_code: 'MEDIUM',
          is_half_and_half: false,
          is_resold_pool_item: false,
          prep_state: null,
          extra_cheese_qty: 0,
          modifiers: [],
        },
      ],
    },
    customer_ticket: overrides.customer_ticket ?? {
      header_legend: 'NOTA DE PEDIDO - SIN VALIDEZ TRIBUTARIA',
      order_number: orderNumber,
      formatted_order_number: formatted,
      business_date: '2026-12-30',
      created_at: '2026-12-30T19:30:00Z',
      order_type: overrides.order_type ?? 'DINE_IN',
      order_type_label: 'MESA',
      customer_name: overrides.customer_name ?? null,
      customer_dni: overrides.customer_dni ?? null,
      includes_garlic_bread: overrides.includes_garlic_bread ?? false,
      customer_note: overrides.customer_note ?? null,
      lines: [
        {
          quantity: 1,
          description: 'Americana (Mediana)',
          unit_price: '26.00',
          modifiers: [],
          line_total: '26.00',
        },
      ],
      subtotal_amount: overrides.subtotal_amount ?? totalAmount,
      discount_amount: overrides.discount_amount ?? '0.00',
      discount_line: null,
      discount_reason: null,
      total_amount: totalAmount,
      payment_status: paymentStatus,
      payment_stamp: paymentStatus === 'PAID' ? 'PAGADO' : 'PENDIENTE DE PAGO',
      amount_paid: amountPaid,
      balance_due: balanceDue,
    },
  };
}

class FakeWebSocket {
  static readonly OPEN = 1;
  static readonly CLOSED = 3;
  readonly url: string;
  readyState = 1;
  onopen: ((ev: Event) => void) | null = null;
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  onclose: ((ev: CloseEvent) => void) | null = null;
  constructor(url: string) {
    this.url = url;
  }
  send(): void {
    // noop
  }
  close(): void {
    this.readyState = FakeWebSocket.CLOSED;
  }
}

describe('Handoff 07 — POS Rápido, Mitad y Mitad, Pool Revendible, IndexedDB y Tickets 58 mm', () => {
  beforeEach(async () => {
    vi.stubEnv('VITE_USE_MOCKS', 'false');
    vi.stubEnv('VITE_API_BASE_URL', '/api/v1');
    vi.stubEnv('VITE_WS_URL', '/ws');
    resetHttpClientState();
    resetMockState();
    resetIndexedDbConnection();
    await indexedDbStore.clearAll();
    wsClient.disconnect();
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    vi.stubGlobal('WebSocket', FakeWebSocket as unknown as typeof WebSocket);
  });

  afterEach(() => {
    wsClient.disconnect();
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it('completa un pedido estándar (Americana Mediana en efectivo exacto) en <= 2 clics sin bloquear cuando la tienda está cerrada', async () => {
    const user = userEvent.setup();
    const catalog = createMockCatalog();
    const createdPayloads: OrderCreateRequest[] = [];

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith('/auth/refresh')) return jsonResponse(makeToken('CASHIER'), 200);
        if (url.endsWith('/auth/ws-ticket'))
          return jsonResponse({ ticket: 'ws_t_1', expires_in: 30 }, 201);
        if (url.endsWith('/store/status'))
          return jsonResponse(makeStoreStatus({ is_open: false, is_paused: true }), 200);
        if (url.endsWith('/inventory/summary')) return jsonResponse(makeInventorySummary(), 200);
        if (url.endsWith('/catalog')) return jsonResponse(catalog, 200);
        if (url.includes('/resellables')) return jsonResponse([], 200);
        if (url.endsWith('/orders') && init?.method === 'POST') {
          const body = JSON.parse(String(init.body)) as OrderCreateRequest;
          createdPayloads.push(body);
          return jsonResponse(
            makeOrderDetail({
              order_number: 1,
              client_operation_id: body.client_operation_id ?? null,
              warnings: ['STORE_CLOSED', 'STORE_PAUSED'],
            }),
            201,
          );
        }
        return jsonResponse({}, 404);
      }),
    );

    render(
      <MemoryRouter initialEntries={['/pos']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    // Non-blocking warning ribbon shown when store is closed & paused
    await screen.findByText(/La tienda está cerrada y en Modo Pausa/i);
    expect(screen.getByRole('button', { name: /Abrir tienda \/ Reanudar/i })).toBeInTheDocument();

    // Interaction 1: direct click on Americana Mediana [M]
    const americanaMedBtn = await screen.findByRole('button', {
      name: /Americana Mediana S\/ 26\.00/i,
    });
    await user.click(americanaMedBtn);

    expect(screen.getByTestId('pos-checkout-total')).toHaveTextContent('S/ 26.00');

    // Interaction 2: direct click on Cobrar Efectivo
    await user.click(screen.getByRole('button', { name: /Cobrar Efectivo/i }));

    await waitFor(() => {
      expect(createdPayloads).toHaveLength(1);
    });

    const submitted = createdPayloads[0];
    expect(submitted.order_type).toBe('DINE_IN');
    expect(submitted.client_operation_id).toBeTruthy();
    expect(submitted.items).toHaveLength(1);
    expect(submitted.items[0].product_variant_id).toBe('var-americana-medium');
    expect(submitted.initial_payments).toEqual([
      {
        payment_method: 'CASH',
        amount: '26.00',
        cash_received: '26.00',
        change_via_yape: '0.00',
      },
    ]);

    // Post-order confirmation ribbon with print buttons & warnings
    await screen.findByText(/#01/);
    expect(screen.getByText('Registrado con tienda cerrada')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Imprimir Comanda/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Imprimir Nota Cliente/i })).toBeInTheDocument();
  });

  it('restringe Mitad y Mitad a FAMILIAR con precio MAX y Personalizada a máximo 4 de 15 ingredientes', async () => {
    const user = userEvent.setup();
    const catalog = createMockCatalog();

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/auth/refresh')) return jsonResponse(makeToken('OWNER'), 200);
        if (url.endsWith('/auth/ws-ticket'))
          return jsonResponse({ ticket: 'ws_t_2', expires_in: 30 }, 201);
        if (url.endsWith('/store/status')) return jsonResponse(makeStoreStatus(), 200);
        if (url.endsWith('/inventory/summary')) return jsonResponse(makeInventorySummary(), 200);
        if (url.endsWith('/catalog')) return jsonResponse(catalog, 200);
        if (url.includes('/resellables')) return jsonResponse([], 200);
        return jsonResponse({}, 404);
      }),
    );

    render(
      <MemoryRouter initialEntries={['/pos']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    // 1. Mitad y Mitad Familiar only
    const halfBtn = await screen.findByRole('button', { name: /Mitad y Mitad \(Familiar\)/i });
    await user.click(halfBtn);

    const halfDialog = await screen.findByRole('dialog');
    expect(within(halfDialog).getByText(/Exclusivo Familiar/i)).toBeInTheDocument();

    const firstSelect = within(halfDialog).getByLabelText('1ra mitad (Familiar)');
    const secondSelect = within(halfDialog).getByLabelText('2da mitad (Familiar)');

    // Must not contain Personal or Mediana variants (only FAMILIAR options allowed)
    expect(within(halfDialog).queryByText(/\bPersonal\b/i)).toBeNull();
    expect(within(halfDialog).queryByText(/\bMediana\b/i)).toBeNull();
    const firstOptionValues = Array.from(
      (firstSelect as HTMLSelectElement).options,
      (opt) => opt.value,
    );
    expect(firstOptionValues.every((val) => val.endsWith('-familiar'))).toBe(true);

    await user.selectOptions(firstSelect, 'var-americana-familiar'); // S/ 38.00
    await user.selectOptions(secondSelect, 'var-suprema-familiar'); // S/ 48.00

    // MAX(38.00, 48.00) = 48.00
    expect(within(halfDialog).getByText(/Base: S\/ 48\.00/i)).toBeInTheDocument();
    await user.click(within(halfDialog).getByRole('button', { name: /Agregar Mitad y Mitad/i }));

    expect(screen.getByTestId('pos-checkout-total')).toHaveTextContent('S/ 48.00');

    // 2. Personalizada: strictly 15 is_custom_option options, max 4
    await user.click(
      screen.getByRole('button', { name: /Personalizada Mediana S\/ 32\.00/i }),
    );
    const customDialog = await screen.findByRole('dialog');
    expect(
      within(customDialog).getByText(/Ya incluye base de salsa de tomate y queso Mozzarella/i),
    ).toBeInTheDocument();

    const ingGroup = within(customDialog).getByRole('group', {
      name: /Opciones de ingredientes para pizza Personalizada/i,
    });
    const optionButtons = within(ingGroup).getAllByRole('button');
    expect(optionButtons).toHaveLength(15);
    expect(within(ingGroup).queryByText('Queso Mozzarella')).toBeNull();
    expect(within(ingGroup).queryByText('Salsa de tomate')).toBeNull();

    // Select 4 options -> 5th option becomes disabled
    await user.click(optionButtons[0]);
    await user.click(optionButtons[1]);
    await user.click(optionButtons[2]);
    await user.click(optionButtons[3]);

    expect(within(customDialog).getByText('4 / 4')).toBeInTheDocument();
    expect(optionButtons[4]).toBeDisabled();

    await user.click(within(customDialog).getByRole('button', { name: /Agregar personalizada/i }));
    // 48.00 + 32.00 = 80.00
    expect(screen.getByTestId('pos-checkout-total')).toHaveTextContent('S/ 80.00');
  });

  it('oculta consumo interno, descuentos y cobros para WAITER y envía initial_payments vacío', async () => {
    const user = userEvent.setup();
    const catalog = createMockCatalog();
    const createdPayloads: OrderCreateRequest[] = [];

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith('/auth/refresh')) return jsonResponse(makeToken('WAITER'), 200);
        if (url.endsWith('/auth/ws-ticket'))
          return jsonResponse({ ticket: 'ws_t_w', expires_in: 30 }, 201);
        if (url.endsWith('/store/status')) return jsonResponse(makeStoreStatus(), 200);
        if (url.endsWith('/inventory/summary')) return jsonResponse(makeInventorySummary(), 200);
        if (url.endsWith('/catalog')) return jsonResponse(catalog, 200);
        if (url.includes('/resellables')) return jsonResponse([], 200);
        if (url.endsWith('/orders') && init?.method === 'POST') {
          const body = JSON.parse(String(init.body)) as OrderCreateRequest;
          createdPayloads.push(body);
          return jsonResponse(
            makeOrderDetail({
              order_number: 2,
              payment_status: 'PENDING',
              amount_paid: '0.00',
              balance_due: '26.00',
            }),
            201,
          );
        }
        return jsonResponse({}, 404);
      }),
    );

    render(
      <MemoryRouter initialEntries={['/pos']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    await screen.findByRole('button', { name: /Americana Mediana S\/ 26\.00/i });

    expect(screen.queryByRole('radio', { name: 'Consumo interno' })).toBeNull();
    expect(screen.queryByLabelText(/Descuento global/i)).toBeNull();
    expect(screen.queryByRole('button', { name: /Cobrar Efectivo/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /Cobrar Yape/i })).toBeNull();

    await user.click(screen.getByRole('button', { name: /Americana Mediana S\/ 26\.00/i }));
    await user.click(
      screen.getByRole('button', { name: /Enviar a Cocina - Pago Pendiente/i }),
    );

    await waitFor(() => expect(createdPayloads).toHaveLength(1));
    expect(createdPayloads[0].initial_payments).toEqual([]);
    expect(createdPayloads[0].discount_amount).toBe('0.00');
  });

  it('valida vuelto por Yape, autocompletado Decolecta no bloqueante, pool unitario y reintento idempotente IndexedDB', async () => {
    const user = userEvent.setup();
    const catalog = createMockCatalog();
    const resellablePool: ResellableItemResponse[] = [
      {
        id: 'resell-99',
        source_order_item_id: 'src-99',
        resold_order_item_id: null,
        product_variant_id: 'var-pepperoni-medium',
        second_product_variant_id: null,
        business_date: '2026-12-30',
        size_code: 'MEDIUM',
        item_description_snapshot: 'Pepperoni (Mediana)',
        suggested_price: '28.00',
        prep_state: 'BAKED',
        status: 'AVAILABLE',
        created_by: 'user-owner',
        resolved_by: null,
        resolved_at: null,
        created_at: '2026-12-30T19:00:00Z',
      },
    ];

    let orderAttempts = 0;
    const seenOperationIds: string[] = [];
    let lastPayload: OrderCreateRequest | null = null;

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith('/auth/refresh')) return jsonResponse(makeToken('CASHIER'), 200);
        if (url.endsWith('/auth/ws-ticket'))
          return jsonResponse({ ticket: 'ws_t_3', expires_in: 30 }, 201);
        if (url.endsWith('/store/status')) return jsonResponse(makeStoreStatus(), 200);
        if (url.endsWith('/inventory/summary')) return jsonResponse(makeInventorySummary(), 200);
        if (url.endsWith('/catalog')) return jsonResponse(catalog, 200);
        if (url.includes('/resellables')) return jsonResponse(resellablePool, 200);
        if (url.endsWith('/lookup/document/DNI/12345678')) {
          return jsonResponse(
            {
              document_type: 'DNI',
              document_number: '12345678',
              display_name: 'CARLOS MENDOZA RUIZ',
              source: 'DECOLECTA',
            },
            200,
          );
        }
        if (url.endsWith('/orders') && init?.method === 'POST') {
          orderAttempts += 1;
          const body = JSON.parse(String(init.body)) as OrderCreateRequest;
          seenOperationIds.push(body.client_operation_id ?? '');
          lastPayload = body;
          if (orderAttempts === 1) {
            throw new TypeError('Failed to fetch');
          }
          return jsonResponse(
            makeOrderDetail({
              order_number: 5,
              client_operation_id: body.client_operation_id ?? null,
              total_amount: '28.00',
            }),
            201,
          );
        }
        return jsonResponse({}, 404);
      }),
    );

    render(
      <MemoryRouter initialEntries={['/pos']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    // 1. Add resellable pool item (locked at quantity = 1)
    const poolBtn = await screen.findByRole('button', { name: /Pool disponible: 1/i });
    await user.click(poolBtn);
    const poolDialog = await screen.findByRole('dialog');
    expect(within(poolDialog).getByText('Horneada')).toBeInTheDocument();
    await user.click(within(poolDialog).getByRole('button', { name: /Añadir \(1 u\.\)/i }));

    const plusQtyBtn = screen.getByRole('button', {
      name: /Aumentar cantidad de Pepperoni \(Mediana\)/i,
    });
    expect(plusQtyBtn).toBeDisabled();

    // 2. Switch to TAKEOUT -> box checked by default -> uncheck sends deduct_box_override: false
    await user.click(screen.getByRole('radio', { name: 'Para llevar' }));
    const boxCheckbox = screen.getByLabelText(/Incluir caja \(S\/ 0\.00\)/i);
    expect(boxCheckbox).toBeChecked();
    await user.click(boxCheckbox);

    // 3. Non-blocking DNI lookup auto-fills customer_name
    await user.type(screen.getByLabelText(/DNI \/ RUC/i), '12345678');
    await waitFor(() => {
      expect(screen.getByLabelText(/Nombre \/ Razón social/i)).toHaveValue(
        'CARLOS MENDOZA RUIZ',
      );
    });

    // 4. Cash change via Yape calculation + validation
    await user.click(screen.getByRole('button', { name: /Pago mixto \/ Vuelto por Yape/i }));
    const cashReceivedInput = screen.getByLabelText(/Efectivo recibido/i);
    await user.type(cashReceivedInput, '50');

    // Before setting Yape change, both Vuelto total and Vuelto físico equal S/ 22.00
    expect(screen.getAllByText('S/ 22.00')).toHaveLength(2);

    const yapeChangeInput = screen.getByLabelText(/De los cuales por Yape/i);
    await user.type(yapeChangeInput, '30');
    expect(
      screen.getByText(/El vuelto por Yape excede el vuelto total disponible/i),
    ).toBeInTheDocument();

    await user.clear(yapeChangeInput);
    await user.type(yapeChangeInput, '10');
    expect(screen.getByText('S/ 12.00')).toBeInTheDocument(); // Vuelto físico: 50 - 28 - 10 = 12

    // 5. Submit -> 1st attempt fails due to network outage -> saved in IndexedDB with client_operation_id
    await user.click(screen.getByRole('button', { name: /Confirmar cobro/i }));

    const retryBtn = await screen.findByRole('button', { name: /Reintentar envío/i });
    expect(seenOperationIds).toHaveLength(1);
    expect(seenOperationIds[0]).toBeTruthy();

    // Verify stored in IndexedDB with exact same client_operation_id
    const storedDrafts = await indexedDbStore.listOrderDrafts();
    expect(storedDrafts).toHaveLength(1);
    expect(storedDrafts[0].client_operation_id).toBe(seenOperationIds[0]);

    // 6. Retry -> sends the EXACT same client_operation_id -> succeeds & clears IndexedDB draft
    await user.click(retryBtn);

    await screen.findByText(/#05/);
    expect(seenOperationIds).toHaveLength(2);
    expect(seenOperationIds[1]).toBe(seenOperationIds[0]);
    expect(await indexedDbStore.listOrderDrafts()).toHaveLength(0);

    // Verify payload fields sent cleanly
    expect(lastPayload).not.toBeNull();
    expect(lastPayload!.items[0].resellable_item_id).toBe('resell-99');
    expect(lastPayload!.items[0].quantity).toBe(1);
    expect(lastPayload!.items[0].deduct_box_override).toBe(false);
    expect(lastPayload!.initial_payments?.[0]).toEqual({
      payment_method: 'CASH',
      amount: '28.00',
      cash_received: '50.00',
      change_via_yape: '10.00',
    });
  });

  it('filtra el tablero por #ticket, actualiza por WS y exige decisión unitaria por pizza física al anular', async () => {
    const user = userEvent.setup();
    let boardOrders: OrderDetailResponse[] = [
      makeOrderDetail({
        id: 'ord-10',
        order_number: 10,
        is_printed: false,
        items: [
          {
            id: 'oi-two-pizzas',
            product_variant_id: 'var-americana-medium',
            second_product_variant_id: null,
            product_category: 'PIZZA',
            size_code: 'MEDIUM',
            item_name_snapshot: 'Americana (Mediana)',
            unit_price_snapshot: '26.00',
            quantity: 2,
            extra_cheese_qty: 0,
            extra_cheese_unit_price: '5.00',
            deduct_box: true,
            line_total: '52.00',
            resold_from_resellable_id: null,
            resold_prep_state: null,
            ingredients: [],
          },
        ],
        total_amount: '52.00',
        amount_paid: '52.00',
      }),
      makeOrderDetail({
        id: 'ord-14',
        order_number: 14,
        is_printed: true,
        operational_status: 'READY',
        payment_status: 'PENDING',
        amount_paid: '0.00',
        balance_due: '26.00',
      }),
    ];

    let cancelPayloadReceived: unknown = null;

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith('/auth/refresh')) return jsonResponse(makeToken('CASHIER'), 200);
        if (url.endsWith('/auth/ws-ticket'))
          return jsonResponse({ ticket: 'ws_t_4', expires_in: 30 }, 201);
        if (url.endsWith('/store/status')) return jsonResponse(makeStoreStatus(), 200);
        if (url.endsWith('/inventory/summary')) return jsonResponse(makeInventorySummary(), 200);
        if (url.includes('/orders') && (!init?.method || init.method === 'GET')) {
          return jsonResponse(boardOrders, 200);
        }
        if (url.endsWith('/orders/ord-10/cancel') && init?.method === 'POST') {
          cancelPayloadReceived = JSON.parse(String(init.body));
          boardOrders = boardOrders.map((o) =>
            o.id === 'ord-10' ? { ...o, operational_status: 'CANCELLED' } : o,
          );
          return jsonResponse(boardOrders[0], 200);
        }
        return jsonResponse({}, 404);
      }),
    );

    render(
      <MemoryRouter initialEntries={['/tickets']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    await screen.findByText('#10');
    expect(screen.getByText('#14')).toBeInTheDocument();
    expect(screen.getByText('Sin imprimir')).toBeInTheDocument();

    // Numeric search by #ticket
    const searchInput = screen.getByLabelText(/Buscar por número de ticket/i);
    await user.type(searchInput, '10');
    expect(screen.getByText('#10')).toBeInTheDocument();
    expect(screen.queryByText('#14')).toBeNull();

    // Open cancel modal -> must show 2 independent rows for quantity=2 pizza item
    await user.click(screen.getByRole('button', { name: /Anular/i }));
    const cancelDialog = await screen.findByRole('dialog');
    expect(within(cancelDialog).getByText(/Unidad 1 de 2/i)).toBeInTheDocument();
    expect(within(cancelDialog).getByText(/Unidad 2 de 2/i)).toBeInTheDocument();

    await user.type(
      within(cancelDialog).getByLabelText(/Motivo de anulación/i),
      'Cliente canceló pedido',
    );

    const fieldsets = within(cancelDialog).getAllByRole('group');
    expect(fieldsets).toHaveLength(2);

    await user.click(within(fieldsets[0]).getByLabelText(/Pool revendible \(Sin hornear\)/i));
    await user.click(within(fieldsets[1]).getByLabelText(/Devolver a stock/i));

    await user.click(within(cancelDialog).getByRole('button', { name: /Confirmar anulación/i }));

    await waitFor(() => {
      expect(cancelPayloadReceived).toEqual({
        reason: 'Cliente canceló pedido',
        return_boxes: true,
        pizza_dispositions: [
          {
            order_item_id: 'oi-two-pizzas',
            unit_index: 0,
            action: 'RESELLABLE_POOL',
            prep_state: 'UNBAKED',
          },
          {
            order_item_id: 'oi-two-pizzas',
            unit_index: 1,
            action: 'RETURN_STOCK',
            prep_state: null,
          },
        ],
      });
    });

    // Live WebSocket order.created refreshes board
    boardOrders = [...boardOrders, makeOrderDetail({ id: 'ord-15', order_number: 15 })];
    await user.clear(searchInput);
    act(() => {
      wsClient.dispatchSyntheticEvent({
        event: 'order.created',
        timestamp: '2026-12-30T20:00:00-05:00',
        business_date: '2026-12-30',
        data: {
          order_id: 'ord-15',
          order_number: 15,
          operational_status: 'PREPARING',
        },
      });
    });
    await screen.findByText('#15');
  });

  it('renderiza Comanda de Cocina 58 mm sin precios y Nota de Cliente 58 mm con descuento global y sellos PAGADO / PENDIENTE DE PAGO', () => {
    const kitchenTicket: KitchenTicketDTO = {
      order_number: 7,
      formatted_order_number: '#07',
      business_date: '2026-12-30',
      created_at: '2026-12-30T20:15:00Z',
      order_type: 'TAKEOUT',
      order_type_label: 'PARA LLEVAR',
      customer_name: 'Ana Torres',
      includes_garlic_bread: true,
      garlic_bread_notice: 'INCLUYE PAN AL AJO',
      customer_note: 'Bien crocante',
      lines: [
        {
          quantity: 1,
          title: 'Mitad Americana / Mitad Suprema (Familiar)',
          size_code: 'FAMILIAR',
          is_half_and_half: true,
          is_resold_pool_item: false,
          prep_state: null,
          extra_cheese_qty: 1,
          modifiers: ['Queso extra x1'],
        },
      ],
    };

    const { unmount } = render(<KitchenTicket58mm ticket={kitchenTicket} />);
    const kitchenNode = screen.getByTestId('kitchen-ticket-58mm');
    expect(kitchenNode).toHaveTextContent('#07');
    expect(kitchenNode).toHaveTextContent('PARA LLEVAR');
    expect(kitchenNode).toHaveTextContent('INCLUYE PAN AL AJO');
    expect(kitchenNode).toHaveTextContent('Bien crocante');
    expect(kitchenNode).toHaveTextContent('Queso extra x1');
    // Strictly ZERO monetary symbols or prices
    expect(kitchenNode.textContent).not.toMatch(/S\/|\$\d|TOTAL|PAGADO/i);
    unmount();

    const paidCustomerTicket: CustomerTicketDTO = {
      header_legend: 'NOTA DE PEDIDO - SIN VALIDEZ TRIBUTARIA',
      order_number: 7,
      formatted_order_number: '#07',
      business_date: '2026-12-30',
      created_at: '2026-12-30T20:15:00Z',
      order_type: 'TAKEOUT',
      order_type_label: 'PARA LLEVAR',
      customer_name: 'Ana Torres',
      customer_dni: '12345678',
      includes_garlic_bread: true,
      customer_note: null,
      lines: [
        {
          quantity: 1,
          description: 'Mitad Americana / Mitad Suprema (Familiar)',
          unit_price: '48.00',
          modifiers: ['Queso extra x1 (+S/ 5.00)'],
          line_total: '53.00',
        },
      ],
      subtotal_amount: '53.00',
      discount_amount: '5.00',
      discount_line: 'Descuento global: -S/ 5.00',
      discount_reason: 'Cliente frecuente',
      total_amount: '48.00',
      payment_status: 'PAID',
      payment_stamp: 'PAGADO',
      amount_paid: '48.00',
      balance_due: '0.00',
    };

    const { rerender } = render(<CustomerTicket58mm ticket={paidCustomerTicket} />);
    const paidNode = screen.getByTestId('customer-ticket-58mm');
    expect(paidNode).toHaveTextContent('NOTA DE PEDIDO - SIN VALIDEZ TRIBUTARIA');
    expect(paidNode).toHaveTextContent('Descuento global: -S/ 5.00');
    expect(paidNode).toHaveTextContent('Cliente frecuente');
    expect(paidNode).toHaveTextContent('S/ 48.00');
    expect(paidNode).toHaveTextContent('PAGADO');
    expect(paidNode.querySelector('svg[data-qr], canvas')).toBeNull();

    // Re-render as PARTIAL / PENDIENTE DE PAGO
    rerender(
      <CustomerTicket58mm
        ticket={{
          ...paidCustomerTicket,
          payment_status: 'PARTIAL',
          payment_stamp: 'PENDIENTE DE PAGO',
          amount_paid: '20.00',
          balance_due: '28.00',
        }}
      />,
    );
    const pendingNode = screen.getByTestId('customer-ticket-58mm');
    expect(pendingNode).toHaveTextContent('PENDIENTE DE PAGO');
    expect(pendingNode).toHaveTextContent('S/ 20.00');
    expect(pendingNode).toHaveTextContent('S/ 28.00');
  });

  it('persiste catálogo y borradores usando la API nativa window.indexedDB envuelta en Promesas', async () => {
    // Minimal compliant IDBFactory shim to verify the native window.indexedDB Promise path
    const stores = new Map<string, Map<string, unknown>>();
    const keyPaths = new Map<string, string>();

    const makeRequest = <T,>(run: () => T): IDBRequest<T> => {
      const req = {
        result: undefined as unknown as T,
        error: null as DOMException | null,
        onsuccess: null as ((ev: Event) => void) | null,
        onerror: null as ((ev: Event) => void) | null,
      };
      queueMicrotask(() => {
        try {
          req.result = run();
          req.onsuccess?.(new Event('success'));
        } catch (err) {
          req.error = err as DOMException;
          req.onerror?.(new Event('error'));
        }
      });
      return req as unknown as IDBRequest<T>;
    };

    const fakeDb = {
      objectStoreNames: {
        contains: (name: string) => stores.has(name),
      },
      createObjectStore: (name: string, options?: { keyPath?: string }) => {
        stores.set(name, new Map());
        keyPaths.set(name, options?.keyPath ?? 'key');
        return {};
      },
      transaction: (storeName: string) => {
        const tx = {
          oncomplete: null as (() => void) | null,
          onerror: null as (() => void) | null,
          onabort: null as (() => void) | null,
          error: null,
          objectStore: () => {
            const map = stores.get(storeName)!;
            const kp = keyPaths.get(storeName) ?? 'key';
            return {
              get: (k: string) => {
                const req = makeRequest(() => map.get(k));
                queueMicrotask(() => queueMicrotask(() => tx.oncomplete?.()));
                return req;
              },
              getAll: () => {
                const req = makeRequest(() => Array.from(map.values()));
                queueMicrotask(() => queueMicrotask(() => tx.oncomplete?.()));
                return req;
              },
              put: (val: Record<string, unknown>) => {
                const req = makeRequest(() => {
                  const k = String(val[kp]);
                  map.set(k, structuredClone(val));
                  return k;
                });
                queueMicrotask(() => queueMicrotask(() => tx.oncomplete?.()));
                return req;
              },
              delete: (k: string) => {
                const req = makeRequest(() => {
                  map.delete(k);
                  return undefined;
                });
                queueMicrotask(() => queueMicrotask(() => tx.oncomplete?.()));
                return req;
              },
              clear: () => {
                const req = makeRequest(() => {
                  map.clear();
                  return undefined;
                });
                queueMicrotask(() => queueMicrotask(() => tx.oncomplete?.()));
                return req;
              },
            };
          },
        };
        return tx;
      },
      close: () => undefined,
      onversionchange: null,
    };

    const fakeIndexedDb = {
      open: () => {
        const openReq = {
          result: fakeDb,
          error: null,
          onupgradeneeded: null as (() => void) | null,
          onsuccess: null as (() => void) | null,
          onerror: null as (() => void) | null,
          onblocked: null as (() => void) | null,
        };
        queueMicrotask(() => {
          openReq.onupgradeneeded?.();
          openReq.onsuccess?.();
        });
        return openReq;
      },
    };

    const originalIdb = window.indexedDB;
    Object.defineProperty(window, 'indexedDB', {
      configurable: true,
      writable: true,
      value: fakeIndexedDb,
    });
    resetIndexedDbConnection();

    try {
      const catalog = createMockCatalog();
      await indexedDbStore.saveCachedCatalog(catalog);
      const cached = await indexedDbStore.getCachedCatalog();
      expect(cached?.catalog.products.length).toBe(catalog.products.length);

      await indexedDbStore.saveOrderDraft({
        client_operation_id: 'op-native-idb-1',
        payload: {
          client_operation_id: 'op-native-idb-1',
          order_type: 'DINE_IN',
          items: [{ product_variant_id: 'var-americana-medium', quantity: 1 }],
        },
        summaryLabel: '1x Americana (Mediana)',
        estimatedTotal: '26.00',
        createdAt: '2026-12-30T20:30:00Z',
        lastError: null,
        retryCount: 0,
      });

      const fetched = await indexedDbStore.getOrderDraft('op-native-idb-1');
      expect(fetched?.estimatedTotal).toBe('26.00');
      expect(await indexedDbStore.listOrderDrafts()).toHaveLength(1);

      await indexedDbStore.deleteOrderDraft('op-native-idb-1');
      expect(await indexedDbStore.listOrderDrafts()).toHaveLength(0);
    } finally {
      resetIndexedDbConnection();
      Object.defineProperty(window, 'indexedDB', {
        configurable: true,
        writable: true,
        value: originalIdb,
      });
    }
  });

  it('trata queso extra como toggle binario (0 o 1) en carta, Personalizada y Mitad y Mitad sin permitir >= 2', async () => {
    const user = userEvent.setup();
    const catalog = createMockCatalog();
    const createdPayloads: OrderCreateRequest[] = [];

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith('/auth/refresh')) return jsonResponse(makeToken('CASHIER'), 200);
        if (url.endsWith('/auth/ws-ticket'))
          return jsonResponse({ ticket: 'ws_t_cheese', expires_in: 30 }, 201);
        if (url.endsWith('/store/status')) return jsonResponse(makeStoreStatus(), 200);
        if (url.endsWith('/inventory/summary')) return jsonResponse(makeInventorySummary(), 200);
        if (url.endsWith('/catalog')) return jsonResponse(catalog, 200);
        if (url.includes('/resellables')) return jsonResponse([], 200);
        if (url.endsWith('/orders') && init?.method === 'POST') {
          const body = JSON.parse(String(init.body)) as OrderCreateRequest;
          createdPayloads.push(body);
          return jsonResponse(makeOrderDetail({ order_number: 21 }), 201);
        }
        return jsonResponse({}, 404);
      }),
    );

    render(
      <MemoryRouter initialEntries={['/pos']}>
        <AppRoutes />
      </MemoryRouter>,
    );

    // 1. Standard pizza in cart: binary checkbox toggles 0 -> 1 -> 0
    await user.click(
      await screen.findByRole('button', { name: /Americana Mediana S\/ 26\.00/i }),
    );
    const cartList = screen.getByRole('list', { name: /Ítems del pedido/i });
    const cartCheeseCheckbox = within(cartList).getByRole('checkbox', {
      name: /Queso extra \(\+S\/ 5\.00\)/i,
    });
    expect(cartCheeseCheckbox).not.toBeChecked();
    expect(screen.getByTestId('pos-checkout-total')).toHaveTextContent('S/ 26.00');

    await user.click(cartCheeseCheckbox);
    expect(cartCheeseCheckbox).toBeChecked();
    expect(screen.getByTestId('pos-checkout-total')).toHaveTextContent('S/ 31.00');

    await user.click(cartCheeseCheckbox);
    expect(cartCheeseCheckbox).not.toBeChecked();
    expect(screen.getByTestId('pos-checkout-total')).toHaveTextContent('S/ 26.00');

    // 2. CustomPizzaModal: single checkbox, no increment/decrement buttons
    await user.click(
      screen.getByRole('button', { name: /Personalizada Mediana S\/ 32\.00/i }),
    );
    const customDialog = await screen.findByRole('dialog');
    expect(within(customDialog).queryByRole('button', { name: /Aumentar queso extra/i })).toBeNull();
    expect(within(customDialog).queryByRole('button', { name: /Disminuir queso extra/i })).toBeNull();

    const customIngGroup = within(customDialog).getByRole('group', {
      name: /Opciones de ingredientes para pizza Personalizada/i,
    });
    await user.click(within(customIngGroup).getAllByRole('button')[0]);

    const customCheeseCheckbox = within(customDialog).getByRole('checkbox', {
      name: /Queso extra/i,
    });
    expect(customCheeseCheckbox).not.toBeChecked();
    await user.click(customCheeseCheckbox);
    expect(customCheeseCheckbox).toBeChecked();
    expect(within(customDialog).getByText(/Total ítem: S\/ 37\.00/i)).toBeInTheDocument();

    await user.click(within(customDialog).getByRole('button', { name: /Agregar personalizada/i }));

    // 3. HalfAndHalfModal: single checkbox, no increment/decrement buttons
    await user.click(screen.getByRole('button', { name: /Mitad y Mitad \(Familiar\)/i }));
    const halfDialog = await screen.findByRole('dialog');
    expect(
      within(halfDialog).queryByRole('button', { name: /Aumentar queso extra/i }),
    ).toBeNull();
    expect(
      within(halfDialog).queryByRole('button', { name: /Disminuir queso extra/i }),
    ).toBeNull();

    await user.selectOptions(
      within(halfDialog).getByLabelText('1ra mitad (Familiar)'),
      'var-americana-familiar',
    );
    await user.selectOptions(
      within(halfDialog).getByLabelText('2da mitad (Familiar)'),
      'var-suprema-familiar',
    );

    const halfCheeseCheckbox = within(halfDialog).getByRole('checkbox', {
      name: /Queso extra/i,
    });
    expect(halfCheeseCheckbox).not.toBeChecked();
    await user.click(halfCheeseCheckbox);
    expect(halfCheeseCheckbox).toBeChecked();
    expect(within(halfDialog).getByText(/Precio Familiar: S\/ 53\.00/i)).toBeInTheDocument();

    await user.click(within(halfDialog).getByRole('button', { name: /Agregar Mitad y Mitad/i }));

    // Total: 26.00 (no extra cheese) + 37.00 (32 + 5) + 53.00 (48 + 5) = 116.00
    expect(screen.getByTestId('pos-checkout-total')).toHaveTextContent('S/ 116.00');

    // Submit order and assert strict binary extra_cheese_qty (0 or 1)
    await user.click(screen.getByRole('button', { name: /Cobrar Efectivo/i }));
    await waitFor(() => expect(createdPayloads).toHaveLength(1));

    expect(createdPayloads[0].items.map((item) => item.extra_cheese_qty)).toEqual([0, 1, 1]);
  });
});
