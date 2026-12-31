from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cash.models import Payment
from app.modules.orders.models import Order, OrderItem, OrderItemIngredient, ResellableItem


class OrderRepository:
    """Data access layer for orders, order_items, order_item_ingredients and resellable_items."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def acquire_next_order_number(self, business_date: date) -> int:
        """Acquire a transaction-scoped lock per business_date and return sequential 1..N."""
        await self._session.execute(
            select(func.pg_advisory_xact_lock(business_date.toordinal()))
        )
        stmt = select(func.coalesce(func.max(Order.order_number), 0) + 1).where(
            Order.business_date == business_date
        )
        result = await self._session.execute(stmt)
        return int(result.scalar_one())

    async def get_order_by_client_operation_id(
        self,
        client_operation_id: UUID,
    ) -> Order | None:
        stmt = select(Order).where(Order.client_operation_id == client_operation_id)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_order(self, order_id: UUID, *, for_update: bool = False) -> Order | None:
        stmt = select(Order).where(Order.id == order_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_orders(
        self,
        *,
        business_date: date | None = None,
        order_number: int | None = None,
        operational_status: str | None = None,
        payment_status: str | None = None,
        is_printed: bool | None = None,
    ) -> list[Order]:
        stmt = select(Order)
        if business_date is not None:
            stmt = stmt.where(Order.business_date == business_date)
        if order_number is not None:
            stmt = stmt.where(Order.order_number == order_number)
        if operational_status is not None:
            stmt = stmt.where(Order.operational_status == operational_status)
        if payment_status is not None:
            stmt = stmt.where(Order.payment_status == payment_status)
        if is_printed is not None:
            stmt = stmt.where(Order.is_printed == is_printed)
        stmt = stmt.order_by(Order.business_date.desc(), Order.order_number.desc())
        return list((await self._session.execute(stmt)).scalars().all())

    async def add_order(self, *, created_at: datetime, **values: object) -> Order:
        order = Order(id=uuid4(), created_at=created_at, **values)
        self._session.add(order)
        await self._session.flush()
        return order

    async def add_order_item(self, **values: object) -> OrderItem:
        item = OrderItem(id=uuid4(), **values)
        self._session.add(item)
        await self._session.flush()
        return item

    async def add_order_item_ingredient(self, **values: object) -> OrderItemIngredient:
        item_ing = OrderItemIngredient(id=uuid4(), **values)
        self._session.add(item_ing)
        await self._session.flush()
        return item_ing

    async def list_order_items(self, order_ids: Sequence[UUID]) -> list[OrderItem]:
        if not order_ids:
            return []
        stmt = (
            select(OrderItem)
            .where(OrderItem.order_id.in_(order_ids))
            .order_by(OrderItem.id.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_order_items_by_ids(self, item_ids: Sequence[UUID]) -> list[OrderItem]:
        if not item_ids:
            return []
        stmt = select(OrderItem).where(OrderItem.id.in_(item_ids))
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_order_item_ingredients(
        self,
        order_item_ids: Sequence[UUID],
    ) -> list[OrderItemIngredient]:
        if not order_item_ids:
            return []
        stmt = (
            select(OrderItemIngredient)
            .where(OrderItemIngredient.order_item_id.in_(order_item_ids))
            .order_by(OrderItemIngredient.id.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    # Payments associated with orders
    async def add_payment(self, *, created_at: datetime, **values: object) -> Payment:
        payment = Payment(id=uuid4(), created_at=created_at, **values)
        self._session.add(payment)
        await self._session.flush()
        return payment

    async def list_payments_for_orders(
        self,
        order_ids: Sequence[UUID],
        *,
        for_update: bool = False,
    ) -> list[Payment]:
        if not order_ids:
            return []
        stmt = (
            select(Payment)
            .where(Payment.order_id.in_(order_ids))
            .order_by(Payment.created_at.asc())
        )
        if for_update:
            stmt = stmt.with_for_update()
        return list((await self._session.execute(stmt)).scalars().all())

    # Resellable pool
    async def get_resellable(
        self,
        resellable_id: UUID,
        *,
        for_update: bool = False,
    ) -> ResellableItem | None:
        stmt = select(ResellableItem).where(ResellableItem.id == resellable_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_resellables(self, status: str | None = None) -> list[ResellableItem]:
        stmt = select(ResellableItem)
        if status is not None:
            stmt = stmt.where(ResellableItem.status == status)
        stmt = stmt.order_by(text("created_at ASC"))
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_resellables_by_resold_items(
        self,
        order_item_ids: Sequence[UUID],
        *,
        for_update: bool = False,
    ) -> list[ResellableItem]:
        if not order_item_ids:
            return []
        stmt = select(ResellableItem).where(
            ResellableItem.resold_order_item_id.in_(order_item_ids)
        )
        if for_update:
            stmt = stmt.with_for_update()
        return list((await self._session.execute(stmt)).scalars().all())

    async def add_resellable(
        self,
        *,
        created_at: datetime,
        suggested_price: Decimal,
        **values: object,
    ) -> ResellableItem:
        resellable = ResellableItem(
            id=uuid4(),
            created_at=created_at,
            suggested_price=suggested_price,
            **values,
        )
        self._session.add(resellable)
        await self._session.flush()
        return resellable
