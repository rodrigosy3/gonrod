from datetime import date
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.auth.dependencies import require_roles
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.reporting.schemas import (
    DailyReportDTO,
    MonthlyReportDTO,
    SendDailyTelegramRequest,
    TelegramDeliveryResponse,
)
from app.modules.reporting.service import ReportingService

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


def get_reporting_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ReportingService:
    return ReportingService(session)


@router.get(
    "/daily",
    response_model=DailyReportDTO,
    status_code=status.HTTP_200_OK,
)
async def get_daily_report(
    _current_user: Annotated[
        CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN", "CASHIER"))
    ],
    service: Annotated[ReportingService, Depends(get_reporting_service)],
    business_date: Annotated[date | None, Query()] = None,
) -> DailyReportDTO:
    return await service.get_daily_report(target_date=business_date)


@router.get(
    "/monthly",
    response_model=MonthlyReportDTO,
    status_code=status.HTTP_200_OK,
)
async def get_monthly_report(
    _current_user: Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))],
    service: Annotated[ReportingService, Depends(get_reporting_service)],
    year: Annotated[int, Query(ge=2020, le=2100)],
    month: Annotated[int, Query(ge=1, le=12)],
) -> MonthlyReportDTO:
    return await service.get_monthly_report(year=year, month=month)


@router.post(
    "/telegram/send-daily",
    response_model=TelegramDeliveryResponse,
    status_code=status.HTTP_200_OK,
)
async def send_daily_telegram_report(
    current_user: Annotated[CurrentUserDTO, Depends(require_roles("OWNER"))],
    service: Annotated[ReportingService, Depends(get_reporting_service)],
    payload: Annotated[SendDailyTelegramRequest | None, Body()] = None,
) -> TelegramDeliveryResponse:
    target_date = payload.business_date if payload is not None else None
    return await service.send_manual_daily_telegram(
        target_date=target_date,
        actor=current_user,
    )
