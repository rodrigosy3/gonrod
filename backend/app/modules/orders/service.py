import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationAppError,
)
from app.core.time_utils import compute_business_date, utc_now
from app.modules.audit.schemas import AuditSourceChannel
from app.modules.audit.service import AuditService
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.cash.models import Payment
from app.modules.catalog.models import Ingredient, Product, ProductVariant
from app.modules.catalog.repository import CatalogRepository
from app.modules.catalog.schemas import EXTRA_CHEESE_PRICE, TWO_PLACES
from app.modules.inventory.repository import InventoryRepository
from app.modules.inventory.service import InventoryService
from app.modules.lookup.service import LookupService
from app.modules.orders.models import Order, OrderItem, OrderItemIngredient, ResellableItem
from app.modules.orders.repository import OrderRepository
from app.modules.orders.schemas import (
    OrderCancelRequest,
    OrderCreateRequest,
    OrderDetailResponse,
    OrderItemCreateInput,
    OrderItemIngredientResponse,
    OrderItemResponse,
    OrderOperationalStatusUpdateRequest,
    OrderPaymentResponse,
    OrderSummaryResponse,
    OrderWarningCode,
    PaymentCreateInput,
    PaymentStatus,
    ResellableDiscardRequest,
    ResellableDiscardResponse,
    ResellableItemResponse,
)
from app.modules.orders.ticket_builder import build_customer_ticket, build_kitchen_ticket
from app.modules.store.models import BusinessSettings
from app.modules.store.repository import StoreRepository
from app.realtime.ws_manager import WebSocketManager, ws_manager

logger = logging.getLogger(__name__)

SIZE_LABELS: dict[str, str] = {
    "PERSONAL": "Personal",
    "MEDIUM": "Mediana",
    "FAMILIAR": "Familiar",
}
PIZZA_CATEGORIES = frozenset({"PIZZA", "CUSTOM_PIZZA"})
ZERO = Decimal("0.00")


def compute_order_payment_status(
    *,
    order_type: str,
    total_amount: Decimal,
    active_paid_amount: Decimal,
) -> PaymentStatus:
    """Compute canonical payment_status from active payments vs order total."""
    if order_type == "INTERNAL_CONSUMPTION" or total_amount <= ZERO:
        return "PAID"
    if active_paid_amount <= ZERO:
        return "PENDING"
    if active_paid_amount < total_amount:
        return "PARTIAL"
    return "PAID"


@dataclass
class _ResolvedIngredientLine:
    ingredient: Ingredient
    selection_type: str
    half_side: str
    quantity: int
    unit_price_snapshot: Decimal


@dataclass
class _ResolvedOrderItem:
    input_item: OrderItemCreateInput
    variant1: ProductVariant
    product1: Product
    variant2: ProductVariant | None
    product2: Product | None
    resellable: ResellableItem | None
    is_pizza: bool
    item_name_snapshot: str
    unit_price_snapshot: Decimal
    extra_cheese_unit_price: Decimal
    deduct_box: bool
    box_movement_type: str | None
    line_total: Decimal
    ingredients: list[_ResolvedIngredientLine]


class OrderService:
    """Transactional business logic for orders, Half & Half, 58 mm tickets and resellable pool."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        websocket_manager: WebSocketManager = ws_manager,
        clock: Callable[[], datetime] = utc_now,
        lookup_service: LookupService | None = None,
        inventory_service: InventoryService | None = None,
    ) -> None:
        self._session = session
        self._repo = OrderRepository(session)
        self._catalog_repo = CatalogRepository(session)
        self._inventory_repo = InventoryRepository(session)
        self._store_repo = StoreRepository(session)
        self._audit = AuditService(session)
        self._ws_manager = websocket_manager
        self._clock = clock
        self._lookup = lookup_service or LookupService(session, clock=clock)
        self._inventory = inventory_service or InventoryService(
            session,
            websocket_manager=websocket_manager,
            clock=clock,
        )

    def _business_date(self, settings: BusinessSettings) -> date:
        return compute_business_date(
            self._clock(),
            timezone=settings.timezone,
            cutoff=settings.business_day_cutoff_time,
        )

    # Creation & idempotency
    async def create_order(
        self,
        payload: OrderCreateRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> tuple[OrderDetailResponse, bool]:
        """Create a new order or return existing order if client_operation_id already exists."""
        self._enforce_waiter_restrictions(payload, actor)
        is_internal = payload.order_type == "INTERNAL_CONSUMPTION"

        if is_internal and payload.initial_payments:
            raise ValidationAppError(
                "Los pedidos de consumo interno (INTERNAL_CONSUMPTION) no admiten pagos."
            )

        if payload.client_operation_id is not None:
            existing = await self._repo.get_order_by_client_operation_id(
                payload.client_operation_id
            )
            if existing is not None:
                detail = await self._build_order_detail(existing, warnings=[])
                return detail, False

        settings = await self._store_repo.ensure_default_settings()
        now = self._clock()
        bdate = compute_business_date(
            now,
            timezone=settings.timezone,
            cutoff=settings.business_day_cutoff_time,
        )
        customer_name = await self._resolve_customer_name(
            payload.customer_dni,
            payload.customer_name,
        )

        active_session = await self._store_repo.get_active_session()
        active_pause = await self._store_repo.get_active_pause()

        stock_touched = False
        resellable_touched = False
        payments_created = False

        try:
            resolved_items = await self._resolve_items(payload)
            raw_subtotal = sum((item.line_total for item in resolved_items), ZERO)
            subtotal_amount = ZERO if is_internal else raw_subtotal.quantize(TWO_PLACES)
            discount_amount = (
                ZERO if is_internal else Decimal(payload.discount_amount).quantize(TWO_PLACES)
            )
            if not is_internal and discount_amount > subtotal_amount:
                await self._session.rollback()
                raise ValidationAppError(
                    "El descuento global no puede superar el subtotal del pedido.",
                    details={
                        "subtotal_amount": f"{subtotal_amount:.2f}",
                        "discount_amount": f"{discount_amount:.2f}",
                    },
                )
            total_amount = (subtotal_amount - discount_amount).quantize(TWO_PLACES)

            initial_paid_sum = sum(
                (Decimal(p.amount).quantize(TWO_PLACES) for p in payload.initial_payments),
                ZERO,
            )
            if initial_paid_sum > total_amount:
                await self._session.rollback()
                raise ValidationAppError(
                    "La suma de pagos iniciales excede el total del pedido.",
                    details={
                        "total_amount": f"{total_amount:.2f}",
                        "initial_paid": f"{initial_paid_sum:.2f}",
                    },
                )

            payment_status = compute_order_payment_status(
                order_type=payload.order_type,
                total_amount=total_amount,
                active_paid_amount=initial_paid_sum,
            )
            order_number = await self._repo.acquire_next_order_number(bdate)
            order = await self._repo.add_order(
                order_number=order_number,
                client_operation_id=payload.client_operation_id,
                business_date=bdate,
                store_session_id=active_session.id if active_session is not None else None,
                order_type=payload.order_type,
                operational_status="PREPARING",
                payment_status=payment_status,
                customer_name=customer_name,
                customer_dni=payload.customer_dni,
                includes_garlic_bread=payload.includes_garlic_bread,
                customer_note=payload.customer_note,
                subtotal_amount=subtotal_amount,
                discount_amount=discount_amount,
                discount_reason=None if is_internal else payload.discount_reason,
                total_amount=total_amount,
                is_printed=False,
                source_channel=source_channel,
                created_by=actor.id,
                created_at=now,
            )

            dough_movement_type = "INTERNAL_USE" if is_internal else "SALE_FIFO"
            ingredient_movement_type = "INTERNAL_USE" if is_internal else "SALE_AUTO"

            for resolved in resolved_items:
                created_item = await self._repo.add_order_item(
                    order_id=order.id,
                    product_variant_id=resolved.variant1.id,
                    second_product_variant_id=(
                        resolved.variant2.id if resolved.variant2 is not None else None
                    ),
                    item_name_snapshot=resolved.item_name_snapshot,
                    unit_price_snapshot=resolved.unit_price_snapshot,
                    quantity=resolved.input_item.quantity,
                    extra_cheese_qty=resolved.input_item.extra_cheese_qty,
                    extra_cheese_unit_price=resolved.extra_cheese_unit_price,
                    deduct_box=resolved.deduct_box,
                    line_total=resolved.line_total,
                )

                for ing_line in resolved.ingredients:
                    await self._repo.add_order_item_ingredient(
                        order_item_id=created_item.id,
                        ingredient_id=ing_line.ingredient.id,
                        selection_type=ing_line.selection_type,
                        half_side=ing_line.half_side,
                        quantity=ing_line.quantity,
                        unit_price_snapshot=ing_line.unit_price_snapshot,
                    )

                extra_ing_ids: list[UUID] = []
                for ing_line in resolved.ingredients:
                    if ing_line.selection_type == "EXTRA_INGREDIENT":
                        extra_ing_ids.extend([ing_line.ingredient.id] * ing_line.quantity)

                if resolved.resellable is not None:
                    # Resale from pool: lock was acquired in _resolve_items; omit base dough/cheese
                    resolved.resellable.status = "SOLD"
                    resolved.resellable.resold_order_item_id = created_item.id
                    resolved.resellable.resolved_by = actor.id
                    resolved.resellable.resolved_at = now
                    resellable_touched = True
                    if resolved.input_item.extra_cheese_qty > 0 or extra_ing_ids:
                        consumed = await self._inventory.consume_tracked_ingredients_for_pizza(
                            resolved.variant1.size_code or "PERSONAL",
                            resolved.input_item.extra_cheese_qty,
                            extra_ing_ids,
                            order.id,
                            ingredient_movement_type,
                            actor,
                            pizza_qty=1,
                            include_base=False,
                        )
                        stock_touched = stock_touched or bool(consumed)
                elif resolved.is_pizza:
                    dough_stock_id = resolved.variant1.dough_stock_id
                    if dough_stock_id is None:
                        raise ValidationAppError("La variante de pizza no tiene masa asociada.")
                    await self._inventory.consume_dough_fifo(
                        dough_stock_id,
                        resolved.input_item.quantity,
                        order.id,
                        dough_movement_type,
                        actor,
                    )
                    await self._inventory.consume_tracked_ingredients_for_pizza(
                        resolved.variant1.size_code or "PERSONAL",
                        resolved.input_item.extra_cheese_qty,
                        extra_ing_ids,
                        order.id,
                        ingredient_movement_type,
                        actor,
                        pizza_qty=resolved.input_item.quantity,
                        include_base=True,
                    )
                    stock_touched = True

                if resolved.deduct_box and resolved.box_movement_type is not None:
                    if resolved.variant1.size_code is None:
                        raise ValidationAppError(
                            "El ítem con descuento de caja requiere size_code."
                        )
                    await self._inventory.consume_box_for_order(
                        resolved.variant1.size_code,
                        resolved.input_item.quantity,
                        order.id,
                        resolved.box_movement_type,
                        actor,
                    )
                    stock_touched = True

            for pay_in in payload.initial_payments:
                await self._create_payment_row(
                    order_id=order.id,
                    business_date=bdate,
                    payload=pay_in,
                    actor=actor,
                    now=now,
                )
                payments_created = True

            warnings: list[OrderWarningCode] = []
            if active_session is None:
                warnings.append("STORE_CLOSED")
            if active_pause is not None:
                warnings.append("STORE_PAUSED")
            if await self._inventory.has_any_negative_stock():
                warnings.append("NEGATIVE_STOCK")

            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel=source_channel,
                action="ORDER_CREATED",
                entity_type="order",
                entity_id=order.id,
                details={
                    "order_number": order.order_number,
                    "business_date": bdate.isoformat(),
                    "order_type": order.order_type,
                    "subtotal_amount": f"{subtotal_amount:.2f}",
                    "discount_amount": f"{discount_amount:.2f}",
                    "total_amount": f"{total_amount:.2f}",
                    "payment_status": order.payment_status,
                },
            )
            detail = await self._build_order_detail(order, warnings=warnings)
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            if payload.client_operation_id is not None:
                existing = await self._repo.get_order_by_client_operation_id(
                    payload.client_operation_id
                )
                if existing is not None:
                    detail = await self._build_order_detail(existing, warnings=[])
                    return detail, False
            logger.exception("Integrity error while creating order.")
            raise ConflictError("Conflicto de concurrencia al registrar el pedido.") from exc
        except (ValidationAppError, ForbiddenError, NotFoundError, ConflictError):
            await self._session.rollback()
            raise
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to create order.")
            raise

        await self._ws_manager.broadcast_event(
            event="order.created",
            business_date=bdate,
            timezone=settings.timezone,
            data={
                "order_id": str(detail.id),
                "order_number": detail.order_number,
                "order_type": detail.order_type,
                "operational_status": detail.operational_status,
                "payment_status": detail.payment_status,
            },
        )
        if stock_touched:
            await self._inventory.notify_stock_updated("order", detail.id, settings=settings)
        if payments_created:
            await self._ws_manager.broadcast_event(
                event="cash.updated",
                business_date=bdate,
                timezone=settings.timezone,
                data={"scope": "order_payment", "id": str(detail.id)},
            )
        if resellable_touched:
            await self._ws_manager.broadcast_event(
                event="resellable.updated",
                business_date=bdate,
                timezone=settings.timezone,
                data={"scope": "order_resale", "order_id": str(detail.id)},
            )

        return detail, True

    # Queries
    async def list_orders(
        self,
        *,
        business_date: date | None = None,
        order_number: int | None = None,
        operational_status: str | None = None,
        payment_status: str | None = None,
        is_printed: bool | None = None,
    ) -> list[OrderSummaryResponse]:
        orders = await self._repo.list_orders(
            business_date=business_date,
            order_number=order_number,
            operational_status=operational_status,
            payment_status=payment_status,
            is_printed=is_printed,
        )
        return await self._hydrate_order_summaries(orders)

    async def get_order(self, order_id: UUID) -> OrderDetailResponse:
        order = await self._repo.get_order(order_id)
        if order is None:
            raise NotFoundError("El pedido solicitado no existe.")
        return await self._build_order_detail(order, warnings=[])

    # Status, printing & subsequent payments
    async def update_operational_status(
        self,
        order_id: UUID,
        payload: OrderOperationalStatusUpdateRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> OrderDetailResponse:
        order = await self._repo.get_order(order_id, for_update=True)
        if order is None:
            await self._session.rollback()
            raise NotFoundError("El pedido solicitado no existe.")
        if order.operational_status == "CANCELLED":
            await self._session.rollback()
            raise ConflictError("No se puede cambiar el estado de un pedido anulado.")

        settings = await self._store_repo.ensure_default_settings()
        try:
            previous_status = order.operational_status
            order.operational_status = payload.operational_status
            await self._session.flush()
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel=source_channel,
                action="ORDER_STATUS_UPDATED",
                entity_type="order",
                entity_id=order.id,
                details={
                    "order_number": order.order_number,
                    "previous_status": previous_status,
                    "new_status": order.operational_status,
                },
            )
            detail = await self._build_order_detail(order, warnings=[])
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to update order operational status.")
            raise

        await self._emit_order_updated(detail, settings)
        return detail

    async def mark_printed(
        self,
        order_id: UUID,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> OrderDetailResponse:
        order = await self._repo.get_order(order_id, for_update=True)
        if order is None:
            await self._session.rollback()
            raise NotFoundError("El pedido solicitado no existe.")

        settings = await self._store_repo.ensure_default_settings()
        try:
            order.is_printed = True
            await self._session.flush()
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel=source_channel,
                action="ORDER_MARKED_PRINTED",
                entity_type="order",
                entity_id=order.id,
                details={"order_number": order.order_number},
            )
            detail = await self._build_order_detail(order, warnings=[])
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to mark order as printed.")
            raise

        await self._emit_order_updated(detail, settings)
        return detail

    async def add_order_payment(
        self,
        order_id: UUID,
        payload: PaymentCreateInput,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> OrderDetailResponse:
        """Collect payment on an active order using real collection business_date."""
        order = await self._repo.get_order(order_id, for_update=True)
        if order is None:
            await self._session.rollback()
            raise NotFoundError("El pedido solicitado no existe.")
        if order.operational_status == "CANCELLED":
            await self._session.rollback()
            raise ConflictError("No se puede registrar pagos sobre un pedido anulado.")
        if order.order_type == "INTERNAL_CONSUMPTION":
            await self._session.rollback()
            raise ConflictError("Los pedidos de consumo interno no admiten cobros.")

        settings = await self._store_repo.ensure_default_settings()
        now = self._clock()
        payment_bdate = compute_business_date(
            now,
            timezone=settings.timezone,
            cutoff=settings.business_day_cutoff_time,
        )

        existing_payments = await self._repo.list_payments_for_orders([order.id], for_update=True)
        active_paid = sum(
            (Decimal(p.amount) for p in existing_payments if p.status == "ACTIVE"),
            ZERO,
        )
        new_amount = Decimal(payload.amount).quantize(TWO_PLACES)
        if active_paid + new_amount > Decimal(order.total_amount):
            await self._session.rollback()
            raise ConflictError(
                "El monto del pago excede el saldo pendiente del pedido.",
                details={
                    "total_amount": f"{order.total_amount:.2f}",
                    "already_paid": f"{active_paid:.2f}",
                    "attempted_amount": f"{new_amount:.2f}",
                },
            )

        try:
            payment = await self._create_payment_row(
                order_id=order.id,
                business_date=payment_bdate,
                payload=payload,
                actor=actor,
                now=now,
            )
            order.payment_status = compute_order_payment_status(
                order_type=order.order_type,
                total_amount=Decimal(order.total_amount),
                active_paid_amount=active_paid + new_amount,
            )
            await self._session.flush()
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel=source_channel,
                action="PAYMENT_REGISTERED",
                entity_type="payment",
                entity_id=payment.id,
                details={
                    "order_id": str(order.id),
                    "order_number": order.order_number,
                    "order_business_date": order.business_date.isoformat(),
                    "payment_business_date": payment_bdate.isoformat(),
                    "payment_method": payment.payment_method,
                    "amount": f"{payment.amount:.2f}",
                    "change_via_yape": f"{payment.change_via_yape:.2f}",
                    "new_payment_status": order.payment_status,
                },
            )
            detail = await self._build_order_detail(order, warnings=[])
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to register order payment.")
            raise

        await self._emit_order_updated(detail, settings)
        await self._ws_manager.broadcast_event(
            event="cash.updated",
            business_date=payment_bdate,
            timezone=settings.timezone,
            data={"scope": "payment", "id": str(payment.id)},
        )
        return detail

    # Cancellation & unitary pizza dispositions
    async def cancel_order(
        self,
        order_id: UUID,
        payload: OrderCancelRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> OrderDetailResponse:
        order = await self._repo.get_order(order_id, for_update=True)
        if order is None:
            await self._session.rollback()
            raise NotFoundError("El pedido solicitado no existe.")
        if order.operational_status == "CANCELLED":
            await self._session.rollback()
            raise ConflictError("El pedido ya se encuentra anulado.")

        settings = await self._store_repo.ensure_default_settings()
        now = self._clock()
        current_bdate = compute_business_date(
            now,
            timezone=settings.timezone,
            cutoff=settings.business_day_cutoff_time,
        )

        order_items = await self._repo.list_order_items([order.id])
        item_ingredients = await self._repo.list_order_item_ingredients(
            [oi.id for oi in order_items]
        )
        ings_by_item: dict[UUID, list[OrderItemIngredient]] = defaultdict(list)
        all_ing_ids: set[UUID] = set()
        for link in item_ingredients:
            ings_by_item[link.order_item_id].append(link)
            all_ing_ids.add(link.ingredient_id)
        ingredient_map = {
            ing.id: ing
            for ing in await self._catalog_repo.get_ingredients_by_ids(list(all_ing_ids))
        }

        variant_map: dict[UUID, ProductVariant] = {}
        product_map: dict[UUID, Product] = {}
        for oi in order_items:
            v = await self._catalog_repo.get_variant(oi.product_variant_id)
            if v is not None:
                variant_map[v.id] = v
                p = await self._catalog_repo.get_product(v.product_id)
                if p is not None:
                    product_map[p.id] = p

        pizza_items: dict[UUID, OrderItem] = {}
        for oi in order_items:
            v = variant_map.get(oi.product_variant_id)
            p = product_map.get(v.product_id) if v is not None else None
            if p is not None and p.category in PIZZA_CATEGORIES:
                pizza_items[oi.id] = oi

        expected_keys = {
            (oi.id, unit_idx)
            for oi in pizza_items.values()
            for unit_idx in range(oi.quantity)
        }
        received_keys: set[tuple[UUID, int]] = set()
        for disp in payload.pizza_dispositions:
            key = (disp.order_item_id, disp.unit_index)
            if disp.order_item_id not in pizza_items:
                await self._session.rollback()
                raise ValidationAppError(
                    "pizza_dispositions contiene un order_item_id que no es pizza de este pedido.",
                    details={"order_item_id": str(disp.order_item_id)},
                )
            if key in received_keys:
                await self._session.rollback()
                raise ValidationAppError(
                    "pizza_dispositions contiene entradas duplicadas para la misma unidad.",
                    details={
                        "order_item_id": str(disp.order_item_id),
                        "unit_index": disp.unit_index,
                    },
                )
            received_keys.add(key)

        if received_keys != expected_keys:
            await self._session.rollback()
            raise ValidationAppError(
                "pizza_dispositions debe cubrir exactamente cada unidad física (0..quantity-1) "
                "de todas las pizzas del pedido.",
                details={
                    "expected_units": len(expected_keys),
                    "received_units": len(received_keys),
                },
            )

        origin_resellables = {
            r.resold_order_item_id: r
            for r in await self._repo.list_resellables_by_resold_items(
                list(pizza_items.keys()),
                for_update=True,
            )
            if r.resold_order_item_id is not None
        }
        payments = await self._repo.list_payments_for_orders([order.id], for_update=True)

        try:
            for disp in sorted(
                payload.pizza_dispositions,
                key=lambda d: (str(d.order_item_id), d.unit_index),
            ):
                oi = pizza_items[disp.order_item_id]
                variant = variant_map[oi.product_variant_id]
                size_code = variant.size_code or "PERSONAL"
                extra_ing_ids: list[UUID] = []
                for link in ings_by_item.get(oi.id, []):
                    if link.selection_type == "EXTRA_INGREDIENT":
                        extra_ing_ids.extend([link.ingredient_id] * link.quantity)

                origin_resellable = origin_resellables.get(oi.id)
                if origin_resellable is not None:
                    # Resold pool item: never inflate base dough or base cheese stock
                    if disp.action == "RETURN_STOCK" and (oi.extra_cheese_qty > 0 or extra_ing_ids):
                        await self._inventory.reverse_tracked_ingredients_for_pizza(
                            size_code,
                            oi.extra_cheese_qty,
                            extra_ing_ids,
                            order.id,
                            payload.reason,
                            actor,
                            pizza_qty=1,
                            include_base=False,
                        )
                    if disp.action in {"RESELLABLE_POOL", "RETURN_STOCK"}:
                        origin_resellable.status = "AVAILABLE"
                        origin_resellable.resold_order_item_id = None
                        origin_resellable.resolved_by = None
                        origin_resellable.resolved_at = None
                        if disp.prep_state is not None:
                            origin_resellable.prep_state = disp.prep_state
                    else:
                        origin_resellable.status = "DISCARDED"
                        origin_resellable.resold_order_item_id = None
                        origin_resellable.resolved_by = actor.id
                        origin_resellable.resolved_at = now
                        await self._inventory_repo.add_waste_log(
                            business_date=current_bdate,
                            waste_type="RESELLABLE_DISCARD",
                            resellable_item_id=origin_resellable.id,
                            quantity=Decimal("1.00"),
                            estimated_cost=None,
                            reason=f"Anulación pedido #{order.order_number}: {payload.reason}",
                            source_channel=source_channel,
                            created_by=actor.id,
                        )
                    continue

                if disp.action == "RETURN_STOCK":
                    if variant.dough_stock_id is None:
                        raise ValidationAppError("La variante de pizza no tiene masa asociada.")
                    await self._inventory.reverse_dough_for_order(
                        variant.dough_stock_id,
                        1,
                        order.id,
                        payload.reason,
                        actor,
                        settings=settings,
                    )
                    await self._inventory.reverse_tracked_ingredients_for_pizza(
                        size_code,
                        oi.extra_cheese_qty,
                        extra_ing_ids,
                        order.id,
                        payload.reason,
                        actor,
                        pizza_qty=1,
                        include_base=True,
                    )
                elif disp.action == "RESELLABLE_POOL":
                    unit_price = (Decimal(oi.line_total) / Decimal(oi.quantity)).quantize(
                        TWO_PLACES
                    )
                    if unit_price <= ZERO:
                        unit_price = Decimal(variant.price).quantize(TWO_PLACES)
                    description = self._build_resellable_description(
                        oi,
                        ings_by_item.get(oi.id, []),
                        ingredient_map,
                    )
                    await self._repo.add_resellable(
                        source_order_item_id=oi.id,
                        resold_order_item_id=None,
                        business_date=current_bdate,
                        size_code=size_code,
                        item_description_snapshot=description,
                        suggested_price=unit_price,
                        prep_state=disp.prep_state or "UNBAKED",
                        status="AVAILABLE",
                        created_by=actor.id,
                        resolved_by=None,
                        resolved_at=None,
                        created_at=now,
                    )
                else:
                    await self._inventory_repo.add_waste_log(
                        business_date=current_bdate,
                        waste_type="OTHER",
                        quantity=Decimal("1.00"),
                        estimated_cost=None,
                        reason=(
                            f"Anulación pedido #{order.order_number} "
                            f"({oi.item_name_snapshot}): {payload.reason}"
                        ),
                        source_channel=source_channel,
                        created_by=actor.id,
                    )

            if payload.return_boxes:
                for oi in order_items:
                    if not oi.deduct_box:
                        continue
                    variant = variant_map.get(oi.product_variant_id)
                    if variant is not None and variant.size_code is not None:
                        await self._inventory.reverse_box_for_order(
                            variant.size_code,
                            oi.quantity,
                            order.id,
                            payload.reason,
                            actor,
                        )

            voided_payment_count = 0
            for payment in payments:
                if payment.status == "ACTIVE":
                    payment.status = "VOIDED"
                    voided_payment_count += 1

            order.operational_status = "CANCELLED"
            order.payment_status = compute_order_payment_status(
                order_type=order.order_type,
                total_amount=Decimal(order.total_amount),
                active_paid_amount=ZERO,
            )
            await self._session.flush()

            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel=source_channel,
                action="ORDER_CANCELLED",
                entity_type="order",
                entity_id=order.id,
                details={
                    "order_number": order.order_number,
                    "reason": payload.reason,
                    "return_boxes": payload.return_boxes,
                    "voided_payments": voided_payment_count,
                    "dispositions": [
                        {
                            "order_item_id": str(d.order_item_id),
                            "unit_index": d.unit_index,
                            "action": d.action,
                            "prep_state": d.prep_state,
                        }
                        for d in payload.pizza_dispositions
                    ],
                },
            )
            detail = await self._build_order_detail(order, warnings=[])
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to cancel order.")
            raise

        await self._emit_order_updated(detail, settings)
        await self._inventory.notify_stock_updated("order_cancel", detail.id, settings=settings)
        await self._ws_manager.broadcast_event(
            event="cash.updated",
            business_date=current_bdate,
            timezone=settings.timezone,
            data={"scope": "order_cancel", "id": str(detail.id)},
        )
        await self._ws_manager.broadcast_event(
            event="resellable.updated",
            business_date=current_bdate,
            timezone=settings.timezone,
            data={"scope": "order_cancel", "order_id": str(detail.id)},
        )
        return detail

    # Resellable items pool operations
    async def list_resellables(
        self,
        status: str | None = None,
    ) -> list[ResellableItemResponse]:
        rows = await self._repo.list_resellables(status=status)
        source_items = {
            oi.id: oi
            for oi in await self._repo.list_order_items_by_ids(
                [r.source_order_item_id for r in rows]
            )
        }
        return [
            self._resellable_response(row, source_items.get(row.source_order_item_id))
            for row in rows
        ]

    async def discard_resellable(
        self,
        resellable_id: UUID,
        payload: ResellableDiscardRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> ResellableDiscardResponse:
        resellable = await self._repo.get_resellable(resellable_id, for_update=True)
        if resellable is None:
            await self._session.rollback()
            raise NotFoundError("La pizza revendible no existe.")
        if resellable.status != "AVAILABLE":
            await self._session.rollback()
            raise ConflictError("Solo se pueden descartar pizzas revendibles en estado AVAILABLE.")

        settings = await self._store_repo.ensure_default_settings()
        now = self._clock()
        bdate = compute_business_date(
            now,
            timezone=settings.timezone,
            cutoff=settings.business_day_cutoff_time,
        )
        source_items = await self._repo.list_order_items_by_ids([resellable.source_order_item_id])
        source_item = source_items[0] if source_items else None

        try:
            resellable.status = "DISCARDED"
            resellable.resold_order_item_id = None
            resellable.resolved_by = actor.id
            resellable.resolved_at = now
            waste_log = await self._inventory_repo.add_waste_log(
                business_date=bdate,
                waste_type="RESELLABLE_DISCARD",
                resellable_item_id=resellable.id,
                quantity=Decimal("1.00"),
                estimated_cost=payload.estimated_cost,
                reason=payload.reason,
                source_channel=source_channel,
                created_by=actor.id,
            )
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel=source_channel,
                action="RESELLABLE_ITEM_DISCARDED",
                entity_type="resellable_item",
                entity_id=resellable.id,
                details={
                    "size_code": resellable.size_code,
                    "prep_state": resellable.prep_state,
                    "reason": payload.reason,
                    "waste_log_id": str(waste_log.id),
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to discard resellable item.")
            raise

        await self._ws_manager.broadcast_event(
            event="resellable.updated",
            business_date=bdate,
            timezone=settings.timezone,
            data={"scope": "discard", "resellable_id": str(resellable.id)},
        )
        return ResellableDiscardResponse(
            resellable_item=self._resellable_response(resellable, source_item),
            waste_log_id=waste_log.id,
        )

    # Internal helpers
    @staticmethod
    def _enforce_waiter_restrictions(
        payload: OrderCreateRequest,
        actor: CurrentUserDTO,
    ) -> None:
        if actor.role != "WAITER":
            return
        if (
            payload.discount_amount > ZERO
            or payload.order_type == "INTERNAL_CONSUMPTION"
            or len(payload.initial_payments) > 0
        ):
            raise ForbiddenError(
                "El rol WAITER solo puede registrar pedidos pendientes de pago sin descuentos "
                "ni consumo interno."
            )

    async def _resolve_customer_name(
        self,
        customer_dni: str | None,
        customer_name: str | None,
    ) -> str | None:
        if customer_dni is None:
            return customer_name
        if len(customer_dni) == 8 and customer_dni.isascii() and customer_dni.isdigit():
            doc_type = "DNI"
        elif len(customer_dni) == 11 and customer_dni.isascii() and customer_dni.isdigit():
            doc_type = "RUC"
        else:
            raise ValidationAppError(
                "customer_dni debe contener 8 dígitos (DNI) u 11 dígitos (RUC)."
            )
        if customer_name:
            return customer_name
        result = await self._lookup.resolve_document(doc_type, customer_dni, commit=False)
        if result.display_name:
            return result.display_name[:200]
        return None

    async def _resolve_items(self, payload: OrderCreateRequest) -> list[_ResolvedOrderItem]:
        is_internal = payload.order_type == "INTERNAL_CONSUMPTION"
        seen_resellables: set[UUID] = set()
        resolved: list[_ResolvedOrderItem] = []

        for item in payload.items:
            variant1 = await self._catalog_repo.get_variant(item.product_variant_id)
            if variant1 is None:
                raise NotFoundError("La variante de producto seleccionada no existe.")
            product1 = await self._catalog_repo.get_product(variant1.product_id)
            if product1 is None:
                raise NotFoundError("El producto seleccionado no existe.")
            if not product1.is_active or not variant1.is_active:
                raise ValidationAppError(
                    f"El producto '{product1.name}' o su variante seleccionada no está activo."
                )

            is_pizza_1 = product1.category in PIZZA_CATEGORIES
            variant2: ProductVariant | None = None
            product2: Product | None = None

            if item.second_product_variant_id is not None:
                if not is_pizza_1 or variant1.size_code != "FAMILIAR":
                    raise ValidationAppError(
                        "Mitad y Mitad solo se permite cuando ambas variantes son pizzas FAMILIAR."
                    )
                variant2 = await self._catalog_repo.get_variant(item.second_product_variant_id)
                if variant2 is None:
                    raise NotFoundError("La segunda variante de Mitad y Mitad no existe.")
                product2 = await self._catalog_repo.get_product(variant2.product_id)
                if product2 is None:
                    raise NotFoundError("El segundo producto de Mitad y Mitad no existe.")
                if not product2.is_active or not variant2.is_active:
                    raise ValidationAppError(
                        f"El producto '{product2.name}' o su variante no está activo."
                    )
                if product2.category not in PIZZA_CATEGORIES or variant2.size_code != "FAMILIAR":
                    raise ValidationAppError(
                        "Mitad y Mitad solo se permite cuando ambas variantes son pizzas FAMILIAR."
                    )

            if not is_pizza_1 and (
                item.resellable_item_id is not None
                or item.extra_cheese_qty > 0
                or item.custom_base_ingredients
                or item.extra_ingredients
            ):
                raise ValidationAppError(
                    "Los modificadores de pizza y reventa del pool solo aplican a pizzas."
                )

            resellable: ResellableItem | None = None
            if item.resellable_item_id is not None:
                if item.quantity != 1:
                    raise ValidationAppError(
                        "La reventa desde resellable_items exige quantity == 1."
                    )
                if item.resellable_item_id in seen_resellables:
                    raise ValidationAppError(
                        "No se puede reutilizar el mismo resellable_item_id dos veces en el pedido."
                    )
                seen_resellables.add(item.resellable_item_id)
                resellable = await self._repo.get_resellable(
                    item.resellable_item_id,
                    for_update=True,
                )
                if resellable is None:
                    raise NotFoundError("La pizza revendible indicada no existe.")
                if resellable.status != "AVAILABLE":
                    raise ConflictError("La pizza revendible seleccionada ya no está disponible.")
                if variant1.size_code != resellable.size_code:
                    raise ValidationAppError(
                        "El tamaño de la variante no coincide con la pizza del pool revendible."
                    )

            ing_lines = await self._resolve_item_ingredients(
                item=item,
                product1=product1,
                product2=product2,
                is_internal=is_internal,
            )

            deduct_box, box_movement_type = self._resolve_box_rule(
                order_type=payload.order_type,
                category=product1.category,
                deduct_box_override=item.deduct_box_override,
            )

            if resellable is not None:
                item_name = resellable.item_description_snapshot[:200]
                raw_unit_price = (
                    max(Decimal(variant1.price), Decimal(variant2.price))
                    if variant2 is not None
                    else Decimal(resellable.suggested_price)
                )
            elif variant2 is not None and product2 is not None:
                item_name = f"Mitad {product1.name} / Mitad {product2.name} (Familiar)"
                raw_unit_price = max(Decimal(variant1.price), Decimal(variant2.price))
            elif variant1.size_code is not None:
                item_name = f"{product1.name} ({SIZE_LABELS[variant1.size_code]})"
                raw_unit_price = Decimal(variant1.price)
            else:
                item_name = product1.name
                raw_unit_price = Decimal(variant1.price)

            unit_price_snapshot = ZERO if is_internal else raw_unit_price.quantize(TWO_PLACES)
            extra_cheese_unit_price = ZERO if is_internal else EXTRA_CHEESE_PRICE
            extras_per_unit = sum(
                (line.unit_price_snapshot * line.quantity for line in ing_lines),
                ZERO,
            )
            single_unit_total = (
                unit_price_snapshot
                + (extra_cheese_unit_price * item.extra_cheese_qty)
                + extras_per_unit
            )
            line_total = (single_unit_total * item.quantity).quantize(TWO_PLACES)

            resolved.append(
                _ResolvedOrderItem(
                    input_item=item,
                    variant1=variant1,
                    product1=product1,
                    variant2=variant2,
                    product2=product2,
                    resellable=resellable,
                    is_pizza=is_pizza_1,
                    item_name_snapshot=item_name[:200],
                    unit_price_snapshot=unit_price_snapshot,
                    extra_cheese_unit_price=extra_cheese_unit_price,
                    deduct_box=deduct_box,
                    box_movement_type=box_movement_type,
                    line_total=line_total,
                    ingredients=ing_lines,
                )
            )
        return resolved

    async def _resolve_item_ingredients(
        self,
        *,
        item: OrderItemCreateInput,
        product1: Product,
        product2: Product | None,
        is_internal: bool,
    ) -> list[_ResolvedIngredientLine]:
        requested_ids = [c.ingredient_id for c in item.custom_base_ingredients] + [
            e.ingredient_id for e in item.extra_ingredients
        ]
        if not requested_ids:
            return []

        found = {
            ing.id: ing
            for ing in await self._catalog_repo.get_ingredients_by_ids(
                list(dict.fromkeys(requested_ids))
            )
        }
        lines: list[_ResolvedIngredientLine] = []

        if item.custom_base_ingredients:
            is_half_and_half = product2 is not None
            p1_custom = product1.is_customizable
            p2_custom = product2.is_customizable if product2 is not None else False
            if not p1_custom and not p2_custom:
                raise ValidationAppError(
                    "Solo la pizza Personalizada admite ingredientes CUSTOM_BASE."
                )

            counts_by_side: dict[str, int] = {"FULL": 0, "FIRST_HALF": 0, "SECOND_HALF": 0}
            seen_custom: set[tuple[UUID, str]] = set()

            for custom_in in item.custom_base_ingredients:
                ing = found.get(custom_in.ingredient_id)
                if ing is None or not ing.is_active or not ing.is_custom_option:
                    raise ValidationAppError(
                        "Uno de los ingredientes de Personalizada no existe, está inactivo "
                        "o no tiene is_custom_option = TRUE."
                    )
                pair = (custom_in.ingredient_id, custom_in.half_side)
                if pair in seen_custom:
                    raise ValidationAppError(
                        "No se permiten ingredientes base duplicados en la misma sección."
                    )
                seen_custom.add(pair)

                if not is_half_and_half and custom_in.half_side != "FULL":
                    raise ValidationAppError(
                        "En una pizza entera Personalizada, half_side debe ser FULL."
                    )
                if is_half_and_half:
                    if custom_in.half_side == "FIRST_HALF" and not p1_custom:
                        raise ValidationAppError("La primera mitad no es Personalizada.")
                    if custom_in.half_side == "SECOND_HALF" and not p2_custom:
                        raise ValidationAppError("La segunda mitad no es Personalizada.")
                    if custom_in.half_side == "FULL" and not (p1_custom and p2_custom):
                        raise ValidationAppError(
                            "half_side FULL solo aplica si ambas mitades son Personalizada."
                        )

                counts_by_side[custom_in.half_side] += 1
                lines.append(
                    _ResolvedIngredientLine(
                        ingredient=ing,
                        selection_type="CUSTOM_BASE",
                        half_side=custom_in.half_side,
                        quantity=1,
                        unit_price_snapshot=ZERO,
                    )
                )

            if not is_half_and_half:
                limit = product1.included_ingredients_limit or 4
                if counts_by_side["FULL"] > limit:
                    raise ValidationAppError(
                        f"La pizza Personalizada admite como máximo {limit} ingredientes base."
                    )
            else:
                first_total = counts_by_side["FIRST_HALF"] + counts_by_side["FULL"]
                second_total = counts_by_side["SECOND_HALF"] + counts_by_side["FULL"]
                if first_total > 2 or second_total > 2:
                    raise ValidationAppError(
                        "En Mitad y Mitad, cada mitad Personalizada admite como máximo "
                        "2 ingredientes base."
                    )

        for extra_in in item.extra_ingredients:
            ing = found.get(extra_in.ingredient_id)
            if ing is None or not ing.is_active or not ing.is_extra_option:
                raise ValidationAppError(
                    "Uno de los ingredientes extra no existe, está inactivo "
                    "o no tiene is_extra_option = TRUE."
                )
            if product2 is None and extra_in.half_side != "FULL":
                raise ValidationAppError(
                    "half_side FIRST_HALF / SECOND_HALF solo aplica en Mitad y Mitad."
                )
            price = ZERO if is_internal else Decimal(ing.extra_price).quantize(TWO_PLACES)
            lines.append(
                _ResolvedIngredientLine(
                    ingredient=ing,
                    selection_type="EXTRA_INGREDIENT",
                    half_side=extra_in.half_side,
                    quantity=extra_in.quantity,
                    unit_price_snapshot=price,
                )
            )

        return lines

    @staticmethod
    def _resolve_box_rule(
        *,
        order_type: str,
        category: str,
        deduct_box_override: bool | None,
    ) -> tuple[bool, str | None]:
        if category == "BOX_EXTRA":
            return True, "SOLD_EXTRA"
        if category == "BEVERAGE":
            return False, None
        # Pizza categories (PIZZA, CUSTOM_PIZZA)
        if order_type in {"TAKEOUT", "PICKUP"}:
            should_deduct = True if deduct_box_override is None else deduct_box_override
            return should_deduct, ("TAKEOUT_AUTO" if should_deduct else None)
        if order_type == "DINE_IN":
            return False, None
        # INTERNAL_CONSUMPTION
        should_deduct = bool(deduct_box_override)
        return should_deduct, ("TAKEOUT_AUTO" if should_deduct else None)

    async def _create_payment_row(
        self,
        *,
        order_id: UUID,
        business_date: date,
        payload: PaymentCreateInput,
        actor: CurrentUserDTO,
        now: datetime,
    ) -> Payment:
        if payload.payment_method == "YAPE":
            if payload.mark_verified:
                verification_status = "VERIFIED"
                verified_by = actor.id
                verified_at = now
            else:
                verification_status = "PENDING"
                verified_by = None
                verified_at = None
        else:
            verification_status = "NOT_APPLICABLE"
            verified_by = None
            verified_at = None

        return await self._repo.add_payment(
            order_id=order_id,
            business_date=business_date,
            payment_method=payload.payment_method,
            status="ACTIVE",
            amount=Decimal(payload.amount).quantize(TWO_PLACES),
            cash_received=(
                Decimal(payload.cash_received).quantize(TWO_PLACES)
                if payload.cash_received is not None
                else None
            ),
            change_via_yape=Decimal(payload.change_via_yape).quantize(TWO_PLACES),
            verification_status=verification_status,
            reclassified_from_method=None,
            verified_by=verified_by,
            verified_at=verified_at,
            created_at=now,
        )

    @staticmethod
    def _build_resellable_description(
        item: OrderItem,
        ing_links: list[OrderItemIngredient],
        ingredient_map: dict[UUID, Ingredient],
    ) -> str:
        parts = [item.item_name_snapshot]
        custom_names = [
            ingredient_map[link.ingredient_id].name
            for link in ing_links
            if link.selection_type == "CUSTOM_BASE" and link.ingredient_id in ingredient_map
        ]
        if custom_names:
            parts.append("[" + ", ".join(custom_names) + "]")
        if item.extra_cheese_qty > 0:
            parts.append(f"+Queso x{item.extra_cheese_qty}")
        extra_names = [
            f"+{ingredient_map[link.ingredient_id].name} x{link.quantity}"
            for link in ing_links
            if link.selection_type == "EXTRA_INGREDIENT" and link.ingredient_id in ingredient_map
        ]
        if extra_names:
            parts.append(", ".join(extra_names))
        return " ".join(parts)[:255]

    @staticmethod
    def _resellable_response(
        row: ResellableItem,
        source_item: OrderItem | None,
    ) -> ResellableItemResponse:
        return ResellableItemResponse(
            id=row.id,
            source_order_item_id=row.source_order_item_id,
            resold_order_item_id=row.resold_order_item_id,
            product_variant_id=source_item.product_variant_id if source_item else None,
            second_product_variant_id=(
                source_item.second_product_variant_id if source_item else None
            ),
            business_date=row.business_date,
            size_code=row.size_code,  # type: ignore[arg-type]
            item_description_snapshot=row.item_description_snapshot,
            suggested_price=Decimal(row.suggested_price),
            prep_state=row.prep_state,  # type: ignore[arg-type]
            status=row.status,  # type: ignore[arg-type]
            created_by=row.created_by,
            resolved_by=row.resolved_by,
            resolved_at=row.resolved_at,
            created_at=row.created_at,
        )

    async def _hydrate_order_summaries(
        self,
        orders: list[Order],
    ) -> list[OrderSummaryResponse]:
        if not orders:
            return []
        order_ids = [o.id for o in orders]
        all_items = await self._repo.list_order_items(order_ids)
        all_item_ids = [i.id for i in all_items]
        all_ing_links = await self._repo.list_order_item_ingredients(all_item_ids)
        all_payments = await self._repo.list_payments_for_orders(order_ids)
        resold_links = await self._repo.list_resellables_by_resold_items(all_item_ids)

        resold_by_item = {
            r.resold_order_item_id: r for r in resold_links if r.resold_order_item_id is not None
        }

        variant_ids = list({i.product_variant_id for i in all_items})
        variant_map: dict[UUID, ProductVariant] = {}
        product_map: dict[UUID, Product] = {}
        for vid in variant_ids:
            v = await self._catalog_repo.get_variant(vid)
            if v is not None:
                variant_map[v.id] = v
                if v.product_id not in product_map:
                    p = await self._catalog_repo.get_product(v.product_id)
                    if p is not None:
                        product_map[p.id] = p

        ing_ids = list({link.ingredient_id for link in all_ing_links})
        ing_map = {
            ing.id: ing for ing in await self._catalog_repo.get_ingredients_by_ids(ing_ids)
        }

        ings_by_item: dict[UUID, list[OrderItemIngredientResponse]] = defaultdict(list)
        for link in all_ing_links:
            ing_obj = ing_map.get(link.ingredient_id)
            ings_by_item[link.order_item_id].append(
                OrderItemIngredientResponse(
                    id=link.id,
                    ingredient_id=link.ingredient_id,
                    ingredient_name=ing_obj.name if ing_obj is not None else "Ingrediente",
                    selection_type=link.selection_type,  # type: ignore[arg-type]
                    half_side=link.half_side,  # type: ignore[arg-type]
                    quantity=link.quantity,
                    unit_price_snapshot=Decimal(link.unit_price_snapshot),
                )
            )

        items_by_order: dict[UUID, list[OrderItemResponse]] = defaultdict(list)
        for oi in all_items:
            variant = variant_map.get(oi.product_variant_id)
            product = product_map.get(variant.product_id) if variant is not None else None
            resold = resold_by_item.get(oi.id)
            items_by_order[oi.order_id].append(
                OrderItemResponse(
                    id=oi.id,
                    product_variant_id=oi.product_variant_id,
                    second_product_variant_id=oi.second_product_variant_id,
                    product_category=product.category if product is not None else None,  # type: ignore[arg-type]
                    size_code=variant.size_code if variant is not None else None,  # type: ignore[arg-type]
                    item_name_snapshot=oi.item_name_snapshot,
                    unit_price_snapshot=Decimal(oi.unit_price_snapshot),
                    quantity=oi.quantity,
                    extra_cheese_qty=oi.extra_cheese_qty,
                    extra_cheese_unit_price=Decimal(oi.extra_cheese_unit_price),
                    deduct_box=oi.deduct_box,
                    line_total=Decimal(oi.line_total),
                    resold_from_resellable_id=resold.id if resold is not None else None,
                    resold_prep_state=resold.prep_state if resold is not None else None,  # type: ignore[arg-type]
                    ingredients=ings_by_item.get(oi.id, []),
                )
            )

        payments_by_order: dict[UUID, list[OrderPaymentResponse]] = defaultdict(list)
        active_paid_by_order: dict[UUID, Decimal] = defaultdict(lambda: ZERO)
        for pay in all_payments:
            payments_by_order[pay.order_id].append(OrderPaymentResponse.model_validate(pay))
            if pay.status == "ACTIVE":
                active_paid_by_order[pay.order_id] += Decimal(pay.amount)

        summaries: list[OrderSummaryResponse] = []
        for order in orders:
            total = Decimal(order.total_amount).quantize(TWO_PLACES)
            paid = active_paid_by_order[order.id].quantize(TWO_PLACES)
            balance = ZERO if order.operational_status == "CANCELLED" else max(ZERO, total - paid)
            summaries.append(
                OrderSummaryResponse(
                    id=order.id,
                    order_number=order.order_number,
                    client_operation_id=order.client_operation_id,
                    business_date=order.business_date,
                    store_session_id=order.store_session_id,
                    order_type=order.order_type,  # type: ignore[arg-type]
                    operational_status=order.operational_status,  # type: ignore[arg-type]
                    payment_status=order.payment_status,  # type: ignore[arg-type]
                    customer_name=order.customer_name,
                    customer_dni=order.customer_dni,
                    includes_garlic_bread=order.includes_garlic_bread,
                    customer_note=order.customer_note,
                    subtotal_amount=Decimal(order.subtotal_amount),
                    discount_amount=Decimal(order.discount_amount),
                    discount_reason=order.discount_reason,
                    total_amount=total,
                    amount_paid=paid,
                    balance_due=balance,
                    is_printed=order.is_printed,
                    source_channel=order.source_channel,  # type: ignore[arg-type]
                    created_by=order.created_by,
                    created_at=order.created_at,
                    items=items_by_order.get(order.id, []),
                    payments=payments_by_order.get(order.id, []),
                )
            )
        return summaries

    async def _build_order_detail(
        self,
        order: Order,
        *,
        warnings: list[OrderWarningCode],
    ) -> OrderDetailResponse:
        summary = (await self._hydrate_order_summaries([order]))[0]
        kitchen_ticket = build_kitchen_ticket(order, summary.items)
        customer_ticket = build_customer_ticket(
            order,
            summary.items,
            amount_paid=Decimal(summary.amount_paid),
            balance_due=Decimal(summary.balance_due),
        )
        return OrderDetailResponse(
            **summary.model_dump(),
            warnings=warnings,
            kitchen_ticket=kitchen_ticket,
            customer_ticket=customer_ticket,
        )

    async def _emit_order_updated(
        self,
        detail: OrderDetailResponse,
        settings: BusinessSettings,
    ) -> None:
        await self._ws_manager.broadcast_event(
            event="order.updated",
            business_date=detail.business_date,
            timezone=settings.timezone,
            data={
                "order_id": str(detail.id),
                "order_number": detail.order_number,
                "operational_status": detail.operational_status,
                "payment_status": detail.payment_status,
                "is_printed": detail.is_printed,
            },
        )
