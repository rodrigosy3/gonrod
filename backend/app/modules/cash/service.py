import logging
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.core.time_utils import compute_business_date, utc_now
from app.modules.audit.schemas import AuditSourceChannel
from app.modules.audit.service import AuditService
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.cash.repository import CashRepository
from app.modules.cash.schemas import (
    DailyCashSummaryResponse,
    DailyVolumeMetricsDTO,
    ExpenseCreateRequest,
    ExpenseResponse,
    PaymentVoidRequest,
    PendingYapePaymentItem,
    ReclassifiableCashPaymentItem,
    UnpaidOrderSummaryItem,
)
from app.modules.catalog.schemas import TWO_PLACES
from app.modules.orders.schemas import OrderPaymentResponse
from app.modules.orders.service import PIZZA_CATEGORIES, compute_order_payment_status
from app.modules.store.models import BusinessSettings
from app.modules.store.repository import StoreRepository
from app.realtime.ws_manager import WebSocketManager, ws_manager

logger = logging.getLogger(__name__)

ZERO = Decimal("0.00")


class CashService:
    """Accounting rules for daily cash reconciliation, Yape verification and expenses."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        websocket_manager: WebSocketManager = ws_manager,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._session = session
        self._repo = CashRepository(session)
        self._store_repo = StoreRepository(session)
        self._audit = AuditService(session)
        self._ws_manager = websocket_manager
        self._clock = clock

    def _current_business_date(self, settings: BusinessSettings) -> date:
        return compute_business_date(
            self._clock(),
            timezone=settings.timezone,
            cutoff=settings.business_day_cutoff_time,
        )

    async def get_daily_summary(
        self,
        target_date: date | None = None,
    ) -> DailyCashSummaryResponse:
        """Compute daily cash by payments.business_date and volume by orders.business_date."""
        settings = await self._store_repo.ensure_default_settings()
        bdate = target_date or self._current_business_date(settings)

        store_session = await self._repo.get_session_for_daily_cash(bdate)
        has_session_opened = store_session is not None
        opening_cash_amount = (
            Decimal(store_session.opening_cash_amount).quantize(TWO_PLACES)
            if store_session is not None
            else ZERO
        )
        default_opening_cash = Decimal(settings.default_opening_cash).quantize(TWO_PLACES)

        active_payment_rows = await self._repo.list_active_payments_by_business_date(bdate)
        expenses = await self._repo.list_expenses(business_date=bdate)
        orders_of_day = await self._repo.list_orders_by_business_date(bdate)

        # 1. Monetary totals strictly by payments.business_date == bdate AND status == 'ACTIVE'
        cash_sales = ZERO
        yape_sales_verified = ZERO
        yape_sales_pending = ZERO
        bank_transfer_sales = ZERO
        card_sales = ZERO
        yape_change_out = ZERO

        payment_order_ids: list[UUID] = []
        for payment, order in active_payment_rows:
            if order.order_type == "INTERNAL_CONSUMPTION":
                continue
            amount = Decimal(payment.amount).quantize(TWO_PLACES)
            change_yape = Decimal(payment.change_via_yape).quantize(TWO_PLACES)
            if payment.payment_method == "CASH":
                cash_sales += amount
                yape_change_out += change_yape
                if change_yape == ZERO:
                    payment_order_ids.append(order.id)
            elif payment.payment_method == "YAPE":
                if payment.verification_status == "VERIFIED":
                    yape_sales_verified += amount
                else:
                    yape_sales_pending += amount
                    payment_order_ids.append(order.id)
            elif payment.payment_method == "BANK_TRANSFER":
                bank_transfer_sales += amount
            elif payment.payment_method == "CARD":
                card_sales += amount

        yape_sales_total = (yape_sales_verified + yape_sales_pending).quantize(TWO_PLACES)
        total_net_sales = (
            cash_sales + yape_sales_total + bank_transfer_sales + card_sales
        ).quantize(TWO_PLACES)

        cash_expenses = ZERO
        yape_expenses = ZERO
        other_expenses = ZERO
        for expense in expenses:
            exp_amount = Decimal(expense.amount).quantize(TWO_PLACES)
            if expense.payment_method == "CASH":
                cash_expenses += exp_amount
            elif expense.payment_method == "YAPE":
                yape_expenses += exp_amount
            else:
                other_expenses += exp_amount

        total_expenses = (cash_expenses + yape_expenses + other_expenses).quantize(TWO_PLACES)
        expected_physical_cash = (
            opening_cash_amount + cash_sales + yape_change_out - cash_expenses
        ).quantize(TWO_PLACES)
        expected_net_yape = (
            (yape_sales_verified + yape_sales_pending) - yape_change_out - yape_expenses
        ).quantize(TWO_PLACES)

        # Item labels for pending Yape and reclassifiable CASH payments
        items_by_order_label: dict[UUID, list[str]] = defaultdict(list)
        if payment_order_ids:
            unique_payment_orders = list(dict.fromkeys(payment_order_ids))
            for oi in await self._repo.list_order_items_for_orders(unique_payment_orders):
                items_by_order_label[oi.order_id].append(f"{oi.quantity}x {oi.item_name_snapshot}")

        pending_yape_payments: list[PendingYapePaymentItem] = []
        reclassifiable_cash_payments: list[ReclassifiableCashPaymentItem] = []
        for payment, order in active_payment_rows:
            if order.order_type == "INTERNAL_CONSUMPTION":
                continue
            if payment.payment_method == "YAPE" and payment.verification_status == "PENDING":
                pending_yape_payments.append(
                    PendingYapePaymentItem(
                        payment_id=payment.id,
                        order_id=order.id,
                        order_number=order.order_number,
                        created_at=payment.created_at,
                        amount=Decimal(payment.amount).quantize(TWO_PLACES),
                        items=items_by_order_label.get(order.id, []),
                    )
                )
            elif (
                payment.payment_method == "CASH"
                and Decimal(payment.change_via_yape) == ZERO
            ):
                reclassifiable_cash_payments.append(
                    ReclassifiableCashPaymentItem(
                        payment_id=payment.id,
                        order_id=order.id,
                        order_number=order.order_number,
                        created_at=payment.created_at,
                        amount=Decimal(payment.amount).quantize(TWO_PLACES),
                        items=items_by_order_label.get(order.id, []),
                    )
                )

        # 2. Operational volume & unpaid orders strictly by orders.business_date == bdate
        non_cancelled_orders = [
            o for o in orders_of_day if o.operational_status != "CANCELLED"
        ]
        order_map = {o.id: o for o in non_cancelled_orders}
        catalog_items = await self._repo.list_order_items_with_catalog(list(order_map.keys()))

        pizzas_by_size: dict[str, int] = {"PERSONAL": 0, "MEDIUM": 0, "FAMILIAR": 0}
        pizzas_sold_count = 0
        internal_pizzas_count = 0

        for oi, variant, product in catalog_items:
            if product.category not in PIZZA_CATEGORIES:
                continue
            parent_order = order_map[oi.order_id]
            if parent_order.order_type == "INTERNAL_CONSUMPTION":
                internal_pizzas_count += oi.quantity
            else:
                pizzas_sold_count += oi.quantity
                if variant.size_code in pizzas_by_size:
                    pizzas_by_size[variant.size_code] += oi.quantity

        commercial_orders_count = sum(
            1 for o in non_cancelled_orders if o.order_type != "INTERNAL_CONSUMPTION"
        )
        internal_orders_count = sum(
            1 for o in non_cancelled_orders if o.order_type == "INTERNAL_CONSUMPTION"
        )

        unpaid_candidates = [
            o
            for o in non_cancelled_orders
            if o.order_type != "INTERNAL_CONSUMPTION"
            and o.payment_status in {"PENDING", "PARTIAL"}
        ]
        paid_by_unpaid_order: dict[UUID, Decimal] = defaultdict(lambda: ZERO)
        if unpaid_candidates:
            for p in await self._repo.list_active_payments_for_orders(
                [o.id for o in unpaid_candidates]
            ):
                paid_by_unpaid_order[p.order_id] += Decimal(p.amount)

        unpaid_orders = [
            UnpaidOrderSummaryItem(
                order_id=o.id,
                order_number=o.order_number,
                order_type=o.order_type,  # type: ignore[arg-type]
                operational_status=o.operational_status,  # type: ignore[arg-type]
                payment_status=o.payment_status,  # type: ignore[arg-type]
                customer_name=o.customer_name,
                total_amount=Decimal(o.total_amount).quantize(TWO_PLACES),
                amount_paid=paid_by_unpaid_order[o.id].quantize(TWO_PLACES),
                balance_due=max(
                    ZERO,
                    Decimal(o.total_amount) - paid_by_unpaid_order[o.id],
                ).quantize(TWO_PLACES),
                created_at=o.created_at,
            )
            for o in unpaid_candidates
        ]

        return DailyCashSummaryResponse(
            business_date=bdate,
            has_session_opened=has_session_opened,
            opening_cash_amount=opening_cash_amount,
            default_opening_cash=default_opening_cash,
            cash_sales=cash_sales,
            yape_sales_verified=yape_sales_verified,
            yape_sales_pending=yape_sales_pending,
            yape_sales_total=yape_sales_total,
            bank_transfer_sales=bank_transfer_sales,
            card_sales=card_sales,
            total_net_sales=total_net_sales,
            yape_change_out=yape_change_out,
            cash_expenses=cash_expenses,
            yape_expenses=yape_expenses,
            other_expenses=other_expenses,
            total_expenses=total_expenses,
            expected_physical_cash=expected_physical_cash,
            expected_net_yape=expected_net_yape,
            volume_metrics=DailyVolumeMetricsDTO(
                commercial_orders_count=commercial_orders_count,
                pizzas_sold_count=pizzas_sold_count,
                pizzas_by_size=pizzas_by_size,
                internal_consumption_orders_count=internal_orders_count,
                internal_consumption_pizzas_count=internal_pizzas_count,
            ),
            pending_yape_payments=pending_yape_payments,
            reclassifiable_cash_payments=reclassifiable_cash_payments,
            unpaid_orders=unpaid_orders,
        )

    async def verify_or_reclassify_yape(
        self,
        payment_id: UUID,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> OrderPaymentResponse:
        payment = await self._repo.get_payment(payment_id, for_update=True)
        if payment is None:
            await self._session.rollback()
            raise NotFoundError("El pago indicado no existe.")
        if payment.status != "ACTIVE":
            await self._session.rollback()
            raise ConflictError("No se puede verificar ni reclasificar un pago anulado.")

        order = await self._repo.get_order(payment.order_id, for_update=True)
        if order is None:
            await self._session.rollback()
            raise NotFoundError("El pedido asociado al pago no existe.")

        settings = await self._store_repo.ensure_default_settings()
        now = self._clock()

        if payment.payment_method == "YAPE":
            if payment.verification_status == "VERIFIED":
                await self._session.rollback()
                raise ConflictError("El pago Yape ya se encuentra verificado.")
            action = "PAYMENT_YAPE_VERIFIED"
            previous_method = "YAPE"
        elif payment.payment_method == "CASH" and Decimal(payment.change_via_yape) == ZERO:
            action = "PAYMENT_RECLASSIFIED"
            previous_method = "CASH"
        else:
            await self._session.rollback()
            raise ConflictError(
                "Solo se pueden verificar pagos YAPE pendientes o reclasificar pagos CASH "
                "sin vuelto por Yape."
            )

        try:
            if action == "PAYMENT_RECLASSIFIED":
                payment.payment_method = "YAPE"
                payment.reclassified_from_method = "CASH"
                payment.cash_received = None
            payment.verification_status = "VERIFIED"
            payment.verified_by = actor.id
            payment.verified_at = now
            await self._session.flush()

            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel=source_channel,
                action=action,
                entity_type="payment",
                entity_id=payment.id,
                details={
                    "order_id": str(order.id),
                    "order_number": order.order_number,
                    "business_date": payment.business_date.isoformat(),
                    "amount": f"{payment.amount:.2f}",
                    "previous_method": previous_method,
                    "new_method": payment.payment_method,
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to verify or reclassify Yape payment.")
            raise

        await self._ws_manager.broadcast_event(
            event="cash.updated",
            business_date=payment.business_date,
            timezone=settings.timezone,
            data={"scope": "payment_verify", "id": str(payment.id)},
        )
        await self._ws_manager.broadcast_event(
            event="order.updated",
            business_date=order.business_date,
            timezone=settings.timezone,
            data={
                "order_id": str(order.id),
                "order_number": order.order_number,
                "operational_status": order.operational_status,
                "payment_status": order.payment_status,
                "is_printed": order.is_printed,
            },
        )
        return OrderPaymentResponse.model_validate(payment)

    async def void_payment(
        self,
        payment_id: UUID,
        payload: PaymentVoidRequest | None,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> OrderPaymentResponse:
        payment = await self._repo.get_payment(payment_id, for_update=True)
        if payment is None:
            await self._session.rollback()
            raise NotFoundError("El pago indicado no existe.")
        if payment.status == "VOIDED":
            await self._session.rollback()
            raise ConflictError("El pago ya se encuentra anulado.")

        order = await self._repo.get_order(payment.order_id, for_update=True)
        if order is None:
            await self._session.rollback()
            raise NotFoundError("El pedido asociado al pago no existe.")

        settings = await self._store_repo.ensure_default_settings()
        reason = payload.reason if payload is not None else None

        try:
            payment.status = "VOIDED"
            await self._session.flush()

            remaining_active = await self._repo.list_active_payments_for_orders(
                [order.id],
                for_update=True,
            )
            remaining_paid = sum(
                (Decimal(p.amount) for p in remaining_active if p.id != payment.id),
                ZERO,
            )
            order.payment_status = compute_order_payment_status(
                order_type=order.order_type,
                total_amount=Decimal(order.total_amount),
                active_paid_amount=remaining_paid,
            )
            await self._session.flush()

            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel=source_channel,
                action="PAYMENT_VOIDED",
                entity_type="payment",
                entity_id=payment.id,
                details={
                    "order_id": str(order.id),
                    "order_number": order.order_number,
                    "business_date": payment.business_date.isoformat(),
                    "amount": f"{payment.amount:.2f}",
                    "payment_method": payment.payment_method,
                    "reason": reason,
                    "new_order_payment_status": order.payment_status,
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to void payment.")
            raise

        await self._ws_manager.broadcast_event(
            event="cash.updated",
            business_date=payment.business_date,
            timezone=settings.timezone,
            data={"scope": "payment_void", "id": str(payment.id)},
        )
        await self._ws_manager.broadcast_event(
            event="order.updated",
            business_date=order.business_date,
            timezone=settings.timezone,
            data={
                "order_id": str(order.id),
                "order_number": order.order_number,
                "operational_status": order.operational_status,
                "payment_status": order.payment_status,
                "is_printed": order.is_printed,
            },
        )
        return OrderPaymentResponse.model_validate(payment)

    async def list_expenses(self, business_date: date | None = None) -> list[ExpenseResponse]:
        rows = await self._repo.list_expenses(business_date=business_date)
        return [ExpenseResponse.model_validate(row) for row in rows]

    async def register_expense(
        self,
        payload: ExpenseCreateRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> ExpenseResponse:
        settings = await self._store_repo.ensure_default_settings()
        now = self._clock()
        bdate = compute_business_date(
            now,
            timezone=settings.timezone,
            cutoff=settings.business_day_cutoff_time,
        )

        try:
            expense = await self._repo.add_expense(
                business_date=bdate,
                category=payload.category,
                description=payload.description,
                amount=Decimal(payload.amount).quantize(TWO_PLACES),
                payment_method=payload.payment_method,
                source_channel=source_channel,
                created_by=actor.id,
                created_at=now,
            )
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel=source_channel,
                action="EXPENSE_REGISTERED",
                entity_type="expense",
                entity_id=expense.id,
                details={
                    "business_date": bdate.isoformat(),
                    "category": expense.category,
                    "description": expense.description,
                    "amount": f"{expense.amount:.2f}",
                    "payment_method": expense.payment_method,
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to register expense.")
            raise

        await self._ws_manager.broadcast_event(
            event="cash.updated",
            business_date=bdate,
            timezone=settings.timezone,
            data={"scope": "expense", "id": str(expense.id)},
        )
        return ExpenseResponse.model_validate(expense)
