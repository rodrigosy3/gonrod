from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.repository import AuditRepository
from app.modules.audit.schemas import (
    AuditLogItemResponse,
    AuditLogListResponse,
    AuditSourceChannel,
)

FORBIDDEN_AUDIT_KEYS = {
    "password",
    "password_hash",
    "plain_token",
    "token_hash",
    "refresh_token",
    "access_token",
    "ticket",
    "authorization",
}


def _scrub_details(details: dict[str, Any] | None) -> dict[str, Any]:
    if not details:
        return {}
    cleaned: dict[str, Any] = {}
    for key, value in details.items():
        if key.lower() in FORBIDDEN_AUDIT_KEYS:
            continue
        if isinstance(value, dict):
            cleaned[key] = _scrub_details(value)
        else:
            cleaned[key] = value
    return cleaned


class AuditService:
    """Transactional service for recording and reading immutable audit logs."""

    def __init__(self, session: AsyncSession) -> None:
        self._repo = AuditRepository(session)

    async def record(
        self,
        *,
        actor_user_id: UUID | None,
        actor_username: str,
        actor_role: str,
        source_channel: AuditSourceChannel,
        action: str,
        entity_type: str,
        entity_id: str | UUID,
        details: dict[str, Any] | None = None,
    ) -> AuditLogItemResponse:
        sanitized = _scrub_details(details)
        entry = await self._repo.create(
            actor_user_id=actor_user_id if source_channel != "SYSTEM" else None,
            actor_username=actor_username,
            actor_role=actor_role,
            source_channel=source_channel,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id),
            details=sanitized,
        )
        return AuditLogItemResponse.model_validate(entry)

    async def list_logs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        action: str | None = None,
    ) -> AuditLogListResponse:
        items, total = await self._repo.list_logs(limit=limit, offset=offset, action=action)
        return AuditLogListResponse(
            items=[AuditLogItemResponse.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        )
