from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import (
    Ingredient,
    IngredientSizeStandard,
    PizzaIngredient,
    Product,
    ProductVariant,
)
from app.modules.inventory.models import BoxStock, DoughStock


class CatalogRepository:
    """Data access layer for products, variants, ingredients, standards and recipes."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # Products
    async def list_products(self) -> list[Product]:
        stmt = select(Product).order_by(Product.sort_order.asc(), Product.name.asc())
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_product(self, product_id: UUID, *, for_update: bool = False) -> Product | None:
        stmt = select(Product).where(Product.id == product_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def create_product(
        self,
        *,
        category: str,
        name: str,
        is_customizable: bool,
        included_ingredients_limit: int,
        sort_order: int,
        is_active: bool,
    ) -> Product:
        product = Product(
            id=uuid4(),
            category=category,
            name=name,
            is_customizable=is_customizable,
            included_ingredients_limit=included_ingredients_limit,
            sort_order=sort_order,
            is_active=is_active,
        )
        self._session.add(product)
        await self._session.flush()
        return product

    # Variants
    async def list_variants(
        self,
        product_ids: Sequence[UUID] | None = None,
    ) -> list[ProductVariant]:
        stmt = select(ProductVariant).order_by(ProductVariant.product_id.asc())
        if product_ids is not None:
            stmt = stmt.where(ProductVariant.product_id.in_(product_ids))
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_variant(
        self,
        variant_id: UUID,
        *,
        for_update: bool = False,
    ) -> ProductVariant | None:
        stmt = select(ProductVariant).where(ProductVariant.id == variant_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def create_variant(
        self,
        *,
        product_id: UUID,
        size_code: str | None,
        price: Decimal,
        dough_stock_id: UUID | None,
        box_stock_id: UUID | None,
    ) -> ProductVariant:
        variant = ProductVariant(
            id=uuid4(),
            product_id=product_id,
            size_code=size_code,
            dough_stock_id=dough_stock_id,
            box_stock_id=box_stock_id,
            price=price,
            is_active=True,
        )
        self._session.add(variant)
        await self._session.flush()
        return variant

    async def get_stock_ids_by_size(self) -> tuple[dict[str, UUID], dict[str, UUID]]:
        doughs = (await self._session.execute(select(DoughStock))).scalars().all()
        boxes = (await self._session.execute(select(BoxStock))).scalars().all()
        return (
            {row.size_code: row.id for row in doughs},
            {row.size_code: row.id for row in boxes},
        )

    # Recipes
    async def list_recipe_links(
        self,
        product_ids: Sequence[UUID] | None = None,
    ) -> list[PizzaIngredient]:
        stmt = select(PizzaIngredient)
        if product_ids is not None:
            stmt = stmt.where(PizzaIngredient.product_id.in_(product_ids))
        return list((await self._session.execute(stmt)).scalars().all())

    async def replace_recipe(self, product_id: UUID, ingredient_ids: Sequence[UUID]) -> None:
        await self._session.execute(
            delete(PizzaIngredient).where(PizzaIngredient.product_id == product_id)
        )
        for ingredient_id in dict.fromkeys(ingredient_ids):
            self._session.add(PizzaIngredient(product_id=product_id, ingredient_id=ingredient_id))
        await self._session.flush()

    # Ingredients
    async def list_ingredients(self) -> list[Ingredient]:
        stmt = select(Ingredient).order_by(Ingredient.name.asc())
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_ingredients_by_ids(self, ingredient_ids: Sequence[UUID]) -> list[Ingredient]:
        if not ingredient_ids:
            return []
        stmt = select(Ingredient).where(Ingredient.id.in_(ingredient_ids))
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_ingredient(
        self,
        ingredient_id: UUID,
        *,
        for_update: bool = False,
    ) -> Ingredient | None:
        stmt = select(Ingredient).where(Ingredient.id == ingredient_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def create_ingredient(self, **values: object) -> Ingredient:
        ingredient = Ingredient(id=uuid4(), current_stock=0, is_active=True, **values)
        self._session.add(ingredient)
        await self._session.flush()
        return ingredient

    # Standards
    async def list_standards(
        self,
        ingredient_ids: Sequence[UUID] | None = None,
    ) -> list[IngredientSizeStandard]:
        stmt = select(IngredientSizeStandard)
        if ingredient_ids is not None:
            stmt = stmt.where(IngredientSizeStandard.ingredient_id.in_(ingredient_ids))
        return list((await self._session.execute(stmt)).scalars().all())

    async def replace_standards(
        self,
        ingredient_id: UUID,
        standards: Sequence[tuple[str, int]],
    ) -> None:
        await self._session.execute(
            delete(IngredientSizeStandard).where(
                IngredientSizeStandard.ingredient_id == ingredient_id
            )
        )
        await self._session.flush()
        for portion_code, qty in standards:
            self._session.add(
                IngredientSizeStandard(
                    id=uuid4(),
                    ingredient_id=ingredient_id,
                    portion_code=portion_code,
                    standard_qty=qty,
                )
            )
        await self._session.flush()
