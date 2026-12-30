from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from app.core.exceptions import ConflictError, ValidationAppError
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.inventory.models import DoughBatch, DoughMovement, DoughStock, WasteLog
from app.modules.inventory.schemas import (
    DoughBatchCreateRequest,
    DoughBatchDiscardRequest,
    DoughBatchExtendRequest,
)
from app.modules.inventory.service import InventoryService
from app.modules.store.models import BusinessSettings
from app.realtime.ws_manager import WebSocketManager
from pydantic import ValidationError

NOW = datetime(2026, 12, 28, 21, 0, tzinfo=UTC)  # 16:00 Lima, business date 2026-12-28
TODAY = date(2026, 12, 28)


class FakeInventoryRepo:
    """In-memory stand-in for InventoryRepository covering dough operations."""

    def __init__(self) -> None:
        self.stocks: dict[UUID, DoughStock] = {}
        self.batches: list[DoughBatch] = []
        self.movements: list[DoughMovement] = []
        self.waste_logs: list[WasteLog] = []
        self._tick = 0

    def add_stock(self, size_code: str, current_stock: int = 0) -> DoughStock:
        stock = DoughStock(
            id=uuid4(),
            size_code=size_code,
            name=f"Masa {size_code}",
            slices_count=8,
            current_stock=current_stock,
            min_stock_alert=5,
        )
        self.stocks[stock.id] = stock
        return stock

    def seed_batch(
        self,
        stock: DoughStock,
        *,
        produced: date,
        qty: int,
        remaining: int | None = None,
        expires: date | None = None,
    ) -> DoughBatch:
        self._tick += 1
        expiry = expires or produced + timedelta(days=3)
        batch = DoughBatch(
            id=uuid4(),
            dough_stock_id=stock.id,
            produced_date=produced,
            original_expires_at=expiry,
            expires_at=expiry,
            initial_qty=qty,
            remaining_qty=qty if remaining is None else remaining,
            status="ACTIVE",
            created_by=uuid4(),
            created_at=NOW + timedelta(seconds=self._tick),
        )
        self.batches.append(batch)
        return batch

    async def get_dough_stock(self, dough_stock_id: UUID, *, for_update: bool = False):
        return self.stocks.get(dough_stock_id)

    async def get_dough_stock_by_size(self, size_code: str, *, for_update: bool = False):
        return next((s for s in self.stocks.values() if s.size_code == size_code), None)

    async def list_active_batches(self, dough_stock_id=None, *, for_update: bool = False):
        rows = [
            b
            for b in self.batches
            if b.status == "ACTIVE" and (dough_stock_id is None or b.dough_stock_id == dough_stock_id)
        ]
        return sorted(rows, key=lambda b: (b.produced_date, b.created_at))

    async def get_batch(self, batch_id: UUID, *, for_update: bool = False):
        return next((b for b in self.batches if b.id == batch_id), None)

    async def add_batch(self, **values):
        self._tick += 1
        batch = DoughBatch(id=uuid4(), created_at=NOW + timedelta(seconds=self._tick), **values)
        self.batches.append(batch)
        return batch

    async def add_dough_movement(self, **values):
        movement = DoughMovement(id=uuid4(), **values)
        self.movements.append(movement)
        return movement

    async def add_waste_log(self, **values):
        waste_log = WasteLog(id=uuid4(), created_at=NOW, **values)
        self.waste_logs.append(waste_log)
        return waste_log


def _settings() -> BusinessSettings:
    return BusinessSettings(
        id=1,
        timezone="America/Lima",
        business_day_cutoff_time=datetime(2026, 1, 1, 2, 0).time(),
        dough_shelf_life_days=3,
    )


def _actor(role: str = "CASHIER") -> CurrentUserDTO:
    return CurrentUserDTO(
        id=uuid4(),
        username=role.lower(),
        full_name=role,
        role=role,  # type: ignore[arg-type]
        is_active=True,
    )


def _make_service() -> tuple[InventoryService, FakeInventoryRepo, MagicMock, AsyncMock]:
    session = AsyncMock()
    ws_mgr = MagicMock(spec=WebSocketManager)
    ws_mgr.broadcast_event = AsyncMock()
    service = InventoryService(session, websocket_manager=ws_mgr, clock=lambda: NOW)
    repo = FakeInventoryRepo()
    store_repo = MagicMock()
    store_repo.ensure_default_settings = AsyncMock(return_value=_settings())
    audit = MagicMock()
    audit.record = AsyncMock()
    service._repo = repo  # type: ignore[assignment]
    service._store_repo = store_repo
    service._audit = audit
    return service, repo, ws_mgr, session


def _assert_stock_invariant(repo: FakeInventoryRepo, stock: DoughStock) -> None:
    active_sum = sum(
        b.remaining_qty
        for b in repo.batches
        if b.dough_stock_id == stock.id and b.status == "ACTIVE"
    )
    assert max(stock.current_stock, 0) == active_sum


@pytest.mark.asyncio
async def test_consume_fifo_drains_oldest_batch_first_and_marks_depleted() -> None:
    service, repo, _, _ = _make_service()
    stock = repo.add_stock("FAMILIAR", current_stock=10)
    oldest = repo.seed_batch(stock, produced=date(2026, 12, 26), qty=4)
    newest = repo.seed_batch(stock, produced=date(2026, 12, 27), qty=6)

    movements = await service.consume_dough_fifo(stock.id, 6, uuid4(), "SALE_FIFO", _actor())

    assert oldest.remaining_qty == 0
    assert oldest.status == "DEPLETED"
    assert newest.remaining_qty == 4
    assert newest.status == "ACTIVE"
    assert [(m.dough_batch_id, m.quantity_delta) for m in movements] == [
        (oldest.id, -4),
        (newest.id, -2),
    ]
    assert stock.current_stock == 4
    _assert_stock_invariant(repo, stock)


@pytest.mark.asyncio
async def test_consume_fifo_absorbs_deficit_without_error_and_goes_negative() -> None:
    service, repo, _, _ = _make_service()
    stock = repo.add_stock("MEDIUM", current_stock=2)
    batch = repo.seed_batch(stock, produced=date(2026, 12, 27), qty=2)

    movements = await service.consume_dough_fifo(stock.id, 5, None, "SALE_FIFO", _actor())

    assert batch.status == "DEPLETED"
    assert stock.current_stock == -3
    assert movements[-1].dough_batch_id is None
    assert movements[-1].quantity_delta == -3
    _assert_stock_invariant(repo, stock)


@pytest.mark.asyncio
async def test_consume_fifo_does_not_skip_expired_batches_automatically() -> None:
    service, repo, _, _ = _make_service()
    stock = repo.add_stock("PERSONAL", current_stock=3)
    expired = repo.seed_batch(
        stock,
        produced=date(2026, 12, 20),
        qty=3,
        expires=date(2026, 12, 23),
    )

    await service.consume_dough_fifo(stock.id, 1, None, "INTERNAL_USE", _actor())

    assert expired.remaining_qty == 2


@pytest.mark.asyncio
async def test_consume_fifo_rejects_invalid_quantity_and_movement_type() -> None:
    service, repo, _, _ = _make_service()
    stock = repo.add_stock("PERSONAL", current_stock=3)

    with pytest.raises(ValidationAppError):
        await service.consume_dough_fifo(stock.id, 0, None, "SALE_FIFO", _actor())
    with pytest.raises(ValidationAppError):
        await service.consume_dough_fifo(stock.id, 1, None, "PRODUCTION", _actor())


@pytest.mark.asyncio
async def test_register_batch_exact_deficit_is_born_depleted() -> None:
    service, repo, ws_mgr, session = _make_service()
    stock = repo.add_stock("FAMILIAR", current_stock=-10)

    result = await service.register_dough_batch(
        DoughBatchCreateRequest(size_code="FAMILIAR", produced_date=TODAY, initial_qty=10),
        _actor(),
    )

    assert result.status == "DEPLETED"
    assert result.remaining_qty == 0
    assert stock.current_stock == 0
    assert result.stock_current_stock == 0
    assert repo.movements[-1].movement_type == "PRODUCTION"
    assert repo.movements[-1].quantity_delta == 10
    _assert_stock_invariant(repo, stock)
    session.commit.assert_awaited_once()
    ws_mgr.broadcast_event.assert_awaited_once()
    assert ws_mgr.broadcast_event.await_args.kwargs["event"] == "stock.updated"


@pytest.mark.asyncio
async def test_register_batch_partial_deficit_leaves_active_remainder() -> None:
    service, repo, _, _ = _make_service()
    stock = repo.add_stock("FAMILIAR", current_stock=-10)

    result = await service.register_dough_batch(
        DoughBatchCreateRequest(size_code="FAMILIAR", produced_date=TODAY, initial_qty=12),
        _actor(),
    )

    assert result.status == "ACTIVE"
    assert result.remaining_qty == 2
    assert stock.current_stock == 2
    _assert_stock_invariant(repo, stock)


@pytest.mark.asyncio
async def test_register_batch_computes_expiry_from_shelf_life_and_normal_stock() -> None:
    service, repo, _, _ = _make_service()
    stock = repo.add_stock("PERSONAL", current_stock=4)
    repo.seed_batch(stock, produced=date(2026, 12, 27), qty=4)

    result = await service.register_dough_batch(
        DoughBatchCreateRequest(size_code="PERSONAL", produced_date=TODAY, initial_qty=8),
        _actor(),
    )

    assert result.expires_at == date(2026, 12, 31)
    assert result.original_expires_at == result.expires_at
    assert result.remaining_qty == 8
    assert stock.current_stock == 12
    _assert_stock_invariant(repo, stock)


def test_batch_create_request_rejects_non_positive_quantity() -> None:
    with pytest.raises(ValidationError):
        DoughBatchCreateRequest(size_code="FAMILIAR", produced_date=TODAY, initial_qty=0)


@pytest.mark.asyncio
async def test_extend_batch_keeps_original_expiry_and_records_zero_delta_movement() -> None:
    service, repo, _, _ = _make_service()
    stock = repo.add_stock("FAMILIAR", current_stock=5)
    batch = repo.seed_batch(stock, produced=date(2026, 12, 24), qty=5)
    original = batch.original_expires_at

    result = await service.extend_dough_batch(
        batch.id,
        DoughBatchExtendRequest(new_expires_at=date(2027, 1, 2), reason="Conservado en frío"),
        _actor("ADMIN"),
    )

    assert result.expires_at == date(2027, 1, 2)
    assert batch.original_expires_at == original
    assert repo.movements[-1].movement_type == "EXPIRY_EXTENDED"
    assert repo.movements[-1].quantity_delta == 0
    assert stock.current_stock == 5


@pytest.mark.asyncio
async def test_extend_batch_rejects_date_before_current_business_date() -> None:
    service, repo, _, session = _make_service()
    stock = repo.add_stock("FAMILIAR", current_stock=5)
    batch = repo.seed_batch(stock, produced=date(2026, 12, 20), qty=5)

    with pytest.raises(ValidationAppError):
        await service.extend_dough_batch(
            batch.id,
            DoughBatchExtendRequest(new_expires_at=date(2026, 12, 27), reason="x"),
            _actor("ADMIN"),
        )
    session.rollback.assert_awaited()


@pytest.mark.asyncio
async def test_discard_batch_subtracts_remaining_and_logs_waste() -> None:
    service, repo, _, _ = _make_service()
    stock = repo.add_stock("FAMILIAR", current_stock=9)
    batch = repo.seed_batch(stock, produced=date(2026, 12, 20), qty=10, remaining=4)
    repo.seed_batch(stock, produced=date(2026, 12, 27), qty=5)

    result = await service.discard_dough_batch(
        batch.id,
        DoughBatchDiscardRequest(waste_type="DOUGH_EXPIRED", reason="Lote vencido"),
        _actor(),
    )

    assert batch.status == "DISCARDED"
    assert batch.remaining_qty == 0
    assert stock.current_stock == 5
    assert result.batch.status == "DISCARDED"
    assert repo.movements[-1].movement_type == "WASTE_DISCARD"
    assert repo.movements[-1].quantity_delta == -4
    assert repo.waste_logs[-1].waste_type == "DOUGH_EXPIRED"
    assert int(repo.waste_logs[-1].quantity) == 4
    assert repo.waste_logs[-1].dough_batch_id == batch.id
    _assert_stock_invariant(repo, stock)


@pytest.mark.asyncio
async def test_discard_batch_rejects_already_depleted_batch() -> None:
    service, repo, _, _ = _make_service()
    stock = repo.add_stock("FAMILIAR", current_stock=0)
    batch = repo.seed_batch(stock, produced=date(2026, 12, 20), qty=3, remaining=0)
    batch.status = "DEPLETED"

    with pytest.raises(ConflictError):
        await service.discard_dough_batch(
            batch.id,
            DoughBatchDiscardRequest(waste_type="DOUGH_DAMAGED", reason="x"),
            _actor(),
        )


@pytest.mark.asyncio
async def test_summary_flags_expired_pending_review_and_negative_stock() -> None:
    service, repo, _, _ = _make_service()
    stock = repo.add_stock("FAMILIAR", current_stock=3)
    repo.seed_batch(stock, produced=date(2026, 12, 20), qty=3, expires=date(2026, 12, 23))
    repo.add_stock("PERSONAL", current_stock=-1)

    async def _list_dough_stocks():
        return sorted(repo.stocks.values(), key=lambda s: s.size_code)

    async def _empty():
        return []

    repo.list_dough_stocks = _list_dough_stocks  # type: ignore[attr-defined]
    repo.list_box_stocks = _empty  # type: ignore[attr-defined]
    repo.list_tracked_ingredients = _empty  # type: ignore[attr-defined]

    summary = await service.get_summary()

    assert summary.badges.has_expired_dough_batches is True
    assert summary.badges.has_negative_stock is True
    familiar = next(s for s in summary.dough_stocks if s.size_code == "FAMILIAR")
    assert familiar.active_batches[0].is_expired_pending_review is True
