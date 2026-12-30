from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.auth.dependencies import get_current_user, require_roles
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.catalog.schemas import (
    CatalogResponse,
    IngredientCreateRequest,
    IngredientResponse,
    IngredientStandardsUpdateRequest,
    IngredientUpdateRequest,
    ProductCreateRequest,
    ProductResponse,
    ProductUpdateRequest,
    VariantResponse,
    VariantUpdateRequest,
)
from app.modules.catalog.service import CatalogService

router = APIRouter(prefix="/api/v1/catalog", tags=["catalog"])

ManagerUser = Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))]


def get_catalog_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CatalogService:
    return CatalogService(session)


CatalogServiceDep = Annotated[CatalogService, Depends(get_catalog_service)]


@router.get("", response_model=CatalogResponse, status_code=status.HTTP_200_OK)
async def get_catalog(
    _actor: Annotated[CurrentUserDTO, Depends(get_current_user)],
    service: CatalogServiceDep,
) -> CatalogResponse:
    return await service.get_catalog()


@router.post("/products", response_model=ProductResponse, status_code=status.HTTP_201_CREATED)
async def create_product(
    payload: ProductCreateRequest,
    actor: ManagerUser,
    service: CatalogServiceDep,
) -> ProductResponse:
    return await service.create_product(actor, payload)


@router.patch(
    "/products/{product_id}",
    response_model=ProductResponse,
    status_code=status.HTTP_200_OK,
)
async def update_product(
    product_id: UUID,
    payload: ProductUpdateRequest,
    actor: ManagerUser,
    service: CatalogServiceDep,
) -> ProductResponse:
    return await service.update_product(actor, product_id, payload)


@router.patch(
    "/variants/{variant_id}",
    response_model=VariantResponse,
    status_code=status.HTTP_200_OK,
)
async def update_variant(
    variant_id: UUID,
    payload: VariantUpdateRequest,
    actor: ManagerUser,
    service: CatalogServiceDep,
) -> VariantResponse:
    return await service.update_variant(actor, variant_id, payload)


@router.get(
    "/ingredients",
    response_model=list[IngredientResponse],
    status_code=status.HTTP_200_OK,
)
async def list_ingredients(
    _actor: ManagerUser,
    service: CatalogServiceDep,
) -> list[IngredientResponse]:
    return await service.list_ingredients()


@router.post(
    "/ingredients",
    response_model=IngredientResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_ingredient(
    payload: IngredientCreateRequest,
    actor: ManagerUser,
    service: CatalogServiceDep,
) -> IngredientResponse:
    return await service.create_ingredient(actor, payload)


@router.patch(
    "/ingredients/{ingredient_id}",
    response_model=IngredientResponse,
    status_code=status.HTTP_200_OK,
)
async def update_ingredient(
    ingredient_id: UUID,
    payload: IngredientUpdateRequest,
    actor: ManagerUser,
    service: CatalogServiceDep,
) -> IngredientResponse:
    return await service.update_ingredient(actor, ingredient_id, payload)


@router.put(
    "/ingredients/{ingredient_id}/standards",
    response_model=IngredientResponse,
    status_code=status.HTTP_200_OK,
)
async def replace_ingredient_standards(
    ingredient_id: UUID,
    payload: IngredientStandardsUpdateRequest,
    actor: ManagerUser,
    service: CatalogServiceDep,
) -> IngredientResponse:
    return await service.replace_ingredient_standards(actor, ingredient_id, payload)
