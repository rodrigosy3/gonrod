from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint(
            "category IN ('PIZZA','CUSTOM_PIZZA','BEVERAGE','BOX_EXTRA')",
            name="ck_products_category",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    is_customizable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    included_ingredients_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("TRUE")
    )


class ProductVariant(Base):
    __tablename__ = "product_variants"
    __table_args__ = (
        CheckConstraint(
            "size_code IN ('PERSONAL','MEDIUM','FAMILIAR')",
            name="ck_product_variants_size_code",
        ),
        CheckConstraint("price >= 0", name="ck_product_variants_price_non_neg"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("products.id"), nullable=False
    )
    size_code: Mapped[str | None] = mapped_column(String(15), nullable=True)
    dough_stock_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("dough_stocks.id"), nullable=True
    )
    box_stock_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("box_stocks.id"), nullable=True
    )
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("TRUE")
    )


class Ingredient(Base):
    __tablename__ = "ingredients"
    __table_args__ = (
        CheckConstraint("extra_price >= 0", name="ck_ingredients_extra_price_non_neg"),
        CheckConstraint("stock_unit IN ('GRAMS','UNITS')", name="ck_ingredients_stock_unit"),
        CheckConstraint("min_stock_alert >= 0", name="ck_ingredients_min_alert_non_neg"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    is_custom_option: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    is_extra_option: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    extra_price: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("2.00"), server_default=text("2.00")
    )
    tracks_stock: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    stock_unit: Mapped[str] = mapped_column(
        String(15), nullable=False, default="GRAMS", server_default=text("'GRAMS'")
    )
    current_stock: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    min_stock_alert: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    notify_low_stock: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("FALSE")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("TRUE")
    )


class IngredientSizeStandard(Base):
    __tablename__ = "ingredient_size_standards"
    __table_args__ = (
        CheckConstraint(
            "portion_code IN ('PERSONAL','MEDIUM','FAMILIAR','EXTRA_PORTION')",
            name="ck_ingredient_size_standards_portion_code",
        ),
        CheckConstraint(
            "standard_qty >= 0",
            name="ck_ingredient_size_standards_qty_non_neg",
        ),
        UniqueConstraint(
            "ingredient_id",
            "portion_code",
            name="uq_ingredient_size_standards_ing_portion",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    ingredient_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ingredients.id"), nullable=False
    )
    portion_code: Mapped[str] = mapped_column(String(20), nullable=False)
    standard_qty: Mapped[int] = mapped_column(Integer, nullable=False)


class PizzaIngredient(Base):
    __tablename__ = "pizza_ingredients"

    product_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("products.id"), primary_key=True
    )
    ingredient_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ingredients.id"), primary_key=True
    )
