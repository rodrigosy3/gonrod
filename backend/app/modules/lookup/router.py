from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.lookup.schemas import DocumentLookupResult
from app.modules.lookup.service import LookupService

router = APIRouter(prefix="/api/v1/lookup", tags=["lookup"])


def get_lookup_service(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> LookupService:
    return LookupService(session)


@router.get(
    "/document/{document_type}/{document_number}",
    response_model=DocumentLookupResult,
    status_code=status.HTTP_200_OK,
)
async def lookup_document(
    document_type: str,
    document_number: str,
    _actor: Annotated[CurrentUserDTO, Depends(get_current_user)],
    lookup_service: Annotated[LookupService, Depends(get_lookup_service)],
) -> DocumentLookupResult:
    return await lookup_service.resolve_document(document_type, document_number, commit=True)
