"""0002_catalog_inventory_lookup

Revision ID: 0002_catalog_inventory_lookup
Revises: 0001_core_auth_audit_store
Create Date: 2026-12-30 01:30:00.000000
"""

from collections.abc import Sequence
from uuid import NAMESPACE_URL, UUID, uuid5

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_catalog_inventory_lookup"
down_revision: str | None = "0001_core_auth_audit_store"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SEED_NAMESPACE = uuid5(NAMESPACE_URL, "gonrod/seed/0002_catalog_inventory_lookup")

SIZE_CODES = ("PERSONAL", "MEDIUM", "FAMILIAR")
SIZE_SLICES = {"PERSONAL": 4, "MEDIUM": 6, "FAMILIAR": 8}
SIZE_LABELS = {"PERSONAL": "Personal", "MEDIUM": "Mediana", "FAMILIAR": "Familiar"}

# Selectable ingredients for Personalizada (is_custom_option = TRUE, S/ 2.00 extra)
CUSTOM_INGREDIENTS = (
    "Jamón",
    "Maíz",
    "Chorizo",
    "Tocino",
    "Pepperoni",
    "Cabanossi",
    "Piña",
    "Aceituna",
    "Pimentón",
    "Champiñones",
    "Albahaca",
    "Zanahoria",
    "Tomate",
    "Cebolla",
    "Aceite de oliva",
)

# Recipe-only ingredients (is_custom_option = FALSE)
CHEESE_NAME = "Queso Mozzarella"
SAUCE_NAME = "Salsa de tomate"
BASE_ONLY_INGREDIENTS = (SAUCE_NAME, "Leche condensada", "Sal")
CHEESE_STANDARDS = {"PERSONAL": 60, "MEDIUM": 155, "FAMILIAR": 250, "EXTRA_PORTION": 60}

# (name, (personal, medium, familiar), base recipe ingredient names)
FIXED_PIZZAS = (
    (
        "De la Casa",
        ("17.00", "25.00", "40.00"),
        (CHEESE_NAME, SAUCE_NAME, "Jamón", "Chorizo", "Champiñones", "Cabanossi"),
    ),
    (
        "Americana",
        ("12.00", "20.00", "38.00"),
        (CHEESE_NAME, SAUCE_NAME, "Jamón", "Pimentón"),
    ),
    (
        "Hawaiana",
        ("17.00", "25.00", "40.00"),
        (CHEESE_NAME, SAUCE_NAME, "Jamón", "Piña", "Leche condensada"),
    ),
    (
        "Pepperoni",
        ("17.00", "27.00", "45.00"),
        (CHEESE_NAME, SAUCE_NAME, "Pepperoni"),
    ),
    (
        "Mediterráneo",
        ("17.00", "25.00", "40.00"),
        (CHEESE_NAME, SAUCE_NAME, "Pimentón", "Champiñones", "Aceituna", "Cabanossi"),
    ),
    (
        "Tocino Funghi",
        ("15.00", "25.00", "40.00"),
        (CHEESE_NAME, SAUCE_NAME, "Tocino", "Champiñones", "Albahaca"),
    ),
    (
        "Vegetariana",
        ("12.00", "20.00", "38.00"),
        (CHEESE_NAME, SAUCE_NAME, "Cebolla", "Tomate", "Albahaca", "Zanahoria"),
    ),
    (
        "Margarita",
        ("12.00", "20.00", "38.00"),
        (CHEESE_NAME, SAUCE_NAME, "Albahaca", "Tomate", "Sal", "Aceite de oliva"),
    ),
    (
        "Cusqueña",
        ("15.00", "25.00", "38.00"),
        (CHEESE_NAME, SAUCE_NAME, "Chorizo", "Cebolla", "Jamón"),
    ),
)

CUSTOM_PIZZA = ("Personalizada", ("17.00", "27.00", "48.00"), (CHEESE_NAME, SAUCE_NAME))
BOX_EXTRA_NAME = "Caja Adicional"


def _id(kind: str, key: str) -> UUID:
    """Deterministic UUID so repeated runs (and --sql output) are reproducible."""
    return uuid5(_SEED_NAMESPACE, f"{kind}:{key}")


def _q(value: str) -> str:
    """Quote a trusted seed literal for raw SQL."""
    return "'" + value.replace("'", "''") + "'"


def _insert(table: str, columns: str, rows: list[str]) -> None:
    op.execute(
        sa.text(
            f"INSERT INTO {table} ({columns}) VALUES\n    "
            + ",\n    ".join(rows)
            + "\nON CONFLICT DO NOTHING"
        )
    )


def _uuid_col(name: str, *, pk: bool = False, nullable: bool = False, fk: str | None = None):
    args = [sa.ForeignKey(fk)] if fk else []
    return sa.Column(
        name,
        postgresql.UUID(as_uuid=True),
        *args,
        primary_key=pk,
        nullable=nullable if not pk else False,
    )


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("NOW()"),
    )


def _size_check(column: str, name: str, *, extra: str = "") -> sa.CheckConstraint:
    return sa.CheckConstraint(
        f"{column} IN ('PERSONAL','MEDIUM','FAMILIAR'{extra})",
        name=name,
    )


def upgrade() -> None:
    # 1. dough_stocks
    op.create_table(
        "dough_stocks",
        _uuid_col("id", pk=True),
        sa.Column("size_code", sa.String(length=15), nullable=False, unique=True),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("slices_count", sa.Integer(), nullable=False),
        sa.Column("current_stock", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("min_stock_alert", sa.Integer(), nullable=False, server_default=sa.text("5")),
        _size_check("size_code", "ck_dough_stocks_size_code"),
        sa.CheckConstraint("slices_count IN (4, 6, 8)", name="ck_dough_stocks_slices_count"),
        sa.CheckConstraint("min_stock_alert >= 0", name="ck_dough_stocks_min_alert_non_neg"),
    )

    # 2. box_stocks (no price column: prices live in product_variants)
    op.create_table(
        "box_stocks",
        _uuid_col("id", pk=True),
        sa.Column("size_code", sa.String(length=15), nullable=False, unique=True),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("current_stock", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("min_stock_alert", sa.Integer(), nullable=False, server_default=sa.text("20")),
        _size_check("size_code", "ck_box_stocks_size_code"),
        sa.CheckConstraint("min_stock_alert >= 0", name="ck_box_stocks_min_alert_non_neg"),
    )

    # 3. dough_batches
    op.create_table(
        "dough_batches",
        _uuid_col("id", pk=True),
        _uuid_col("dough_stock_id", fk="dough_stocks.id"),
        sa.Column("produced_date", sa.Date(), nullable=False),
        sa.Column("original_expires_at", sa.Date(), nullable=False),
        sa.Column("expires_at", sa.Date(), nullable=False),
        sa.Column("initial_qty", sa.Integer(), nullable=False),
        sa.Column("remaining_qty", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=15), nullable=False),
        _uuid_col("created_by", fk="users.id"),
        _created_at(),
        sa.CheckConstraint("initial_qty > 0", name="ck_dough_batches_initial_qty_pos"),
        sa.CheckConstraint(
            "remaining_qty >= 0 AND remaining_qty <= initial_qty",
            name="ck_dough_batches_remaining_range",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE','DEPLETED','DISCARDED')",
            name="ck_dough_batches_status",
        ),
    )
    op.create_index(
        "ix_dough_batches_fifo",
        "dough_batches",
        ["dough_stock_id", "produced_date", "created_at"],
        unique=False,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )

    # 4. dough_movements (order_id FK is added by migration 0003)
    op.create_table(
        "dough_movements",
        _uuid_col("id", pk=True),
        _uuid_col("dough_stock_id", fk="dough_stocks.id"),
        _uuid_col("dough_batch_id", nullable=True, fk="dough_batches.id"),
        _uuid_col("order_id", nullable=True),
        sa.Column("movement_type", sa.String(length=25), nullable=False),
        sa.Column("quantity_delta", sa.Integer(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        _uuid_col("created_by", fk="users.id"),
        _created_at(),
        sa.CheckConstraint(
            "movement_type IN ('PRODUCTION','SALE_FIFO','INTERNAL_USE','WASTE_DISCARD',"
            "'VOID_REVERSAL','EXPIRY_EXTENDED','ADJUSTMENT')",
            name="ck_dough_movements_movement_type",
        ),
    )

    # 5. box_movements (order_id FK is added by migration 0003)
    op.create_table(
        "box_movements",
        _uuid_col("id", pk=True),
        _uuid_col("box_stock_id", fk="box_stocks.id"),
        _uuid_col("order_id", nullable=True),
        sa.Column("movement_type", sa.String(length=25), nullable=False),
        sa.Column("quantity_delta", sa.Integer(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        _uuid_col("created_by", fk="users.id"),
        _created_at(),
        sa.CheckConstraint(
            "movement_type IN ('RESTOCK','TAKEOUT_AUTO','SOLD_EXTRA','DAMAGED',"
            "'VOID_REVERSAL','ADJUSTMENT')",
            name="ck_box_movements_movement_type",
        ),
    )

    # 6. products
    op.create_table(
        "products",
        _uuid_col("id", pk=True),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False, unique=True),
        sa.Column(
            "is_customizable",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "included_ingredients_limit",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.CheckConstraint(
            "category IN ('PIZZA','CUSTOM_PIZZA','BEVERAGE','BOX_EXTRA')",
            name="ck_products_category",
        ),
    )

    # 7. product_variants (single source of truth for prices)
    op.create_table(
        "product_variants",
        _uuid_col("id", pk=True),
        _uuid_col("product_id", fk="products.id"),
        sa.Column("size_code", sa.String(length=15), nullable=True),
        _uuid_col("dough_stock_id", nullable=True, fk="dough_stocks.id"),
        _uuid_col("box_stock_id", nullable=True, fk="box_stocks.id"),
        sa.Column("price", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.CheckConstraint(
            "size_code IN ('PERSONAL','MEDIUM','FAMILIAR')",
            name="ck_product_variants_size_code",
        ),
        sa.CheckConstraint("price >= 0", name="ck_product_variants_price_non_neg"),
    )
    op.create_index(
        "uq_product_variants_prod_size",
        "product_variants",
        ["product_id", sa.text("COALESCE(size_code, 'NONE')")],
        unique=True,
    )

    # 8. ingredients
    op.create_table(
        "ingredients",
        _uuid_col("id", pk=True),
        sa.Column("name", sa.String(length=80), nullable=False, unique=True),
        sa.Column(
            "is_custom_option",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "is_extra_option",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "extra_price",
            sa.Numeric(precision=10, scale=2),
            nullable=False,
            server_default=sa.text("2.00"),
        ),
        sa.Column("tracks_stock", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.Column(
            "stock_unit",
            sa.String(length=15),
            nullable=False,
            server_default=sa.text("'GRAMS'"),
        ),
        sa.Column("current_stock", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("min_stock_alert", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "notify_low_stock",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.CheckConstraint("extra_price >= 0", name="ck_ingredients_extra_price_non_neg"),
        sa.CheckConstraint("stock_unit IN ('GRAMS','UNITS')", name="ck_ingredients_stock_unit"),
        sa.CheckConstraint("min_stock_alert >= 0", name="ck_ingredients_min_alert_non_neg"),
    )

    # 9. ingredient_size_standards
    op.create_table(
        "ingredient_size_standards",
        _uuid_col("id", pk=True),
        _uuid_col("ingredient_id", fk="ingredients.id"),
        sa.Column("portion_code", sa.String(length=20), nullable=False),
        sa.Column("standard_qty", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "portion_code IN ('PERSONAL','MEDIUM','FAMILIAR','EXTRA_PORTION')",
            name="ck_ingredient_size_standards_portion_code",
        ),
        sa.CheckConstraint(
            "standard_qty >= 0",
            name="ck_ingredient_size_standards_qty_non_neg",
        ),
        sa.UniqueConstraint(
            "ingredient_id",
            "portion_code",
            name="uq_ingredient_size_standards_ing_portion",
        ),
    )

    # 10. ingredient_movements (order_id FK is added by migration 0003)
    op.create_table(
        "ingredient_movements",
        _uuid_col("id", pk=True),
        _uuid_col("ingredient_id", fk="ingredients.id"),
        _uuid_col("order_id", nullable=True),
        sa.Column("movement_type", sa.String(length=25), nullable=False),
        sa.Column("quantity_delta", sa.Integer(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        _uuid_col("created_by", fk="users.id"),
        _created_at(),
        sa.CheckConstraint(
            "movement_type IN ('PURCHASE_MOLD','SALE_AUTO','INTERNAL_USE','RECONCILIATION',"
            "'WASTE','VOID_REVERSAL')",
            name="ck_ingredient_movements_movement_type",
        ),
    )

    # 11. pizza_ingredients (base recipes)
    op.create_table(
        "pizza_ingredients",
        _uuid_col("product_id", pk=True, fk="products.id"),
        _uuid_col("ingredient_id", pk=True, fk="ingredients.id"),
    )

    # 12. waste_logs (resellable_item_id FK is added by migration 0003)
    op.create_table(
        "waste_logs",
        _uuid_col("id", pk=True),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("waste_type", sa.String(length=25), nullable=False),
        _uuid_col("dough_batch_id", nullable=True, fk="dough_batches.id"),
        _uuid_col("box_stock_id", nullable=True, fk="box_stocks.id"),
        _uuid_col("ingredient_id", nullable=True, fk="ingredients.id"),
        _uuid_col("resellable_item_id", nullable=True),
        sa.Column("quantity", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("estimated_cost", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("source_channel", sa.String(length=10), nullable=False),
        _uuid_col("created_by", fk="users.id"),
        _created_at(),
        sa.CheckConstraint(
            "waste_type IN ('DOUGH_EXPIRED','DOUGH_DAMAGED','BOX_DAMAGED',"
            "'INGREDIENT_SPOILED','RESELLABLE_DISCARD','OTHER')",
            name="ck_waste_logs_waste_type",
        ),
        sa.CheckConstraint("quantity > 0", name="ck_waste_logs_quantity_pos"),
        sa.CheckConstraint(
            "estimated_cost IS NULL OR estimated_cost >= 0",
            name="ck_waste_logs_estimated_cost_non_neg",
        ),
        sa.CheckConstraint(
            "source_channel IN ('PWA','MCP')",
            name="ck_waste_logs_source_channel",
        ),
    )

    # 13. document_lookups (Decolecta cache)
    op.create_table(
        "document_lookups",
        _uuid_col("id", pk=True),
        sa.Column("document_type", sa.String(length=10), nullable=False),
        sa.Column("document_number", sa.String(length=15), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column(
            "raw_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "document_type IN ('DNI','RUC')",
            name="ck_document_lookups_document_type",
        ),
        sa.UniqueConstraint(
            "document_type",
            "document_number",
            name="uq_document_lookups_type_number",
        ),
    )

    _seed_stocks()
    _seed_ingredients()
    _seed_products()


def _seed_stocks() -> None:
    _insert(
        "dough_stocks",
        "id, size_code, name, slices_count",
        [
            f"('{_id('dough_stock', code)}', {_q(code)}, "
            f"{_q('Masa ' + SIZE_LABELS[code])}, {SIZE_SLICES[code]})"
            for code in SIZE_CODES
        ],
    )
    _insert(
        "box_stocks",
        "id, size_code, name",
        [
            f"('{_id('box_stock', code)}', {_q(code)}, {_q('Caja ' + SIZE_LABELS[code])})"
            for code in SIZE_CODES
        ],
    )


def _seed_ingredients() -> None:
    rows = [
        f"('{_id('ingredient', name)}', {_q(name)}, TRUE, TRUE, 2.00, FALSE, 'GRAMS', 0, 0, FALSE)"
        for name in CUSTOM_INGREDIENTS
    ]
    rows.append(
        f"('{_id('ingredient', CHEESE_NAME)}', {_q(CHEESE_NAME)}, "
        "FALSE, FALSE, 2.00, TRUE, 'GRAMS', 0, 1500, TRUE)"
    )
    rows.extend(
        f"('{_id('ingredient', name)}', {_q(name)}, FALSE, FALSE, 2.00, FALSE, 'GRAMS', 0, 0, FALSE)"
        for name in BASE_ONLY_INGREDIENTS
    )
    _insert(
        "ingredients",
        "id, name, is_custom_option, is_extra_option, extra_price, tracks_stock, "
        "stock_unit, current_stock, min_stock_alert, notify_low_stock",
        rows,
    )
    _insert(
        "ingredient_size_standards",
        "id, ingredient_id, portion_code, standard_qty",
        [
            f"('{_id('standard', CHEESE_NAME + ':' + portion)}', "
            f"'{_id('ingredient', CHEESE_NAME)}', {_q(portion)}, {qty})"
            for portion, qty in CHEESE_STANDARDS.items()
        ],
    )


def _seed_products() -> None:
    product_rows: list[str] = []
    variant_rows: list[str] = []
    recipe_rows: list[str] = []

    for order, (name, prices, recipe) in enumerate(FIXED_PIZZAS, start=1):
        product_rows.append(
            f"('{_id('product', name)}', 'PIZZA', {_q(name)}, FALSE, 0, {order * 10})"
        )
        recipe_rows.extend(_recipe_rows(name, recipe))
        variant_rows.extend(_pizza_variant_rows(name, prices))

    name, prices, recipe = CUSTOM_PIZZA
    product_rows.append(
        f"('{_id('product', name)}', 'CUSTOM_PIZZA', {_q(name)}, TRUE, 4, "
        f"{(len(FIXED_PIZZAS) + 1) * 10})"
    )
    recipe_rows.extend(_recipe_rows(name, recipe))
    variant_rows.extend(_pizza_variant_rows(name, prices))

    # Caja Adicional: price not provided by the business yet -> inactive placeholder
    product_rows.append(
        f"('{_id('product', BOX_EXTRA_NAME)}', 'BOX_EXTRA', {_q(BOX_EXTRA_NAME)}, FALSE, 0, "
        f"{(len(FIXED_PIZZAS) + 2) * 10})"
    )
    for code in SIZE_CODES:
        variant_rows.append(
            f"('{_id('variant', BOX_EXTRA_NAME + ':' + code)}', "
            f"'{_id('product', BOX_EXTRA_NAME)}', {_q(code)}, NULL, "
            f"'{_id('box_stock', code)}', 0.00, FALSE)"
        )

    _insert(
        "products",
        "id, category, name, is_customizable, included_ingredients_limit, sort_order",
        product_rows,
    )
    _insert(
        "product_variants",
        "id, product_id, size_code, dough_stock_id, box_stock_id, price, is_active",
        variant_rows,
    )
    _insert("pizza_ingredients", "product_id, ingredient_id", recipe_rows)


def _pizza_variant_rows(product_name: str, prices: tuple[str, str, str]) -> list[str]:
    return [
        f"('{_id('variant', product_name + ':' + code)}', '{_id('product', product_name)}', "
        f"{_q(code)}, '{_id('dough_stock', code)}', NULL, {price}, TRUE)"
        for code, price in zip(SIZE_CODES, prices, strict=True)
    ]


def _recipe_rows(product_name: str, ingredient_names: Sequence[str]) -> list[str]:
    return [
        f"('{_id('product', product_name)}', '{_id('ingredient', ingredient)}')"
        for ingredient in ingredient_names
    ]


def downgrade() -> None:
    op.drop_table("document_lookups")
    op.drop_table("waste_logs")
    op.drop_table("pizza_ingredients")
    op.drop_table("ingredient_movements")
    op.drop_table("ingredient_size_standards")
    op.drop_table("ingredients")
    op.drop_index("uq_product_variants_prod_size", table_name="product_variants")
    op.drop_table("product_variants")
    op.drop_table("products")
    op.drop_table("box_movements")
    op.drop_table("dough_movements")
    op.drop_index("ix_dough_batches_fifo", table_name="dough_batches")
    op.drop_table("dough_batches")
    op.drop_table("box_stocks")
    op.drop_table("dough_stocks")
