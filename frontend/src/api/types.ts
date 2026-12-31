// Strictly aligned with Pydantic schemas in backend/app/modules/ and app/core/exceptions.py

export type MoneyString = string;
export type MoneyInput = string | number;

// Standard backend error envelope (backend/app/core/exceptions.py)
export interface ApiErrorBody {
  code: string;
  message: string;
  details: unknown;
}

export interface ApiErrorEnvelope {
  error: ApiErrorBody;
}

// Auth & RBAC (backend/app/modules/auth/schemas.py)
export type UserRole = 'OWNER' | 'ADMIN' | 'CASHIER' | 'WAITER' | 'CUSTOMER';
export type StaffRole = 'OWNER' | 'ADMIN' | 'CASHIER' | 'WAITER';

export interface LoginRequest {
  username: string;
  password: string;
  device_label?: string;
}

export interface AuthUserSummary {
  id: string;
  username: string;
  full_name: string;
  role: UserRole;
}

export interface TokenResponse {
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
  user: AuthUserSummary;
}

export interface SessionItemResponse {
  id: string;
  device_label: string;
  ip_address: string | null;
  created_at: string;
  expires_at: string;
  is_current: boolean;
}

export interface WsTicketResponse {
  ticket: string;
  expires_in: number;
}

export interface UserResponse {
  id: string;
  username: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface UserCreateRequest {
  username: string;
  password: string;
  full_name: string;
  role: StaffRole;
}

export interface UserUpdateRequest {
  full_name?: string | null;
  role?: StaffRole | null;
  password?: string | null;
  is_active?: boolean | null;
}

export interface McpTokenCreateRequest {
  label: string;
  expires_in_days?: number | null;
  user_id?: string | null;
}

export interface McpTokenCreatedResponse {
  id: string;
  user_id: string;
  label: string;
  token_prefix: string;
  plain_token: string;
  expires_at: string | null;
  created_at: string;
}

export interface McpTokenItemResponse {
  id: string;
  user_id: string;
  label: string;
  token_prefix: string;
  last_used_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

// Store status, sessions, pauses & settings (backend/app/modules/store/schemas.py)
export type TriggerMode = 'HYBRID_CLOSE' | 'FIXED_TIME';
export type ReportScope = 'CURRENT_DAY' | 'PREVIOUS_DAY';

export interface ActiveSessionSummary {
  id: string;
  opened_at: string;
  opening_cash_amount: MoneyString;
}

export interface ActivePauseSummary {
  id: string;
  started_at: string;
  reason: string | null;
}

export interface StoreStatusResponse {
  business_date: string;
  is_open: boolean;
  active_session: ActiveSessionSummary | null;
  suggested_opening_cash: MoneyString;
  is_paused: boolean;
  active_pause: ActivePauseSummary | null;
  is_non_working_day: boolean;
  mcp_enabled: boolean;
}

export interface OpenStoreSessionRequest {
  opening_cash_amount?: MoneyInput | null;
  notes?: string | null;
}

export interface CloseStoreSessionRequest {
  notes?: string | null;
}

export interface StoreSessionResponse {
  id: string;
  business_date: string;
  opening_cash_amount: MoneyString;
  opened_at: string;
  opened_by: string;
  closed_at: string | null;
  closed_by: string | null;
  close_type: string | null;
  notes: string | null;
}

export interface StartStorePauseRequest {
  reason?: string | null;
}

export interface StorePauseResponse {
  id: string;
  started_at: string;
  ended_at: string | null;
  reason: string | null;
  started_by: string;
  ended_by: string | null;
}

export interface BusinessSettingsResponse {
  id: number;
  timezone: string;
  business_day_cutoff_time: string;
  reference_open_time: string;
  reference_close_time: string;
  post_close_grace_minutes: number;
  non_working_days: number[];
  default_opening_cash: MoneyString;
  dough_shelf_life_days: number;
  telegram_reports_enabled: boolean;
  negative_stock_alert_hours: number;
  mcp_enabled: boolean;
  mcp_confirm_cooldown_seconds: number;
  updated_by: string | null;
  updated_at: string;
}

export interface BusinessSettingsUpdateRequest {
  timezone?: string | null;
  business_day_cutoff_time?: string | null;
  reference_open_time?: string | null;
  reference_close_time?: string | null;
  post_close_grace_minutes?: number | null;
  non_working_days?: number[] | null;
  default_opening_cash?: MoneyInput | null;
  dough_shelf_life_days?: number | null;
  telegram_reports_enabled?: boolean | null;
  negative_stock_alert_hours?: number | null;
  mcp_enabled?: boolean | null;
  mcp_confirm_cooldown_seconds?: number | null;
}

export interface ReportScheduleItemResponse {
  id: string;
  slot_code: string;
  trigger_mode: TriggerMode;
  scheduled_time: string | null;
  report_scope: ReportScope;
  is_active: boolean;
}

export interface ReportScheduleUpdateItem {
  slot_code: string;
  trigger_mode: TriggerMode;
  scheduled_time?: string | null;
  report_scope: ReportScope;
  is_active: boolean;
}

export interface ReportSchedulesUpdateRequest {
  schedules: ReportScheduleUpdateItem[];
}

// Catalog mutations (backend/app/modules/catalog/schemas.py)
export interface VariantCreateItem {
  size_code?: SizeCode | null;
  price: MoneyInput;
}

export interface ProductCreateRequest {
  category: ProductCategory;
  name: string;
  is_customizable?: boolean;
  included_ingredients_limit?: number;
  sort_order?: number;
  is_active?: boolean;
  base_ingredient_ids?: string[];
  variants: VariantCreateItem[];
}

export interface ProductUpdateRequest {
  name?: string | null;
  is_customizable?: boolean | null;
  included_ingredients_limit?: number | null;
  sort_order?: number | null;
  is_active?: boolean | null;
  base_ingredient_ids?: string[] | null;
}

export interface VariantUpdateRequest {
  price?: MoneyInput | null;
  is_active?: boolean | null;
}

export interface IngredientCreateRequest {
  name: string;
  is_custom_option?: boolean;
  is_extra_option?: boolean;
  extra_price?: MoneyInput;
  tracks_stock?: boolean;
  stock_unit?: StockUnit;
  min_stock_alert?: number;
  notify_low_stock?: boolean;
}

export interface IngredientUpdateRequest {
  name?: string | null;
  is_custom_option?: boolean | null;
  is_extra_option?: boolean | null;
  extra_price?: MoneyInput | null;
  tracks_stock?: boolean | null;
  stock_unit?: StockUnit | null;
  min_stock_alert?: number | null;
  notify_low_stock?: boolean | null;
  is_active?: boolean | null;
}

export interface IngredientStandardsUpdateRequest {
  standards: IngredientStandardItem[];
}

// Inventory mutations & waste logs (backend/app/modules/inventory/schemas.py)
export type DoughDiscardWasteType = 'DOUGH_EXPIRED' | 'DOUGH_DAMAGED';
export type GeneralWasteType = 'INGREDIENT_SPOILED' | 'OTHER';
export type BoxMovementInputType = 'RESTOCK' | 'DAMAGED' | 'ADJUSTMENT';
export type DoughBatchStatus = 'ACTIVE' | 'DEPLETED' | 'DISCARDED';

export interface DoughBatchCreateRequest {
  size_code: SizeCode;
  produced_date: string;
  initial_qty: number;
}

export interface DoughBatchResponse {
  id: string;
  size_code: SizeCode;
  produced_date: string;
  original_expires_at: string;
  expires_at: string;
  initial_qty: number;
  remaining_qty: number;
  status: DoughBatchStatus;
  stock_current_stock: number;
}

export interface DoughBatchExtendRequest {
  new_expires_at: string;
  reason: string;
}

export interface DoughBatchDiscardRequest {
  waste_type: DoughDiscardWasteType;
  reason: string;
  estimated_cost?: MoneyInput | null;
}

export interface DoughBatchDiscardResponse {
  batch: DoughBatchResponse;
  waste_log_id: string;
}

export interface BoxMovementCreateRequest {
  size_code: SizeCode;
  movement_type: BoxMovementInputType;
  quantity_delta: number;
  notes?: string | null;
  estimated_cost?: MoneyInput | null;
}

export interface BoxMovementResponse {
  id: string;
  box_stock_id: string;
  size_code: SizeCode;
  movement_type: string;
  quantity_delta: number;
  notes: string | null;
  current_stock: number;
  waste_log_id: string | null;
}

export interface IngredientMoldsRequest {
  mold_weights_grams: number[];
  notes?: string | null;
}

export interface IngredientReconcileRequest {
  counted_stock: number;
  notes?: string | null;
}

export interface IngredientMovementResponse {
  movement_id: string;
  ingredient_id: string;
  movement_type: string;
  quantity_delta: number;
  previous_stock: number;
  current_stock: number;
}

export interface WasteLogCreateRequest {
  waste_type: GeneralWasteType;
  quantity: MoneyInput;
  reason: string;
  ingredient_id?: string | null;
  estimated_cost?: MoneyInput | null;
}

export interface WasteLogResponse {
  id: string;
  business_date: string;
  waste_type: string;
  dough_batch_id: string | null;
  box_stock_id: string | null;
  ingredient_id: string | null;
  resellable_item_id: string | null;
  quantity: MoneyString;
  estimated_cost: MoneyString | null;
  reason: string;
  source_channel: string;
  created_by: string;
  created_at: string;
}

// Billing Reminders (backend/app/modules/billing_reminders/schemas.py)
export type InvoiceDocumentType = 'BOLETA' | 'FACTURA';
export type InvoiceReminderStatus = 'PENDING' | 'ISSUED' | 'CANCELLED';
export type InvoiceReminderResolutionStatus = 'ISSUED' | 'CANCELLED';

export interface InvoiceReminderCreateRequest {
  order_id?: string | null;
  document_type: InvoiceDocumentType;
  customer_document_number: string;
  customer_name?: string | null;
  amount: MoneyInput;
  notes?: string | null;
}

export interface InvoiceReminderUpdateRequest {
  status?: InvoiceReminderResolutionStatus | null;
  customer_name?: string | null;
  notes?: string | null;
}

export interface InvoiceReminderResponse {
  id: string;
  order_id: string | null;
  business_date: string;
  document_type: InvoiceDocumentType;
  customer_document_number: string;
  customer_name: string;
  amount: MoneyString;
  notes: string | null;
  status: InvoiceReminderStatus;
  created_by: string;
  resolved_by: string | null;
  resolved_at: string | null;
  created_at: string;
}

// Reporting (backend/app/modules/reporting/schemas.py)
export type DeliveryType =
  | 'DAILY_SCHEDULED'
  | 'MONTHLY_SUMMARY'
  | 'NEGATIVE_STOCK_ALERT'
  | 'DOUGH_EXPIRY_ALERT'
  | 'LOW_BOX_ALERT'
  | 'LOW_INGREDIENT_ALERT';
export type DeliveryStatus = 'PENDING' | 'SENT' | 'FAILED';

export interface MonthlyPeriodDTO {
  year: number;
  month: number;
  start_date: string;
  end_date: string;
}

export interface MonthlyFinancialsDTO {
  gross_sales_before_discounts: MoneyString;
  discounts_granted_total: MoneyString;
  net_sales_collected: MoneyString;
  sales_by_method: Record<string, MoneyString>;
  yape_change_total: MoneyString;
  expenses_by_category: Record<string, MoneyString>;
  expenses_total: MoneyString;
  net_cashflow: MoneyString;
}

export interface TopVarietyDTO {
  name: string;
  quantity: number;
}

export interface ResellableRecoveryDTO {
  recovered_sold_count: number;
  discarded_count: number;
  available_count: number;
  recovered_amount: MoneyString;
  recovery_rate_pct: MoneyString;
}

export interface MonthlyOperationsDTO {
  total_orders: number;
  orders_by_type: Record<string, number>;
  top_varieties: TopVarietyDTO[];
  pizzas_by_size: Record<string, number>;
  half_and_half_count: number;
  internal_consumption_count: number;
  cancelled_orders_count: number;
  resellable_recovered_vs_discarded: ResellableRecoveryDTO;
}

export interface MonthlyDailyBreakdownItemDTO {
  business_date: string;
  net_sales_collected: MoneyString;
  expenses_total: MoneyString;
  orders_count: number;
  was_paused: boolean;
}

export interface RealHoursMetricsDTO {
  manual_sessions_count: number;
  excluded_auto_timeout_count: number;
  excluded_paused_sessions_count: number;
  avg_open_time_local: string | null;
  avg_close_time_local: string | null;
  avg_duration_minutes: number | null;
}

export interface MonthlyWasteInformativeDTO {
  count: number;
  by_type: Record<string, number>;
  estimated_cost_total: MoneyString;
}

export interface MonthlyReportDTO {
  period: MonthlyPeriodDTO;
  financials: MonthlyFinancialsDTO;
  operations: MonthlyOperationsDTO;
  daily_breakdown: MonthlyDailyBreakdownItemDTO[];
  real_hours_metrics: RealHoursMetricsDTO;
  waste_informative_total: MonthlyWasteInformativeDTO;
}

export interface SendDailyTelegramRequest {
  business_date?: string | null;
}

export interface TelegramDeliveryResponse {
  id: string;
  delivery_type: DeliveryType;
  business_date: string;
  slot_key: string;
  status: DeliveryStatus;
  retry_count: number;
  telegram_message_id: string | null;
  error_detail: string | null;
  created_at: string;
  sent_at: string | null;
}

// Audit Logs (backend/app/modules/audit/schemas.py)
export type AuditSourceChannel = 'PWA' | 'MCP' | 'SYSTEM';

export interface AuditLogItemResponse {
  id: string;
  actor_user_id: string | null;
  actor_username: string;
  actor_role: string;
  source_channel: string;
  action: string;
  entity_type: string;
  entity_id: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface AuditLogListResponse {
  items: AuditLogItemResponse[];
  total: number;
  limit: number;
  offset: number;
}

// Catalog & Inventory (backend/app/modules/catalog/schemas.py & inventory/schemas.py)
export type ProductCategory = 'PIZZA' | 'CUSTOM_PIZZA' | 'BEVERAGE' | 'BOX_EXTRA';
export type SizeCode = 'PERSONAL' | 'MEDIUM' | 'FAMILIAR';
export type PortionCode = 'PERSONAL' | 'MEDIUM' | 'FAMILIAR' | 'EXTRA_PORTION';
export type StockUnit = 'GRAMS' | 'UNITS';

export interface VariantResponse {
  id: string;
  size_code: SizeCode | null;
  price: MoneyString;
  is_active: boolean;
}

export interface ProductResponse {
  id: string;
  category: ProductCategory;
  name: string;
  is_customizable: boolean;
  included_ingredients_limit: number;
  sort_order: number;
  is_active: boolean;
  variants: VariantResponse[];
  base_ingredient_ids: string[];
}

export interface IngredientStandardItem {
  portion_code: PortionCode;
  standard_qty: number;
}

export interface IngredientResponse {
  id: string;
  name: string;
  is_custom_option: boolean;
  is_extra_option: boolean;
  extra_price: MoneyString;
  tracks_stock: boolean;
  stock_unit: StockUnit;
  current_stock: number;
  min_stock_alert: number;
  notify_low_stock: boolean;
  is_active: boolean;
  standards: IngredientStandardItem[];
}

export interface CatalogResponse {
  products: ProductResponse[];
  ingredients: IngredientResponse[];
  extra_cheese_price: MoneyString;
}

export interface SummaryBadges {
  has_negative_stock: boolean;
  has_expired_dough_batches: boolean;
  has_low_stock: boolean;
}

export interface ActiveBatchSummary {
  id: string;
  produced_date: string;
  original_expires_at: string;
  expires_at: string;
  initial_qty: number;
  remaining_qty: number;
  is_expired_pending_review: boolean;
}

export interface DoughStockSummary {
  id: string;
  size_code: SizeCode;
  current_stock: number;
  min_stock_alert: number;
  active_batches: ActiveBatchSummary[];
}

export interface BoxStockSummary {
  id: string;
  size_code: SizeCode;
  current_stock: number;
  min_stock_alert: number;
}

export interface TrackedIngredientSummary {
  id: string;
  name: string;
  stock_unit: StockUnit;
  current_stock: number;
  min_stock_alert: number;
}

export interface InventorySummaryResponse {
  badges: SummaryBadges;
  dough_stocks: DoughStockSummary[];
  box_stocks: BoxStockSummary[];
  tracked_ingredients: TrackedIngredientSummary[];
}

// Orders, 58 mm Tickets & Resellables (backend/app/modules/orders/schemas.py)
export type OrderType = 'DINE_IN' | 'TAKEOUT' | 'PICKUP' | 'INTERNAL_CONSUMPTION';
export type OperationalStatus = 'PREPARING' | 'READY' | 'DELIVERED' | 'CANCELLED';
export type OperationalTransitionStatus = 'READY' | 'DELIVERED';
export type PaymentStatus = 'PENDING' | 'PARTIAL' | 'PAID';
export type OrderSourceChannel = 'PWA' | 'MCP';
export type HalfSide = 'FULL' | 'FIRST_HALF' | 'SECOND_HALF';
export type IngredientSelectionType = 'CUSTOM_BASE' | 'EXTRA_INGREDIENT';
export type PrepState = 'UNBAKED' | 'BAKED';
export type ResellableStatus = 'AVAILABLE' | 'SOLD' | 'DISCARDED';
export type PizzaCancelAction = 'RETURN_STOCK' | 'RESELLABLE_POOL' | 'WASTE';
export type OrderWarningCode = 'STORE_CLOSED' | 'STORE_PAUSED' | 'NEGATIVE_STOCK';
export type PaymentMethod = 'CASH' | 'YAPE' | 'BANK_TRANSFER' | 'CARD';
export type PaymentRecordStatus = 'ACTIVE' | 'VOIDED';
export type PaymentVerificationStatus = 'PENDING' | 'VERIFIED' | 'NOT_APPLICABLE';

export interface CustomBaseIngredientInput {
  ingredient_id: string;
  half_side?: HalfSide;
}

export interface ExtraIngredientInput {
  ingredient_id: string;
  half_side?: HalfSide;
  quantity?: number;
}

export interface OrderItemCreateInput {
  product_variant_id: string;
  second_product_variant_id?: string | null;
  resellable_item_id?: string | null;
  quantity?: number;
  extra_cheese_qty?: number;
  deduct_box_override?: boolean | null;
  custom_base_ingredients?: CustomBaseIngredientInput[];
  extra_ingredients?: ExtraIngredientInput[];
}

export interface PaymentCreateInput {
  payment_method: PaymentMethod;
  amount: MoneyInput;
  cash_received?: MoneyInput | null;
  change_via_yape?: MoneyInput;
  mark_verified?: boolean;
}

export interface OrderCreateRequest {
  client_operation_id?: string | null;
  order_type: OrderType;
  customer_name?: string | null;
  customer_dni?: string | null;
  includes_garlic_bread?: boolean;
  customer_note?: string | null;
  discount_amount?: MoneyInput;
  discount_reason?: string | null;
  items: OrderItemCreateInput[];
  initial_payments?: PaymentCreateInput[];
}

export interface OrderOperationalStatusUpdateRequest {
  operational_status: OperationalTransitionStatus;
}

export interface PizzaUnitDispositionInput {
  order_item_id: string;
  unit_index: number;
  action: PizzaCancelAction;
  prep_state?: PrepState | null;
}

export interface OrderCancelRequest {
  reason: string;
  pizza_dispositions: PizzaUnitDispositionInput[];
  return_boxes?: boolean;
}

export interface ResellableDiscardRequest {
  reason: string;
  estimated_cost?: MoneyInput | null;
}

export interface KitchenTicketLineDTO {
  quantity: number;
  title: string;
  size_code: SizeCode | null;
  is_half_and_half: boolean;
  is_resold_pool_item: boolean;
  prep_state: PrepState | null;
  extra_cheese_qty: number;
  modifiers: string[];
}

export interface KitchenTicketDTO {
  order_number: number;
  formatted_order_number: string;
  business_date: string;
  created_at: string;
  order_type: OrderType;
  order_type_label: string;
  customer_name: string | null;
  includes_garlic_bread: boolean;
  garlic_bread_notice: string | null;
  customer_note: string | null;
  lines: KitchenTicketLineDTO[];
}

export interface CustomerTicketLineDTO {
  quantity: number;
  description: string;
  unit_price: MoneyString;
  modifiers: string[];
  line_total: MoneyString;
}

export interface CustomerTicketDTO {
  header_legend: string;
  order_number: number;
  formatted_order_number: string;
  business_date: string;
  created_at: string;
  order_type: OrderType;
  order_type_label: string;
  customer_name: string | null;
  customer_dni: string | null;
  includes_garlic_bread: boolean;
  customer_note: string | null;
  lines: CustomerTicketLineDTO[];
  subtotal_amount: MoneyString;
  discount_amount: MoneyString;
  discount_line: string | null;
  discount_reason: string | null;
  total_amount: MoneyString;
  payment_status: PaymentStatus;
  payment_stamp: 'PAGADO' | 'PENDIENTE DE PAGO';
  amount_paid: MoneyString;
  balance_due: MoneyString;
}

export interface OrderItemIngredientResponse {
  id: string;
  ingredient_id: string;
  ingredient_name: string;
  selection_type: IngredientSelectionType;
  half_side: HalfSide;
  quantity: number;
  unit_price_snapshot: MoneyString;
}

export interface OrderItemResponse {
  id: string;
  product_variant_id: string;
  second_product_variant_id: string | null;
  product_category: ProductCategory | null;
  size_code: SizeCode | null;
  item_name_snapshot: string;
  unit_price_snapshot: MoneyString;
  quantity: number;
  extra_cheese_qty: number;
  extra_cheese_unit_price: MoneyString;
  deduct_box: boolean;
  line_total: MoneyString;
  resold_from_resellable_id: string | null;
  resold_prep_state: PrepState | null;
  ingredients: OrderItemIngredientResponse[];
}

export interface OrderPaymentResponse {
  id: string;
  order_id: string;
  business_date: string;
  payment_method: PaymentMethod;
  status: PaymentRecordStatus;
  amount: MoneyString;
  cash_received: MoneyString | null;
  change_via_yape: MoneyString;
  verification_status: PaymentVerificationStatus;
  reclassified_from_method: string | null;
  verified_by: string | null;
  verified_at: string | null;
  created_at: string;
}

export interface OrderSummaryResponse {
  id: string;
  order_number: number;
  client_operation_id: string | null;
  business_date: string;
  store_session_id: string | null;
  order_type: OrderType;
  operational_status: OperationalStatus;
  payment_status: PaymentStatus;
  customer_name: string | null;
  customer_dni: string | null;
  includes_garlic_bread: boolean;
  customer_note: string | null;
  subtotal_amount: MoneyString;
  discount_amount: MoneyString;
  discount_reason: string | null;
  total_amount: MoneyString;
  amount_paid: MoneyString;
  balance_due: MoneyString;
  is_printed: boolean;
  source_channel: OrderSourceChannel;
  created_by: string;
  created_at: string;
  items: OrderItemResponse[];
  payments: OrderPaymentResponse[];
}

export interface OrderDetailResponse extends OrderSummaryResponse {
  warnings: OrderWarningCode[];
  kitchen_ticket: KitchenTicketDTO;
  customer_ticket: CustomerTicketDTO;
}

export interface ResellableItemResponse {
  id: string;
  source_order_item_id: string;
  resold_order_item_id: string | null;
  product_variant_id: string | null;
  second_product_variant_id: string | null;
  business_date: string;
  size_code: SizeCode;
  item_description_snapshot: string;
  suggested_price: MoneyString;
  prep_state: PrepState;
  status: ResellableStatus;
  created_by: string;
  resolved_by: string | null;
  resolved_at: string | null;
  created_at: string;
}

export interface ResellableDiscardResponse {
  resellable_item: ResellableItemResponse;
  waste_log_id: string;
}

// Cash & Expenses (backend/app/modules/cash/schemas.py)
export type ExpenseCategory = 'INGREDIENTS' | 'PACKAGING' | 'UTILITIES' | 'SUPPLIES' | 'OTHER';
export type ExpenseSourceChannel = 'PWA' | 'MCP';

export interface PaymentVoidRequest {
  reason?: string | null;
}

export interface ExpenseCreateRequest {
  category: ExpenseCategory;
  description: string;
  amount: MoneyInput;
  payment_method: PaymentMethod;
}

export interface ExpenseResponse {
  id: string;
  business_date: string;
  category: ExpenseCategory;
  description: string;
  amount: MoneyString;
  payment_method: PaymentMethod;
  source_channel: ExpenseSourceChannel;
  created_by: string;
  created_at: string;
}

export interface PendingYapePaymentItem {
  payment_id: string;
  order_id: string;
  order_number: number;
  created_at: string;
  amount: MoneyString;
  items: string[];
}

export interface ReclassifiableCashPaymentItem {
  payment_id: string;
  order_id: string;
  order_number: number;
  created_at: string;
  amount: MoneyString;
  items: string[];
}

export interface UnpaidOrderSummaryItem {
  order_id: string;
  order_number: number;
  order_type: OrderType;
  operational_status: OperationalStatus;
  payment_status: PaymentStatus;
  customer_name: string | null;
  total_amount: MoneyString;
  amount_paid: MoneyString;
  balance_due: MoneyString;
  created_at: string;
}

export interface DailyVolumeMetricsDTO {
  commercial_orders_count: number;
  pizzas_sold_count: number;
  pizzas_by_size: Record<string, number>;
  internal_consumption_orders_count: number;
  internal_consumption_pizzas_count: number;
}

export interface DailyCashSummaryResponse {
  business_date: string;
  has_session_opened: boolean;
  opening_cash_amount: MoneyString;
  default_opening_cash: MoneyString;
  cash_sales: MoneyString;
  yape_sales_verified: MoneyString;
  yape_sales_pending: MoneyString;
  yape_sales_total: MoneyString;
  bank_transfer_sales: MoneyString;
  card_sales: MoneyString;
  total_net_sales: MoneyString;
  yape_change_out: MoneyString;
  cash_expenses: MoneyString;
  yape_expenses: MoneyString;
  other_expenses: MoneyString;
  total_expenses: MoneyString;
  expected_physical_cash: MoneyString;
  expected_net_yape: MoneyString;
  volume_metrics: DailyVolumeMetricsDTO;
  pending_yape_payments: PendingYapePaymentItem[];
  reclassifiable_cash_payments: ReclassifiableCashPaymentItem[];
  unpaid_orders: UnpaidOrderSummaryItem[];
}

// Document Lookup / Decolecta proxy (backend/app/modules/lookup/schemas.py)
export type DocumentType = 'DNI' | 'RUC';
export type LookupSource = 'CACHE' | 'DECOLECTA' | 'FALLBACK_MANUAL';

export interface DocumentLookupResult {
  document_type: DocumentType;
  document_number: string;
  display_name: string | null;
  source: LookupSource;
}

// WebSocket events (backend/app/realtime/ws_manager.py & module services)
export type WsEventName =
  | 'store.state_changed'
  | 'stock.updated'
  | 'order.created'
  | 'order.updated'
  | 'cash.updated'
  | 'resellable.updated';

export interface StoreStateChangedData {
  is_open: boolean;
  is_paused: boolean;
  active_session_id: string | null;
  close_type?: string;
}

export interface StockUpdatedData {
  scope: string;
  id: string | null;
}

export interface OrderEventData {
  order_id: string;
  order_number: number;
  order_type?: string;
  operational_status: string;
  payment_status?: string;
}

export interface CashUpdatedData {
  scope: string;
  id: string;
}

export interface ResellableUpdatedData {
  scope: string;
  order_id?: string;
  resellable_id?: string;
}

export type WsEventEnvelope =
  | {
      event: 'store.state_changed';
      timestamp: string;
      business_date: string;
      data: StoreStateChangedData;
    }
  | {
      event: 'stock.updated';
      timestamp: string;
      business_date: string;
      data: StockUpdatedData;
    }
  | {
      event: 'order.created';
      timestamp: string;
      business_date: string;
      data: OrderEventData;
    }
  | {
      event: 'order.updated';
      timestamp: string;
      business_date: string;
      data: OrderEventData;
    }
  | {
      event: 'cash.updated';
      timestamp: string;
      business_date: string;
      data: CashUpdatedData;
    }
  | {
      event: 'resellable.updated';
      timestamp: string;
      business_date: string;
      data: ResellableUpdatedData;
    };
