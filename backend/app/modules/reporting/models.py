from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ReportDelivery(Base):
    """Idempotent ledger of outbound Telegram report and operational alert deliveries."""

    __tablename__ = "report_deliveries"
    __table_args__ = (
        CheckConstraint(
            "delivery_type IN ('DAILY_SCHEDULED','MONTHLY_SUMMARY',"
            "'NEGATIVE_STOCK_ALERT','DOUGH_EXPIRY_ALERT',"
            "'LOW_BOX_ALERT','LOW_INGREDIENT_ALERT')",
            name="ck_report_deliveries_delivery_type",
        ),
        CheckConstraint(
            "status IN ('PENDING','SENT','FAILED')",
            name="ck_report_deliveries_status",
        ),
        CheckConstraint(
            "retry_count >= 0",
            name="ck_report_deliveries_retry_count_non_neg",
        ),
        UniqueConstraint(
            "delivery_type",
            "business_date",
            "slot_key",
            name="uq_report_deliveries_type_date_slot",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    delivery_type: Mapped[str] = mapped_column(String(30), nullable=False)
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    slot_key: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(15), nullable=False)
    retry_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    telegram_message_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
