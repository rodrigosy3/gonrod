from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)

TWO_PLACES = Decimal("0.01")

MoneyDecimal = Annotated[
    Decimal,
    PlainSerializer(lambda v: f"{Decimal(v).quantize(TWO_PLACES):.2f}", return_type=str),
]

TriggerMode = Literal["HYBRID_CLOSE", "FIXED_TIME"]
ReportScope = Literal["CURRENT_DAY", "PREVIOUS_DAY"]


class ActiveSessionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    opened_at: datetime
    opening_cash_amount: MoneyDecimal


class ActivePauseSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    started_at: datetime
    reason: str | None


class StoreStatusResponse(BaseModel):
    business_date: date
    is_open: bool
    active_session: ActiveSessionSummary | None
    suggested_opening_cash: MoneyDecimal
    is_paused: bool
    active_pause: ActivePauseSummary | None
    is_non_working_day: bool
    mcp_enabled: bool


class OpenStoreSessionRequest(BaseModel):
    opening_cash_amount: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("opening_cash_amount")
    @classmethod
    def quantize_cash(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return value.quantize(TWO_PLACES)


class CloseStoreSessionRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=2000)


class StoreSessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    business_date: date
    opening_cash_amount: MoneyDecimal
    opened_at: datetime
    opened_by: UUID
    closed_at: datetime | None
    closed_by: UUID | None
    close_type: str | None
    notes: str | None


class StartStorePauseRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


class StorePauseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    started_at: datetime
    ended_at: datetime | None
    reason: str | None
    started_by: UUID
    ended_by: UUID | None


class BusinessSettingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    timezone: str
    business_day_cutoff_time: time
    reference_open_time: time
    reference_close_time: time
    post_close_grace_minutes: int
    non_working_days: list[int]
    default_opening_cash: MoneyDecimal
    dough_shelf_life_days: int
    telegram_reports_enabled: bool
    negative_stock_alert_hours: int
    mcp_enabled: bool
    mcp_confirm_cooldown_seconds: int
    updated_by: UUID | None
    updated_at: datetime


class BusinessSettingsUpdateRequest(BaseModel):
    timezone: str | None = Field(default=None, min_length=1, max_length=50)
    business_day_cutoff_time: time | None = None
    reference_open_time: time | None = None
    reference_close_time: time | None = None
    post_close_grace_minutes: int | None = Field(default=None, ge=0, le=720)
    non_working_days: list[int] | None = None
    default_opening_cash: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    dough_shelf_life_days: int | None = Field(default=None, ge=1, le=30)
    telegram_reports_enabled: bool | None = None
    negative_stock_alert_hours: int | None = Field(default=None, ge=1, le=24)
    mcp_enabled: bool | None = None
    mcp_confirm_cooldown_seconds: int | None = Field(default=None, ge=1, le=60)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        try:
            ZoneInfo(cleaned)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Zona horaria IANA inválida: '{cleaned}'.") from exc
        return cleaned

    @field_validator("non_working_days")
    @classmethod
    def validate_non_working_days(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return None
        for day in value:
            if day < 1 or day > 7:
                raise ValueError("Los días no laborables deben usar enteros ISO entre 1 y 7.")
        return sorted(set(value))

    @field_validator("default_opening_cash")
    @classmethod
    def quantize_default_cash(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return value.quantize(TWO_PLACES)


class ReportScheduleItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slot_code: str
    trigger_mode: TriggerMode
    scheduled_time: time | None
    report_scope: ReportScope
    is_active: bool


class ReportScheduleUpdateItem(BaseModel):
    slot_code: str = Field(min_length=1, max_length=40)
    trigger_mode: TriggerMode
    scheduled_time: time | None = None
    report_scope: ReportScope
    is_active: bool

    @model_validator(mode="after")
    def validate_fixed_time_schedule(self) -> "ReportScheduleUpdateItem":
        if self.trigger_mode == "FIXED_TIME" and self.scheduled_time is None:
            raise ValueError("scheduled_time es obligatorio cuando trigger_mode es FIXED_TIME.")
        return self


class ReportSchedulesUpdateRequest(BaseModel):
    schedules: list[ReportScheduleUpdateItem] = Field(min_length=1)
