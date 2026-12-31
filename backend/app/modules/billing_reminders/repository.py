from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.billing_reminders.models import InvoiceReminder
from app.modules.orders.models import Order


class BillingReminderRepository:
    """Data access layer for SUNAT boleta/factura reminders."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_reminders(
        self,
        *,
        status: str | None = None,
        business_date: date | None = None,
    ) -> list[InvoiceReminder]:
        stmt = select(InvoiceReminder)
        if status is not None:
            stmt = stmt.where(InvoiceReminder.status == status)
        if business_date is not None:
            stmt = stmt.where(InvoiceReminder.business_date == business_date)
        stmt = stmt.order_by(InvoiceReminder.created_at.desc())
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_reminder(
        self,
        reminder_id: UUID,
        *,
        for_update: bool = False,
    ) -> InvoiceReminder | None:
        stmt = select(InvoiceReminder).where(InvoiceReminder.id == reminder_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_order(self, order_id: UUID) -> Order | None:
        stmt = select(Order).where(Order.id == order_id)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def add_reminder(self, *, created_at: datetime, **values: object) -> InvoiceReminder:
        reminder = InvoiceReminder(id=uuid4(), created_at=created_at, **values)
        self._session.add(reminder)
        await self._session.flush()
        return reminder
