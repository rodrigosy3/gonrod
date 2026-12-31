from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.auth.dependencies import require_roles
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.cash.schemas import (
    DailyCashSummaryResponse,
    ExpenseCreateRequest,
    ExpenseResponse,
    PaymentVoidRequest,
)
from app.modules.cash.service import CashService
from app.modules.orders.schemas import OrderPaymentResponse

router = APIRouter(prefix="/api/v1/cash", tags=["cash"])

CashOperatorUser = Annotated[
    CurrentUserDTO,
    Depends(require_roles("OWNER", "ADMIN", "CASHIER")),
]


def get_cash_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CashService:
    return CashService(session)


CashServiceDep = Annotated[CashService, Depends(get_cash_service)]


@router.get(
    "/daily-summary",
    response_model=DailyCashSummaryResponse,
    status_code=status.HTTP_200_OK,
)
async def get_daily_cash_summary(
    _actor: CashOperatorUser,
    service: CashServiceDep,
    business_date: Annotated[date | None, Query()] = None,
) -> DailyCashSummaryResponse:
    return await service.get_daily_summary(target_date=business_date)


@router.post(
    "/payments/{payment_id}/verify-yape",
    response_model=OrderPaymentResponse,
    status_code=status.HTTP_200_OK,
)
async def verify_or_reclassify_yape_payment(
    payment_id: UUID,
    actor: CashOperatorUser,
    service: CashServiceDep,
) -> OrderPaymentResponse:
    return await service.verify_or_reclassify_yape(payment_id, actor)


@router.post(
    "/payments/{payment_id}/void",
    response_model=OrderPaymentResponse,
    status_code=status.HTTP_200_OK,
)
async def void_payment(
    payment_id: UUID,
    actor: CashOperatorUser,
    service: CashServiceDep,
    payload: Annotated[PaymentVoidRequest | None, Body()] = None,
) -> OrderPaymentResponse:
    return await service.void_payment(payment_id, payload, actor)


@router.get(
    "/expenses",
    response_model=list[ExpenseResponse],
    status_code=status.HTTP_200_OK,
)
async def list_expenses(
    _actor: CashOperatorUser,
    service: CashServiceDep,
    business_date: Annotated[date | None, Query()] = None,
) -> list[ExpenseResponse]:
    return await service.list_expenses(business_date=business_date)


@router.post(
    "/expenses",
    response_model=ExpenseResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_expense(
    payload: ExpenseCreateRequest,
    actor: CashOperatorUser,
    service: CashServiceDep,
) -> ExpenseResponse:
    return await service.register_expense(payload, actor)
