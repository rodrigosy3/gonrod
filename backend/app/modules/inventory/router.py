from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.auth.dependencies import get_current_user, require_roles
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.inventory.schemas import (
    BoxMovementCreateRequest,
    BoxMovementResponse,
    DoughBatchCreateRequest,
    DoughBatchDiscardRequest,
    DoughBatchDiscardResponse,
    DoughBatchExtendRequest,
    DoughBatchResponse,
    IngredientMoldsRequest,
    IngredientMovementResponse,
    IngredientReconcileRequest,
    InventorySummaryResponse,
    WasteLogCreateRequest,
    WasteLogResponse,
)
from app.modules.inventory.service import InventoryService

router = APIRouter(prefix="/api/v1/inventory", tags=["inventory"])

OperatorUser = Annotated[
    CurrentUserDTO,
    Depends(require_roles("OWNER", "ADMIN", "CASHIER")),
]
ManagerUser = Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))]


def get_inventory_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> InventoryService:
    return InventoryService(session)


InventoryServiceDep = Annotated[InventoryService, Depends(get_inventory_service)]


@router.get("/summary", response_model=InventorySummaryResponse, status_code=status.HTTP_200_OK)
async def get_inventory_summary(
    _actor: Annotated[CurrentUserDTO, Depends(get_current_user)],
    service: InventoryServiceDep,
) -> InventorySummaryResponse:
    return await service.get_summary()


@router.post(
    "/dough-batches",
    response_model=DoughBatchResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_dough_batch(
    payload: DoughBatchCreateRequest,
    actor: OperatorUser,
    service: InventoryServiceDep,
) -> DoughBatchResponse:
    return await service.register_dough_batch(payload, actor)


@router.post(
    "/dough-batches/{batch_id}/extend",
    response_model=DoughBatchResponse,
    status_code=status.HTTP_200_OK,
)
async def extend_dough_batch(
    batch_id: UUID,
    payload: DoughBatchExtendRequest,
    actor: ManagerUser,
    service: InventoryServiceDep,
) -> DoughBatchResponse:
    return await service.extend_dough_batch(batch_id, payload, actor)


@router.post(
    "/dough-batches/{batch_id}/discard",
    response_model=DoughBatchDiscardResponse,
    status_code=status.HTTP_200_OK,
)
async def discard_dough_batch(
    batch_id: UUID,
    payload: DoughBatchDiscardRequest,
    actor: OperatorUser,
    service: InventoryServiceDep,
) -> DoughBatchDiscardResponse:
    return await service.discard_dough_batch(batch_id, payload, actor)


@router.post(
    "/boxes/movements",
    response_model=BoxMovementResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_box_movement(
    payload: BoxMovementCreateRequest,
    actor: OperatorUser,
    service: InventoryServiceDep,
) -> BoxMovementResponse:
    return await service.register_box_movement(payload, actor)


@router.post(
    "/ingredients/{ingredient_id}/molds",
    response_model=IngredientMovementResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_ingredient_molds(
    ingredient_id: UUID,
    payload: IngredientMoldsRequest,
    actor: OperatorUser,
    service: InventoryServiceDep,
) -> IngredientMovementResponse:
    return await service.register_ingredient_molds(ingredient_id, payload, actor)


@router.post(
    "/ingredients/{ingredient_id}/reconcile",
    response_model=IngredientMovementResponse,
    status_code=status.HTTP_200_OK,
)
async def reconcile_ingredient_stock(
    ingredient_id: UUID,
    payload: IngredientReconcileRequest,
    actor: ManagerUser,
    service: InventoryServiceDep,
) -> IngredientMovementResponse:
    return await service.reconcile_ingredient_stock(ingredient_id, payload, actor)


@router.get(
    "/waste-logs",
    response_model=list[WasteLogResponse],
    status_code=status.HTTP_200_OK,
)
async def list_waste_logs(
    _actor: OperatorUser,
    service: InventoryServiceDep,
    business_date: Annotated[date | None, Query()] = None,
) -> list[WasteLogResponse]:
    return await service.list_waste_logs(business_date)


@router.post(
    "/waste-logs",
    response_model=WasteLogResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_waste_log(
    payload: WasteLogCreateRequest,
    actor: OperatorUser,
    service: InventoryServiceDep,
) -> WasteLogResponse:
    return await service.create_waste_log(payload, actor)
