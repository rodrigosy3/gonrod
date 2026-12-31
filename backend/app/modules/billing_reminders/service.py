import logging
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, ValidationAppError
from app.core.time_utils import compute_business_date, utc_now
from app.modules.audit.schemas import AuditSourceChannel
from app.modules.audit.service import AuditService
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.billing_reminders.repository import BillingReminderRepository
from app.modules.billing_reminders.schemas import (
    InvoiceReminderCreateRequest,
    InvoiceReminderResponse,
    InvoiceReminderUpdateRequest,
)
from app.modules.catalog.schemas import TWO_PLACES
from app.modules.lookup.service import LookupService
from app.modules.store.repository import StoreRepository

logger = logging.getLogger(__name__)


class BillingReminderService:
    """Business rules for scheduling and resolving SUNAT boleta/factura reminders."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        clock: Callable[[], datetime] = utc_now,
        lookup_service: LookupService | None = None,
    ) -> None:
        self._session = session
        self._repo = BillingReminderRepository(session)
        self._store_repo = StoreRepository(session)
        self._audit = AuditService(session)
        self._clock = clock
        self._lookup = lookup_service or LookupService(session, clock=clock)

    @staticmethod
    def _resolve_lookup_type(document_type: str, doc_number: str) -> str:
        is_digits = doc_number.isascii() and doc_number.isdigit()
        if document_type == "FACTURA":
            if not (is_digits and len(doc_number) == 11):
                raise ValidationAppError("FACTURA exige un RUC numérico de 11 dígitos.")
            return "RUC"
        if is_digits and len(doc_number) == 8:
            return "DNI"
        if is_digits and len(doc_number) == 11:
            return "RUC"
        raise ValidationAppError(
            "BOLETA exige un DNI numérico de 8 dígitos o RUC numérico de 11 dígitos."
        )

    async def list_reminders(
        self,
        *,
        status: str | None = None,
        business_date: date | None = None,
    ) -> list[InvoiceReminderResponse]:
        rows = await self._repo.list_reminders(status=status, business_date=business_date)
        return [InvoiceReminderResponse.model_validate(row) for row in rows]

    async def create_reminder(
        self,
        payload: InvoiceReminderCreateRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> InvoiceReminderResponse:
        lookup_type = self._resolve_lookup_type(
            payload.document_type,
            payload.customer_document_number,
        )
        if payload.order_id is not None:
            order = await self._repo.get_order(payload.order_id)
            if order is None:
                raise NotFoundError("El pedido asociado al recordatorio no existe.")

        customer_name = payload.customer_name
        if not customer_name:
            lookup_res = await self._lookup.resolve_document(
                lookup_type,
                payload.customer_document_number,
                commit=False,
            )
            customer_name = (
                lookup_res.display_name
                if lookup_res.display_name
                else f"CLIENTE {payload.customer_document_number}"
            )
        customer_name = customer_name[:255]

        settings = await self._store_repo.ensure_default_settings()
        now = self._clock()
        bdate = compute_business_date(
            now,
            timezone=settings.timezone,
            cutoff=settings.business_day_cutoff_time,
        )

        try:
            reminder = await self._repo.add_reminder(
                order_id=payload.order_id,
                business_date=bdate,
                document_type=payload.document_type,
                customer_document_number=payload.customer_document_number,
                customer_name=customer_name,
                amount=Decimal(payload.amount).quantize(TWO_PLACES),
                notes=payload.notes,
                status="PENDING",
                created_by=actor.id,
                resolved_by=None,
                resolved_at=None,
                created_at=now,
            )
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel=source_channel,
                action="INVOICE_REMINDER_CREATED",
                entity_type="invoice_reminder",
                entity_id=reminder.id,
                details={
                    "document_type": reminder.document_type,
                    "customer_document_number": reminder.customer_document_number,
                    "customer_name": reminder.customer_name,
                    "amount": f"{reminder.amount:.2f}",
                    "order_id": str(reminder.order_id) if reminder.order_id else None,
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to create invoice reminder.")
            raise

        return InvoiceReminderResponse.model_validate(reminder)

    async def update_reminder(
        self,
        reminder_id: UUID,
        payload: InvoiceReminderUpdateRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> InvoiceReminderResponse:
        reminder = await self._repo.get_reminder(reminder_id, for_update=True)
        if reminder is None:
            await self._session.rollback()
            raise NotFoundError("El recordatorio de comprobante no existe.")

        if payload.status is not None and reminder.status != "PENDING":
            await self._session.rollback()
            raise ConflictError("Solo se puede resolver un recordatorio en estado PENDING.")

        if "customer_name" in payload.model_fields_set and payload.customer_name is None:
            await self._session.rollback()
            raise ValidationAppError("El nombre del cliente no puede ser vacío.")

        now = self._clock()
        try:
            previous_status = reminder.status
            if payload.status is not None:
                reminder.status = payload.status
                reminder.resolved_by = actor.id
                reminder.resolved_at = now
            if "customer_name" in payload.model_fields_set and payload.customer_name is not None:
                reminder.customer_name = payload.customer_name[:255]
            if "notes" in payload.model_fields_set:
                reminder.notes = payload.notes
            await self._session.flush()

            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel=source_channel,
                action="INVOICE_REMINDER_UPDATED",
                entity_type="invoice_reminder",
                entity_id=reminder.id,
                details={
                    "previous_status": previous_status,
                    "new_status": reminder.status,
                    "customer_document_number": reminder.customer_document_number,
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to update invoice reminder.")
            raise

        return InvoiceReminderResponse.model_validate(reminder)
