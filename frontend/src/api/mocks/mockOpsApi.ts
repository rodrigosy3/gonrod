import { ApiError } from '../httpClient';
import type {
  AuditLogListResponse,
  BoxMovementCreateRequest,
  BoxMovementResponse,
  BusinessSettingsResponse,
  BusinessSettingsUpdateRequest,
  DailyCashSummaryResponse,
  DoughBatchCreateRequest,
  DoughBatchDiscardRequest,
  DoughBatchDiscardResponse,
  DoughBatchExtendRequest,
  DoughBatchResponse,
  ExpenseCreateRequest,
  ExpenseResponse,
  IngredientCreateRequest,
  IngredientMoldsRequest,
  IngredientMovementResponse,
  IngredientReconcileRequest,
  IngredientResponse,
  IngredientStandardsUpdateRequest,
  IngredientUpdateRequest,
  InvoiceReminderCreateRequest,
  InvoiceReminderResponse,
  InvoiceReminderStatus,
  InvoiceReminderUpdateRequest,
  McpTokenCreatedResponse,
  McpTokenCreateRequest,
  McpTokenItemResponse,
  MonthlyReportDTO,
  OrderPaymentResponse,
  ProductCreateRequest,
  ProductResponse,
  ProductUpdateRequest,
  ReportScheduleItemResponse,
  ReportSchedulesUpdateRequest,
  TelegramDeliveryResponse,
  UserCreateRequest,
  UserResponse,
  UserUpdateRequest,
  VariantResponse,
  VariantUpdateRequest,
  WasteLogCreateRequest,
  WasteLogResponse,
} from '../types';

const MOCK_DATE = '2026-12-30';

let mockExpenses: ExpenseResponse[] = [
  {
    id: 'exp-1',
    business_date: MOCK_DATE,
    category: 'INGREDIENTS',
    description: 'Albahaca fresca y tomates',
    amount: '18.50',
    payment_method: 'CASH',
    source_channel: 'PWA',
    created_by: 'user-owner',
    created_at: '2026-12-30T19:15:00-05:00',
  },
];

let mockCashSummary: DailyCashSummaryResponse = {
  business_date: MOCK_DATE,
  has_session_opened: true,
  opening_cash_amount: '50.00',
  default_opening_cash: '50.00',
  cash_sales: '120.00',
  yape_sales_verified: '45.00',
  yape_sales_pending: '35.00',
  yape_sales_total: '80.00',
  bank_transfer_sales: '0.00',
  card_sales: '0.00',
  total_net_sales: '200.00',
  yape_change_out: '10.00',
  cash_expenses: '18.50',
  yape_expenses: '0.00',
  other_expenses: '0.00',
  total_expenses: '18.50',
  expected_physical_cash: '161.50',
  expected_net_yape: '70.00',
  volume_metrics: {
    commercial_orders_count: 6,
    pizzas_sold_count: 8,
    pizzas_by_size: { PERSONAL: 2, MEDIUM: 2, FAMILIAR: 4 },
    internal_consumption_orders_count: 1,
    internal_consumption_pizzas_count: 1,
  },
  pending_yape_payments: [
    {
      payment_id: 'pay-yape-1',
      order_id: 'ord-101',
      order_number: 1,
      created_at: '2026-12-30T19:30:00-05:00',
      amount: '35.00',
      items: ['1x Pepperoni Familiar'],
    },
  ],
  reclassifiable_cash_payments: [
    {
      payment_id: 'pay-cash-1',
      order_id: 'ord-102',
      order_number: 2,
      created_at: '2026-12-30T19:45:00-05:00',
      amount: '30.00',
      items: ['1x Americana Familiar'],
    },
  ],
  unpaid_orders: [
    {
      order_id: 'ord-103',
      order_number: 3,
      order_type: 'PICKUP',
      operational_status: 'READY',
      payment_status: 'PENDING',
      customer_name: 'Carlos Ramos',
      total_amount: '42.00',
      amount_paid: '0.00',
      balance_due: '42.00',
      created_at: '2026-12-30T20:00:00-05:00',
    },
  ],
};

let mockWasteLogs: WasteLogResponse[] = [
  {
    id: 'waste-1',
    business_date: MOCK_DATE,
    waste_type: 'OTHER',
    dough_batch_id: null,
    box_stock_id: null,
    ingredient_id: null,
    resellable_item_id: null,
    quantity: '1.00',
    estimated_cost: '8.00',
    reason: 'Pizza quemada en borde',
    source_channel: 'PWA',
    created_by: 'user-owner',
    created_at: '2026-12-30T20:10:00-05:00',
  },
];

let mockReminders: InvoiceReminderResponse[] = [
  {
    id: 'rem-1',
    order_id: null,
    business_date: MOCK_DATE,
    document_type: 'BOLETA',
    customer_document_number: '12345678',
    customer_name: 'MARIA LOPEZ TORRES',
    amount: '42.00',
    notes: 'Enviar por WhatsApp al emitir',
    status: 'PENDING',
    created_by: 'user-owner',
    resolved_by: null,
    resolved_at: null,
    created_at: '2026-12-30T19:50:00-05:00',
  },
];

let mockSettings: BusinessSettingsResponse = {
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

let mockSchedules: ReportScheduleItemResponse[] = [
  {
    id: 'sched-1',
    slot_code: 'NIGHT_CLOSE',
    trigger_mode: 'HYBRID_CLOSE',
    scheduled_time: null,
    report_scope: 'CURRENT_DAY',
    is_active: true,
  },
  {
    id: 'sched-2',
    slot_code: 'MORNING_REVIEW',
    trigger_mode: 'FIXED_TIME',
    scheduled_time: '09:00:00',
    report_scope: 'PREVIOUS_DAY',
    is_active: true,
  },
];

let mockUsers: UserResponse[] = [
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
    full_name: 'Administrador Local',
    role: 'ADMIN',
    is_active: true,
    created_at: '2026-01-02T10:00:00-05:00',
  },
  {
    id: 'user-cashier',
    username: 'cajero1',
    full_name: 'Cajero Turno Noche',
    role: 'CASHIER',
    is_active: true,
    created_at: '2026-01-05T10:00:00-05:00',
  },
];

let mockMcpTokens: McpTokenItemResponse[] = [
  {
    id: 'pat-1',
    user_id: 'user-owner',
    label: 'Asistente Claude Desktop',
    token_prefix: 'gonrod_pat_a1b2',
    last_used_at: '2026-12-30T19:00:00-05:00',
    expires_at: null,
    revoked_at: null,
    created_at: '2026-12-01T10:00:00-05:00',
  },
];

const mockAuditLogs: AuditLogListResponse = {
  items: [
    {
      id: 'aud-1',
      actor_user_id: 'user-owner',
      actor_username: 'owner',
      actor_role: 'OWNER',
      source_channel: 'PWA',
      action: 'STORE_SESSION_OPENED',
      entity_type: 'store_sessions',
      entity_id: 'sess-1',
      details: { opening_cash_amount: '50.00' },
      created_at: '2026-12-30T18:05:00-05:00',
    },
  ],
  total: 1,
  limit: 50,
  offset: 0,
};

function toMoney(value: number): string {
  return value.toFixed(2);
}

// Cash mocks
export async function mockGetDailyCashSummary(): Promise<DailyCashSummaryResponse> {
  return structuredClone(mockCashSummary);
}

export async function mockVerifyOrReclassifyYape(
  paymentId: string,
): Promise<OrderPaymentResponse> {
  const pendingIdx = mockCashSummary.pending_yape_payments.findIndex(
    (p) => p.payment_id === paymentId,
  );
  if (pendingIdx >= 0) {
    const item = mockCashSummary.pending_yape_payments[pendingIdx];
    const amt = Number(item.amount);
    mockCashSummary.pending_yape_payments.splice(pendingIdx, 1);
    mockCashSummary.yape_sales_pending = toMoney(
      Math.max(0, Number(mockCashSummary.yape_sales_pending) - amt),
    );
    mockCashSummary.yape_sales_verified = toMoney(
      Number(mockCashSummary.yape_sales_verified) + amt,
    );
    return {
      id: item.payment_id,
      order_id: item.order_id,
      business_date: MOCK_DATE,
      payment_method: 'YAPE',
      status: 'ACTIVE',
      amount: item.amount,
      cash_received: null,
      change_via_yape: '0.00',
      verification_status: 'VERIFIED',
      reclassified_from_method: null,
      verified_by: 'user-owner',
      verified_at: new Date().toISOString(),
      created_at: item.created_at,
    };
  }

  const cashIdx = mockCashSummary.reclassifiable_cash_payments.findIndex(
    (p) => p.payment_id === paymentId,
  );
  if (cashIdx >= 0) {
    const item = mockCashSummary.reclassifiable_cash_payments[cashIdx];
    const amt = Number(item.amount);
    mockCashSummary.reclassifiable_cash_payments.splice(cashIdx, 1);
    mockCashSummary.cash_sales = toMoney(Math.max(0, Number(mockCashSummary.cash_sales) - amt));
    mockCashSummary.expected_physical_cash = toMoney(
      Number(mockCashSummary.expected_physical_cash) - amt,
    );
    mockCashSummary.yape_sales_verified = toMoney(
      Number(mockCashSummary.yape_sales_verified) + amt,
    );
    mockCashSummary.yape_sales_total = toMoney(Number(mockCashSummary.yape_sales_total) + amt);
    mockCashSummary.expected_net_yape = toMoney(Number(mockCashSummary.expected_net_yape) + amt);
    return {
      id: item.payment_id,
      order_id: item.order_id,
      business_date: MOCK_DATE,
      payment_method: 'YAPE',
      status: 'ACTIVE',
      amount: item.amount,
      cash_received: null,
      change_via_yape: '0.00',
      verification_status: 'VERIFIED',
      reclassified_from_method: 'CASH',
      verified_by: 'user-owner',
      verified_at: new Date().toISOString(),
      created_at: item.created_at,
    };
  }

  throw new ApiError(404, 'PAYMENT_NOT_FOUND', 'Pago no encontrado.');
}

export async function mockVoidPayment(paymentId: string): Promise<OrderPaymentResponse> {
  return {
    id: paymentId,
    order_id: 'ord-101',
    business_date: MOCK_DATE,
    payment_method: 'CASH',
    status: 'VOIDED',
    amount: '0.00',
    cash_received: null,
    change_via_yape: '0.00',
    verification_status: 'NOT_APPLICABLE',
    reclassified_from_method: null,
    verified_by: null,
    verified_at: null,
    created_at: new Date().toISOString(),
  };
}

export async function mockListExpenses(): Promise<ExpenseResponse[]> {
  return structuredClone(mockExpenses);
}

export async function mockRegisterExpense(
  payload: ExpenseCreateRequest,
): Promise<ExpenseResponse> {
  const amt = Number(payload.amount);
  const created: ExpenseResponse = {
    id: `exp-${mockExpenses.length + 1}`,
    business_date: MOCK_DATE,
    category: payload.category,
    description: payload.description,
    amount: toMoney(amt),
    payment_method: payload.payment_method,
    source_channel: 'PWA',
    created_by: 'user-owner',
    created_at: new Date().toISOString(),
  };
  mockExpenses = [created, ...mockExpenses];
  mockCashSummary.total_expenses = toMoney(Number(mockCashSummary.total_expenses) + amt);
  if (payload.payment_method === 'CASH') {
    mockCashSummary.cash_expenses = toMoney(Number(mockCashSummary.cash_expenses) + amt);
    mockCashSummary.expected_physical_cash = toMoney(
      Number(mockCashSummary.expected_physical_cash) - amt,
    );
  } else if (payload.payment_method === 'YAPE') {
    mockCashSummary.yape_expenses = toMoney(Number(mockCashSummary.yape_expenses) + amt);
    mockCashSummary.expected_net_yape = toMoney(
      Number(mockCashSummary.expected_net_yape) - amt,
    );
  } else {
    mockCashSummary.other_expenses = toMoney(Number(mockCashSummary.other_expenses) + amt);
  }
  return structuredClone(created);
}

// Inventory mocks
export async function mockRegisterDoughBatch(
  payload: DoughBatchCreateRequest,
): Promise<DoughBatchResponse> {
  return {
    id: `batch-${Date.now()}`,
    size_code: payload.size_code,
    produced_date: payload.produced_date,
    original_expires_at: payload.produced_date,
    expires_at: payload.produced_date,
    initial_qty: payload.initial_qty,
    remaining_qty: payload.initial_qty,
    status: 'ACTIVE',
    stock_current_stock: payload.initial_qty,
  };
}

export async function mockExtendDoughBatch(
  batchId: string,
  payload: DoughBatchExtendRequest,
): Promise<DoughBatchResponse> {
  return {
    id: batchId,
    size_code: 'FAMILIAR',
    produced_date: MOCK_DATE,
    original_expires_at: MOCK_DATE,
    expires_at: payload.new_expires_at,
    initial_qty: 10,
    remaining_qty: 5,
    status: 'ACTIVE',
    stock_current_stock: 5,
  };
}

export async function mockDiscardDoughBatch(
  batchId: string,
  payload: DoughBatchDiscardRequest,
): Promise<DoughBatchDiscardResponse> {
  const wasteId = `waste-${Date.now()}`;
  mockWasteLogs = [
    {
      id: wasteId,
      business_date: MOCK_DATE,
      waste_type: payload.waste_type,
      dough_batch_id: batchId,
      box_stock_id: null,
      ingredient_id: null,
      resellable_item_id: null,
      quantity: '5.00',
      estimated_cost: payload.estimated_cost !== undefined && payload.estimated_cost !== null
        ? toMoney(Number(payload.estimated_cost))
        : null,
      reason: payload.reason,
      source_channel: 'PWA',
      created_by: 'user-owner',
      created_at: new Date().toISOString(),
    },
    ...mockWasteLogs,
  ];
  return {
    batch: {
      id: batchId,
      size_code: 'FAMILIAR',
      produced_date: MOCK_DATE,
      original_expires_at: MOCK_DATE,
      expires_at: MOCK_DATE,
      initial_qty: 10,
      remaining_qty: 0,
      status: 'DISCARDED',
      stock_current_stock: 0,
    },
    waste_log_id: wasteId,
  };
}

export async function mockRegisterBoxMovement(
  payload: BoxMovementCreateRequest,
): Promise<BoxMovementResponse> {
  return {
    id: `box-mov-${Date.now()}`,
    box_stock_id: `box-${payload.size_code.toLowerCase()}`,
    size_code: payload.size_code,
    movement_type: payload.movement_type,
    quantity_delta: payload.quantity_delta,
    notes: payload.notes ?? null,
    current_stock: Math.max(0, 20 + payload.quantity_delta),
    waste_log_id: payload.movement_type === 'DAMAGED' ? `waste-${Date.now()}` : null,
  };
}

export async function mockRegisterIngredientMolds(
  ingredientId: string,
  payload: IngredientMoldsRequest,
): Promise<IngredientMovementResponse> {
  const totalGrams = payload.mold_weights_grams.reduce((acc, n) => acc + n, 0);
  return {
    movement_id: `ing-mov-${Date.now()}`,
    ingredient_id: ingredientId,
    movement_type: 'MOLD_ENTRY',
    quantity_delta: totalGrams,
    previous_stock: 1200,
    current_stock: 1200 + totalGrams,
  };
}

export async function mockReconcileIngredientStock(
  ingredientId: string,
  payload: IngredientReconcileRequest,
): Promise<IngredientMovementResponse> {
  return {
    movement_id: `ing-rec-${Date.now()}`,
    ingredient_id: ingredientId,
    movement_type: 'RECONCILIATION',
    quantity_delta: payload.counted_stock - 1200,
    previous_stock: 1200,
    current_stock: payload.counted_stock,
  };
}

export async function mockListWasteLogs(): Promise<WasteLogResponse[]> {
  return structuredClone(mockWasteLogs);
}

export async function mockCreateWasteLog(
  payload: WasteLogCreateRequest,
): Promise<WasteLogResponse> {
  const created: WasteLogResponse = {
    id: `waste-${Date.now()}`,
    business_date: MOCK_DATE,
    waste_type: payload.waste_type,
    dough_batch_id: null,
    box_stock_id: null,
    ingredient_id: payload.ingredient_id ?? null,
    resellable_item_id: null,
    quantity: toMoney(Number(payload.quantity)),
    estimated_cost:
      payload.estimated_cost !== undefined && payload.estimated_cost !== null
        ? toMoney(Number(payload.estimated_cost))
        : null,
    reason: payload.reason,
    source_channel: 'PWA',
    created_by: 'user-owner',
    created_at: new Date().toISOString(),
  };
  mockWasteLogs = [created, ...mockWasteLogs];
  return structuredClone(created);
}

// Reminders mocks
export async function mockListReminders(
  status?: InvoiceReminderStatus,
): Promise<InvoiceReminderResponse[]> {
  if (!status) {
    return structuredClone(mockReminders);
  }
  return structuredClone(mockReminders.filter((item) => item.status === status));
}

export async function mockCreateReminder(
  payload: InvoiceReminderCreateRequest,
): Promise<InvoiceReminderResponse> {
  const created: InvoiceReminderResponse = {
    id: `rem-${Date.now()}`,
    order_id: payload.order_id ?? null,
    business_date: MOCK_DATE,
    document_type: payload.document_type,
    customer_document_number: payload.customer_document_number,
    customer_name: payload.customer_name ?? 'Cliente',
    amount: toMoney(Number(payload.amount)),
    notes: payload.notes ?? null,
    status: 'PENDING',
    created_by: 'user-owner',
    resolved_by: null,
    resolved_at: null,
    created_at: new Date().toISOString(),
  };
  mockReminders = [created, ...mockReminders];
  return structuredClone(created);
}

export async function mockUpdateReminder(
  reminderId: string,
  payload: InvoiceReminderUpdateRequest,
): Promise<InvoiceReminderResponse> {
  const idx = mockReminders.findIndex((r) => r.id === reminderId);
  if (idx < 0) {
    throw new ApiError(404, 'REMINDER_NOT_FOUND', 'Recordatorio no encontrado.');
  }
  const current = mockReminders[idx];
  const updated: InvoiceReminderResponse = {
    ...current,
    status: payload.status ?? current.status,
    customer_name: payload.customer_name ?? current.customer_name,
    notes: payload.notes !== undefined ? payload.notes : current.notes,
    resolved_by: payload.status ? 'user-owner' : current.resolved_by,
    resolved_at: payload.status ? new Date().toISOString() : current.resolved_at,
  };
  mockReminders[idx] = updated;
  return structuredClone(updated);
}

// Reporting mocks
export async function mockGetMonthlyReport(
  year: number,
  month: number,
): Promise<MonthlyReportDTO> {
  const mm = String(month).padStart(2, '0');
  return {
    period: {
      year,
      month,
      start_date: `${year}-${mm}-01`,
      end_date: `${year}-${mm}-28`,
    },
    financials: {
      gross_sales_before_discounts: '12450.00',
      discounts_granted_total: '180.00',
      net_sales_collected: '12270.00',
      sales_by_method: {
        CASH: '6800.00',
        YAPE: '4970.00',
        CARD: '350.00',
        BANK_TRANSFER: '150.00',
      },
      yape_change_total: '240.00',
      expenses_by_category: {
        INGREDIENTS: '3100.00',
        PACKAGING: '480.00',
        UTILITIES: '420.00',
      },
      expenses_total: '4000.00',
      net_cashflow: '8270.00',
    },
    operations: {
      total_orders: 312,
      orders_by_type: {
        DINE_IN: 98,
        TAKEOUT: 145,
        PICKUP: 62,
        INTERNAL_CONSUMPTION: 7,
      },
      top_varieties: [
        { name: 'Pepperoni', quantity: 112 },
        { name: 'Americana', quantity: 89 },
        { name: 'Hawaiana', quantity: 64 },
      ],
      pizzas_by_size: { PERSONAL: 68, MEDIUM: 95, FAMILIAR: 240 },
      half_and_half_count: 42,
      internal_consumption_count: 7,
      cancelled_orders_count: 4,
      resellable_recovered_vs_discarded: {
        recovered_sold_count: 6,
        discarded_count: 1,
        available_count: 0,
        recovered_amount: '185.00',
        recovery_rate_pct: '85.71',
      },
    },
    daily_breakdown: [
      {
        business_date: `${year}-${mm}-01`,
        net_sales_collected: '540.00',
        expenses_total: '120.00',
        orders_count: 14,
        was_paused: false,
      },
      {
        business_date: `${year}-${mm}-02`,
        net_sales_collected: '0.00',
        expenses_total: '0.00',
        orders_count: 0,
        was_paused: true,
      },
    ],
    real_hours_metrics: {
      manual_sessions_count: 24,
      excluded_auto_timeout_count: 2,
      excluded_paused_sessions_count: 1,
      avg_open_time_local: '18:08',
      avg_close_time_local: '23:12',
      avg_duration_minutes: 304,
    },
    waste_informative_total: {
      count: 5,
      by_type: { DOUGH_EXPIRED: 2, RESELLABLE_DISCARD: 1, OTHER: 2 },
      estimated_cost_total: '46.50',
    },
  };
}

export async function mockSendDailyTelegram(): Promise<TelegramDeliveryResponse> {
  return {
    id: `del-${Date.now()}`,
    delivery_type: 'DAILY_SCHEDULED',
    business_date: MOCK_DATE,
    slot_key: 'MANUAL',
    status: 'SENT',
    retry_count: 0,
    telegram_message_id: '9001',
    error_detail: null,
    created_at: new Date().toISOString(),
    sent_at: new Date().toISOString(),
  };
}

// Settings, Schedules, Catalog Admin, Users, PATs, Audit mocks
export async function mockGetBusinessSettings(): Promise<BusinessSettingsResponse> {
  return structuredClone(mockSettings);
}

export async function mockUpdateBusinessSettings(
  payload: BusinessSettingsUpdateRequest,
): Promise<BusinessSettingsResponse> {
  mockSettings = {
    ...mockSettings,
    timezone: payload.timezone ?? mockSettings.timezone,
    business_day_cutoff_time:
      payload.business_day_cutoff_time ?? mockSettings.business_day_cutoff_time,
    reference_open_time: payload.reference_open_time ?? mockSettings.reference_open_time,
    reference_close_time: payload.reference_close_time ?? mockSettings.reference_close_time,
    post_close_grace_minutes:
      payload.post_close_grace_minutes ?? mockSettings.post_close_grace_minutes,
    non_working_days: payload.non_working_days ?? mockSettings.non_working_days,
    default_opening_cash:
      payload.default_opening_cash !== undefined && payload.default_opening_cash !== null
        ? toMoney(Number(payload.default_opening_cash))
        : mockSettings.default_opening_cash,
    dough_shelf_life_days: payload.dough_shelf_life_days ?? mockSettings.dough_shelf_life_days,
    telegram_reports_enabled:
      payload.telegram_reports_enabled ?? mockSettings.telegram_reports_enabled,
    negative_stock_alert_hours:
      payload.negative_stock_alert_hours ?? mockSettings.negative_stock_alert_hours,
    mcp_enabled: payload.mcp_enabled ?? mockSettings.mcp_enabled,
    mcp_confirm_cooldown_seconds:
      payload.mcp_confirm_cooldown_seconds ?? mockSettings.mcp_confirm_cooldown_seconds,
    updated_at: new Date().toISOString(),
  };
  return structuredClone(mockSettings);
}

export async function mockGetReportSchedules(): Promise<ReportScheduleItemResponse[]> {
  return structuredClone(mockSchedules);
}

export async function mockUpdateReportSchedules(
  payload: ReportSchedulesUpdateRequest,
): Promise<ReportScheduleItemResponse[]> {
  mockSchedules = payload.schedules.map((item, index) => ({
    id: `sched-${index + 1}`,
    slot_code: item.slot_code,
    trigger_mode: item.trigger_mode,
    scheduled_time: item.scheduled_time ?? null,
    report_scope: item.report_scope,
    is_active: item.is_active,
  }));
  return structuredClone(mockSchedules);
}

export async function mockCreateProduct(
  payload: ProductCreateRequest,
): Promise<ProductResponse> {
  return {
    id: `prod-${Date.now()}`,
    category: payload.category,
    name: payload.name,
    is_customizable: payload.is_customizable ?? false,
    included_ingredients_limit: payload.included_ingredients_limit ?? 0,
    sort_order: payload.sort_order ?? 0,
    is_active: payload.is_active ?? true,
    base_ingredient_ids: payload.base_ingredient_ids ?? [],
    variants: payload.variants.map((v, idx) => ({
      id: `var-${Date.now()}-${idx}`,
      size_code: v.size_code ?? null,
      price: toMoney(Number(v.price)),
      is_active: true,
    })),
  };
}

export async function mockUpdateProduct(
  productId: string,
  payload: ProductUpdateRequest,
): Promise<ProductResponse> {
  return {
    id: productId,
    category: 'PIZZA',
    name: payload.name ?? 'Producto actualizado',
    is_customizable: payload.is_customizable ?? false,
    included_ingredients_limit: payload.included_ingredients_limit ?? 0,
    sort_order: payload.sort_order ?? 0,
    is_active: payload.is_active ?? true,
    base_ingredient_ids: payload.base_ingredient_ids ?? [],
    variants: [],
  };
}

export async function mockUpdateVariant(
  variantId: string,
  payload: VariantUpdateRequest,
): Promise<VariantResponse> {
  return {
    id: variantId,
    size_code: 'FAMILIAR',
    price: payload.price !== undefined && payload.price !== null ? toMoney(Number(payload.price)) : '2.00',
    is_active: payload.is_active ?? true,
  };
}

export async function mockCreateIngredient(
  payload: IngredientCreateRequest,
): Promise<IngredientResponse> {
  return {
    id: `ing-${Date.now()}`,
    name: payload.name,
    is_custom_option: payload.is_custom_option ?? false,
    is_extra_option: payload.is_extra_option ?? false,
    extra_price: toMoney(Number(payload.extra_price ?? 2)),
    tracks_stock: payload.tracks_stock ?? false,
    stock_unit: payload.stock_unit ?? 'GRAMS',
    current_stock: 0,
    min_stock_alert: payload.min_stock_alert ?? 0,
    notify_low_stock: payload.notify_low_stock ?? false,
    is_active: true,
    standards: [],
  };
}

export async function mockUpdateIngredient(
  ingredientId: string,
  payload: IngredientUpdateRequest,
): Promise<IngredientResponse> {
  return {
    id: ingredientId,
    name: payload.name ?? 'Ingrediente',
    is_custom_option: payload.is_custom_option ?? true,
    is_extra_option: payload.is_extra_option ?? true,
    extra_price:
      payload.extra_price !== undefined && payload.extra_price !== null
        ? toMoney(Number(payload.extra_price))
        : '2.00',
    tracks_stock: payload.tracks_stock ?? false,
    stock_unit: payload.stock_unit ?? 'GRAMS',
    current_stock: 0,
    min_stock_alert: payload.min_stock_alert ?? 0,
    notify_low_stock: payload.notify_low_stock ?? false,
    is_active: payload.is_active ?? true,
    standards: [],
  };
}

export async function mockReplaceIngredientStandards(
  ingredientId: string,
  payload: IngredientStandardsUpdateRequest,
): Promise<IngredientResponse> {
  return {
    id: ingredientId,
    name: 'Queso Mozzarella',
    is_custom_option: false,
    is_extra_option: false,
    extra_price: '5.00',
    tracks_stock: true,
    stock_unit: 'GRAMS',
    current_stock: 2400,
    min_stock_alert: 1500,
    notify_low_stock: true,
    is_active: true,
    standards: payload.standards,
  };
}

export async function mockListUsers(): Promise<UserResponse[]> {
  return structuredClone(mockUsers);
}

export async function mockCreateUser(payload: UserCreateRequest): Promise<UserResponse> {
  const created: UserResponse = {
    id: `user-${Date.now()}`,
    username: payload.username,
    full_name: payload.full_name,
    role: payload.role,
    is_active: true,
    created_at: new Date().toISOString(),
  };
  mockUsers = [...mockUsers, created];
  return structuredClone(created);
}

export async function mockUpdateUser(
  userId: string,
  payload: UserUpdateRequest,
): Promise<UserResponse> {
  const idx = mockUsers.findIndex((u) => u.id === userId);
  if (idx < 0) {
    throw new ApiError(404, 'USER_NOT_FOUND', 'Usuario no encontrado.');
  }
  const current = mockUsers[idx];
  const updated: UserResponse = {
    ...current,
    full_name: payload.full_name ?? current.full_name,
    role: payload.role ?? current.role,
    is_active: payload.is_active ?? current.is_active,
  };
  mockUsers[idx] = updated;
  return structuredClone(updated);
}

export async function mockDeleteUser(userId: string): Promise<void> {
  mockUsers = mockUsers.filter((u) => u.id !== userId);
}

export async function mockListMcpTokens(): Promise<McpTokenItemResponse[]> {
  return structuredClone(mockMcpTokens);
}

export async function mockCreateMcpToken(
  payload: McpTokenCreateRequest,
): Promise<McpTokenCreatedResponse> {
  const prefix = `gonrod_pat_${Math.random().toString(16).slice(2, 6)}`;
  const plainToken = `${prefix}_${Math.random().toString(36).slice(2, 14)}`;
  const expiresAt = payload.expires_in_days
    ? new Date(Date.now() + payload.expires_in_days * 86400 * 1000).toISOString()
    : null;
  const item: McpTokenItemResponse = {
    id: `pat-${Date.now()}`,
    user_id: payload.user_id ?? 'user-owner',
    label: payload.label,
    token_prefix: prefix,
    last_used_at: null,
    expires_at: expiresAt,
    revoked_at: null,
    created_at: new Date().toISOString(),
  };
  mockMcpTokens = [item, ...mockMcpTokens];
  return {
    id: item.id,
    user_id: item.user_id,
    label: item.label,
    token_prefix: item.token_prefix,
    plain_token: plainToken,
    expires_at: item.expires_at,
    created_at: item.created_at,
  };
}

export async function mockRevokeMcpToken(tokenId: string): Promise<void> {
  mockMcpTokens = mockMcpTokens.map((t) =>
    t.id === tokenId ? { ...t, revoked_at: new Date().toISOString() } : t,
  );
}

export async function mockListAuditLogs(): Promise<AuditLogListResponse> {
  return structuredClone(mockAuditLogs);
}
