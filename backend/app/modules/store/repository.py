from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import utc_now
from app.modules.store.models import (
    BusinessSettings,
    ReportSchedule,
    StorePause,
    StoreSession,
)


class StoreRepository:
    """Data access layer for business_settings, report_schedules, store_sessions, store_pauses."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_settings(self, *, for_update: bool = False) -> BusinessSettings | None:
        stmt = select(BusinessSettings).where(BusinessSettings.id == 1)
        if for_update:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def ensure_default_settings(self) -> BusinessSettings:
        existing = await self.get_settings()
        if existing is not None:
            return existing
        created = BusinessSettings(id=1, updated_at=utc_now())
        self._session.add(created)
        await self._session.flush()
        return created

    async def get_active_session(self, *, for_update: bool = False) -> StoreSession | None:
        stmt = select(StoreSession).where(StoreSession.closed_at.is_(None))
        if for_update:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_first_session_for_business_date(
        self,
        business_date: date,
    ) -> StoreSession | None:
        stmt = (
            select(StoreSession)
            .where(StoreSession.business_date == business_date)
            .order_by(StoreSession.opened_at.asc())
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_session(
        self,
        *,
        business_date: date,
        opening_cash_amount: Decimal,
        opened_by: UUID,
        notes: str | None,
    ) -> StoreSession:
        store_session = StoreSession(
            id=uuid4(),
            business_date=business_date,
            opening_cash_amount=opening_cash_amount,
            opened_at=utc_now(),
            opened_by=opened_by,
            closed_at=None,
            closed_by=None,
            close_type=None,
            notes=notes,
        )
        self._session.add(store_session)
        await self._session.flush()
        return store_session

    async def get_active_pause(self, *, for_update: bool = False) -> StorePause | None:
        stmt = select(StorePause).where(StorePause.ended_at.is_(None))
        if for_update:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_pause(
        self,
        *,
        started_by: UUID,
        reason: str | None,
    ) -> StorePause:
        pause = StorePause(
            id=uuid4(),
            started_at=utc_now(),
            ended_at=None,
            reason=reason,
            started_by=started_by,
            ended_by=None,
        )
        self._session.add(pause)
        await self._session.flush()
        return pause

    async def list_report_schedules(self) -> list[ReportSchedule]:
        stmt = select(ReportSchedule).order_by(ReportSchedule.slot_code.asc())
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_report_schedule_by_slot(
        self,
        slot_code: str,
        *,
        for_update: bool = False,
    ) -> ReportSchedule | None:
        stmt = select(ReportSchedule).where(ReportSchedule.slot_code == slot_code)
        if for_update:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()
