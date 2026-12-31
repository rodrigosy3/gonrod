from collections.abc import Sequence
from datetime import date, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import delete, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import McpPendingAction
from app.modules.billing_reminders.models import InvoiceReminder
from app.modules.cash.models import Expense, Payment
from app.modules.catalog.models import Ingredient, Product, ProductVariant
from app.modules.inventory.models import BoxStock, DoughBatch, DoughStock, WasteLog
from app.modules.orders.models import Order, OrderItem, ResellableItem
from app.modules.reporting.models import ReportDelivery
from app.modules.store.models import StorePause, StoreSession

MAX_DELIVERY_RETRIES = 3
RETRY_BACKOFF_MINUTES = 5


class ReportingRepository:
    """Data access layer for deterministic reports, scheduler state, and delivery ledger."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # --- Delivery ledger (idempotent claim & status updates) ---

    async def claim_delivery(
        self,
        *,
        delivery_type: str,
        business_date: date,
        slot_key: str,
        now: datetime,
    ) -> ReportDelivery | None:
        """Atomically claim a delivery slot; returns None if already SENT/PENDING or in backoff."""
        insert_stmt = (
            pg_insert(ReportDelivery)
            .values(
                id=uuid4(),
                delivery_type=delivery_type,
                business_date=business_date,
                slot_key=slot_key,
                status="PENDING",
                retry_count=0,
                created_at=now,
            )
            .on_conflict_do_nothing(
                index_elements=["delivery_type", "business_date", "slot_key"]
            )
            .returning(ReportDelivery)
        )
        result = await self._session.execute(insert_stmt)
        inserted = result.scalar_one_or_none()
        if inserted is not None:
            return inserted

        select_stmt = (
            select(ReportDelivery)
            .where(
                ReportDelivery.delivery_type == delivery_type,
                ReportDelivery.business_date == business_date,
                ReportDelivery.slot_key == slot_key,
            )
            .with_for_update()
        )
        existing = (await self._session.execute(select_stmt)).scalar_one_or_none()
        if existing is None or existing.status != "FAILED":
            return None

        if existing.retry_count >= MAX_DELIVERY_RETRIES:
            return None

        required_wait = timedelta(minutes=RETRY_BACKOFF_MINUTES * (existing.retry_count + 1))
        if now - existing.created_at < required_wait:
            return None

        existing.status = "PENDING"
        existing.retry_count += 1
        existing.error_detail = None
        await self._session.flush()
        return existing

    async def mark_delivery_sent(
        self,
        delivery_id: UUID,
        *,
        telegram_message_id: str | None,
        sent_at: datetime,
    ) -> ReportDelivery:
        stmt = select(ReportDelivery).where(ReportDelivery.id == delivery_id).with_for_update()
        delivery = (await self._session.execute(stmt)).scalar_one()
        delivery.status = "SENT"
        delivery.telegram_message_id = telegram_message_id
        delivery.error_detail = None
        delivery.sent_at = sent_at
        await self._session.flush()
        return delivery

    async def mark_delivery_failed(
        self,
        delivery_id: UUID,
        *,
        error_detail: str,
    ) -> ReportDelivery:
        stmt = select(ReportDelivery).where(ReportDelivery.id == delivery_id).with_for_update()
        delivery = (await self._session.execute(stmt)).scalar_one()
        delivery.status = "FAILED"
        delivery.error_detail = error_detail
        await self._session.flush()
        return delivery

    # --- Ephemeral maintenance ---

    async def purge_expired_mcp_pending_actions(self, *, older_than: datetime) -> int:
        stmt = delete(McpPendingAction).where(McpPendingAction.expires_at < older_than)
        result = await self._session.execute(stmt)
        return int(result.rowcount or 0)

    # --- Activity & Store session queries ---

    async def get_latest_session_for_business_date(
        self,
        business_date: date,
    ) -> StoreSession | None:
        stmt = (
            select(StoreSession)
            .where(StoreSession.business_date == business_date)
            .order_by(StoreSession.opened_at.desc())
            .limit(1)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def has_activity_on_business_date(self, business_date: date) -> bool:
        for model in (StoreSession, Order, Payment, Expense):
            stmt = select(model.id).where(model.business_date == business_date).limit(1)
            if (await self._session.execute(stmt)).scalar_one_or_none() is not None:
                return True
        return False

    async def has_activity_in_date_range(self, start_date: date, end_date: date) -> bool:
        for model in (Order, Expense):
            stmt = (
                select(model.id)
                .where(model.business_date >= start_date, model.business_date <= end_date)
                .limit(1)
            )
            if (await self._session.execute(stmt)).scalar_one_or_none() is not None:
                return True
        return False

    async def list_store_sessions_in_range(
        self,
        start_date: date,
        end_date: date,
    ) -> list[StoreSession]:
        stmt = (
            select(StoreSession)
            .where(
                StoreSession.business_date >= start_date,
                StoreSession.business_date <= end_date,
            )
            .order_by(StoreSession.opened_at.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_store_pauses_overlapping_range(
        self,
        start_dt: datetime,
        end_dt: datetime,
    ) -> list[StorePause]:
        stmt = (
            select(StorePause)
            .where(
                StorePause.started_at <= end_dt,
                or_(StorePause.ended_at.is_(None), StorePause.ended_at >= start_dt),
            )
            .order_by(StorePause.started_at.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_latest_ended_pause(self) -> StorePause | None:
        stmt = (
            select(StorePause)
            .where(StorePause.ended_at.is_not(None))
            .order_by(StorePause.ended_at.desc())
            .limit(1)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    # --- Financial & operational queries ---

    async def list_active_payments_in_range(
        self,
        start_date: date,
        end_date: date,
    ) -> list[tuple[Payment, Order]]:
        stmt = (
            select(Payment, Order)
            .join(Order, Payment.order_id == Order.id)
            .where(
                Payment.business_date >= start_date,
                Payment.business_date <= end_date,
                Payment.status == "ACTIVE",
            )
            .order_by(Payment.created_at.asc())
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], row[1]) for row in rows]

    async def list_expenses_in_range(
        self,
        start_date: date,
        end_date: date,
    ) -> list[Expense]:
        stmt = (
            select(Expense)
            .where(
                Expense.business_date >= start_date,
                Expense.business_date <= end_date,
            )
            .order_by(Expense.created_at.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_orders_in_range(
        self,
        start_date: date,
        end_date: date,
    ) -> list[Order]:
        stmt = (
            select(Order)
            .where(
                Order.business_date >= start_date,
                Order.business_date <= end_date,
            )
            .order_by(Order.business_date.asc(), Order.order_number.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_order_items_for_orders(
        self,
        order_ids: Sequence[UUID],
    ) -> list[OrderItem]:
        if not order_ids:
            return []
        stmt = select(OrderItem).where(OrderItem.order_id.in_(order_ids))
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_order_items_with_catalog_for_orders(
        self,
        order_ids: Sequence[UUID],
    ) -> list[tuple[OrderItem, ProductVariant, Product]]:
        if not order_ids:
            return []
        stmt = (
            select(OrderItem, ProductVariant, Product)
            .join(ProductVariant, OrderItem.product_variant_id == ProductVariant.id)
            .join(Product, ProductVariant.product_id == Product.id)
            .where(OrderItem.order_id.in_(order_ids))
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], row[1], row[2]) for row in rows]

    async def get_product_names_by_variant_ids(
        self,
        variant_ids: Sequence[UUID],
    ) -> dict[UUID, str]:
        if not variant_ids:
            return {}
        stmt = (
            select(ProductVariant.id, Product.name)
            .join(Product, ProductVariant.product_id == Product.id)
            .where(ProductVariant.id.in_(variant_ids))
        )
        rows = (await self._session.execute(stmt)).all()
        return {row[0]: row[1] for row in rows}

    async def list_active_payments_for_orders(
        self,
        order_ids: Sequence[UUID],
    ) -> list[Payment]:
        if not order_ids:
            return []
        stmt = select(Payment).where(
            Payment.order_id.in_(order_ids),
            Payment.status == "ACTIVE",
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_available_resellables(self) -> list[ResellableItem]:
        stmt = (
            select(ResellableItem)
            .where(ResellableItem.status == "AVAILABLE")
            .order_by(ResellableItem.created_at.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_resellables_in_range(
        self,
        start_date: date,
        end_date: date,
    ) -> list[ResellableItem]:
        stmt = (
            select(ResellableItem)
            .where(
                ResellableItem.business_date >= start_date,
                ResellableItem.business_date <= end_date,
            )
            .order_by(ResellableItem.created_at.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_pending_invoice_reminders(self) -> list[InvoiceReminder]:
        stmt = (
            select(InvoiceReminder)
            .where(InvoiceReminder.status == "PENDING")
            .order_by(InvoiceReminder.business_date.asc(), InvoiceReminder.created_at.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_waste_logs_in_range(
        self,
        start_date: date,
        end_date: date,
    ) -> list[WasteLog]:
        stmt = (
            select(WasteLog)
            .where(
                WasteLog.business_date >= start_date,
                WasteLog.business_date <= end_date,
            )
            .order_by(WasteLog.created_at.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    # --- Inventory snapshot queries ---

    async def list_dough_stocks(self) -> list[DoughStock]:
        stmt = select(DoughStock).order_by(DoughStock.slices_count.asc())
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_active_dough_batches(self) -> list[DoughBatch]:
        stmt = (
            select(DoughBatch)
            .where(DoughBatch.status == "ACTIVE", DoughBatch.remaining_qty > 0)
            .order_by(DoughBatch.expires_at.asc(), DoughBatch.produced_date.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_box_stocks(self) -> list[BoxStock]:
        stmt = select(BoxStock).order_by(BoxStock.size_code.asc())
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_tracked_ingredients(self) -> list[Ingredient]:
        stmt = (
            select(Ingredient)
            .where(Ingredient.tracks_stock.is_(True), Ingredient.is_active.is_(True))
            .order_by(Ingredient.name.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())
