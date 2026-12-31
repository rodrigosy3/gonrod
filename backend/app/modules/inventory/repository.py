from collections.abc import Sequence
from datetime import date
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Ingredient, IngredientSizeStandard
from app.modules.inventory.models import (
    BoxMovement,
    BoxStock,
    DoughBatch,
    DoughMovement,
    DoughStock,
    IngredientMovement,
    WasteLog,
)


class InventoryRepository:
    """Data access layer for dough, boxes, ingredient stock, movements and waste logs."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # Dough stocks and batches
    async def list_dough_stocks(self) -> list[DoughStock]:
        stmt = select(DoughStock).order_by(DoughStock.slices_count.asc())
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_dough_stock(
        self,
        dough_stock_id: UUID,
        *,
        for_update: bool = False,
    ) -> DoughStock | None:
        stmt = select(DoughStock).where(DoughStock.id == dough_stock_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_dough_stock_by_size(
        self,
        size_code: str,
        *,
        for_update: bool = False,
    ) -> DoughStock | None:
        stmt = select(DoughStock).where(DoughStock.size_code == size_code)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_active_batches(
        self,
        dough_stock_id: UUID | None = None,
        *,
        for_update: bool = False,
    ) -> list[DoughBatch]:
        stmt = select(DoughBatch).where(DoughBatch.status == "ACTIVE")
        if dough_stock_id is not None:
            stmt = stmt.where(DoughBatch.dough_stock_id == dough_stock_id)
        stmt = stmt.order_by(DoughBatch.produced_date.asc(), DoughBatch.created_at.asc())
        if for_update:
            stmt = stmt.with_for_update()
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_batch(self, batch_id: UUID, *, for_update: bool = False) -> DoughBatch | None:
        stmt = select(DoughBatch).where(DoughBatch.id == batch_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_recoverable_batches_for_order(
        self,
        order_id: UUID,
        dough_stock_id: UUID,
        *,
        for_update: bool = False,
    ) -> list[DoughBatch]:
        subq = (
            select(DoughMovement.dough_batch_id)
            .where(
                DoughMovement.order_id == order_id,
                DoughMovement.dough_stock_id == dough_stock_id,
                DoughMovement.dough_batch_id.is_not(None),
                DoughMovement.movement_type.in_(("SALE_FIFO", "INTERNAL_USE")),
            )
            .distinct()
        )
        stmt = (
            select(DoughBatch)
            .where(
                DoughBatch.id.in_(subq),
                DoughBatch.status.in_(("ACTIVE", "DEPLETED")),
                DoughBatch.remaining_qty < DoughBatch.initial_qty,
            )
            .order_by(DoughBatch.produced_date.desc(), DoughBatch.created_at.desc())
        )
        if for_update:
            stmt = stmt.with_for_update()
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_recoverable_batches_for_stock(
        self,
        dough_stock_id: UUID,
        *,
        for_update: bool = False,
    ) -> list[DoughBatch]:
        stmt = (
            select(DoughBatch)
            .where(
                DoughBatch.dough_stock_id == dough_stock_id,
                DoughBatch.status.in_(("ACTIVE", "DEPLETED")),
                DoughBatch.remaining_qty < DoughBatch.initial_qty,
            )
            .order_by(DoughBatch.produced_date.desc(), DoughBatch.created_at.desc())
        )
        if for_update:
            stmt = stmt.with_for_update()
        return list((await self._session.execute(stmt)).scalars().all())

    async def add_batch(self, **values: object) -> DoughBatch:
        batch = DoughBatch(id=uuid4(), **values)
        self._session.add(batch)
        await self._session.flush()
        return batch

    async def add_dough_movement(self, **values: object) -> DoughMovement:
        movement = DoughMovement(id=uuid4(), **values)
        self._session.add(movement)
        await self._session.flush()
        return movement

    # Boxes
    async def list_box_stocks(self) -> list[BoxStock]:
        stmt = select(BoxStock).order_by(BoxStock.name.asc())
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_box_stock_by_size(
        self,
        size_code: str,
        *,
        for_update: bool = False,
    ) -> BoxStock | None:
        stmt = select(BoxStock).where(BoxStock.size_code == size_code)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def add_box_movement(self, **values: object) -> BoxMovement:
        movement = BoxMovement(id=uuid4(), **values)
        self._session.add(movement)
        await self._session.flush()
        return movement

    # Ingredients
    async def list_tracked_ingredients(self, *, for_update: bool = False) -> list[Ingredient]:
        stmt = (
            select(Ingredient)
            .where(Ingredient.tracks_stock.is_(True), Ingredient.is_active.is_(True))
            .order_by(Ingredient.id.asc() if for_update else Ingredient.name.asc())
        )
        if for_update:
            stmt = stmt.with_for_update()
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_ingredient(
        self,
        ingredient_id: UUID,
        *,
        for_update: bool = False,
    ) -> Ingredient | None:
        stmt = select(Ingredient).where(Ingredient.id == ingredient_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_standards(
        self,
        ingredient_ids: Sequence[UUID],
    ) -> list[IngredientSizeStandard]:
        if not ingredient_ids:
            return []
        stmt = select(IngredientSizeStandard).where(
            IngredientSizeStandard.ingredient_id.in_(ingredient_ids)
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_ingredient_by_name(self, name: str) -> Ingredient | None:
        stmt = select(Ingredient).where(Ingredient.name == name)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def add_ingredient_movement(self, **values: object) -> IngredientMovement:
        movement = IngredientMovement(id=uuid4(), **values)
        self._session.add(movement)
        await self._session.flush()
        return movement

    # Waste logs
    async def add_waste_log(self, **values: object) -> WasteLog:
        waste_log = WasteLog(id=uuid4(), **values)
        self._session.add(waste_log)
        await self._session.flush()
        return waste_log

    async def list_waste_logs(self, business_date: date | None) -> list[WasteLog]:
        stmt = select(WasteLog).order_by(WasteLog.created_at.desc())
        if business_date is not None:
            stmt = stmt.where(WasteLog.business_date == business_date)
        return list((await self._session.execute(stmt)).scalars().all())
