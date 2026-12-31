from collections.abc import Sequence
from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cash.models import Expense, Payment
from app.modules.catalog.models import Product, ProductVariant
from app.modules.orders.models import Order, OrderItem
from app.modules.store.models import StoreSession


class CashRepository:
    """Data access layer for payments, expenses and daily cash reconciliation queries."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_session_for_daily_cash(self, business_date: date) -> StoreSession | None:
        """Return open session on target_date, or latest closed session on target_date."""
        open_stmt = (
            select(StoreSession)
            .where(
                StoreSession.business_date == business_date,
                StoreSession.closed_at.is_(None),
            )
            .limit(1)
        )
        open_session = (await self._session.execute(open_stmt)).scalar_one_or_none()
        if open_session is not None:
            return open_session

        latest_stmt = (
            select(StoreSession)
            .where(StoreSession.business_date == business_date)
            .order_by(StoreSession.opened_at.desc())
            .limit(1)
        )
        return (await self._session.execute(latest_stmt)).scalar_one_or_none()

    async def list_active_payments_by_business_date(
        self,
        business_date: date,
    ) -> list[tuple[Payment, Order]]:
        """Return ACTIVE payments collected on payments.business_date paired with their orders."""
        stmt = (
            select(Payment, Order)
            .join(Order, Payment.order_id == Order.id)
            .where(
                Payment.business_date == business_date,
                Payment.status == "ACTIVE",
                Order.order_type != "INTERNAL_CONSUMPTION",
            )
            .order_by(Payment.created_at.asc())
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], row[1]) for row in rows]

    async def list_orders_by_business_date(self, business_date: date) -> list[Order]:
        """Return orders whose operational orders.business_date matches target_date."""
        stmt = (
            select(Order)
            .where(Order.business_date == business_date)
            .order_by(Order.order_number.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_order_items_with_catalog(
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
            .order_by(OrderItem.id.asc())
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], row[1], row[2]) for row in rows]

    async def list_order_items_for_orders(self, order_ids: Sequence[UUID]) -> list[OrderItem]:
        if not order_ids:
            return []
        stmt = (
            select(OrderItem)
            .where(OrderItem.order_id.in_(order_ids))
            .order_by(OrderItem.id.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_active_payments_for_orders(
        self,
        order_ids: Sequence[UUID],
        *,
        for_update: bool = False,
    ) -> list[Payment]:
        if not order_ids:
            return []
        stmt = select(Payment).where(
            Payment.order_id.in_(order_ids),
            Payment.status == "ACTIVE",
        )
        if for_update:
            stmt = stmt.with_for_update()
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_payment(
        self,
        payment_id: UUID,
        *,
        for_update: bool = False,
    ) -> Payment | None:
        stmt = select(Payment).where(Payment.id == payment_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_order(
        self,
        order_id: UUID,
        *,
        for_update: bool = False,
    ) -> Order | None:
        stmt = select(Order).where(Order.id == order_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_expenses(self, business_date: date | None = None) -> list[Expense]:
        stmt = select(Expense)
        if business_date is not None:
            stmt = stmt.where(Expense.business_date == business_date)
        stmt = stmt.order_by(Expense.created_at.desc())
        return list((await self._session.execute(stmt)).scalars().all())

    async def add_expense(self, *, created_at: datetime, **values: object) -> Expense:
        expense = Expense(id=uuid4(), created_at=created_at, **values)
        self._session.add(expense)
        await self._session.flush()
        return expense
