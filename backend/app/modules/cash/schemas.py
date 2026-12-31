from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.catalog.schemas import MoneyDecimal
from app.modules.orders.schemas import (
    OperationalStatus,
    OrderType,
    PaymentMethod,
    PaymentStatus,
    PositiveMoneyInput,
)

ExpenseCategory = Literal["INGREDIENTS", "PACKAGING", "UTILITIES", "SUPPLIES", "OTHER"]
ExpenseSourceChannel = Literal["PWA", "MCP"]


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class PaymentVoidRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def _strip_reason(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)


class ExpenseCreateRequest(BaseModel):
    category: ExpenseCategory
    description: str = Field(min_length=1, max_length=255)
    amount: PositiveMoneyInput
    payment_method: PaymentMethod

    @field_validator("description")
    @classmethod
    def _strip_description(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("La descripción no puede estar vacía.")
        return cleaned


class ExpenseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    business_date: date
    category: ExpenseCategory
    description: str
    amount: MoneyDecimal
    payment_method: PaymentMethod
    source_channel: ExpenseSourceChannel
    created_by: UUID
    created_at: datetime


class PendingYapePaymentItem(BaseModel):
    payment_id: UUID
    order_id: UUID
    order_number: int
    created_at: datetime
    amount: MoneyDecimal
    items: list[str]


class ReclassifiableCashPaymentItem(BaseModel):
    payment_id: UUID
    order_id: UUID
    order_number: int
    created_at: datetime
    amount: MoneyDecimal
    items: list[str]


class UnpaidOrderSummaryItem(BaseModel):
    order_id: UUID
    order_number: int
    order_type: OrderType
    operational_status: OperationalStatus
    payment_status: PaymentStatus
    customer_name: str | None
    total_amount: MoneyDecimal
    amount_paid: MoneyDecimal
    balance_due: MoneyDecimal
    created_at: datetime


class DailyVolumeMetricsDTO(BaseModel):
    """Operational volume metrics strictly aggregated by orders.business_date."""

    commercial_orders_count: int
    pizzas_sold_count: int
    pizzas_by_size: dict[str, int]
    internal_consumption_orders_count: int
    internal_consumption_pizzas_count: int


class DailyCashSummaryResponse(BaseModel):
    """Daily cash reconciliation strictly aggregated by payments.business_date."""

    business_date: date
    has_session_opened: bool
    opening_cash_amount: MoneyDecimal
    default_opening_cash: MoneyDecimal
    cash_sales: MoneyDecimal
    yape_sales_verified: MoneyDecimal
    yape_sales_pending: MoneyDecimal
    yape_sales_total: MoneyDecimal
    bank_transfer_sales: MoneyDecimal
    card_sales: MoneyDecimal
    total_net_sales: MoneyDecimal
    yape_change_out: MoneyDecimal
    cash_expenses: MoneyDecimal
    yape_expenses: MoneyDecimal
    other_expenses: MoneyDecimal
    total_expenses: MoneyDecimal
    expected_physical_cash: MoneyDecimal
    expected_net_yape: MoneyDecimal
    volume_metrics: DailyVolumeMetricsDTO
    pending_yape_payments: list[PendingYapePaymentItem]
    reclassifiable_cash_payments: list[ReclassifiableCashPaymentItem]
    unpaid_orders: list[UnpaidOrderSummaryItem]
