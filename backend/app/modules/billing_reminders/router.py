from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.auth.dependencies import require_roles
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.billing_reminders.schemas import (
    InvoiceReminderCreateRequest,
    InvoiceReminderResponse,
    InvoiceReminderStatus,
    InvoiceReminderUpdateRequest,
)
from app.modules.billing_reminders.service import BillingReminderService

router = APIRouter(prefix="/api/v1/billing-reminders", tags=["billing-reminders"])

CashOperatorUser = Annotated[
    CurrentUserDTO,
    Depends(require_roles("OWNER", "ADMIN", "CASHIER")),
]


def get_billing_reminder_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> BillingReminderService:
    return BillingReminderService(session)


BillingReminderServiceDep = Annotated[
    BillingReminderService,
    Depends(get_billing_reminder_service),
]


@router.get(
    "",
    response_model=list[InvoiceReminderResponse],
    status_code=status.HTTP_200_OK,
)
async def list_billing_reminders(
    _actor: CashOperatorUser,
    service: BillingReminderServiceDep,
    reminder_status: Annotated[InvoiceReminderStatus | None, Query(alias="status")] = None,
    business_date: Annotated[date | None, Query()] = None,
) -> list[InvoiceReminderResponse]:
    return await service.list_reminders(status=reminder_status, business_date=business_date)


@router.post(
    "",
    response_model=InvoiceReminderResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_billing_reminder(
    payload: InvoiceReminderCreateRequest,
    actor: CashOperatorUser,
    service: BillingReminderServiceDep,
) -> InvoiceReminderResponse:
    return await service.create_reminder(payload, actor)


@router.patch(
    "/{reminder_id}",
    response_model=InvoiceReminderResponse,
    status_code=status.HTTP_200_OK,
)
async def update_billing_reminder(
    reminder_id: UUID,
    payload: InvoiceReminderUpdateRequest,
    actor: CashOperatorUser,
    service: BillingReminderServiceDep,
) -> InvoiceReminderResponse:
    return await service.update_reminder(reminder_id, payload, actor)
