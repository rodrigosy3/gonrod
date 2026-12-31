"""0003_orders_resellables_cash_reminders

Revision ID: 0003_orders_resellables_cash_reminders
Revises: 0002_catalog_inventory_lookup
Create Date: 2026-12-30 19:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_orders_resellables_cash_reminders"
down_revision: str | None = "0002_catalog_inventory_lookup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _uuid_col(
    name: str,
    *,
    pk: bool = False,
    nullable: bool = False,
    unique: bool = False,
    fk: str | None = None,
) -> sa.Column:
    args = [sa.ForeignKey(fk)] if fk else []
    return sa.Column(
        name,
        postgresql.UUID(as_uuid=True),
        *args,
        primary_key=pk,
        nullable=nullable if not pk else False,
        unique=unique,
    )


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("NOW()"),
    )


def upgrade() -> None:
    # Widen alembic_version.version_num so 38-char revision IDs fit cleanly in PostgreSQL
    op.alter_column(
        "alembic_version",
        "version_num",
        existing_type=sa.String(length=32),
        type_=sa.String(length=64),
        existing_nullable=False,
    )

    # 1. orders
    op.create_table(
        "orders",
        _uuid_col("id", pk=True),
        sa.Column("order_number", sa.Integer(), nullable=False),
        _uuid_col("client_operation_id", nullable=True, unique=True),
        sa.Column("business_date", sa.Date(), nullable=False),
        _uuid_col("store_session_id", nullable=True, fk="store_sessions.id"),
        sa.Column("order_type", sa.String(length=25), nullable=False),
        sa.Column("operational_status", sa.String(length=15), nullable=False),
        sa.Column("payment_status", sa.String(length=15), nullable=False),
        sa.Column("customer_name", sa.String(length=200), nullable=True),
        sa.Column("customer_dni", sa.String(length=15), nullable=True),
        sa.Column(
            "includes_garlic_bread",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("customer_note", sa.Text(), nullable=True),
        sa.Column("subtotal_amount", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column(
            "discount_amount",
            sa.Numeric(precision=10, scale=2),
            nullable=False,
            server_default=sa.text("0.00"),
        ),
        sa.Column("discount_reason", sa.String(length=200), nullable=True),
        sa.Column("total_amount", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column(
            "is_printed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("source_channel", sa.String(length=10), nullable=False),
        _uuid_col("created_by", fk="users.id"),
        _created_at(),
        sa.CheckConstraint("order_number > 0", name="ck_orders_order_number_pos"),
        sa.CheckConstraint(
            "order_type IN ('DINE_IN','TAKEOUT','PICKUP','INTERNAL_CONSUMPTION')",
            name="ck_orders_order_type",
        ),
        sa.CheckConstraint(
            "operational_status IN ('PREPARING','READY','DELIVERED','CANCELLED')",
            name="ck_orders_operational_status",
        ),
        sa.CheckConstraint(
            "payment_status IN ('PENDING','PARTIAL','PAID')",
            name="ck_orders_payment_status",
        ),
        sa.CheckConstraint("subtotal_amount >= 0", name="ck_orders_subtotal_non_neg"),
        sa.CheckConstraint(
            "discount_amount >= 0 AND discount_amount <= subtotal_amount",
            name="ck_orders_discount_range",
        ),
        sa.CheckConstraint("total_amount >= 0", name="ck_orders_total_non_neg"),
        sa.CheckConstraint(
            "source_channel IN ('PWA','MCP')",
            name="ck_orders_source_channel",
        ),
        sa.UniqueConstraint(
            "business_date",
            "order_number",
            name="uq_orders_business_date_order_number",
        ),
    )

    # 2. order_items (strictly NO FK toward resellable_items to avoid circular dependency)
    op.create_table(
        "order_items",
        _uuid_col("id", pk=True),
        _uuid_col("order_id", fk="orders.id"),
        _uuid_col("product_variant_id", fk="product_variants.id"),
        _uuid_col("second_product_variant_id", nullable=True, fk="product_variants.id"),
        sa.Column("item_name_snapshot", sa.String(length=200), nullable=False),
        sa.Column("unit_price_snapshot", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column(
            "extra_cheese_qty",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "extra_cheese_unit_price",
            sa.Numeric(precision=10, scale=2),
            nullable=False,
            server_default=sa.text("5.00"),
        ),
        sa.Column(
            "deduct_box",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("line_total", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.CheckConstraint(
            "unit_price_snapshot >= 0",
            name="ck_order_items_unit_price_non_neg",
        ),
        sa.CheckConstraint("quantity > 0", name="ck_order_items_quantity_pos"),
        sa.CheckConstraint(
            "extra_cheese_qty >= 0",
            name="ck_order_items_extra_cheese_qty_non_neg",
        ),
        sa.CheckConstraint(
            "extra_cheese_unit_price >= 0",
            name="ck_order_items_extra_cheese_price_non_neg",
        ),
        sa.CheckConstraint("line_total >= 0", name="ck_order_items_line_total_non_neg"),
    )
    op.create_index("ix_order_items_order_id", "order_items", ["order_id"], unique=False)

    # 3. order_item_ingredients
    op.create_table(
        "order_item_ingredients",
        _uuid_col("id", pk=True),
        _uuid_col("order_item_id", fk="order_items.id"),
        _uuid_col("ingredient_id", fk="ingredients.id"),
        sa.Column("selection_type", sa.String(length=20), nullable=False),
        sa.Column(
            "half_side",
            sa.String(length=15),
            nullable=False,
            server_default=sa.text("'FULL'"),
        ),
        sa.Column(
            "quantity",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column("unit_price_snapshot", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.CheckConstraint(
            "selection_type IN ('CUSTOM_BASE','EXTRA_INGREDIENT')",
            name="ck_order_item_ingredients_selection_type",
        ),
        sa.CheckConstraint(
            "half_side IN ('FULL','FIRST_HALF','SECOND_HALF')",
            name="ck_order_item_ingredients_half_side",
        ),
        sa.CheckConstraint("quantity > 0", name="ck_order_item_ingredients_quantity_pos"),
        sa.CheckConstraint(
            "unit_price_snapshot >= 0",
            name="ck_order_item_ingredients_unit_price_non_neg",
        ),
    )
    op.create_index(
        "ix_order_item_ingredients_order_item_id",
        "order_item_ingredients",
        ["order_item_id"],
        unique=False,
    )

    # 4. resellable_items (1 row = 1 exact physical pizza)
    op.create_table(
        "resellable_items",
        _uuid_col("id", pk=True),
        _uuid_col("source_order_item_id", fk="order_items.id"),
        _uuid_col("resold_order_item_id", nullable=True, fk="order_items.id"),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("size_code", sa.String(length=15), nullable=False),
        sa.Column("item_description_snapshot", sa.String(length=255), nullable=False),
        sa.Column("suggested_price", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("prep_state", sa.String(length=15), nullable=False),
        sa.Column("status", sa.String(length=15), nullable=False),
        _uuid_col("created_by", fk="users.id"),
        _uuid_col("resolved_by", nullable=True, fk="users.id"),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.CheckConstraint(
            "size_code IN ('PERSONAL','MEDIUM','FAMILIAR')",
            name="ck_resellable_items_size_code",
        ),
        sa.CheckConstraint(
            "suggested_price >= 0",
            name="ck_resellable_items_suggested_price_non_neg",
        ),
        sa.CheckConstraint(
            "prep_state IN ('UNBAKED','BAKED')",
            name="ck_resellable_items_prep_state",
        ),
        sa.CheckConstraint(
            "status IN ('AVAILABLE','SOLD','DISCARDED')",
            name="ck_resellable_items_status",
        ),
        sa.CheckConstraint(
            "(status = 'SOLD' AND resold_order_item_id IS NOT NULL) OR "
            "(status IN ('AVAILABLE','DISCARDED') AND resold_order_item_id IS NULL)",
            name="ck_resellable_items_resold_consistency",
        ),
    )
    op.create_index(
        "uq_resellable_items_resold_order_item",
        "resellable_items",
        ["resold_order_item_id"],
        unique=True,
        postgresql_where=sa.text("resold_order_item_id IS NOT NULL"),
    )

    # 5. payments
    op.create_table(
        "payments",
        _uuid_col("id", pk=True),
        _uuid_col("order_id", fk="orders.id"),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("payment_method", sa.String(length=20), nullable=False),
        sa.Column(
            "status",
            sa.String(length=15),
            nullable=False,
            server_default=sa.text("'ACTIVE'"),
        ),
        sa.Column("amount", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("cash_received", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column(
            "change_via_yape",
            sa.Numeric(precision=10, scale=2),
            nullable=False,
            server_default=sa.text("0.00"),
        ),
        sa.Column("verification_status", sa.String(length=20), nullable=False),
        sa.Column("reclassified_from_method", sa.String(length=20), nullable=True),
        _uuid_col("verified_by", nullable=True, fk="users.id"),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.CheckConstraint(
            "payment_method IN ('CASH','YAPE','BANK_TRANSFER','CARD')",
            name="ck_payments_payment_method",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE','VOIDED')",
            name="ck_payments_status",
        ),
        sa.CheckConstraint("amount > 0", name="ck_payments_amount_pos"),
        sa.CheckConstraint(
            "change_via_yape >= 0",
            name="ck_payments_change_via_yape_non_neg",
        ),
        sa.CheckConstraint(
            "verification_status IN ('PENDING','VERIFIED','NOT_APPLICABLE')",
            name="ck_payments_verification_status",
        ),
        sa.CheckConstraint(
            "payment_method = 'CASH' OR (cash_received IS NULL AND change_via_yape = 0)",
            name="ck_payments_non_cash_fields",
        ),
        sa.CheckConstraint(
            "change_via_yape = 0 OR cash_received IS NOT NULL",
            name="ck_payments_yape_change_requires_cash_received",
        ),
        sa.CheckConstraint(
            "cash_received IS NULL OR (cash_received - amount - change_via_yape >= 0)",
            name="ck_payments_cash_change_balance",
        ),
    )
    op.create_index("ix_payments_business_date", "payments", ["business_date"], unique=False)
    op.create_index("ix_payments_order_id", "payments", ["order_id"], unique=False)

    # 6. expenses
    op.create_table(
        "expenses",
        _uuid_col("id", pk=True),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("amount", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("payment_method", sa.String(length=20), nullable=False),
        sa.Column("source_channel", sa.String(length=10), nullable=False),
        _uuid_col("created_by", fk="users.id"),
        _created_at(),
        sa.CheckConstraint(
            "category IN ('INGREDIENTS','PACKAGING','UTILITIES','SUPPLIES','OTHER')",
            name="ck_expenses_category",
        ),
        sa.CheckConstraint("amount > 0", name="ck_expenses_amount_pos"),
        sa.CheckConstraint(
            "payment_method IN ('CASH','YAPE','BANK_TRANSFER','CARD')",
            name="ck_expenses_payment_method",
        ),
        sa.CheckConstraint(
            "source_channel IN ('PWA','MCP')",
            name="ck_expenses_source_channel",
        ),
    )
    op.create_index("ix_expenses_business_date", "expenses", ["business_date"], unique=False)

    # 7. invoice_reminders
    op.create_table(
        "invoice_reminders",
        _uuid_col("id", pk=True),
        _uuid_col("order_id", nullable=True, fk="orders.id"),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("document_type", sa.String(length=15), nullable=False),
        sa.Column("customer_document_number", sa.String(length=15), nullable=False),
        sa.Column("customer_name", sa.String(length=255), nullable=False),
        sa.Column("amount", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=15),
            nullable=False,
            server_default=sa.text("'PENDING'"),
        ),
        _uuid_col("created_by", fk="users.id"),
        _uuid_col("resolved_by", nullable=True, fk="users.id"),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.CheckConstraint(
            "document_type IN ('BOLETA','FACTURA')",
            name="ck_invoice_reminders_document_type",
        ),
        sa.CheckConstraint("amount > 0", name="ck_invoice_reminders_amount_pos"),
        sa.CheckConstraint(
            "status IN ('PENDING','ISSUED','CANCELLED')",
            name="ck_invoice_reminders_status",
        ),
    )
    op.create_index(
        "ix_invoice_reminders_status",
        "invoice_reminders",
        ["status", "business_date"],
        unique=False,
    )

    # 8. Deferred FKs on tables created in migration 0002
    op.create_foreign_key(
        "fk_dough_movements_order_id_orders",
        "dough_movements",
        "orders",
        ["order_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_box_movements_order_id_orders",
        "box_movements",
        "orders",
        ["order_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_ingredient_movements_order_id_orders",
        "ingredient_movements",
        "orders",
        ["order_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_waste_logs_resellable_item_id_resellable_items",
        "waste_logs",
        "resellable_items",
        ["resellable_item_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_waste_logs_resellable_item_id_resellable_items",
        "waste_logs",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_ingredient_movements_order_id_orders",
        "ingredient_movements",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_box_movements_order_id_orders",
        "box_movements",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_dough_movements_order_id_orders",
        "dough_movements",
        type_="foreignkey",
    )

    op.drop_index("ix_invoice_reminders_status", table_name="invoice_reminders")
    op.drop_table("invoice_reminders")

    op.drop_index("ix_expenses_business_date", table_name="expenses")
    op.drop_table("expenses")

    op.drop_index("ix_payments_order_id", table_name="payments")
    op.drop_index("ix_payments_business_date", table_name="payments")
    op.drop_table("payments")

    op.drop_index("uq_resellable_items_resold_order_item", table_name="resellable_items")
    op.drop_table("resellable_items")

    op.drop_index(
        "ix_order_item_ingredients_order_item_id",
        table_name="order_item_ingredients",
    )
    op.drop_table("order_item_ingredients")

    op.drop_index("ix_order_items_order_id", table_name="order_items")
    op.drop_table("order_items")

    op.drop_table("orders")
