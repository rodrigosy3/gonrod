import logging
from collections import defaultdict
from decimal import Decimal
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, ValidationAppError
from app.modules.audit.service import AuditService
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.catalog.models import Ingredient, Product, ProductVariant
from app.modules.catalog.repository import CatalogRepository
from app.modules.catalog.schemas import (
    EXTRA_CHEESE_PRICE,
    CatalogResponse,
    IngredientCreateRequest,
    IngredientResponse,
    IngredientStandardItem,
    IngredientStandardsUpdateRequest,
    IngredientUpdateRequest,
    ProductCreateRequest,
    ProductResponse,
    ProductUpdateRequest,
    VariantResponse,
    VariantUpdateRequest,
)

logger = logging.getLogger(__name__)


def _money(value: Decimal) -> str:
    return f"{Decimal(value):.2f}"


class CatalogService:
    """Business rules for products, variant prices, ingredients and base recipes."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = CatalogRepository(session)
        self._audit = AuditService(session)

    # Response builders
    def _product_response(
        self,
        product: Product,
        variants: list[ProductVariant],
        ingredient_ids: list[UUID],
    ) -> ProductResponse:
        ordered_variants = sorted(variants, key=lambda v: _SIZE_ORDER.get(v.size_code or "", 0))
        return ProductResponse(
            id=product.id,
            category=product.category,  # type: ignore[arg-type]
            name=product.name,
            is_customizable=product.is_customizable,
            included_ingredients_limit=product.included_ingredients_limit,
            sort_order=product.sort_order,
            is_active=product.is_active,
            variants=[VariantResponse.model_validate(v) for v in ordered_variants],
            base_ingredient_ids=ingredient_ids,
        )

    @staticmethod
    def _ingredient_response(
        ingredient: Ingredient,
        standards: list[IngredientStandardItem],
    ) -> IngredientResponse:
        return IngredientResponse(
            id=ingredient.id,
            name=ingredient.name,
            is_custom_option=ingredient.is_custom_option,
            is_extra_option=ingredient.is_extra_option,
            extra_price=ingredient.extra_price,
            tracks_stock=ingredient.tracks_stock,
            stock_unit=ingredient.stock_unit,  # type: ignore[arg-type]
            current_stock=ingredient.current_stock,
            min_stock_alert=ingredient.min_stock_alert,
            notify_low_stock=ingredient.notify_low_stock,
            is_active=ingredient.is_active,
            standards=standards,
        )

    async def _load_products(self, products: list[Product]) -> list[ProductResponse]:
        product_ids = [p.id for p in products]
        variants_by_product: dict[UUID, list[ProductVariant]] = defaultdict(list)
        for variant in await self._repo.list_variants(product_ids):
            variants_by_product[variant.product_id].append(variant)
        recipe_by_product: dict[UUID, list[UUID]] = defaultdict(list)
        for link in await self._repo.list_recipe_links(product_ids):
            recipe_by_product[link.product_id].append(link.ingredient_id)
        return [
            self._product_response(
                p,
                variants_by_product.get(p.id, []),
                sorted(recipe_by_product.get(p.id, []), key=str),
            )
            for p in products
        ]

    async def _load_ingredients(self, ingredients: list[Ingredient]) -> list[IngredientResponse]:
        standards_by_ingredient: dict[UUID, list[IngredientStandardItem]] = defaultdict(list)
        for row in await self._repo.list_standards([i.id for i in ingredients]):
            standards_by_ingredient[row.ingredient_id].append(
                IngredientStandardItem.model_validate(row)
            )
        return [
            self._ingredient_response(
                i,
                sorted(standards_by_ingredient.get(i.id, []), key=lambda s: s.portion_code),
            )
            for i in ingredients
        ]

    # Queries
    async def get_catalog(self) -> CatalogResponse:
        products = await self._load_products(await self._repo.list_products())
        ingredients = await self._load_ingredients(await self._repo.list_ingredients())
        return CatalogResponse(
            products=products,
            ingredients=ingredients,
            extra_cheese_price=EXTRA_CHEESE_PRICE,
        )

    async def list_ingredients(self) -> list[IngredientResponse]:
        return await self._load_ingredients(await self._repo.list_ingredients())

    # Products
    async def _assert_ingredients_exist(self, ingredient_ids: list[UUID]) -> None:
        unique_ids = list(dict.fromkeys(ingredient_ids))
        found = {i.id for i in await self._repo.get_ingredients_by_ids(unique_ids)}
        missing = [str(i) for i in unique_ids if i not in found]
        if missing:
            raise ValidationAppError(
                "Hay ingredientes base inexistentes.",
                details={"base_ingredient_ids": missing},
            )

    async def create_product(
        self,
        actor: CurrentUserDTO,
        payload: ProductCreateRequest,
    ) -> ProductResponse:
        await self._assert_ingredients_exist(payload.base_ingredient_ids)
        dough_ids, box_ids = await self._repo.get_stock_ids_by_size()
        try:
            product = await self._repo.create_product(
                category=payload.category,
                name=payload.name,
                is_customizable=payload.is_customizable,
                included_ingredients_limit=payload.included_ingredients_limit,
                sort_order=payload.sort_order,
                is_active=payload.is_active,
            )
            variants: list[ProductVariant] = []
            for item in payload.variants:
                is_pizza = payload.category in {"PIZZA", "CUSTOM_PIZZA"}
                variants.append(
                    await self._repo.create_variant(
                        product_id=product.id,
                        size_code=item.size_code,
                        price=item.price,
                        dough_stock_id=dough_ids.get(item.size_code or "") if is_pizza else None,
                        box_stock_id=(
                            box_ids.get(item.size_code or "")
                            if payload.category == "BOX_EXTRA"
                            else None
                        ),
                    )
                )
            await self._repo.replace_recipe(product.id, payload.base_ingredient_ids)
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="PRODUCT_CREATED",
                entity_type="product",
                entity_id=product.id,
                details={
                    "name": product.name,
                    "category": product.category,
                    "prices": {str(v.size_code): _money(v.price) for v in variants},
                },
            )
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            logger.exception("Integrity error while creating product.")
            raise ConflictError("Ya existe un producto con ese nombre.") from exc
        except Exception:
            await self._session.rollback()
            raise
        recipe_ids = list(dict.fromkeys(payload.base_ingredient_ids))
        return self._product_response(product, variants, recipe_ids)

    async def update_product(
        self,
        actor: CurrentUserDTO,
        product_id: UUID,
        payload: ProductUpdateRequest,
    ) -> ProductResponse:
        product = await self._repo.get_product(product_id, for_update=True)
        if product is None:
            await self._session.rollback()
            raise NotFoundError("El producto no existe.")
        changes = payload.model_dump(exclude_unset=True)
        recipe_ids = changes.pop("base_ingredient_ids", None)
        for field, value in changes.items():
            if value is None:
                await self._session.rollback()
                raise ValidationAppError(f"El campo {field} no admite valor nulo.")
        if recipe_ids is not None:
            await self._assert_ingredients_exist(recipe_ids)

        try:
            previous = {field: getattr(product, field) for field in changes}
            for field, value in changes.items():
                setattr(product, field, value)
            if recipe_ids is not None:
                await self._repo.replace_recipe(product.id, recipe_ids)
            await self._session.flush()
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="PRODUCT_UPDATED",
                entity_type="product",
                entity_id=product.id,
                details={
                    "changes": {f: {"from": previous[f], "to": changes[f]} for f in changes},
                    "base_ingredients_replaced": recipe_ids is not None,
                },
            )
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            logger.exception("Integrity error while updating product.")
            raise ConflictError("Ya existe un producto con ese nombre.") from exc
        except Exception:
            await self._session.rollback()
            raise
        return (await self._load_products([product]))[0]

    async def update_variant(
        self,
        actor: CurrentUserDTO,
        variant_id: UUID,
        payload: VariantUpdateRequest,
    ) -> VariantResponse:
        variant = await self._repo.get_variant(variant_id, for_update=True)
        if variant is None:
            await self._session.rollback()
            raise NotFoundError("La variante no existe.")
        try:
            old_price = variant.price
            old_active = variant.is_active
            if payload.price is not None:
                variant.price = payload.price
            if payload.is_active is not None:
                variant.is_active = payload.is_active
            await self._session.flush()
            price_changed = payload.price is not None and payload.price != old_price
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="VARIANT_PRICE_CHANGED" if price_changed else "VARIANT_UPDATED",
                entity_type="product_variant",
                entity_id=variant.id,
                details={
                    "product_id": str(variant.product_id),
                    "size_code": variant.size_code,
                    "old_price": _money(old_price),
                    "new_price": _money(variant.price),
                    "old_is_active": old_active,
                    "new_is_active": variant.is_active,
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return VariantResponse.model_validate(variant)

    # Ingredients
    async def create_ingredient(
        self,
        actor: CurrentUserDTO,
        payload: IngredientCreateRequest,
    ) -> IngredientResponse:
        try:
            ingredient = await self._repo.create_ingredient(**payload.model_dump())
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="INGREDIENT_CREATED",
                entity_type="ingredient",
                entity_id=ingredient.id,
                details={"name": ingredient.name, "tracks_stock": ingredient.tracks_stock},
            )
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            logger.exception("Integrity error while creating ingredient.")
            raise ConflictError("Ya existe un ingrediente con ese nombre.") from exc
        except Exception:
            await self._session.rollback()
            raise
        return self._ingredient_response(ingredient, [])

    async def update_ingredient(
        self,
        actor: CurrentUserDTO,
        ingredient_id: UUID,
        payload: IngredientUpdateRequest,
    ) -> IngredientResponse:
        ingredient = await self._repo.get_ingredient(ingredient_id, for_update=True)
        if ingredient is None:
            await self._session.rollback()
            raise NotFoundError("El ingrediente no existe.")
        changes = payload.model_dump(exclude_unset=True)
        if any(value is None for value in changes.values()):
            await self._session.rollback()
            raise ValidationAppError("Los campos enviados no admiten valor nulo.")
        try:
            previous = {field: getattr(ingredient, field) for field in changes}
            for field, value in changes.items():
                setattr(ingredient, field, value)
            await self._session.flush()
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="INGREDIENT_UPDATED",
                entity_type="ingredient",
                entity_id=ingredient.id,
                details={
                    "changes": {
                        f: {"from": _plain(previous[f]), "to": _plain(changes[f])}
                        for f in changes
                    }
                },
            )
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            logger.exception("Integrity error while updating ingredient.")
            raise ConflictError("Ya existe un ingrediente con ese nombre.") from exc
        except Exception:
            await self._session.rollback()
            raise
        return (await self._load_ingredients([ingredient]))[0]

    async def replace_ingredient_standards(
        self,
        actor: CurrentUserDTO,
        ingredient_id: UUID,
        payload: IngredientStandardsUpdateRequest,
    ) -> IngredientResponse:
        ingredient = await self._repo.get_ingredient(ingredient_id, for_update=True)
        if ingredient is None:
            await self._session.rollback()
            raise NotFoundError("El ingrediente no existe.")
        try:
            await self._repo.replace_standards(
                ingredient.id,
                [(item.portion_code, item.standard_qty) for item in payload.standards],
            )
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="INGREDIENT_STANDARDS_REPLACED",
                entity_type="ingredient",
                entity_id=ingredient.id,
                details={
                    "standards": {i.portion_code: i.standard_qty for i in payload.standards}
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return (await self._load_ingredients([ingredient]))[0]


_SIZE_ORDER = {"": 0, "PERSONAL": 1, "MEDIUM": 2, "FAMILIAR": 3}


def _plain(value: object) -> object:
    return f"{value:.2f}" if isinstance(value, Decimal) else value
