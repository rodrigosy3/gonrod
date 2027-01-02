from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.catalog.schemas import MoneyDecimal, ProductCategory, SizeCode

OrderType = Literal["DINE_IN", "TAKEOUT", "PICKUP", "INTERNAL_CONSUMPTION"]
OperationalStatus = Literal["PREPARING", "READY", "DELIVERED", "CANCELLED"]
OperationalTransitionStatus = Literal["READY", "DELIVERED"]
PaymentStatus = Literal["PENDING", "PARTIAL", "PAID"]
OrderSourceChannel = Literal["PWA", "MCP"]
HalfSide = Literal["FULL", "FIRST_HALF", "SECOND_HALF"]
IngredientSelectionType = Literal["CUSTOM_BASE", "EXTRA_INGREDIENT"]
PrepState = Literal["UNBAKED", "BAKED"]
ResellableStatus = Literal["AVAILABLE", "SOLD", "DISCARDED"]
PizzaCancelAction = Literal["RETURN_STOCK", "RESELLABLE_POOL", "WASTE"]
OrderWarningCode = Literal["STORE_CLOSED", "STORE_PAUSED", "NEGATIVE_STOCK"]
PaymentMethod = Literal["CASH", "YAPE", "BANK_TRANSFER", "CARD"]
PaymentRecordStatus = Literal["ACTIVE", "VOIDED"]
PaymentVerificationStatus = Literal["PENDING", "VERIFIED", "NOT_APPLICABLE"]

NonNegativeMoneyInput = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]
PositiveMoneyInput = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


# Order inputs
class CustomBaseIngredientInput(BaseModel):
    ingredient_id: UUID
    half_side: HalfSide = "FULL"


class ExtraIngredientInput(BaseModel):
    ingredient_id: UUID
    half_side: HalfSide = "FULL"
    quantity: int = Field(default=1, gt=0)


class OrderItemCreateInput(BaseModel):
    product_variant_id: UUID
    second_product_variant_id: UUID | None = None
    resellable_item_id: UUID | None = None
    quantity: int = Field(default=1, gt=0)
    extra_cheese_qty: int = Field(default=0, ge=0, le=1)
    deduct_box_override: bool | None = None
    custom_base_ingredients: list[CustomBaseIngredientInput] = Field(default_factory=list)
    extra_ingredients: list[ExtraIngredientInput] = Field(default_factory=list)


class PaymentCreateInput(BaseModel):
    payment_method: PaymentMethod
    amount: PositiveMoneyInput
    cash_received: NonNegativeMoneyInput | None = None
    change_via_yape: NonNegativeMoneyInput = Decimal("0.00")
    mark_verified: bool = False

    @model_validator(mode="after")
    def _validate_cash_and_yape_change(self) -> "PaymentCreateInput":
        if self.payment_method != "CASH" and (
            self.cash_received is not None or self.change_via_yape > Decimal("0.00")
        ):
            raise ValueError(
                "cash_received y change_via_yape solo se permiten cuando payment_method es CASH."
            )
        if self.change_via_yape > Decimal("0.00") and self.cash_received is None:
            raise ValueError(
                "Se requiere cash_received cuando change_via_yape es mayor a 0."
            )
        if (
            self.cash_received is not None
            and self.cash_received - self.amount - self.change_via_yape < Decimal("0.00")
        ):
            raise ValueError(
                "cash_received debe ser mayor o igual a amount + change_via_yape."
            )
        return self


class OrderCreateRequest(BaseModel):
    client_operation_id: UUID | None = None
    order_type: OrderType
    customer_name: str | None = Field(default=None, max_length=200)
    customer_dni: str | None = Field(default=None, max_length=15)
    includes_garlic_bread: bool = False
    customer_note: str | None = Field(default=None, max_length=1000)
    discount_amount: NonNegativeMoneyInput = Decimal("0.00")
    discount_reason: str | None = Field(default=None, max_length=200)
    items: list[OrderItemCreateInput] = Field(min_length=1)
    initial_payments: list[PaymentCreateInput] = Field(default_factory=list)

    @field_validator("customer_name", "customer_dni", "customer_note", "discount_reason")
    @classmethod
    def _strip_text_fields(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)


class OrderOperationalStatusUpdateRequest(BaseModel):
    operational_status: OperationalTransitionStatus


class PizzaUnitDispositionInput(BaseModel):
    order_item_id: UUID
    unit_index: int = Field(ge=0)
    action: PizzaCancelAction
    prep_state: PrepState | None = None

    @model_validator(mode="after")
    def _require_prep_state_for_pool(self) -> "PizzaUnitDispositionInput":
        if self.action == "RESELLABLE_POOL" and self.prep_state is None:
            raise ValueError("prep_state es obligatorio cuando action = 'RESELLABLE_POOL'.")
        return self


class OrderCancelRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    pizza_dispositions: list[PizzaUnitDispositionInput] = Field(default_factory=list)
    return_boxes: bool = True

    @field_validator("reason")
    @classmethod
    def _strip_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El motivo no puede estar vacío.")
        return cleaned


class ResellableDiscardRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    estimated_cost: NonNegativeMoneyInput | None = None

    @field_validator("reason")
    @classmethod
    def _strip_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El motivo no puede estar vacío.")
        return cleaned


# Ticket 58 mm DTOs
class KitchenTicketLineDTO(BaseModel):
    """Kitchen comanda line — strictly zero monetary fields."""

    quantity: int
    title: str
    size_code: SizeCode | None
    is_half_and_half: bool
    is_resold_pool_item: bool
    prep_state: PrepState | None = None
    extra_cheese_qty: int
    modifiers: list[str]


class KitchenTicketDTO(BaseModel):
    """58 mm kitchen comanda structure without any prices."""

    order_number: int
    formatted_order_number: str
    business_date: date
    created_at: datetime
    order_type: OrderType
    order_type_label: str
    customer_name: str | None
    includes_garlic_bread: bool
    garlic_bread_notice: str | None
    customer_note: str | None
    lines: list[KitchenTicketLineDTO]


class CustomerTicketLineDTO(BaseModel):
    quantity: int
    description: str
    unit_price: MoneyDecimal
    modifiers: list[str]
    line_total: MoneyDecimal


class CustomerTicketDTO(BaseModel):
    """58 mm customer note structure with global discount and payment stamp."""

    header_legend: str
    order_number: int
    formatted_order_number: str
    business_date: date
    created_at: datetime
    order_type: OrderType
    order_type_label: str
    customer_name: str | None
    customer_dni: str | None
    includes_garlic_bread: bool
    customer_note: str | None
    lines: list[CustomerTicketLineDTO]
    subtotal_amount: MoneyDecimal
    discount_amount: MoneyDecimal
    discount_line: str | None
    discount_reason: str | None
    total_amount: MoneyDecimal
    payment_status: PaymentStatus
    payment_stamp: Literal["PAGADO", "PENDIENTE DE PAGO"]
    amount_paid: MoneyDecimal
    balance_due: MoneyDecimal


# Order outputs
class OrderItemIngredientResponse(BaseModel):
    id: UUID
    ingredient_id: UUID
    ingredient_name: str
    selection_type: IngredientSelectionType
    half_side: HalfSide
    quantity: int
    unit_price_snapshot: MoneyDecimal


class OrderItemResponse(BaseModel):
    id: UUID
    product_variant_id: UUID
    second_product_variant_id: UUID | None
    product_category: ProductCategory | None
    size_code: SizeCode | None
    item_name_snapshot: str
    unit_price_snapshot: MoneyDecimal
    quantity: int
    extra_cheese_qty: int
    extra_cheese_unit_price: MoneyDecimal
    deduct_box: bool
    line_total: MoneyDecimal
    resold_from_resellable_id: UUID | None = None
    resold_prep_state: PrepState | None = None
    ingredients: list[OrderItemIngredientResponse]


class OrderPaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_id: UUID
    business_date: date
    payment_method: PaymentMethod
    status: PaymentRecordStatus
    amount: MoneyDecimal
    cash_received: MoneyDecimal | None
    change_via_yape: MoneyDecimal
    verification_status: PaymentVerificationStatus
    reclassified_from_method: str | None
    verified_by: UUID | None
    verified_at: datetime | None
    created_at: datetime


class OrderSummaryResponse(BaseModel):
    id: UUID
    order_number: int
    client_operation_id: UUID | None
    business_date: date
    store_session_id: UUID | None
    order_type: OrderType
    operational_status: OperationalStatus
    payment_status: PaymentStatus
    customer_name: str | None
    customer_dni: str | None
    includes_garlic_bread: bool
    customer_note: str | None
    subtotal_amount: MoneyDecimal
    discount_amount: MoneyDecimal
    discount_reason: str | None
    total_amount: MoneyDecimal
    amount_paid: MoneyDecimal
    balance_due: MoneyDecimal
    is_printed: bool
    source_channel: OrderSourceChannel
    created_by: UUID
    created_at: datetime
    items: list[OrderItemResponse]
    payments: list[OrderPaymentResponse]


class OrderDetailResponse(OrderSummaryResponse):
    warnings: list[OrderWarningCode] = Field(default_factory=list)
    kitchen_ticket: KitchenTicketDTO
    customer_ticket: CustomerTicketDTO


class ResellableItemResponse(BaseModel):
    id: UUID
    source_order_item_id: UUID
    resold_order_item_id: UUID | None
    product_variant_id: UUID | None = None
    second_product_variant_id: UUID | None = None
    business_date: date
    size_code: SizeCode
    item_description_snapshot: str
    suggested_price: MoneyDecimal
    prep_state: PrepState
    status: ResellableStatus
    created_by: UUID
    resolved_by: UUID | None
    resolved_at: datetime | None
    created_at: datetime


class ResellableDiscardResponse(BaseModel):
    resellable_item: ResellableItemResponse
    waste_log_id: UUID
