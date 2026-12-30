from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from app.core.exceptions import ConflictError, NotFoundError, ValidationAppError
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.catalog.models import Ingredient, IngredientSizeStandard
from app.modules.inventory.models import (
    BoxMovement,
    BoxStock,
    IngredientMovement,
    WasteLog,
)
from app.modules.inventory.schemas import (
    BoxMovementCreateRequest,
    IngredientMoldsRequest,
    IngredientReconcileRequest,
    WasteLogCreateRequest,
)
from app.modules.inventory.service import InventoryService
from app.modules.store.models import BusinessSettings
from app.realtime.ws_manager import WebSocketManager
from pydantic import ValidationError

NOW = datetime(2026, 12, 28, 21, 0, tzinfo=UTC)


class FakeIngredientRepo:
    """In-memory stand-in for InventoryRepository covering ingredients, boxes and waste."""

    def __init__(self) -> None:
        self.ingredients: dict[UUID, Ingredient] = {}
        self.standards: list[IngredientSizeStandard] = []
        self.ingredient_movements: list[IngredientMovement] = []
        self.box_stocks: dict[str, BoxStock] = {}
        self.box_movements: list[BoxMovement] = []
        self.waste_logs: list[WasteLog] = []

    def add_ingredient(
        self,
        name: str,
        *,
        tracks_stock: bool = True,
        current_stock: int = 0,
        standards: dict[str, int] | None = None,
    ) -> Ingredient:
        ingredient = Ingredient(
            id=uuid4(),
            name=name,
            tracks_stock=tracks_stock,
            stock_unit="GRAMS",
            current_stock=current_stock,
            min_stock_alert=1500,
            notify_low_stock=True,
            is_active=True,
        )
        self.ingredients[ingredient.id] = ingredient
        for portion, qty in (standards or {}).items():
            self.standards.append(
                IngredientSizeStandard(
                    id=uuid4(),
                    ingredient_id=ingredient.id,
                    portion_code=portion,
                    standard_qty=qty,
                )
            )
        return ingredient

    async def list_tracked_ingredients(self, *, for_update: bool = False):
        return [i for i in self.ingredients.values() if i.tracks_stock and i.is_active]

    async def get_standards(self, ingredient_ids):
        return [s for s in self.standards if s.ingredient_id in set(ingredient_ids)]

    async def get_ingredient(self, ingredient_id: UUID, *, for_update: bool = False):
        return self.ingredients.get(ingredient_id)

    async def add_ingredient_movement(self, **values):
        movement = IngredientMovement(id=uuid4(), **values)
        self.ingredient_movements.append(movement)
        return movement

    async def get_box_stock_by_size(self, size_code: str, *, for_update: bool = False):
        return self.box_stocks.get(size_code)

    async def add_box_movement(self, **values):
        movement = BoxMovement(id=uuid4(), **values)
        self.box_movements.append(movement)
        return movement

    async def add_waste_log(self, **values):
        waste_log = WasteLog(id=uuid4(), created_at=NOW, **values)
        self.waste_logs.append(waste_log)
        return waste_log


def _actor(role: str = "CASHIER") -> CurrentUserDTO:
    return CurrentUserDTO(
        id=uuid4(),
        username=role.lower(),
        full_name=role,
        role=role,  # type: ignore[arg-type]
        is_active=True,
    )


def _make_service() -> tuple[InventoryService, FakeIngredientRepo, AsyncMock, MagicMock]:
    session = AsyncMock()
    ws_mgr = MagicMock(spec=WebSocketManager)
    ws_mgr.broadcast_event = AsyncMock()
    service = InventoryService(session, websocket_manager=ws_mgr, clock=lambda: NOW)
    repo = FakeIngredientRepo()
    store_repo = MagicMock()
    store_repo.ensure_default_settings = AsyncMock(
        return_value=BusinessSettings(
            id=1,
            timezone="America/Lima",
            business_day_cutoff_time=datetime(2026, 1, 1, 2, 0).time(),
            dough_shelf_life_days=3,
        )
    )
    audit = MagicMock()
    audit.record = AsyncMock()
    service._repo = repo  # type: ignore[assignment]
    service._store_repo = store_repo
    service._audit = audit
    return service, repo, session, ws_mgr


def _cheese(repo: FakeIngredientRepo, current_stock: int = 5000) -> Ingredient:
    return repo.add_ingredient(
        "Queso Mozzarella",
        current_stock=current_stock,
        standards={"PERSONAL": 60, "MEDIUM": 155, "FAMILIAR": 250, "EXTRA_PORTION": 60},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(("size_code", "grams"), [("PERSONAL", 60), ("MEDIUM", 155), ("FAMILIAR", 250)])
async def test_cheese_consumption_uses_standard_grams_per_size(size_code: str, grams: int) -> None:
    service, repo, _, _ = _make_service()
    cheese = _cheese(repo)

    consumed = await service.consume_tracked_ingredients_for_pizza(
        size_code, 0, [], uuid4(), "SALE_AUTO", _actor()
    )

    assert consumed == [(cheese.id, grams)]
    assert cheese.current_stock == 5000 - grams
    assert repo.ingredient_movements[-1].quantity_delta == -grams
    assert repo.ingredient_movements[-1].movement_type == "SALE_AUTO"


@pytest.mark.asyncio
async def test_extra_cheese_adds_extra_portions_and_stock_can_go_negative() -> None:
    service, repo, _, _ = _make_service()
    cheese = _cheese(repo, current_stock=100)

    await service.consume_tracked_ingredients_for_pizza(
        "FAMILIAR", 2, [], None, "SALE_AUTO", _actor()
    )

    assert cheese.current_stock == 100 - (250 + 2 * 60)
    assert cheese.current_stock < 0


@pytest.mark.asyncio
async def test_consumption_ignores_untracked_ingredients_and_missing_standards() -> None:
    service, repo, _, _ = _make_service()
    _cheese(repo)
    repo.add_ingredient("Jamón", tracks_stock=False, standards={"PERSONAL": 30})
    repo.add_ingredient("Tocino", tracks_stock=True)

    consumed = await service.consume_tracked_ingredients_for_pizza(
        "PERSONAL", 0, [], None, "INTERNAL_USE", _actor()
    )

    assert len(consumed) == 1
    assert len(repo.ingredient_movements) == 1


@pytest.mark.asyncio
async def test_consumption_rejects_negative_extra_cheese_and_bad_movement_type() -> None:
    service, repo, _, _ = _make_service()
    _cheese(repo)

    with pytest.raises(ValidationAppError):
        await service.consume_tracked_ingredients_for_pizza(
            "PERSONAL", -1, [], None, "SALE_AUTO", _actor()
        )
    with pytest.raises(ValidationAppError):
        await service.consume_tracked_ingredients_for_pizza(
            "PERSONAL", 0, [], None, "PURCHASE_MOLD", _actor()
        )


@pytest.mark.asyncio
async def test_register_molds_sums_weights_and_stores_breakdown() -> None:
    service, repo, session, ws_mgr = _make_service()
    cheese = _cheese(repo, current_stock=500)

    result = await service.register_ingredient_molds(
        cheese.id,
        IngredientMoldsRequest(mold_weights_grams=[1190, 1225, 1200], notes="3 moldes proveedor"),
        _actor(),
    )

    assert result.quantity_delta == 3615
    assert result.previous_stock == 500
    assert cheese.current_stock == 4115
    movement = repo.ingredient_movements[-1]
    assert movement.movement_type == "PURCHASE_MOLD"
    assert "1190 g" in (movement.notes or "")
    assert "1225 g" in (movement.notes or "")
    assert "3 moldes proveedor" in (movement.notes or "")
    session.commit.assert_awaited_once()
    ws_mgr.broadcast_event.assert_awaited_once()


def test_molds_request_rejects_non_positive_weights_and_empty_list() -> None:
    with pytest.raises(ValidationError):
        IngredientMoldsRequest(mold_weights_grams=[1200, 0])
    with pytest.raises(ValidationError):
        IngredientMoldsRequest(mold_weights_grams=[])


@pytest.mark.asyncio
async def test_register_molds_rejects_untracked_and_unknown_ingredient() -> None:
    service, repo, session, _ = _make_service()
    ham = repo.add_ingredient("Jamón", tracks_stock=False)

    with pytest.raises(ConflictError):
        await service.register_ingredient_molds(
            ham.id, IngredientMoldsRequest(mold_weights_grams=[100]), _actor()
        )
    with pytest.raises(NotFoundError):
        await service.register_ingredient_molds(
            uuid4(), IngredientMoldsRequest(mold_weights_grams=[100]), _actor()
        )
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_reconcile_sets_counted_stock_and_records_signed_delta() -> None:
    service, repo, _, _ = _make_service()
    cheese = _cheese(repo, current_stock=3500)

    result = await service.reconcile_ingredient_stock(
        cheese.id, IngredientReconcileRequest(counted_stock=3150, notes="Pesaje cierre"), _actor("ADMIN")
    )

    assert result.quantity_delta == -350
    assert cheese.current_stock == 3150
    assert repo.ingredient_movements[-1].movement_type == "RECONCILIATION"


@pytest.mark.asyncio
async def test_reconcile_with_zero_delta_still_records_count_evidence() -> None:
    service, repo, _, _ = _make_service()
    cheese = _cheese(repo, current_stock=2000)

    await service.reconcile_ingredient_stock(
        cheese.id, IngredientReconcileRequest(counted_stock=2000), _actor("ADMIN")
    )

    assert len(repo.ingredient_movements) == 1
    assert repo.ingredient_movements[0].quantity_delta == 0
    assert cheese.current_stock == 2000


@pytest.mark.asyncio
async def test_reconcile_rolls_back_when_persistence_fails() -> None:
    service, repo, session, ws_mgr = _make_service()
    cheese = _cheese(repo, current_stock=2000)
    service._audit.record = AsyncMock(side_effect=RuntimeError("audit down"))  # type: ignore[attr-defined]

    with pytest.raises(RuntimeError):
        await service.reconcile_ingredient_stock(
            cheese.id, IngredientReconcileRequest(counted_stock=10), _actor("ADMIN")
        )

    session.rollback.assert_awaited()
    session.commit.assert_not_awaited()
    ws_mgr.broadcast_event.assert_not_awaited()


# Boxes and waste logs
def test_box_request_validates_delta_sign_per_movement_type() -> None:
    with pytest.raises(ValidationError):
        BoxMovementCreateRequest(size_code="MEDIUM", movement_type="DAMAGED", quantity_delta=3)
    with pytest.raises(ValidationError):
        BoxMovementCreateRequest(size_code="MEDIUM", movement_type="RESTOCK", quantity_delta=-3)
    with pytest.raises(ValidationError):
        BoxMovementCreateRequest(size_code="MEDIUM", movement_type="ADJUSTMENT", quantity_delta=0)
    assert BoxMovementCreateRequest(
        size_code="MEDIUM", movement_type="ADJUSTMENT", quantity_delta=-2
    )


@pytest.mark.asyncio
async def test_damaged_boxes_reduce_stock_and_create_waste_log() -> None:
    service, repo, _, _ = _make_service()
    repo.box_stocks["MEDIUM"] = BoxStock(
        id=uuid4(), size_code="MEDIUM", name="Caja Mediana", current_stock=10, min_stock_alert=20
    )

    result = await service.register_box_movement(
        BoxMovementCreateRequest(
            size_code="MEDIUM", movement_type="DAMAGED", quantity_delta=-3, notes="Humedad"
        ),
        _actor(),
    )

    assert result.current_stock == 7
    assert result.waste_log_id is not None
    assert repo.waste_logs[-1].waste_type == "BOX_DAMAGED"
    assert int(repo.waste_logs[-1].quantity) == 3
    assert repo.waste_logs[-1].reason == "Humedad"


@pytest.mark.asyncio
async def test_restock_increases_box_stock_without_waste_and_allows_negative_adjustment() -> None:
    service, repo, _, _ = _make_service()
    box = BoxStock(
        id=uuid4(), size_code="FAMILIAR", name="Caja Familiar", current_stock=2, min_stock_alert=20
    )
    repo.box_stocks["FAMILIAR"] = box

    restock = await service.register_box_movement(
        BoxMovementCreateRequest(size_code="FAMILIAR", movement_type="RESTOCK", quantity_delta=50),
        _actor(),
    )
    assert restock.current_stock == 52
    assert restock.waste_log_id is None
    assert repo.waste_logs == []

    await service.register_box_movement(
        BoxMovementCreateRequest(size_code="FAMILIAR", movement_type="ADJUSTMENT", quantity_delta=-60),
        _actor(),
    )
    assert box.current_stock == -8


def test_waste_log_request_requires_ingredient_when_spoiled() -> None:
    with pytest.raises(ValidationError):
        WasteLogCreateRequest(waste_type="INGREDIENT_SPOILED", quantity="1.00", reason="Moho")
    with pytest.raises(ValidationError):
        WasteLogCreateRequest(waste_type="DOUGH_EXPIRED", quantity="1.00", reason="x")  # type: ignore[arg-type]
    assert WasteLogCreateRequest(waste_type="OTHER", quantity="2.50", reason="Se cayó una bandeja")


@pytest.mark.asyncio
async def test_create_waste_log_is_informational_and_keeps_stock_untouched() -> None:
    service, repo, _, _ = _make_service()
    cheese = _cheese(repo, current_stock=1000)

    result = await service.create_waste_log(
        WasteLogCreateRequest(
            waste_type="INGREDIENT_SPOILED",
            quantity="150",
            reason="Queso con moho",
            ingredient_id=cheese.id,
        ),
        _actor(),
    )

    assert result.waste_type == "INGREDIENT_SPOILED"
    assert cheese.current_stock == 1000
    assert repo.ingredient_movements == []
    assert repo.waste_logs[-1].source_channel == "PWA"
