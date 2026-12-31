import logging
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, ValidationAppError
from app.core.time_utils import compute_business_date, utc_now
from app.modules.audit.schemas import AuditSourceChannel
from app.modules.audit.service import AuditService
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.inventory.models import BoxStock, DoughBatch, DoughMovement, DoughStock
from app.modules.inventory.repository import InventoryRepository
from app.modules.inventory.schemas import (
    ActiveBatchSummary,
    BoxMovementCreateRequest,
    BoxMovementResponse,
    BoxStockSummary,
    DoughBatchCreateRequest,
    DoughBatchDiscardRequest,
    DoughBatchDiscardResponse,
    DoughBatchExtendRequest,
    DoughBatchResponse,
    DoughStockSummary,
    IngredientMoldsRequest,
    IngredientMovementResponse,
    IngredientReconcileRequest,
    InventorySummaryResponse,
    SummaryBadges,
    TrackedIngredientSummary,
    WasteLogCreateRequest,
    WasteLogResponse,
)
from app.modules.store.models import BusinessSettings
from app.modules.store.repository import StoreRepository
from app.realtime.ws_manager import WebSocketManager, ws_manager

logger = logging.getLogger(__name__)

CHEESE_INGREDIENT_NAME = "Queso Mozzarella"
EXTRA_PORTION_CODE = "EXTRA_PORTION"
DOUGH_CONSUMPTION_TYPES = frozenset({"SALE_FIFO", "INTERNAL_USE"})
INGREDIENT_CONSUMPTION_TYPES = frozenset({"SALE_AUTO", "INTERNAL_USE"})
ORDER_BOX_CONSUMPTION_TYPES = frozenset({"TAKEOUT_AUTO", "SOLD_EXTRA"})


class InventoryService:
    """FIFO dough, boxes, tracked ingredient stock and waste logs (non-blocking deficits)."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        websocket_manager: WebSocketManager = ws_manager,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._session = session
        self._repo = InventoryRepository(session)
        self._store_repo = StoreRepository(session)
        self._audit = AuditService(session)
        self._ws_manager = websocket_manager
        self._clock = clock

    # Shared helpers
    def _business_date(self, settings: BusinessSettings) -> date:
        return compute_business_date(
            self._clock(),
            timezone=settings.timezone,
            cutoff=settings.business_day_cutoff_time,
        )

    async def notify_stock_updated(
        self,
        scope: str,
        entity_id: UUID | None = None,
        *,
        settings: BusinessSettings | None = None,
    ) -> None:
        """Emit `stock.updated` after a successful commit (also used by order services)."""
        effective = settings or await self._store_repo.ensure_default_settings()
        await self._ws_manager.broadcast_event(
            event="stock.updated",
            business_date=self._business_date(effective),
            timezone=effective.timezone,
            data={"scope": scope, "id": str(entity_id) if entity_id else None},
        )

    async def _record_audit(
        self,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel,
        *,
        action: str,
        entity_type: str,
        entity_id: UUID,
        details: dict[str, object],
    ) -> None:
        await self._audit.record(
            actor_user_id=actor.id,
            actor_username=actor.username,
            actor_role=actor.role,
            source_channel=source_channel,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=details,
        )

    @staticmethod
    def _batch_response(batch: DoughBatch, stock: DoughStock) -> DoughBatchResponse:
        return DoughBatchResponse(
            id=batch.id,
            size_code=stock.size_code,  # type: ignore[arg-type]
            produced_date=batch.produced_date,
            original_expires_at=batch.original_expires_at,
            expires_at=batch.expires_at,
            initial_qty=batch.initial_qty,
            remaining_qty=batch.remaining_qty,
            status=batch.status,  # type: ignore[arg-type]
            stock_current_stock=stock.current_stock,
        )

    # Summary
    async def get_summary(self) -> InventorySummaryResponse:
        settings = await self._store_repo.ensure_default_settings()
        today = self._business_date(settings)
        stocks = await self._repo.list_dough_stocks()
        batches = await self._repo.list_active_batches()
        boxes = await self._repo.list_box_stocks()
        ingredients = await self._repo.list_tracked_ingredients()

        batches_by_stock: dict[UUID, list[ActiveBatchSummary]] = {}
        has_expired = False
        for batch in batches:
            is_expired = batch.remaining_qty > 0 and batch.expires_at < today
            has_expired = has_expired or is_expired
            batches_by_stock.setdefault(batch.dough_stock_id, []).append(
                ActiveBatchSummary(
                    id=batch.id,
                    produced_date=batch.produced_date,
                    original_expires_at=batch.original_expires_at,
                    expires_at=batch.expires_at,
                    initial_qty=batch.initial_qty,
                    remaining_qty=batch.remaining_qty,
                    is_expired_pending_review=is_expired,
                )
            )

        alert_ingredients = [i for i in ingredients if i.notify_low_stock]
        levels = [(s.current_stock, s.min_stock_alert) for s in stocks]
        levels += [(b.current_stock, b.min_stock_alert) for b in boxes]
        levels += [(i.current_stock, i.min_stock_alert) for i in alert_ingredients]
        all_stocks = [s.current_stock for s in stocks] + [b.current_stock for b in boxes]
        all_stocks += [i.current_stock for i in ingredients]

        return InventorySummaryResponse(
            badges=SummaryBadges(
                has_negative_stock=any(value < 0 for value in all_stocks),
                has_expired_dough_batches=has_expired,
                has_low_stock=any(current <= minimum for current, minimum in levels),
            ),
            dough_stocks=[
                DoughStockSummary(
                    id=s.id,
                    size_code=s.size_code,  # type: ignore[arg-type]
                    current_stock=s.current_stock,
                    min_stock_alert=s.min_stock_alert,
                    active_batches=batches_by_stock.get(s.id, []),
                )
                for s in stocks
            ],
            box_stocks=[
                BoxStockSummary(
                    id=b.id,
                    size_code=b.size_code,  # type: ignore[arg-type]
                    current_stock=b.current_stock,
                    min_stock_alert=b.min_stock_alert,
                )
                for b in boxes
            ],
            tracked_ingredients=[
                TrackedIngredientSummary(
                    id=i.id,
                    name=i.name,
                    stock_unit=i.stock_unit,  # type: ignore[arg-type]
                    current_stock=i.current_stock,
                    min_stock_alert=i.min_stock_alert,
                )
                for i in ingredients
            ],
        )

    # FIFO dough engine
    async def consume_dough_fifo(
        self,
        dough_stock_id: UUID,
        qty: int,
        order_id: UUID | None,
        movement_type: str,
        actor: CurrentUserDTO,
    ) -> list[DoughMovement]:
        """Consume dough FIFO inside the caller's transaction (no commit, deficit allowed)."""
        if qty <= 0:
            raise ValidationAppError("La cantidad a consumir debe ser mayor a 0.")
        if movement_type not in DOUGH_CONSUMPTION_TYPES:
            raise ValidationAppError("Tipo de movimiento de masa inválido para consumo.")

        stock = await self._repo.get_dough_stock(dough_stock_id, for_update=True)
        if stock is None:
            raise NotFoundError("El stock de masa no existe.")
        batches = await self._repo.list_active_batches(dough_stock_id, for_update=True)

        movements: list[DoughMovement] = []
        pending = qty
        for batch in batches:
            if pending == 0:
                break
            taken = min(batch.remaining_qty, pending)
            batch.remaining_qty -= taken
            if batch.remaining_qty == 0:
                batch.status = "DEPLETED"
            pending -= taken
            movements.append(
                await self._repo.add_dough_movement(
                    dough_stock_id=stock.id,
                    dough_batch_id=batch.id,
                    order_id=order_id,
                    movement_type=movement_type,
                    quantity_delta=-taken,
                    notes=None,
                    created_by=actor.id,
                )
            )
        if pending > 0:
            # Deficit is absorbed without error: negative stock with no batch attached
            movements.append(
                await self._repo.add_dough_movement(
                    dough_stock_id=stock.id,
                    dough_batch_id=None,
                    order_id=order_id,
                    movement_type=movement_type,
                    quantity_delta=-pending,
                    notes="Déficit sin lote activo",
                    created_by=actor.id,
                )
            )
        stock.current_stock -= qty
        await self._session.flush()
        return movements

    async def reverse_dough_for_order(
        self,
        dough_stock_id: UUID,
        qty: int,
        order_id: UUID,
        reason: str,
        actor: CurrentUserDTO,
        *,
        settings: BusinessSettings | None = None,
    ) -> list[DoughMovement]:
        """Reverse dough consumption inside caller's transaction preserving ADR-004 invariant."""
        if qty <= 0:
            raise ValidationAppError("La cantidad de masa a revertir debe ser mayor a 0.")

        stock = await self._repo.get_dough_stock(dough_stock_id, for_update=True)
        if stock is None:
            raise NotFoundError("El stock de masa no existe.")

        movements: list[DoughMovement] = []
        for _ in range(qty):
            if stock.current_stock < 0:
                stock.current_stock += 1
                movements.append(
                    await self._repo.add_dough_movement(
                        dough_stock_id=stock.id,
                        dough_batch_id=None,
                        order_id=order_id,
                        movement_type="VOID_REVERSAL",
                        quantity_delta=1,
                        notes=reason,
                        created_by=actor.id,
                    )
                )
                continue

            candidates = await self._repo.list_recoverable_batches_for_order(
                order_id,
                stock.id,
                for_update=True,
            )
            if not candidates:
                candidates = await self._repo.list_recoverable_batches_for_stock(
                    stock.id,
                    for_update=True,
                )

            if candidates:
                target = candidates[0]
                target.remaining_qty += 1
                if target.status == "DEPLETED":
                    target.status = "ACTIVE"
                stock.current_stock += 1
                movements.append(
                    await self._repo.add_dough_movement(
                        dough_stock_id=stock.id,
                        dough_batch_id=target.id,
                        order_id=order_id,
                        movement_type="VOID_REVERSAL",
                        quantity_delta=1,
                        notes=reason,
                        created_by=actor.id,
                    )
                )
            else:
                effective = settings or await self._store_repo.ensure_default_settings()
                today = self._business_date(effective)
                expires_at = today + timedelta(days=effective.dough_shelf_life_days)
                recovery_batch = await self._repo.add_batch(
                    dough_stock_id=stock.id,
                    produced_date=today,
                    original_expires_at=expires_at,
                    expires_at=expires_at,
                    initial_qty=1,
                    remaining_qty=1,
                    status="ACTIVE",
                    created_by=actor.id,
                )
                stock.current_stock += 1
                movements.append(
                    await self._repo.add_dough_movement(
                        dough_stock_id=stock.id,
                        dough_batch_id=recovery_batch.id,
                        order_id=order_id,
                        movement_type="VOID_REVERSAL",
                        quantity_delta=1,
                        notes=reason,
                        created_by=actor.id,
                    )
                )

        await self._session.flush()
        return movements

    async def register_dough_batch(
        self,
        payload: DoughBatchCreateRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> DoughBatchResponse:
        stock = await self._repo.get_dough_stock_by_size(payload.size_code, for_update=True)
        if stock is None:
            await self._session.rollback()
            raise NotFoundError("El tamaño de masa indicado no existe.")
        settings = await self._store_repo.ensure_default_settings()

        try:
            batch = await self._create_batch(
                stock,
                produced_date=payload.produced_date,
                initial_qty=payload.initial_qty,
                shelf_life_days=settings.dough_shelf_life_days,
                actor=actor,
            )
            await self._record_audit(
                actor,
                source_channel,
                action="DOUGH_BATCH_REGISTERED",
                entity_type="dough_batch",
                entity_id=batch.id,
                details={
                    "size_code": stock.size_code,
                    "initial_qty": batch.initial_qty,
                    "remaining_qty": batch.remaining_qty,
                    "status": batch.status,
                    "expires_at": batch.expires_at.isoformat(),
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to register dough batch.")
            raise

        await self.notify_stock_updated("dough", stock.id, settings=settings)
        return self._batch_response(batch, stock)

    async def _create_batch(
        self,
        stock: DoughStock,
        *,
        produced_date: date,
        initial_qty: int,
        shelf_life_days: int,
        actor: CurrentUserDTO,
    ) -> DoughBatch:
        expires_at = produced_date + timedelta(days=shelf_life_days)
        # A negative stock is absorbed first: the batch is born with the leftover quantity
        absorbed = min(initial_qty, abs(stock.current_stock)) if stock.current_stock < 0 else 0
        remaining = initial_qty - absorbed
        batch = await self._repo.add_batch(
            dough_stock_id=stock.id,
            produced_date=produced_date,
            original_expires_at=expires_at,
            expires_at=expires_at,
            initial_qty=initial_qty,
            remaining_qty=remaining,
            status="DEPLETED" if remaining == 0 else "ACTIVE",
            created_by=actor.id,
        )
        stock.current_stock += initial_qty
        await self._repo.add_dough_movement(
            dough_stock_id=stock.id,
            dough_batch_id=batch.id,
            order_id=None,
            movement_type="PRODUCTION",
            quantity_delta=initial_qty,
            notes=f"Déficit absorbido: {absorbed}" if absorbed else None,
            created_by=actor.id,
        )
        await self._session.flush()
        return batch

    async def _lock_stock_and_batch(self, batch_id: UUID) -> tuple[DoughStock, DoughBatch]:
        """Lock dough_stocks before the batch (same order as consume_dough_fifo)."""
        probe = await self._repo.get_batch(batch_id)
        if probe is None:
            await self._session.rollback()
            raise NotFoundError("El lote de masa no existe.")
        stock = await self._repo.get_dough_stock(probe.dough_stock_id, for_update=True)
        batch = await self._repo.get_batch(batch_id, for_update=True)
        if stock is None or batch is None:
            await self._session.rollback()
            raise NotFoundError("El lote de masa no existe.")
        return stock, batch

    async def extend_dough_batch(
        self,
        batch_id: UUID,
        payload: DoughBatchExtendRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> DoughBatchResponse:
        stock, batch = await self._lock_stock_and_batch(batch_id)
        settings = await self._store_repo.ensure_default_settings()
        today = self._business_date(settings)

        if batch.status != "ACTIVE" or batch.remaining_qty <= 0:
            await self._session.rollback()
            raise ConflictError("Solo se puede extender un lote activo con unidades restantes.")
        if payload.new_expires_at < today:
            await self._session.rollback()
            raise ValidationAppError(
                "La nueva fecha de vencimiento no puede ser anterior a la fecha operativa.",
                details={"new_expires_at": f"Mínimo permitido: {today.isoformat()}."},
            )

        try:
            previous_expiry = batch.expires_at
            batch.expires_at = payload.new_expires_at  # original_expires_at stays untouched
            await self._repo.add_dough_movement(
                dough_stock_id=stock.id,
                dough_batch_id=batch.id,
                order_id=None,
                movement_type="EXPIRY_EXTENDED",
                quantity_delta=0,
                notes=(
                    f"{previous_expiry.isoformat()} -> "
                    f"{payload.new_expires_at.isoformat()}: {payload.reason}"
                ),
                created_by=actor.id,
            )
            await self._record_audit(
                actor,
                source_channel,
                action="DOUGH_BATCH_EXPIRY_EXTENDED",
                entity_type="dough_batch",
                entity_id=batch.id,
                details={
                    "original_expires_at": batch.original_expires_at.isoformat(),
                    "previous_expires_at": previous_expiry.isoformat(),
                    "new_expires_at": payload.new_expires_at.isoformat(),
                    "reason": payload.reason,
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to extend dough batch expiry.")
            raise

        await self.notify_stock_updated("dough", stock.id, settings=settings)
        return self._batch_response(batch, stock)

    async def discard_dough_batch(
        self,
        batch_id: UUID,
        payload: DoughBatchDiscardRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> DoughBatchDiscardResponse:
        stock, batch = await self._lock_stock_and_batch(batch_id)
        settings = await self._store_repo.ensure_default_settings()

        if batch.status != "ACTIVE" or batch.remaining_qty <= 0:
            await self._session.rollback()
            raise ConflictError("Solo se puede descartar un lote activo con unidades restantes.")

        try:
            discarded = batch.remaining_qty
            batch.status = "DISCARDED"
            batch.remaining_qty = 0
            stock.current_stock -= discarded
            await self._repo.add_dough_movement(
                dough_stock_id=stock.id,
                dough_batch_id=batch.id,
                order_id=None,
                movement_type="WASTE_DISCARD",
                quantity_delta=-discarded,
                notes=payload.reason,
                created_by=actor.id,
            )
            waste_log = await self._repo.add_waste_log(
                business_date=self._business_date(settings),
                waste_type=payload.waste_type,
                dough_batch_id=batch.id,
                quantity=Decimal(discarded),
                estimated_cost=payload.estimated_cost,
                reason=payload.reason,
                source_channel=source_channel,
                created_by=actor.id,
            )
            await self._record_audit(
                actor,
                source_channel,
                action="DOUGH_BATCH_DISCARDED",
                entity_type="dough_batch",
                entity_id=batch.id,
                details={
                    "waste_type": payload.waste_type,
                    "discarded_qty": discarded,
                    "reason": payload.reason,
                    "waste_log_id": str(waste_log.id),
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to discard dough batch.")
            raise

        await self.notify_stock_updated("dough", stock.id, settings=settings)
        return DoughBatchDiscardResponse(
            batch=self._batch_response(batch, stock),
            waste_log_id=waste_log.id,
        )

    # Boxes
    async def consume_box_for_order(
        self,
        size_code: str,
        qty: int,
        order_id: UUID,
        movement_type: str,
        actor: CurrentUserDTO,
    ) -> BoxStock:
        """Consume boxes inside caller's transaction (no commit, non-blocking negative stock)."""
        if qty <= 0:
            raise ValidationAppError("La cantidad de cajas a consumir debe ser mayor a 0.")
        if movement_type not in ORDER_BOX_CONSUMPTION_TYPES:
            raise ValidationAppError("Tipo de movimiento de caja inválido para pedido.")
        stock = await self._repo.get_box_stock_by_size(size_code, for_update=True)
        if stock is None:
            raise NotFoundError("El tamaño de caja indicado no existe.")
        stock.current_stock -= qty
        await self._repo.add_box_movement(
            box_stock_id=stock.id,
            order_id=order_id,
            movement_type=movement_type,
            quantity_delta=-qty,
            notes=None,
            created_by=actor.id,
        )
        await self._session.flush()
        return stock

    async def reverse_box_for_order(
        self,
        size_code: str,
        qty: int,
        order_id: UUID,
        reason: str,
        actor: CurrentUserDTO,
    ) -> BoxStock:
        """Reverse boxes on order cancellation inside caller's transaction (no commit)."""
        if qty <= 0:
            raise ValidationAppError("La cantidad de cajas a revertir debe ser mayor a 0.")
        stock = await self._repo.get_box_stock_by_size(size_code, for_update=True)
        if stock is None:
            raise NotFoundError("El tamaño de caja indicado no existe.")
        stock.current_stock += qty
        await self._repo.add_box_movement(
            box_stock_id=stock.id,
            order_id=order_id,
            movement_type="VOID_REVERSAL",
            quantity_delta=qty,
            notes=reason,
            created_by=actor.id,
        )
        await self._session.flush()
        return stock

    async def register_box_movement(
        self,
        payload: BoxMovementCreateRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> BoxMovementResponse:
        stock: BoxStock | None = await self._repo.get_box_stock_by_size(
            payload.size_code,
            for_update=True,
        )
        if stock is None:
            await self._session.rollback()
            raise NotFoundError("El tamaño de caja indicado no existe.")
        settings = await self._store_repo.ensure_default_settings()

        try:
            stock.current_stock += payload.quantity_delta
            movement = await self._repo.add_box_movement(
                box_stock_id=stock.id,
                order_id=None,
                movement_type=payload.movement_type,
                quantity_delta=payload.quantity_delta,
                notes=payload.notes,
                created_by=actor.id,
            )
            waste_log_id: UUID | None = None
            if payload.movement_type == "DAMAGED":
                waste_log = await self._repo.add_waste_log(
                    business_date=self._business_date(settings),
                    waste_type="BOX_DAMAGED",
                    box_stock_id=stock.id,
                    quantity=Decimal(abs(payload.quantity_delta)),
                    estimated_cost=payload.estimated_cost,
                    reason=payload.notes or "Cajas dañadas",
                    source_channel=source_channel,
                    created_by=actor.id,
                )
                waste_log_id = waste_log.id
            await self._record_audit(
                actor,
                source_channel,
                action="BOX_MOVEMENT_REGISTERED",
                entity_type="box_stock",
                entity_id=stock.id,
                details={
                    "size_code": stock.size_code,
                    "movement_type": payload.movement_type,
                    "quantity_delta": payload.quantity_delta,
                    "notes": payload.notes,
                    "waste_log_id": str(waste_log_id) if waste_log_id else None,
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to register box movement.")
            raise

        await self.notify_stock_updated("box", stock.id, settings=settings)
        return BoxMovementResponse(
            id=movement.id,
            box_stock_id=stock.id,
            size_code=stock.size_code,  # type: ignore[arg-type]
            movement_type=movement.movement_type,
            quantity_delta=movement.quantity_delta,
            notes=movement.notes,
            current_stock=stock.current_stock,
            waste_log_id=waste_log_id,
        )

    # Tracked ingredients (cheese)
    async def consume_tracked_ingredients_for_pizza(
        self,
        size_code: str,
        extra_cheese_qty: int,
        extra_ingredient_ids: list[UUID],
        order_id: UUID | None,
        movement_type: str,
        actor: CurrentUserDTO,
        *,
        pizza_qty: int = 1,
        include_base: bool = True,
    ) -> list[tuple[UUID, int]]:
        """Consume standard grams per tracked ingredient (no commit, negative stock allowed).

        `extra_cheese_qty` multiplies the EXTRA_PORTION standard of the cheese ingredient;
        any other tracked ingredient listed in `extra_ingredient_ids` consumes EXTRA_PORTION
        multiplied by its occurrences.
        """
        if movement_type not in INGREDIENT_CONSUMPTION_TYPES:
            raise ValidationAppError("Tipo de movimiento de ingrediente inválido para consumo.")
        if extra_cheese_qty < 0:
            raise ValidationAppError("La cantidad de queso extra no puede ser negativa.")
        if pizza_qty <= 0:
            raise ValidationAppError("La cantidad de pizzas debe ser mayor a 0.")

        tracked = await self._repo.list_tracked_ingredients(for_update=True)
        standards = await self._repo.get_standards([i.id for i in tracked])
        by_ingredient: dict[UUID, dict[str, int]] = {}
        for row in standards:
            by_ingredient.setdefault(row.ingredient_id, {})[row.portion_code] = row.standard_qty
        extra_counts = Counter(extra_ingredient_ids)

        consumed: list[tuple[UUID, int]] = []
        for ingredient in tracked:
            portions = by_ingredient.get(ingredient.id, {})
            unit_total = portions.get(size_code, 0) if include_base else 0
            extra_portion = portions.get(EXTRA_PORTION_CODE, 0)
            if ingredient.name == CHEESE_INGREDIENT_NAME:
                unit_total += extra_cheese_qty * extra_portion
            if ingredient.id in extra_counts:
                unit_total += extra_counts[ingredient.id] * extra_portion
            total = unit_total * pizza_qty
            if total <= 0:
                continue
            ingredient.current_stock -= total
            await self._repo.add_ingredient_movement(
                ingredient_id=ingredient.id,
                order_id=order_id,
                movement_type=movement_type,
                quantity_delta=-total,
                notes=f"Porción {size_code}",
                created_by=actor.id,
            )
            consumed.append((ingredient.id, total))
        await self._session.flush()
        return consumed

    async def reverse_tracked_ingredients_for_pizza(
        self,
        size_code: str,
        extra_cheese_qty: int,
        extra_ingredient_ids: list[UUID],
        order_id: UUID | None,
        reason: str,
        actor: CurrentUserDTO,
        *,
        pizza_qty: int = 1,
        include_base: bool = True,
    ) -> list[tuple[UUID, int]]:
        """Reverse standard grams per tracked ingredient on cancellation (no commit)."""
        if extra_cheese_qty < 0:
            raise ValidationAppError("La cantidad de queso extra no puede ser negativa.")
        if pizza_qty <= 0:
            raise ValidationAppError("La cantidad de pizzas debe ser mayor a 0.")

        tracked = await self._repo.list_tracked_ingredients(for_update=True)
        standards = await self._repo.get_standards([i.id for i in tracked])
        by_ingredient: dict[UUID, dict[str, int]] = {}
        for row in standards:
            by_ingredient.setdefault(row.ingredient_id, {})[row.portion_code] = row.standard_qty
        extra_counts = Counter(extra_ingredient_ids)

        restored: list[tuple[UUID, int]] = []
        for ingredient in tracked:
            portions = by_ingredient.get(ingredient.id, {})
            unit_total = portions.get(size_code, 0) if include_base else 0
            extra_portion = portions.get(EXTRA_PORTION_CODE, 0)
            if ingredient.name == CHEESE_INGREDIENT_NAME:
                unit_total += extra_cheese_qty * extra_portion
            if ingredient.id in extra_counts:
                unit_total += extra_counts[ingredient.id] * extra_portion
            total = unit_total * pizza_qty
            if total <= 0:
                continue
            ingredient.current_stock += total
            await self._repo.add_ingredient_movement(
                ingredient_id=ingredient.id,
                order_id=order_id,
                movement_type="VOID_REVERSAL",
                quantity_delta=total,
                notes=f"Reversión {size_code}: {reason}",
                created_by=actor.id,
            )
            restored.append((ingredient.id, total))
        await self._session.flush()
        return restored

    async def has_any_negative_stock(self) -> bool:
        """Check if any dough, box or tracked ingredient currently has negative stock."""
        doughs = await self._repo.list_dough_stocks()
        if any(s.current_stock < 0 for s in doughs):
            return True
        boxes = await self._repo.list_box_stocks()
        if any(b.current_stock < 0 for b in boxes):
            return True
        ingredients = await self._repo.list_tracked_ingredients()
        return any(i.current_stock < 0 for i in ingredients)

    async def _lock_tracked_ingredient(self, ingredient_id: UUID):  # noqa: ANN202
        ingredient = await self._repo.get_ingredient(ingredient_id, for_update=True)
        if ingredient is None:
            await self._session.rollback()
            raise NotFoundError("El ingrediente no existe.")
        if not ingredient.tracks_stock:
            await self._session.rollback()
            raise ConflictError("El ingrediente no tiene control de stock habilitado.")
        return ingredient

    async def register_ingredient_molds(
        self,
        ingredient_id: UUID,
        payload: IngredientMoldsRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> IngredientMovementResponse:
        ingredient = await self._lock_tracked_ingredient(ingredient_id)
        if ingredient.stock_unit != "GRAMS":
            await self._session.rollback()
            raise ConflictError("El registro por moldes solo aplica a ingredientes en gramos.")
        settings = await self._store_repo.ensure_default_settings()

        try:
            total = sum(payload.mold_weights_grams)
            previous = ingredient.current_stock
            ingredient.current_stock += total
            breakdown = " + ".join(f"{w} g" for w in payload.mold_weights_grams)
            notes = f"Moldes: {breakdown} = {total} g"
            if payload.notes:
                notes += f". {payload.notes}"
            movement = await self._repo.add_ingredient_movement(
                ingredient_id=ingredient.id,
                order_id=None,
                movement_type="PURCHASE_MOLD",
                quantity_delta=total,
                notes=notes,
                created_by=actor.id,
            )
            await self._record_audit(
                actor,
                source_channel,
                action="INGREDIENT_MOLDS_REGISTERED",
                entity_type="ingredient",
                entity_id=ingredient.id,
                details={
                    "mold_weights_grams": payload.mold_weights_grams,
                    "total_grams": total,
                    "previous_stock": previous,
                    "current_stock": ingredient.current_stock,
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to register ingredient molds.")
            raise

        await self.notify_stock_updated("ingredient", ingredient.id, settings=settings)
        return IngredientMovementResponse(
            movement_id=movement.id,
            ingredient_id=ingredient.id,
            movement_type="PURCHASE_MOLD",
            quantity_delta=total,
            previous_stock=previous,
            current_stock=ingredient.current_stock,
        )

    async def reconcile_ingredient_stock(
        self,
        ingredient_id: UUID,
        payload: IngredientReconcileRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> IngredientMovementResponse:
        ingredient = await self._lock_tracked_ingredient(ingredient_id)
        settings = await self._store_repo.ensure_default_settings()

        try:
            previous = ingredient.current_stock
            delta = payload.counted_stock - previous
            ingredient.current_stock = payload.counted_stock
            # A zero delta is still recorded as proof of the physical count
            movement = await self._repo.add_ingredient_movement(
                ingredient_id=ingredient.id,
                order_id=None,
                movement_type="RECONCILIATION",
                quantity_delta=delta,
                notes=payload.notes,
                created_by=actor.id,
            )
            await self._record_audit(
                actor,
                source_channel,
                action="INGREDIENT_STOCK_RECONCILED",
                entity_type="ingredient",
                entity_id=ingredient.id,
                details={
                    "previous_stock": previous,
                    "counted_stock": payload.counted_stock,
                    "delta": delta,
                    "notes": payload.notes,
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to reconcile ingredient stock.")
            raise

        await self.notify_stock_updated("ingredient", ingredient.id, settings=settings)
        return IngredientMovementResponse(
            movement_id=movement.id,
            ingredient_id=ingredient.id,
            movement_type="RECONCILIATION",
            quantity_delta=delta,
            previous_stock=previous,
            current_stock=ingredient.current_stock,
        )

    # Waste logs
    async def list_waste_logs(self, business_date: date | None) -> list[WasteLogResponse]:
        rows = await self._repo.list_waste_logs(business_date)
        return [WasteLogResponse.model_validate(row) for row in rows]

    async def create_waste_log(
        self,
        payload: WasteLogCreateRequest,
        actor: CurrentUserDTO,
        source_channel: AuditSourceChannel = "PWA",
    ) -> WasteLogResponse:
        settings = await self._store_repo.ensure_default_settings()
        if payload.ingredient_id is not None:
            ingredient = await self._repo.get_ingredient(payload.ingredient_id)
            if ingredient is None:
                await self._session.rollback()
                raise NotFoundError("El ingrediente no existe.")

        try:
            # Informational only: it never touches stock nor cash
            waste_log = await self._repo.add_waste_log(
                business_date=self._business_date(settings),
                waste_type=payload.waste_type,
                ingredient_id=payload.ingredient_id,
                quantity=payload.quantity,
                estimated_cost=payload.estimated_cost,
                reason=payload.reason,
                source_channel=source_channel,
                created_by=actor.id,
            )
            await self._record_audit(
                actor,
                source_channel,
                action="WASTE_LOG_CREATED",
                entity_type="waste_log",
                entity_id=waste_log.id,
                details={
                    "waste_type": payload.waste_type,
                    "quantity": f"{payload.quantity:.2f}",
                    "reason": payload.reason,
                },
            )
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            logger.exception("Integrity error while creating waste log.")
            raise ConflictError("No se pudo registrar la merma.") from exc
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to create waste log.")
            raise
        return WasteLogResponse.model_validate(waste_log)
