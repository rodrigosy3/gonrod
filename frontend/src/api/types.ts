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

export interface ReportScheduleItemResponse {
  id: string;
  slot_code: string;
  trigger_mode: TriggerMode;
  scheduled_time: string | null;
  report_scope: ReportScope;
  is_active: boolean;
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
