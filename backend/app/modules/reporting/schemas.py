from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.cash.schemas import PendingYapePaymentItem, UnpaidOrderSummaryItem
from app.modules.catalog.schemas import MoneyDecimal

DeliveryType = Literal[
    "DAILY_SCHEDULED",
    "MONTHLY_SUMMARY",
    "NEGATIVE_STOCK_ALERT",
    "DOUGH_EXPIRY_ALERT",
    "LOW_BOX_ALERT",
    "LOW_INGREDIENT_ALERT",
]
DeliveryStatus = Literal["PENDING", "SENT", "FAILED"]


class AvailableResellableItemDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    business_date: date
    size_code: str
    item_description_snapshot: str
    suggested_price: MoneyDecimal
    prep_state: str
    created_at: datetime


class PendingInvoiceReminderDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_id: UUID | None
    business_date: date
    document_type: str
    customer_document_number: str
    customer_name: str
    amount: MoneyDecimal
    notes: str | None
    created_at: datetime


class InternalConsumptionSummaryDTO(BaseModel):
    orders_count: int
    items_count: int
    items: list[str]
    total_amount: MoneyDecimal = Decimal("0.00")


class WasteLogSummaryItemDTO(BaseModel):
    id: UUID
    business_date: date
    waste_type: str
    quantity: Decimal
    estimated_cost: MoneyDecimal | None
    reason: str
    created_at: datetime


class WasteSummaryDTO(BaseModel):
    count: int
    by_type: dict[str, int]
    estimated_cost_total: MoneyDecimal
    items: list[WasteLogSummaryItemDTO]


class DoughBatchSnapshotDTO(BaseModel):
    id: UUID
    produced_date: date
    expires_at: date
    remaining_qty: int
    is_expired: bool
    expires_soon: bool


class DoughStockSnapshotDTO(BaseModel):
    id: UUID
    size_code: str
    name: str
    current_stock: int
    min_stock_alert: int
    has_low_stock: bool
    active_batches: list[DoughBatchSnapshotDTO]


class BoxStockSnapshotDTO(BaseModel):
    id: UUID
    size_code: str
    name: str
    current_stock: int
    min_stock_alert: int
    has_low_stock: bool


class TrackedIngredientSnapshotDTO(BaseModel):
    id: UUID
    name: str
    stock_unit: str
    current_stock: int
    min_stock_alert: int
    notify_low_stock: bool
    has_low_stock: bool


class DailyReportDTO(BaseModel):
    """Deterministic daily report separating payments.business_date and orders.business_date."""

    business_date: date
    has_session_opened: bool

    # Monetary block (payments.business_date == business_date & ACTIVE, expenses.business_date)
    opening_cash_amount: MoneyDecimal
    default_opening_cash: MoneyDecimal
    sales_by_method: dict[str, MoneyDecimal]
    total_sales: MoneyDecimal
    yape_verified_amount: MoneyDecimal
    yape_pending_amount: MoneyDecimal
    yape_change_given_total: MoneyDecimal
    expenses_by_method: dict[str, MoneyDecimal]
    expenses_total: MoneyDecimal
    expected_physical_cash: MoneyDecimal
    expected_net_yape: MoneyDecimal
    net_operating_balance: MoneyDecimal

    # Pending & reconciliation block
    pending_yape_list: list[PendingYapePaymentItem]
    unpaid_or_partial_orders: list[UnpaidOrderSummaryItem]
    available_resellable_items: list[AvailableResellableItemDTO]
    pending_invoice_reminders: list[PendingInvoiceReminderDTO]

    # Operational & inventory block (orders.business_date == business_date)
    completed_orders_count: int
    pizzas_sold_by_size: dict[str, int]
    internal_consumption_summary: InternalConsumptionSummaryDTO
    waste_summary: WasteSummaryDTO
    dough_stocks_snapshot: list[DoughStockSnapshotDTO]
    box_stocks_snapshot: list[BoxStockSnapshotDTO]
    tracked_ingredients_snapshot: list[TrackedIngredientSnapshotDTO]


class MonthlyPeriodDTO(BaseModel):
    year: int = Field(ge=2020, le=2100)
    month: int = Field(ge=1, le=12)
    start_date: date
    end_date: date


class MonthlyFinancialsDTO(BaseModel):
    gross_sales_before_discounts: MoneyDecimal
    discounts_granted_total: MoneyDecimal
    net_sales_collected: MoneyDecimal
    sales_by_method: dict[str, MoneyDecimal]
    yape_change_total: MoneyDecimal
    expenses_by_category: dict[str, MoneyDecimal]
    expenses_total: MoneyDecimal
    net_cashflow: MoneyDecimal


class TopVarietyDTO(BaseModel):
    name: str
    quantity: int


class ResellableRecoveryDTO(BaseModel):
    recovered_sold_count: int
    discarded_count: int
    available_count: int
    recovered_amount: MoneyDecimal
    recovery_rate_pct: Decimal


class MonthlyOperationsDTO(BaseModel):
    total_orders: int
    orders_by_type: dict[str, int]
    top_varieties: list[TopVarietyDTO]
    pizzas_by_size: dict[str, int]
    half_and_half_count: int
    internal_consumption_count: int
    cancelled_orders_count: int
    resellable_recovered_vs_discarded: ResellableRecoveryDTO


class MonthlyDailyBreakdownItemDTO(BaseModel):
    business_date: date
    net_sales_collected: MoneyDecimal
    expenses_total: MoneyDecimal
    orders_count: int
    was_paused: bool


class RealHoursMetricsDTO(BaseModel):
    manual_sessions_count: int
    excluded_auto_timeout_count: int
    excluded_paused_sessions_count: int
    avg_open_time_local: str | None
    avg_close_time_local: str | None
    avg_duration_minutes: float | None


class MonthlyWasteInformativeDTO(BaseModel):
    count: int
    by_type: dict[str, int]
    estimated_cost_total: MoneyDecimal


class MonthlyReportDTO(BaseModel):
    """Deterministic monthly report shared by REST and gonrod-mcp."""

    period: MonthlyPeriodDTO
    financials: MonthlyFinancialsDTO
    operations: MonthlyOperationsDTO
    daily_breakdown: list[MonthlyDailyBreakdownItemDTO]
    real_hours_metrics: RealHoursMetricsDTO
    waste_informative_total: MonthlyWasteInformativeDTO


class SendDailyTelegramRequest(BaseModel):
    business_date: date | None = None


class TelegramDeliveryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    delivery_type: DeliveryType
    business_date: date
    slot_key: str
    status: DeliveryStatus
    retry_count: int
    telegram_message_id: str | None
    error_detail: str | None
    created_at: datetime
    sent_at: datetime | None
