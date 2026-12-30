from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import utc_now
from app.modules.audit.models import AuditLog


class AuditRepository:
    """Append-only persistence layer for audit_logs (update and delete are prohibited)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        actor_user_id: UUID | None,
        actor_username: str,
        actor_role: str,
        source_channel: str,
        action: str,
        entity_type: str,
        entity_id: str,
        details: dict[str, Any],
    ) -> AuditLog:
        entry = AuditLog(
            id=uuid4(),
            actor_user_id=actor_user_id,
            actor_username=actor_username,
            actor_role=actor_role,
            source_channel=source_channel,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=details,
            created_at=utc_now(),
        )
        self._session.add(entry)
        await self._session.flush()
        return entry

    async def list_logs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        action: str | None = None,
    ) -> tuple[list[AuditLog], int]:
        filters = []
        if action:
            filters.append(AuditLog.action == action)

        count_stmt = select(func.count()).select_from(AuditLog)
        if filters:
            count_stmt = count_stmt.where(*filters)
        total_result = await self._session.execute(count_stmt)
        total = int(total_result.scalar_one())

        stmt = (
            select(AuditLog)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        if filters:
            stmt = stmt.where(*filters)
        rows = await self._session.execute(stmt)
        return list(rows.scalars().all()), total
