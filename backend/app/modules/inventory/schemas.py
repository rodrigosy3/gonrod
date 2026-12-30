from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.catalog.schemas import MoneyDecimal, SizeCode, StockUnit

DoughDiscardWasteType = Literal["DOUGH_EXPIRED", "DOUGH_DAMAGED"]
GeneralWasteType = Literal["INGREDIENT_SPOILED", "OTHER"]
BoxMovementInputType = Literal["RESTOCK", "DAMAGED", "ADJUSTMENT"]
WasteSourceChannel = Literal["PWA", "MCP"]

CostInput = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]
PositiveQuantity = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


# Summary
class SummaryBadges(BaseModel):
    has_negative_stock: bool
    has_expired_dough_batches: bool
    has_low_stock: bool


class ActiveBatchSummary(BaseModel):
    id: UUID
    produced_date: date
    original_expires_at: date
    expires_at: date
    initial_qty: int
    remaining_qty: int
    is_expired_pending_review: bool


class DoughStockSummary(BaseModel):
    id: UUID
    size_code: SizeCode
    current_stock: int
    min_stock_alert: int
    active_batches: list[ActiveBatchSummary]


class BoxStockSummary(BaseModel):
    id: UUID
    size_code: SizeCode
    current_stock: int
    min_stock_alert: int


class TrackedIngredientSummary(BaseModel):
    id: UUID
    name: str
    stock_unit: StockUnit
    current_stock: int
    min_stock_alert: int


class InventorySummaryResponse(BaseModel):
    badges: SummaryBadges
    dough_stocks: list[DoughStockSummary]
    box_stocks: list[BoxStockSummary]
    tracked_ingredients: list[TrackedIngredientSummary]


# Dough batches
class DoughBatchCreateRequest(BaseModel):
    size_code: SizeCode
    produced_date: date
    initial_qty: int = Field(gt=0)


class DoughBatchResponse(BaseModel):
    id: UUID
    size_code: SizeCode
    produced_date: date
    original_expires_at: date
    expires_at: date
    initial_qty: int
    remaining_qty: int
    status: Literal["ACTIVE", "DEPLETED", "DISCARDED"]
    stock_current_stock: int


class DoughBatchExtendRequest(BaseModel):
    new_expires_at: date
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def _strip_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El motivo no puede estar vacío.")
        return cleaned


class DoughBatchDiscardRequest(BaseModel):
    waste_type: DoughDiscardWasteType
    reason: str = Field(min_length=1, max_length=500)
    estimated_cost: CostInput | None = None

    @field_validator("reason")
    @classmethod
    def _strip_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El motivo no puede estar vacío.")
        return cleaned


class DoughBatchDiscardResponse(BaseModel):
    batch: DoughBatchResponse
    waste_log_id: UUID


# Boxes
class BoxMovementCreateRequest(BaseModel):
    size_code: SizeCode
    movement_type: BoxMovementInputType
    quantity_delta: int
    notes: str | None = Field(default=None, max_length=500)
    estimated_cost: CostInput | None = None

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @model_validator(mode="after")
    def _validate_delta_sign(self) -> "BoxMovementCreateRequest":
        if self.quantity_delta == 0:
            raise ValueError("quantity_delta no puede ser 0.")
        if self.movement_type == "RESTOCK" and self.quantity_delta < 0:
            raise ValueError("RESTOCK requiere quantity_delta positivo.")
        if self.movement_type == "DAMAGED" and self.quantity_delta > 0:
            raise ValueError("DAMAGED requiere quantity_delta negativo.")
        return self


class BoxMovementResponse(BaseModel):
    id: UUID
    box_stock_id: UUID
    size_code: SizeCode
    movement_type: str
    quantity_delta: int
    notes: str | None
    current_stock: int
    waste_log_id: UUID | None


# Ingredients
class IngredientMoldsRequest(BaseModel):
    mold_weights_grams: list[int] = Field(min_length=1)
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("mold_weights_grams")
    @classmethod
    def _positive_weights(cls, value: list[int]) -> list[int]:
        if any(weight <= 0 for weight in value):
            raise ValueError("Cada molde debe pesar más de 0 gramos.")
        return value

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)


class IngredientReconcileRequest(BaseModel):
    counted_stock: int = Field(ge=0)
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)


class IngredientMovementResponse(BaseModel):
    movement_id: UUID
    ingredient_id: UUID
    movement_type: str
    quantity_delta: int
    previous_stock: int
    current_stock: int


# Waste logs
class WasteLogCreateRequest(BaseModel):
    waste_type: GeneralWasteType
    quantity: PositiveQuantity
    reason: str = Field(min_length=1, max_length=500)
    ingredient_id: UUID | None = None
    estimated_cost: CostInput | None = None

    @field_validator("reason")
    @classmethod
    def _strip_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El motivo no puede estar vacío.")
        return cleaned

    @model_validator(mode="after")
    def _ingredient_required_when_spoiled(self) -> "WasteLogCreateRequest":
        if self.waste_type == "INGREDIENT_SPOILED" and self.ingredient_id is None:
            raise ValueError("INGREDIENT_SPOILED requiere ingredient_id.")
        return self


class WasteLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    business_date: date
    waste_type: str
    dough_batch_id: UUID | None
    box_stock_id: UUID | None
    ingredient_id: UUID | None
    resellable_item_id: UUID | None
    quantity: MoneyDecimal
    estimated_cost: MoneyDecimal | None
    reason: str
    source_channel: str
    created_by: UUID
    created_at: datetime
