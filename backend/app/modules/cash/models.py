from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint(
            "payment_method IN ('CASH','YAPE','BANK_TRANSFER','CARD')",
            name="ck_payments_payment_method",
        ),
        CheckConstraint("status IN ('ACTIVE','VOIDED')", name="ck_payments_status"),
        CheckConstraint("amount > 0", name="ck_payments_amount_pos"),
        CheckConstraint("change_via_yape >= 0", name="ck_payments_change_via_yape_non_neg"),
        CheckConstraint(
            "verification_status IN ('PENDING','VERIFIED','NOT_APPLICABLE')",
            name="ck_payments_verification_status",
        ),
        CheckConstraint(
            "payment_method = 'CASH' OR (cash_received IS NULL AND change_via_yape = 0)",
            name="ck_payments_non_cash_fields",
        ),
        CheckConstraint(
            "change_via_yape = 0 OR cash_received IS NOT NULL",
            name="ck_payments_yape_change_requires_cash_received",
        ),
        CheckConstraint(
            "cash_received IS NULL OR (cash_received - amount - change_via_yape >= 0)",
            name="ck_payments_cash_change_balance",
        ),
        Index("ix_payments_business_date", "business_date"),
        Index("ix_payments_order_id", "order_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("orders.id"), nullable=False
    )
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    payment_method: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(
        String(15), nullable=False, default="ACTIVE", server_default=text("'ACTIVE'")
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    cash_received: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    change_via_yape: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("0.00"), server_default=text("0.00")
    )
    verification_status: Mapped[str] = mapped_column(String(20), nullable=False)
    reclassified_from_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    verified_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Expense(Base):
    __tablename__ = "expenses"
    __table_args__ = (
        CheckConstraint(
            "category IN ('INGREDIENTS','PACKAGING','UTILITIES','SUPPLIES','OTHER')",
            name="ck_expenses_category",
        ),
        CheckConstraint("amount > 0", name="ck_expenses_amount_pos"),
        CheckConstraint(
            "payment_method IN ('CASH','YAPE','BANK_TRANSFER','CARD')",
            name="ck_expenses_payment_method",
        ),
        CheckConstraint("source_channel IN ('PWA','MCP')", name="ck_expenses_source_channel"),
        Index("ix_expenses_business_date", "business_date"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    payment_method: Mapped[str] = mapped_column(String(20), nullable=False)
    source_channel: Mapped[str] = mapped_column(String(10), nullable=False)
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
