from datetime import date, datetime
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
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("order_number > 0", name="ck_orders_order_number_pos"),
        CheckConstraint(
            "order_type IN ('DINE_IN','TAKEOUT','PICKUP','INTERNAL_CONSUMPTION')",
            name="ck_orders_order_type",
        ),
        CheckConstraint(
            "operational_status IN ('PREPARING','READY','DELIVERED','CANCELLED')",
            name="ck_orders_operational_status",
        ),
        CheckConstraint(
            "payment_status IN ('PENDING','PARTIAL','PAID')",
            name="ck_orders_payment_status",
        ),
        CheckConstraint("subtotal_amount >= 0", name="ck_orders_subtotal_non_neg"),
        CheckConstraint(
            "discount_amount >= 0 AND discount_amount <= subtotal_amount",
            name="ck_orders_discount_range",
        ),
        CheckConstraint("total_amount >= 0", name="ck_orders_total_non_neg"),
        CheckConstraint("source_channel IN ('PWA','MCP')", name="ck_orders_source_channel"),
        UniqueConstraint(
            "business_date",
            "order_number",
            name="uq_orders_business_date_order_number",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    order_number: Mapped[int] = mapped_column(Integer, nullable=False)
    client_operation_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True, unique=True
    )
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    store_session_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("store_sessions.id"), nullable=True
    )
    order_type: Mapped[str] = mapped_column(String(25), nullable=False)
    operational_status: Mapped[str] = mapped_column(String(15), nullable=False)
    payment_status: Mapped[str] = mapped_column(String(15), nullable=False)
    customer_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    customer_dni: Mapped[str | None] = mapped_column(String(15), nullable=True)
    includes_garlic_bread: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    customer_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtotal_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("0.00"), server_default=text("0.00")
    )
    discount_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    is_printed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    source_channel: Mapped[str] = mapped_column(String(10), nullable=False)
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class OrderItem(Base):
    """Order line item without any FK to resellable_items (zero circular dependency)."""

    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("unit_price_snapshot >= 0", name="ck_order_items_unit_price_non_neg"),
        CheckConstraint("quantity > 0", name="ck_order_items_quantity_pos"),
        CheckConstraint(
            "extra_cheese_qty IN (0, 1)",
            name="ck_order_items_extra_cheese_qty_binary",
        ),
        CheckConstraint(
            "extra_cheese_unit_price >= 0",
            name="ck_order_items_extra_cheese_price_non_neg",
        ),
        CheckConstraint("line_total >= 0", name="ck_order_items_line_total_non_neg"),
        Index("ix_order_items_order_id", "order_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("orders.id"), nullable=False
    )
    product_variant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_variants.id"), nullable=False
    )
    second_product_variant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_variants.id"), nullable=True
    )
    item_name_snapshot: Mapped[str] = mapped_column(String(200), nullable=False)
    unit_price_snapshot: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    extra_cheese_qty: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    extra_cheese_unit_price: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("5.00"), server_default=text("5.00")
    )
    deduct_box: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    line_total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)


class OrderItemIngredient(Base):
    __tablename__ = "order_item_ingredients"
    __table_args__ = (
        CheckConstraint(
            "selection_type IN ('CUSTOM_BASE','EXTRA_INGREDIENT')",
            name="ck_order_item_ingredients_selection_type",
        ),
        CheckConstraint(
            "half_side IN ('FULL','FIRST_HALF','SECOND_HALF')",
            name="ck_order_item_ingredients_half_side",
        ),
        CheckConstraint("quantity > 0", name="ck_order_item_ingredients_quantity_pos"),
        CheckConstraint(
            "unit_price_snapshot >= 0",
            name="ck_order_item_ingredients_unit_price_non_neg",
        ),
        Index("ix_order_item_ingredients_order_item_id", "order_item_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    order_item_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("order_items.id"), nullable=False
    )
    ingredient_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ingredients.id"), nullable=False
    )
    selection_type: Mapped[str] = mapped_column(String(20), nullable=False)
    half_side: Mapped[str] = mapped_column(
        String(15), nullable=False, default="FULL", server_default=text("'FULL'")
    )
    quantity: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    unit_price_snapshot: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)


class ResellableItem(Base):
    """Unitary pool entry where 1 row represents 1 exact physical pizza."""

    __tablename__ = "resellable_items"
    __table_args__ = (
        CheckConstraint(
            "size_code IN ('PERSONAL','MEDIUM','FAMILIAR')",
            name="ck_resellable_items_size_code",
        ),
        CheckConstraint(
            "suggested_price >= 0",
            name="ck_resellable_items_suggested_price_non_neg",
        ),
        CheckConstraint(
            "prep_state IN ('UNBAKED','BAKED')",
            name="ck_resellable_items_prep_state",
        ),
        CheckConstraint(
            "status IN ('AVAILABLE','SOLD','DISCARDED')",
            name="ck_resellable_items_status",
        ),
        CheckConstraint(
            "(status = 'SOLD' AND resold_order_item_id IS NOT NULL) OR "
            "(status IN ('AVAILABLE','DISCARDED') AND resold_order_item_id IS NULL)",
            name="ck_resellable_items_resold_consistency",
        ),
        Index(
            "uq_resellable_items_resold_order_item",
            "resold_order_item_id",
            unique=True,
            postgresql_where=text("resold_order_item_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    source_order_item_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("order_items.id"), nullable=False
    )
    resold_order_item_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("order_items.id"), nullable=True
    )
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    size_code: Mapped[str] = mapped_column(String(15), nullable=False)
    item_description_snapshot: Mapped[str] = mapped_column(String(255), nullable=False)
    suggested_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    prep_state: Mapped[str] = mapped_column(String(15), nullable=False)
    status: Mapped[str] = mapped_column(String(15), nullable=False)
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    resolved_by: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
