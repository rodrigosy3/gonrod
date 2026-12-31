from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.auth.dependencies import get_current_user, require_roles
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.orders.schemas import (
    OperationalStatus,
    OrderCancelRequest,
    OrderCreateRequest,
    OrderDetailResponse,
    OrderOperationalStatusUpdateRequest,
    OrderSummaryResponse,
    PaymentCreateInput,
    PaymentStatus,
    ResellableDiscardRequest,
    ResellableDiscardResponse,
    ResellableItemResponse,
    ResellableStatus,
)
from app.modules.orders.service import OrderService

router = APIRouter(prefix="/api/v1/orders", tags=["orders"])
resellables_router = APIRouter(prefix="/api/v1/resellables", tags=["resellables"])

StaffUser = Annotated[
    CurrentUserDTO,
    Depends(require_roles("OWNER", "ADMIN", "CASHIER", "WAITER")),
]
CashOperatorUser = Annotated[
    CurrentUserDTO,
    Depends(require_roles("OWNER", "ADMIN", "CASHIER")),
]
AuthenticatedUser = Annotated[CurrentUserDTO, Depends(get_current_user)]


def get_order_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> OrderService:
    return OrderService(session)


OrderServiceDep = Annotated[OrderService, Depends(get_order_service)]


@router.post(
    "",
    response_model=OrderDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_order(
    payload: OrderCreateRequest,
    response: Response,
    actor: StaffUser,
    service: OrderServiceDep,
) -> OrderDetailResponse:
    detail, created = await service.create_order(payload, actor)
    if not created:
        response.status_code = status.HTTP_200_OK
    return detail


@router.get(
    "",
    response_model=list[OrderSummaryResponse],
    status_code=status.HTTP_200_OK,
)
async def list_orders(
    _actor: AuthenticatedUser,
    service: OrderServiceDep,
    business_date: Annotated[date | None, Query()] = None,
    order_number: Annotated[int | None, Query(gt=0)] = None,
    operational_status: Annotated[OperationalStatus | None, Query()] = None,
    payment_status: Annotated[PaymentStatus | None, Query()] = None,
    is_printed: Annotated[bool | None, Query()] = None,
) -> list[OrderSummaryResponse]:
    return await service.list_orders(
        business_date=business_date,
        order_number=order_number,
        operational_status=operational_status,
        payment_status=payment_status,
        is_printed=is_printed,
    )


@router.get(
    "/{order_id}",
    response_model=OrderDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def get_order(
    order_id: UUID,
    _actor: AuthenticatedUser,
    service: OrderServiceDep,
) -> OrderDetailResponse:
    return await service.get_order(order_id)


@router.patch(
    "/{order_id}/operational-status",
    response_model=OrderDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def update_operational_status(
    order_id: UUID,
    payload: OrderOperationalStatusUpdateRequest,
    actor: AuthenticatedUser,
    service: OrderServiceDep,
) -> OrderDetailResponse:
    return await service.update_operational_status(order_id, payload, actor)


@router.patch(
    "/{order_id}/mark-printed",
    response_model=OrderDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def mark_order_printed(
    order_id: UUID,
    actor: AuthenticatedUser,
    service: OrderServiceDep,
) -> OrderDetailResponse:
    return await service.mark_printed(order_id, actor)


@router.post(
    "/{order_id}/payments",
    response_model=OrderDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_order_payment(
    order_id: UUID,
    payload: PaymentCreateInput,
    actor: CashOperatorUser,
    service: OrderServiceDep,
) -> OrderDetailResponse:
    return await service.add_order_payment(order_id, payload, actor)


@router.post(
    "/{order_id}/cancel",
    response_model=OrderDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def cancel_order(
    order_id: UUID,
    payload: OrderCancelRequest,
    actor: CashOperatorUser,
    service: OrderServiceDep,
) -> OrderDetailResponse:
    return await service.cancel_order(order_id, payload, actor)


@resellables_router.get(
    "",
    response_model=list[ResellableItemResponse],
    status_code=status.HTTP_200_OK,
)
async def list_resellable_items(
    _actor: AuthenticatedUser,
    service: OrderServiceDep,
    resellable_status: Annotated[ResellableStatus | None, Query(alias="status")] = None,
) -> list[ResellableItemResponse]:
    return await service.list_resellables(status=resellable_status)


@resellables_router.post(
    "/{resellable_id}/discard",
    response_model=ResellableDiscardResponse,
    status_code=status.HTTP_200_OK,
)
async def discard_resellable_item(
    resellable_id: UUID,
    payload: ResellableDiscardRequest,
    actor: CashOperatorUser,
    service: OrderServiceDep,
) -> ResellableDiscardResponse:
    return await service.discard_resellable(resellable_id, payload, actor)
