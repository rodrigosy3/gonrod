from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.catalog.schemas import MoneyDecimal
from app.modules.orders.schemas import PositiveMoneyInput

InvoiceDocumentType = Literal["BOLETA", "FACTURA"]
InvoiceReminderStatus = Literal["PENDING", "ISSUED", "CANCELLED"]
InvoiceReminderResolutionStatus = Literal["ISSUED", "CANCELLED"]


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class InvoiceReminderCreateRequest(BaseModel):
    order_id: UUID | None = None
    document_type: InvoiceDocumentType
    customer_document_number: str = Field(min_length=1, max_length=15)
    customer_name: str | None = Field(default=None, max_length=255)
    amount: PositiveMoneyInput
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("customer_document_number")
    @classmethod
    def _strip_doc_number(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El número de documento no puede estar vacío.")
        return cleaned

    @field_validator("customer_name", "notes")
    @classmethod
    def _strip_optional_fields(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)


class InvoiceReminderUpdateRequest(BaseModel):
    status: InvoiceReminderResolutionStatus | None = None
    customer_name: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("customer_name", "notes")
    @classmethod
    def _strip_optional_fields(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @model_validator(mode="after")
    def _require_any_field(self) -> "InvoiceReminderUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("Debe indicar al menos un campo a actualizar.")
        return self


class InvoiceReminderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_id: UUID | None
    business_date: date
    document_type: InvoiceDocumentType
    customer_document_number: str
    customer_name: str
    amount: MoneyDecimal
    notes: str | None
    status: InvoiceReminderStatus
    created_by: UUID
    resolved_by: UUID | None
    resolved_at: datetime | None
    created_at: datetime
