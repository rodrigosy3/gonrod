from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.audit.schemas import AuditLogListResponse
from app.modules.audit.service import AuditService
from app.modules.auth.dependencies import require_roles
from app.modules.auth.schemas import CurrentUserDTO

router = APIRouter(prefix="/api/v1", tags=["audit"])


def get_audit_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuditService:
    return AuditService(session)


@router.get(
    "/audit-logs",
    response_model=AuditLogListResponse,
    status_code=status.HTTP_200_OK,
)
async def list_audit_logs(
    _actor: Annotated[CurrentUserDTO, Depends(require_roles("OWNER", "ADMIN"))],
    audit_service: Annotated[AuditService, Depends(get_audit_service)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    action: Annotated[str | None, Query(max_length=80)] = None,
) -> AuditLogListResponse:
    return await audit_service.list_logs(limit=limit, offset=offset, action=action)
