from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.auth.dependencies import get_current_user, require_roles
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.store.schemas import (
    BusinessSettingsResponse,
    BusinessSettingsUpdateRequest,
    CloseStoreSessionRequest,
    OpenStoreSessionRequest,
    ReportScheduleItemResponse,
    ReportSchedulesUpdateRequest,
    StartStorePauseRequest,
    StorePauseResponse,
    StoreSessionResponse,
    StoreStatusResponse,
)
from app.modules.store.service import StoreService

router = APIRouter(prefix="/api/v1/store", tags=["store"])


def get_store_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> StoreService:
    return StoreService(session)


@router.get("/status", response_model=StoreStatusResponse, status_code=status.HTTP_200_OK)
async def get_store_status(
    _actor: Annotated[CurrentUserDTO, Depends(get_current_user)],
    store_service: Annotated[StoreService, Depends(get_store_service)],
) -> StoreStatusResponse:
    return await store_service.get_status()


@router.post(
    "/sessions/open",
    response_model=StoreSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def open_store_session(
    actor: Annotated[
        CurrentUserDTO,
        Depends(require_roles("OWNER", "ADMIN", "CASHIER")),
    ],
    store_service: Annotated[StoreService, Depends(get_store_service)],
    payload: OpenStoreSessionRequest | None = None,
) -> StoreSessionResponse:
    effective_payload = payload or OpenStoreSessionRequest()
    return await store_service.open_session(actor, effective_payload)


@router.post(
    "/sessions/close",
    response_model=StoreSessionResponse,
    status_code=status.HTTP_200_OK,
)
async def close_store_session(
    actor: Annotated[
        CurrentUserDTO,
        Depends(require_roles("OWNER", "ADMIN", "CASHIER")),
    ],
    store_service: Annotated[StoreService, Depends(get_store_service)],
    payload: CloseStoreSessionRequest | None = None,
) -> StoreSessionResponse:
    effective_payload = payload or CloseStoreSessionRequest()
    return await store_service.close_session(actor, effective_payload)


@router.post(
    "/pauses/start",
    response_model=StorePauseResponse,
    status_code=status.HTTP_201_CREATED,
)
async def start_store_pause(
    actor: Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))],
    store_service: Annotated[StoreService, Depends(get_store_service)],
    payload: StartStorePauseRequest | None = None,
) -> StorePauseResponse:
    effective_payload = payload or StartStorePauseRequest()
    return await store_service.start_pause(actor, effective_payload)


@router.post(
    "/pauses/resume",
    response_model=StorePauseResponse,
    status_code=status.HTTP_200_OK,
)
async def resume_store_pause(
    actor: Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))],
    store_service: Annotated[StoreService, Depends(get_store_service)],
) -> StorePauseResponse:
    return await store_service.resume_pause(actor)


@router.get(
    "/settings",
    response_model=BusinessSettingsResponse,
    status_code=status.HTTP_200_OK,
)
async def get_store_settings(
    _actor: Annotated[CurrentUserDTO, Depends(get_current_user)],
    store_service: Annotated[StoreService, Depends(get_store_service)],
) -> BusinessSettingsResponse:
    return await store_service.get_settings()


@router.put(
    "/settings",
    response_model=BusinessSettingsResponse,
    status_code=status.HTTP_200_OK,
)
async def update_store_settings(
    payload: BusinessSettingsUpdateRequest,
    actor: Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))],
    store_service: Annotated[StoreService, Depends(get_store_service)],
) -> BusinessSettingsResponse:
    return await store_service.update_settings(actor, payload)


@router.get(
    "/report-schedules",
    response_model=list[ReportScheduleItemResponse],
    status_code=status.HTTP_200_OK,
)
async def get_report_schedules(
    _actor: Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))],
    store_service: Annotated[StoreService, Depends(get_store_service)],
) -> list[ReportScheduleItemResponse]:
    return await store_service.list_report_schedules()


@router.put(
    "/report-schedules",
    response_model=list[ReportScheduleItemResponse],
    status_code=status.HTTP_200_OK,
)
async def update_report_schedules(
    payload: ReportSchedulesUpdateRequest,
    actor: Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))],
    store_service: Annotated[StoreService, Depends(get_store_service)],
) -> list[ReportScheduleItemResponse]:
    return await store_service.update_report_schedules(actor, payload)
