from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class BusinessSettings(Base):
    __tablename__ = "business_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_business_settings_singleton"),
        CheckConstraint(
            "post_close_grace_minutes >= 0",
            name="ck_business_settings_grace_non_neg",
        ),
        CheckConstraint(
            "default_opening_cash >= 0",
            name="ck_business_settings_opening_cash_non_neg",
        ),
        CheckConstraint(
            "dough_shelf_life_days >= 1",
            name="ck_business_settings_shelf_life_min",
        ),
        CheckConstraint(
            "negative_stock_alert_hours BETWEEN 1 AND 24",
            name="ck_business_settings_neg_stock_hours",
        ),
        CheckConstraint(
            "mcp_confirm_cooldown_seconds BETWEEN 1 AND 60",
            name="ck_business_settings_mcp_cooldown",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    timezone: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="America/Lima",
        server_default=text("'America/Lima'"),
    )
    business_day_cutoff_time: Mapped[time] = mapped_column(
        Time,
        nullable=False,
        default=time(2, 0),
        server_default=text("'02:00:00'"),
    )
    reference_open_time: Mapped[time] = mapped_column(
        Time,
        nullable=False,
        default=time(16, 0),
        server_default=text("'16:00:00'"),
    )
    reference_close_time: Mapped[time] = mapped_column(
        Time,
        nullable=False,
        default=time(23, 0),
        server_default=text("'23:00:00'"),
    )
    post_close_grace_minutes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=30,
        server_default=text("30"),
    )
    non_working_days: Mapped[list[int]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    default_opening_cash: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
        default=Decimal("50.00"),
        server_default=text("50.00"),
    )
    dough_shelf_life_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=3,
        server_default=text("3"),
    )
    telegram_reports_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("TRUE"),
    )
    negative_stock_alert_hours: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=6,
        server_default=text("6"),
    )
    mcp_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("TRUE"),
    )
    mcp_confirm_cooldown_seconds: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=4,
        server_default=text("4"),
    )
    updated_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class ReportSchedule(Base):
    __tablename__ = "report_schedules"
    __table_args__ = (
        CheckConstraint(
            "trigger_mode IN ('HYBRID_CLOSE','FIXED_TIME')",
            name="ck_report_schedules_trigger_mode",
        ),
        CheckConstraint(
            "report_scope IN ('CURRENT_DAY','PREVIOUS_DAY')",
            name="ck_report_schedules_report_scope",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    slot_code: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    trigger_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    scheduled_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    report_scope: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("TRUE"),
    )


class StoreSession(Base):
    __tablename__ = "store_sessions"
    __table_args__ = (
        CheckConstraint(
            "opening_cash_amount >= 0",
            name="ck_store_sessions_opening_cash_non_neg",
        ),
        CheckConstraint(
            "close_type IN ('MANUAL','AUTO_TIMEOUT')",
            name="ck_store_sessions_close_type",
        ),
        Index(
            "uq_store_sessions_single_open",
            text("(1)"),
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    opening_cash_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    opened_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )
    close_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class StorePause(Base):
    __tablename__ = "store_pauses"
    __table_args__ = (
        Index(
            "uq_store_pauses_single_active",
            text("(1)"),
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    started_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
    )
    ended_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )
