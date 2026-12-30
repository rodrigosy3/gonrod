from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class DoughStock(Base):
    __tablename__ = "dough_stocks"
    __table_args__ = (
        CheckConstraint(
            "size_code IN ('PERSONAL','MEDIUM','FAMILIAR')",
            name="ck_dough_stocks_size_code",
        ),
        CheckConstraint("slices_count IN (4, 6, 8)", name="ck_dough_stocks_slices_count"),
        CheckConstraint("min_stock_alert >= 0", name="ck_dough_stocks_min_alert_non_neg"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    size_code: Mapped[str] = mapped_column(String(15), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    slices_count: Mapped[int] = mapped_column(Integer, nullable=False)
    # Negative values are allowed (non-blocking deficit)
    current_stock: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    min_stock_alert: Mapped[int] = mapped_column(
        Integer, nullable=False, default=5, server_default=text("5")
    )


class DoughBatch(Base):
    __tablename__ = "dough_batches"
    __table_args__ = (
        CheckConstraint("initial_qty > 0", name="ck_dough_batches_initial_qty_pos"),
        CheckConstraint(
            "remaining_qty >= 0 AND remaining_qty <= initial_qty",
            name="ck_dough_batches_remaining_range",
        ),
        CheckConstraint(
            "status IN ('ACTIVE','DEPLETED','DISCARDED')",
            name="ck_dough_batches_status",
        ),
        Index(
            "ix_dough_batches_fifo",
            "dough_stock_id",
            "produced_date",
            "created_at",
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    dough_stock_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("dough_stocks.id"), nullable=False
    )
    produced_date: Mapped[date] = mapped_column(Date, nullable=False)
    original_expires_at: Mapped[date] = mapped_column(Date, nullable=False)
    expires_at: Mapped[date] = mapped_column(Date, nullable=False)
    initial_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    remaining_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(15), nullable=False)
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DoughMovement(Base):
    __tablename__ = "dough_movements"
    __table_args__ = (
        CheckConstraint(
            "movement_type IN ('PRODUCTION','SALE_FIFO','INTERNAL_USE','WASTE_DISCARD',"
            "'VOID_REVERSAL','EXPIRY_EXTENDED','ADJUSTMENT')",
            name="ck_dough_movements_movement_type",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    dough_stock_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("dough_stocks.id"), nullable=False
    )
    dough_batch_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("dough_batches.id"), nullable=True
    )
    # FK to orders is added by migration 0003
    order_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    movement_type: Mapped[str] = mapped_column(String(25), nullable=False)
    quantity_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BoxStock(Base):
    __tablename__ = "box_stocks"
    __table_args__ = (
        CheckConstraint(
            "size_code IN ('PERSONAL','MEDIUM','FAMILIAR')",
            name="ck_box_stocks_size_code",
        ),
        CheckConstraint("min_stock_alert >= 0", name="ck_box_stocks_min_alert_non_neg"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    size_code: Mapped[str] = mapped_column(String(15), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    current_stock: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    min_stock_alert: Mapped[int] = mapped_column(
        Integer, nullable=False, default=20, server_default=text("20")
    )


class BoxMovement(Base):
    __tablename__ = "box_movements"
    __table_args__ = (
        CheckConstraint(
            "movement_type IN ('RESTOCK','TAKEOUT_AUTO','SOLD_EXTRA','DAMAGED',"
            "'VOID_REVERSAL','ADJUSTMENT')",
            name="ck_box_movements_movement_type",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    box_stock_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("box_stocks.id"), nullable=False
    )
    # FK to orders is added by migration 0003
    order_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    movement_type: Mapped[str] = mapped_column(String(25), nullable=False)
    quantity_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class IngredientMovement(Base):
    __tablename__ = "ingredient_movements"
    __table_args__ = (
        CheckConstraint(
            "movement_type IN ('PURCHASE_MOLD','SALE_AUTO','INTERNAL_USE','RECONCILIATION',"
            "'WASTE','VOID_REVERSAL')",
            name="ck_ingredient_movements_movement_type",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    ingredient_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ingredients.id"), nullable=False
    )
    # FK to orders is added by migration 0003
    order_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    movement_type: Mapped[str] = mapped_column(String(25), nullable=False)
    quantity_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class WasteLog(Base):
    __tablename__ = "waste_logs"
    __table_args__ = (
        CheckConstraint(
            "waste_type IN ('DOUGH_EXPIRED','DOUGH_DAMAGED','BOX_DAMAGED',"
            "'INGREDIENT_SPOILED','RESELLABLE_DISCARD','OTHER')",
            name="ck_waste_logs_waste_type",
        ),
        CheckConstraint("quantity > 0", name="ck_waste_logs_quantity_pos"),
        CheckConstraint(
            "estimated_cost IS NULL OR estimated_cost >= 0",
            name="ck_waste_logs_estimated_cost_non_neg",
        ),
        CheckConstraint("source_channel IN ('PWA','MCP')", name="ck_waste_logs_source_channel"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    waste_type: Mapped[str] = mapped_column(String(25), nullable=False)
    dough_batch_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("dough_batches.id"), nullable=True
    )
    box_stock_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("box_stocks.id"), nullable=True
    )
    ingredient_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ingredients.id"), nullable=True
    )
    # FK to resellable_items is added by migration 0003
    resellable_item_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    estimated_cost: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    source_channel: Mapped[str] = mapped_column(String(10), nullable=False)
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
