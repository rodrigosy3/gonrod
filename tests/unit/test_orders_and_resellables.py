from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from app.core.database import Base
from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    ValidationAppError,
)
from app.main import create_app
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.cash.models import Payment
from app.modules.catalog.models import (
    Ingredient,
    IngredientSizeStandard,
    Product,
    ProductVariant,
)
from app.modules.inventory.models import (
    BoxMovement,
    BoxStock,
    DoughBatch,
    DoughMovement,
    DoughStock,
    IngredientMovement,
    WasteLog,
)
from app.modules.inventory.service import InventoryService
from app.modules.lookup.schemas import DocumentLookupResult
from app.modules.orders.models import (
    Order,
    OrderItem,
    OrderItemIngredient,
    ResellableItem,
)
from app.modules.orders.router import get_order_service
from app.modules.orders.schemas import (
    CustomBaseIngredientInput,
    ExtraIngredientInput,
    OrderCancelRequest,
    OrderCreateRequest,
    OrderItemCreateInput,
    OrderOperationalStatusUpdateRequest,
    PaymentCreateInput,
    PizzaUnitDispositionInput,
    ResellableDiscardRequest,
)
from app.modules.orders.service import OrderService
from app.modules.store.models import BusinessSettings, StorePause, StoreSession
from app.realtime.ws_manager import WebSocketManager
from fastapi.testclient import TestClient
from pydantic import ValidationError

NOW = datetime(2026, 12, 30, 22, 0, tzinfo=UTC)  # 17:00 Lima -> business_date 2026-12-30
TODAY = date(2026, 12, 30)


def _actor(role: str = "CASHIER") -> CurrentUserDTO:
    return CurrentUserDTO(
        id=uuid4(),
        username=role.lower(),
        full_name=role.title(),
        role=role,  # type: ignore[arg-type]
        is_active=True,
    )


class InMemoryWorld:
    """In-memory relational test harness wiring OrderService and InventoryService."""

    def __init__(self) -> None:
        self.now = NOW
        self.settings = BusinessSettings(
            id=1,
            timezone="America/Lima",
            business_day_cutoff_time=datetime(2026, 1, 1, 2, 0).time(),
            default_opening_cash=Decimal("50.00"),
            dough_shelf_life_days=3,
        )
        self.active_session: StoreSession | None = StoreSession(
            id=uuid4(),
            business_date=TODAY,
            opening_cash_amount=Decimal("50.00"),
            opened_at=NOW - timedelta(hours=1),
            opened_by=uuid4(),
        )
        self.active_pause: StorePause | None = None

        self.dough_stocks: dict[UUID, DoughStock] = {}
        self.dough_batches: list[DoughBatch] = []
        self.dough_movements: list[DoughMovement] = []
        self.box_stocks: dict[str, BoxStock] = {}
        self.box_movements: list[BoxMovement] = []
        self.ingredients: dict[UUID, Ingredient] = {}
        self.standards: list[IngredientSizeStandard] = []
        self.ingredient_movements: list[IngredientMovement] = []
        self.waste_logs: list[WasteLog] = []

        self.products: dict[UUID, Product] = {}
        self.variants: dict[UUID, ProductVariant] = {}

        self.orders: dict[UUID, Order] = {}
        self.order_items: dict[UUID, OrderItem] = {}
        self.order_item_ingredients: list[OrderItemIngredient] = []
        self.payments: dict[UUID, Payment] = {}
        self.resellables: dict[UUID, ResellableItem] = {}
        self._tick = 0

        self._seed_catalog_and_stock()

    def _seed_catalog_and_stock(self) -> None:
        for size, slices in (("PERSONAL", 4), ("MEDIUM", 6), ("FAMILIAR", 8)):
            ds = DoughStock(
                id=uuid4(),
                size_code=size,
                name=f"Masa {size}",
                slices_count=slices,
                current_stock=10,
                min_stock_alert=5,
            )
            self.dough_stocks[ds.id] = ds
            self.dough_batches.append(
                DoughBatch(
                    id=uuid4(),
                    dough_stock_id=ds.id,
                    produced_date=TODAY,
                    original_expires_at=TODAY + timedelta(days=3),
                    expires_at=TODAY + timedelta(days=3),
                    initial_qty=10,
                    remaining_qty=10,
                    status="ACTIVE",
                    created_by=uuid4(),
                    created_at=NOW,
                )
            )
            bs = BoxStock(
                id=uuid4(),
                size_code=size,
                name=f"Caja {size}",
                current_stock=20,
                min_stock_alert=5,
            )
            self.box_stocks[size] = bs

        # Cheese with standards
        self.cheese = Ingredient(
            id=uuid4(),
            name="Queso Mozzarella",
            is_custom_option=False,
            is_extra_option=False,
            extra_price=Decimal("2.00"),
            tracks_stock=True,
            stock_unit="GRAMS",
            current_stock=5000,
            min_stock_alert=1500,
            notify_low_stock=True,
            is_active=True,
        )
        self.ingredients[self.cheese.id] = self.cheese
        for portion, qty in (
            ("PERSONAL", 60),
            ("MEDIUM", 155),
            ("FAMILIAR", 250),
            ("EXTRA_PORTION", 60),
        ):
            self.standards.append(
                IngredientSizeStandard(
                    id=uuid4(),
                    ingredient_id=self.cheese.id,
                    portion_code=portion,
                    standard_qty=qty,
                )
            )

        self.sauce = Ingredient(
            id=uuid4(),
            name="Salsa de tomate",
            is_custom_option=False,
            is_extra_option=False,
            extra_price=Decimal("2.00"),
            tracks_stock=False,
            stock_unit="GRAMS",
            current_stock=0,
            min_stock_alert=0,
            notify_low_stock=False,
            is_active=True,
        )
        self.ingredients[self.sauce.id] = self.sauce

        self.custom_options: list[Ingredient] = []
        for name in ("Jamón", "Piña", "Pepperoni", "Champiñones", "Tocino"):
            ing = Ingredient(
                id=uuid4(),
                name=name,
                is_custom_option=True,
                is_extra_option=True,
                extra_price=Decimal("2.00"),
                tracks_stock=False,
                stock_unit="GRAMS",
                current_stock=0,
                min_stock_alert=0,
                notify_low_stock=False,
                is_active=True,
            )
            self.ingredients[ing.id] = ing
            self.custom_options.append(ing)

        dough_by_size = {s.size_code: s.id for s in self.dough_stocks.values()}

        # Americana, Pepperoni, Personalizada, Caja Adicional (inactive), Gaseosa
        self.americana_variants = self._add_pizza(
            "Americana",
            "PIZZA",
            {"PERSONAL": "12.00", "MEDIUM": "20.00", "FAMILIAR": "38.00"},
            dough_by_size,
        )
        self.pepperoni_variants = self._add_pizza(
            "Pepperoni",
            "PIZZA",
            {"PERSONAL": "17.00", "MEDIUM": "27.00", "FAMILIAR": "45.00"},
            dough_by_size,
        )
        self.custom_variants = self._add_pizza(
            "Personalizada",
            "CUSTOM_PIZZA",
            {"PERSONAL": "17.00", "MEDIUM": "27.00", "FAMILIAR": "48.00"},
            dough_by_size,
            customizable=True,
            limit=4,
        )

        box_prod = Product(
            id=uuid4(),
            category="BOX_EXTRA",
            name="Caja Adicional",
            is_customizable=False,
            included_ingredients_limit=0,
            sort_order=110,
            is_active=True,
        )
        self.products[box_prod.id] = box_prod
        self.box_extra_familiar = ProductVariant(
            id=uuid4(),
            product_id=box_prod.id,
            size_code="FAMILIAR",
            dough_stock_id=None,
            box_stock_id=self.box_stocks["FAMILIAR"].id,
            price=Decimal("0.00"),
            is_active=False,  # Deviation #1 from Handoff 02
        )
        self.variants[self.box_extra_familiar.id] = self.box_extra_familiar

        bev_prod = Product(
            id=uuid4(),
            category="BEVERAGE",
            name="Gaseosa 1.5L",
            is_customizable=False,
            included_ingredients_limit=0,
            sort_order=120,
            is_active=True,
        )
        self.products[bev_prod.id] = bev_prod
        self.beverage_variant = ProductVariant(
            id=uuid4(),
            product_id=bev_prod.id,
            size_code=None,
            dough_stock_id=None,
            box_stock_id=None,
            price=Decimal("8.00"),
            is_active=True,
        )
        self.variants[self.beverage_variant.id] = self.beverage_variant

    def _add_pizza(
        self,
        name: str,
        category: str,
        prices: dict[str, str],
        dough_by_size: dict[str, UUID],
        *,
        customizable: bool = False,
        limit: int = 0,
    ) -> dict[str, ProductVariant]:
        prod = Product(
            id=uuid4(),
            category=category,
            name=name,
            is_customizable=customizable,
            included_ingredients_limit=limit,
            sort_order=10,
            is_active=True,
        )
        self.products[prod.id] = prod
        out: dict[str, ProductVariant] = {}
        for size, price in prices.items():
            v = ProductVariant(
                id=uuid4(),
                product_id=prod.id,
                size_code=size,
                dough_stock_id=dough_by_size[size],
                box_stock_id=None,
                price=Decimal(price),
                is_active=True,
            )
            self.variants[v.id] = v
            out[size] = v
        return out

    # StoreRepo methods
    async def ensure_default_settings(self) -> BusinessSettings:
        return self.settings

    async def get_active_session(self, *, for_update: bool = False) -> StoreSession | None:
        return self.active_session

    async def get_active_pause(self, *, for_update: bool = False) -> StorePause | None:
        return self.active_pause

    # CatalogRepo methods
    async def get_variant(self, variant_id: UUID, *, for_update: bool = False):
        return self.variants.get(variant_id)

    async def get_product(self, product_id: UUID, *, for_update: bool = False):
        return self.products.get(product_id)

    async def get_ingredients_by_ids(self, ingredient_ids):
        wanted = set(ingredient_ids)
        return [i for i in self.ingredients.values() if i.id in wanted]

    # InventoryRepo methods
    async def list_dough_stocks(self):
        return list(self.dough_stocks.values())

    async def get_dough_stock(self, dough_stock_id: UUID, *, for_update: bool = False):
        return self.dough_stocks.get(dough_stock_id)

    async def get_dough_stock_by_size(self, size_code: str, *, for_update: bool = False):
        return next((s for s in self.dough_stocks.values() if s.size_code == size_code), None)

    async def list_active_batches(self, dough_stock_id=None, *, for_update: bool = False):
        rows = [
            b
            for b in self.dough_batches
            if b.status == "ACTIVE"
            and (dough_stock_id is None or b.dough_stock_id == dough_stock_id)
        ]
        return sorted(rows, key=lambda b: (b.produced_date, b.created_at))

    async def list_recoverable_batches_for_order(
        self,
        order_id: UUID,
        dough_stock_id: UUID,
        *,
        for_update: bool = False,
    ):
        batch_ids = {
            m.dough_batch_id
            for m in self.dough_movements
            if m.order_id == order_id
            and m.dough_stock_id == dough_stock_id
            and m.dough_batch_id is not None
            and m.movement_type in {"SALE_FIFO", "INTERNAL_USE"}
        }
        rows = [
            b
            for b in self.dough_batches
            if b.id in batch_ids
            and b.status in {"ACTIVE", "DEPLETED"}
            and b.remaining_qty < b.initial_qty
        ]
        return sorted(rows, key=lambda b: (b.produced_date, b.created_at), reverse=True)

    async def list_recoverable_batches_for_stock(
        self,
        dough_stock_id: UUID,
        *,
        for_update: bool = False,
    ):
        rows = [
            b
            for b in self.dough_batches
            if b.dough_stock_id == dough_stock_id
            and b.status in {"ACTIVE", "DEPLETED"}
            and b.remaining_qty < b.initial_qty
        ]
        return sorted(rows, key=lambda b: (b.produced_date, b.created_at), reverse=True)

    async def add_batch(self, **values):
        self._tick += 1
        b = DoughBatch(id=uuid4(), created_at=self.now + timedelta(seconds=self._tick), **values)
        self.dough_batches.append(b)
        return b

    async def add_dough_movement(self, **values):
        m = DoughMovement(id=uuid4(), created_at=self.now, **values)
        self.dough_movements.append(m)
        return m

    async def list_box_stocks(self):
        return list(self.box_stocks.values())

    async def get_box_stock_by_size(self, size_code: str, *, for_update: bool = False):
        return self.box_stocks.get(size_code)

    async def add_box_movement(self, **values):
        m = BoxMovement(id=uuid4(), created_at=self.now, **values)
        self.box_movements.append(m)
        return m

    async def list_tracked_ingredients(self, *, for_update: bool = False):
        return [i for i in self.ingredients.values() if i.tracks_stock and i.is_active]

    async def get_standards(self, ingredient_ids):
        wanted = set(ingredient_ids)
        return [s for s in self.standards if s.ingredient_id in wanted]

    async def add_ingredient_movement(self, **values):
        m = IngredientMovement(id=uuid4(), created_at=self.now, **values)
        self.ingredient_movements.append(m)
        return m

    async def add_waste_log(self, **values):
        w = WasteLog(id=uuid4(), created_at=self.now, **values)
        self.waste_logs.append(w)
        return w

    # OrderRepo methods
    async def acquire_next_order_number(self, business_date: date) -> int:
        nums = [o.order_number for o in self.orders.values() if o.business_date == business_date]
        return (max(nums) if nums else 0) + 1

    async def get_order_by_client_operation_id(self, client_operation_id: UUID):
        return next(
            (o for o in self.orders.values() if o.client_operation_id == client_operation_id),
            None,
        )

    async def get_order(self, order_id: UUID, *, for_update: bool = False):
        return self.orders.get(order_id)

    async def list_orders(
        self,
        *,
        business_date=None,
        order_number=None,
        operational_status=None,
        payment_status=None,
        is_printed=None,
    ):
        rows = list(self.orders.values())
        if business_date is not None:
            rows = [o for o in rows if o.business_date == business_date]
        if order_number is not None:
            rows = [o for o in rows if o.order_number == order_number]
        if operational_status is not None:
            rows = [o for o in rows if o.operational_status == operational_status]
        if payment_status is not None:
            rows = [o for o in rows if o.payment_status == payment_status]
        if is_printed is not None:
            rows = [o for o in rows if o.is_printed == is_printed]
        return sorted(rows, key=lambda o: (o.business_date, o.order_number), reverse=True)

    async def add_order(self, *, created_at: datetime, **values):
        order = Order(id=uuid4(), created_at=created_at, **values)
        self.orders[order.id] = order
        return order

    async def add_order_item(self, **values):
        item = OrderItem(id=uuid4(), **values)
        self.order_items[item.id] = item
        return item

    async def add_order_item_ingredient(self, **values):
        ing = OrderItemIngredient(id=uuid4(), **values)
        self.order_item_ingredients.append(ing)
        return ing

    async def list_order_items(self, order_ids):
        wanted = set(order_ids)
        return [i for i in self.order_items.values() if i.order_id in wanted]

    async def list_order_items_by_ids(self, item_ids):
        wanted = set(item_ids)
        return [i for i in self.order_items.values() if i.id in wanted]

    async def list_order_item_ingredients(self, order_item_ids):
        wanted = set(order_item_ids)
        return [x for x in self.order_item_ingredients if x.order_item_id in wanted]

    async def add_payment(self, *, created_at: datetime, **values):
        p = Payment(id=uuid4(), created_at=created_at, **values)
        self.payments[p.id] = p
        return p

    async def list_payments_for_orders(self, order_ids, *, for_update: bool = False):
        wanted = set(order_ids)
        return sorted(
            [p for p in self.payments.values() if p.order_id in wanted],
            key=lambda p: p.created_at,
        )

    async def get_resellable(self, resellable_id: UUID, *, for_update: bool = False):
        return self.resellables.get(resellable_id)

    async def list_resellables(self, status: str | None = None):
        rows = list(self.resellables.values())
        if status is not None:
            rows = [r for r in rows if r.status == status]
        return sorted(rows, key=lambda r: r.created_at)

    async def list_resellables_by_resold_items(self, order_item_ids, *, for_update: bool = False):
        wanted = set(order_item_ids)
        return [
            r for r in self.resellables.values() if r.resold_order_item_id in wanted
        ]

    async def add_resellable(self, *, created_at: datetime, suggested_price: Decimal, **values):
        self._tick += 1
        r = ResellableItem(
            id=uuid4(),
            created_at=created_at + timedelta(microseconds=self._tick),
            suggested_price=suggested_price,
            **values,
        )
        self.resellables[r.id] = r
        return r


def _build_order_service(
    world: InMemoryWorld | None = None,
) -> tuple[OrderService, InMemoryWorld, AsyncMock, MagicMock, MagicMock]:
    w = world or InMemoryWorld()
    session = AsyncMock()
    ws_mgr = MagicMock(spec=WebSocketManager)
    ws_mgr.broadcast_event = AsyncMock()
    lookup = MagicMock()
    lookup.resolve_document = AsyncMock(
        return_value=DocumentLookupResult(
            document_type="DNI",
            document_number="12345678",
            display_name="MARIA QUISPE",
            source="CACHE",
        )
    )
    audit = MagicMock()
    audit.record = AsyncMock()

    inv_service = InventoryService(session, websocket_manager=ws_mgr, clock=lambda: w.now)
    inv_service._repo = w  # type: ignore[assignment]
    inv_service._store_repo = w  # type: ignore[assignment]
    inv_service._audit = audit

    service = OrderService(
        session,
        websocket_manager=ws_mgr,
        clock=lambda: w.now,
        lookup_service=lookup,
        inventory_service=inv_service,
    )
    service._repo = w  # type: ignore[assignment]
    service._catalog_repo = w  # type: ignore[assignment]
    service._inventory_repo = w  # type: ignore[assignment]
    service._store_repo = w  # type: ignore[assignment]
    service._audit = audit
    return service, w, session, ws_mgr, lookup


def _assert_dough_invariant(world: InMemoryWorld) -> None:
    for stock in world.dough_stocks.values():
        active_sum = sum(
            b.remaining_qty
            for b in world.dough_batches
            if b.dough_stock_id == stock.id and b.status == "ACTIVE"
        )
        assert max(stock.current_stock, 0) == active_sum


# 1. Structural ORM & constraint verification
def test_schema_has_no_circular_fk_and_enforces_resellable_and_payment_checks() -> None:
    order_items_table = Base.metadata.tables["order_items"]
    fk_targets = {fk.column.table.name for fk in order_items_table.foreign_keys}
    assert "resellable_items" not in fk_targets
    assert "resellable_item_id" not in order_items_table.c
    order_item_checks = [
        str(c.sqltext)
        for c in order_items_table.constraints
        if hasattr(c, "sqltext")
    ]
    assert any("extra_cheese_qty IN (0, 1)" in sql for sql in order_item_checks)

    resellables_table = Base.metadata.tables["resellable_items"]
    partial_indexes = {
        idx.name: idx for idx in resellables_table.indexes if idx.unique
    }
    assert "uq_resellable_items_resold_order_item" in partial_indexes
    idx = partial_indexes["uq_resellable_items_resold_order_item"]
    assert [col.name for col in idx.columns] == ["resold_order_item_id"]
    where_clause = str(idx.dialect_options["postgresql"]["where"])
    assert "resold_order_item_id IS NOT NULL" in where_clause

    payments_table = Base.metadata.tables["payments"]
    check_sqls = [
        str(c.sqltext)
        for c in payments_table.constraints
        if hasattr(c, "sqltext")
    ]
    assert any(
        "change_via_yape = 0 OR cash_received IS NOT NULL" in sql
        for sql in check_sqls
    )


# 2. Idempotency, LookupService DNI, Warnings & 58 mm Tickets
@pytest.mark.asyncio
async def test_create_order_idempotency_lookup_warnings_and_58mm_tickets() -> None:
    service, world, _, ws_mgr, lookup = _build_order_service()
    world.active_session = None  # Trigger STORE_CLOSED
    world.active_pause = StorePause(id=uuid4(), started_by=uuid4(), started_at=NOW)
    op_id = uuid4()

    req = OrderCreateRequest(
        client_operation_id=op_id,
        order_type="TAKEOUT",
        customer_dni="12345678",
        includes_garlic_bread=True,
        customer_note="Bien dorada",
        discount_amount=Decimal("3.00"),
        discount_reason="Cliente frecuente",
        items=[
            OrderItemCreateInput(
                product_variant_id=world.americana_variants["MEDIUM"].id,
                quantity=1,
                extra_cheese_qty=1,
            )
        ],
        initial_payments=[
            PaymentCreateInput(
                payment_method="CASH",
                amount=Decimal("10.00"),
                cash_received=Decimal("10.00"),
            )
        ],
    )

    detail, created = await service.create_order(req, _actor("CASHIER"))

    assert created is True
    assert detail.order_number == 1
    assert detail.customer_name == "MARIA QUISPE"
    lookup.resolve_document.assert_awaited_once_with("DNI", "12345678", commit=False)
    # 20.00 + 5.00 extra cheese = 25.00 subtotal; -3.00 discount = 22.00 total; 10.00 paid
    assert Decimal(detail.subtotal_amount) == Decimal("25.00")
    assert Decimal(detail.total_amount) == Decimal("22.00")
    assert detail.payment_status == "PARTIAL"
    assert Decimal(detail.amount_paid) == Decimal("10.00")
    assert Decimal(detail.balance_due) == Decimal("12.00")
    assert "STORE_CLOSED" in detail.warnings
    assert "STORE_PAUSED" in detail.warnings

    # Kitchen ticket strictly has NO monetary fields
    kt_dump = detail.kitchen_ticket.model_dump()
    assert "price" not in str(kt_dump).lower()
    assert "total" not in str(kt_dump).lower()
    assert "s/" not in str(kt_dump).lower()
    assert detail.kitchen_ticket.order_type_label == "PARA LLEVAR"
    assert detail.kitchen_ticket.garlic_bread_notice == "INCLUYE PAN AL AJO"

    # Customer ticket has global discount line and PENDIENTE DE PAGO stamp
    ct = detail.customer_ticket
    assert ct.header_legend == "NOTA DE PEDIDO - SIN VALIDEZ TRIBUTARIA"
    assert ct.discount_line == "Descuento global: -S/ 3.00"
    assert ct.payment_stamp == "PENDIENTE DE PAGO"

    # Stock before replay: Medium dough 10 -> 9, Medium box 20 -> 19, Cheese 5000 -> 5000 - (155+60)
    assert world.cheese.current_stock == 5000 - 215
    assert world.box_stocks["MEDIUM"].current_stock == 19

    # Replay with same client_operation_id -> created=False, zero extra stock/payment effects
    ws_mgr.broadcast_event.reset_mock()
    replay, replay_created = await service.create_order(req, _actor("CASHIER"))
    assert replay_created is False
    assert replay.id == detail.id
    assert world.cheese.current_stock == 5000 - 215
    assert world.box_stocks["MEDIUM"].current_stock == 19
    assert len(world.payments) == 1
    ws_mgr.broadcast_event.assert_not_awaited()


# 3. RBAC restrictions for WAITER
@pytest.mark.asyncio
async def test_waiter_can_only_take_pending_regular_orders_without_discounts() -> None:
    service, world, _, _, _ = _build_order_service()
    waiter = _actor("WAITER")
    base_item = [OrderItemCreateInput(product_variant_id=world.americana_variants["PERSONAL"].id)]

    # Allowed: pending DINE_IN without discount or payments
    detail, created = await service.create_order(
        OrderCreateRequest(order_type="DINE_IN", items=base_item),
        waiter,
    )
    assert created is True
    assert detail.payment_status == "PENDING"
    assert detail.items[0].deduct_box is False

    # Forbidden: discount > 0
    with pytest.raises(ForbiddenError):
        await service.create_order(
            OrderCreateRequest(
                order_type="DINE_IN",
                discount_amount=Decimal("2.00"),
                items=base_item,
            ),
            waiter,
        )

    # Forbidden: INTERNAL_CONSUMPTION
    with pytest.raises(ForbiddenError):
        await service.create_order(
            OrderCreateRequest(order_type="INTERNAL_CONSUMPTION", items=base_item),
            waiter,
        )

    # Forbidden: initial_payments
    with pytest.raises(ForbiddenError):
        await service.create_order(
            OrderCreateRequest(
                order_type="DINE_IN",
                items=base_item,
                initial_payments=[
                    PaymentCreateInput(payment_method="YAPE", amount=Decimal("12.00"))
                ],
            ),
            waiter,
        )


# 4. Mitad y Mitad Familiar & Personalizada limits & Extra Cheese edge case
@pytest.mark.asyncio
async def test_half_and_half_charges_max_price_and_deducts_single_familiar() -> None:
    service, world, _, _, _ = _build_order_service()
    familiar_dough = next(s for s in world.dough_stocks.values() if s.size_code == "FAMILIAR")

    # Reject non-FAMILIAR Mitad y Mitad
    with pytest.raises(ValidationAppError):
        await service.create_order(
            OrderCreateRequest(
                order_type="DINE_IN",
                items=[
                    OrderItemCreateInput(
                        product_variant_id=world.americana_variants["MEDIUM"].id,
                        second_product_variant_id=world.pepperoni_variants["MEDIUM"].id,
                    )
                ],
            ),
            _actor(),
        )

    # Valid FAMILIAR Mitad Pepperoni (45.00) / Mitad Americana (38.00) -> 45.00
    detail, _ = await service.create_order(
        OrderCreateRequest(
            order_type="DINE_IN",
            items=[
                OrderItemCreateInput(
                    product_variant_id=world.americana_variants["FAMILIAR"].id,
                    second_product_variant_id=world.pepperoni_variants["FAMILIAR"].id,
                )
            ],
        ),
        _actor(),
    )

    assert Decimal(detail.total_amount) == Decimal("45.00")
    assert familiar_dough.current_stock == 9  # Only 1 FAMILIAR dough consumed
    assert world.cheese.current_stock == 5000 - 250  # Only 1 FAMILIAR cheese portion consumed


@pytest.mark.asyncio
async def test_custom_pizza_enforces_4_full_or_2_per_half_and_extra_cheese_never_fails() -> None:
    service, world, _, _, _ = _build_order_service()
    opts = world.custom_options

    # Reject > 4 ingredients on full Personalizada
    with pytest.raises(ValidationAppError):
        await service.create_order(
            OrderCreateRequest(
                order_type="DINE_IN",
                items=[
                    OrderItemCreateInput(
                        product_variant_id=world.custom_variants["PERSONAL"].id,
                        custom_base_ingredients=[
                            CustomBaseIngredientInput(ingredient_id=ing.id) for ing in opts[:5]
                        ],
                    )
                ],
            ),
            _actor(),
        )

    # Reject non-custom ingredient (Salsa de tomate) in CUSTOM_BASE
    with pytest.raises(ValidationAppError):
        await service.create_order(
            OrderCreateRequest(
                order_type="DINE_IN",
                items=[
                    OrderItemCreateInput(
                        product_variant_id=world.custom_variants["PERSONAL"].id,
                        custom_base_ingredients=[
                            CustomBaseIngredientInput(ingredient_id=world.sauce.id)
                        ],
                    )
                ],
            ),
            _actor(),
        )

    # Reject > 2 ingredients on FIRST_HALF of Mitad Personalizada / Mitad Americana
    with pytest.raises(ValidationAppError):
        await service.create_order(
            OrderCreateRequest(
                order_type="DINE_IN",
                items=[
                    OrderItemCreateInput(
                        product_variant_id=world.custom_variants["FAMILIAR"].id,
                        second_product_variant_id=world.americana_variants["FAMILIAR"].id,
                        custom_base_ingredients=[
                            CustomBaseIngredientInput(
                                ingredient_id=ing.id,
                                half_side="FIRST_HALF",
                            )
                            for ing in opts[:3]
                        ],
                    )
                ],
            ),
            _actor(),
        )

    # Valid Personalizada with 4 base options + extra x2 + extra cheese without EXTRA_PORTION
    world.standards = [s for s in world.standards if s.portion_code != "EXTRA_PORTION"]
    detail, _ = await service.create_order(
        OrderCreateRequest(
            order_type="DINE_IN",
            items=[
                OrderItemCreateInput(
                    product_variant_id=world.custom_variants["PERSONAL"].id,
                    extra_cheese_qty=1,
                    custom_base_ingredients=[
                        CustomBaseIngredientInput(ingredient_id=ing.id) for ing in opts[:4]
                    ],
                    extra_ingredients=[
                        ExtraIngredientInput(ingredient_id=opts[0].id, quantity=2)
                    ],
                )
            ],
        ),
        _actor(),
    )
    # 17.00 base + 1*5.00 extra cheese + 2*2.00 extra ingredient = 26.00
    assert Decimal(detail.total_amount) == Decimal("26.00")
    assert world.cheese.current_stock == 5000 - 60  # Base 60g consumed without error


# 5. Inactive Caja Adicional, Beverage & INTERNAL_CONSUMPTION
@pytest.mark.asyncio
async def test_inactive_box_extra_rejected_and_internal_consumption_forces_zero_money() -> None:
    service, world, _, _, _ = _build_order_service()

    # Inactive Caja Adicional (Handoff 02 Deviation #1) -> 422
    with pytest.raises(ValidationAppError):
        await service.create_order(
            OrderCreateRequest(
                order_type="DINE_IN",
                items=[OrderItemCreateInput(product_variant_id=world.box_extra_familiar.id)],
            ),
            _actor(),
        )

    # Activate Caja Adicional at S/ 2.50 -> deducts SOLD_EXTRA box
    world.box_extra_familiar.is_active = True
    world.box_extra_familiar.price = Decimal("2.50")
    detail_box, _ = await service.create_order(
        OrderCreateRequest(
            order_type="DINE_IN",
            items=[
                OrderItemCreateInput(product_variant_id=world.box_extra_familiar.id),
                OrderItemCreateInput(product_variant_id=world.beverage_variant.id, quantity=2),
            ],
        ),
        _actor(),
    )
    assert Decimal(detail_box.total_amount) == Decimal("18.50")
    assert world.box_stocks["FAMILIAR"].current_stock == 19
    assert world.box_movements[-1].movement_type == "SOLD_EXTRA"

    # INTERNAL_CONSUMPTION rejects initial_payments
    with pytest.raises(ValidationAppError):
        await service.create_order(
            OrderCreateRequest(
                order_type="INTERNAL_CONSUMPTION",
                items=[OrderItemCreateInput(product_variant_id=world.americana_variants["PERSONAL"].id)],
                initial_payments=[
                    PaymentCreateInput(payment_method="CASH", amount=Decimal("12.00"))
                ],
            ),
            _actor("OWNER"),
        )

    # INTERNAL_CONSUMPTION forces S/ 0.00 and PAID, while deducting dough & cheese INTERNAL_USE
    personal_dough = next(s for s in world.dough_stocks.values() if s.size_code == "PERSONAL")
    internal_detail, _ = await service.create_order(
        OrderCreateRequest(
            order_type="INTERNAL_CONSUMPTION",
            discount_amount=Decimal("5.00"),
            items=[OrderItemCreateInput(product_variant_id=world.americana_variants["PERSONAL"].id)],
        ),
        _actor("OWNER"),
    )
    assert Decimal(internal_detail.subtotal_amount) == Decimal("0.00")
    assert Decimal(internal_detail.discount_amount) == Decimal("0.00")
    assert Decimal(internal_detail.total_amount) == Decimal("0.00")
    assert internal_detail.payment_status == "PAID"
    assert internal_detail.customer_ticket.payment_stamp == "PAGADO"
    assert personal_dough.current_stock == 9
    assert world.dough_movements[-1].movement_type == "INTERNAL_USE"
    assert world.ingredient_movements[-1].movement_type == "INTERNAL_USE"


# 6. QA Criterion #2: Unitary resellable_items pool & resale without dough/cheese deduction
@pytest.mark.asyncio
async def test_cancel_qty_2_to_resellable_creates_2_rows_and_resale_skips_stock() -> None:
    service, world, _, _, _ = _build_order_service()
    medium_dough = next(s for s in world.dough_stocks.values() if s.size_code == "MEDIUM")

    # Order 1: quantity = 2 Pepperoni Mediana (TAKEOUT, paid in CASH)
    order1, _ = await service.create_order(
        OrderCreateRequest(
            order_type="TAKEOUT",
            items=[
                OrderItemCreateInput(
                    product_variant_id=world.pepperoni_variants["MEDIUM"].id,
                    quantity=2,
                )
            ],
            initial_payments=[
                PaymentCreateInput(payment_method="CASH", amount=Decimal("54.00"))
            ],
        ),
        _actor(),
    )
    assert medium_dough.current_stock == 8
    assert world.cheese.current_stock == 5000 - (2 * 155)
    assert world.box_stocks["MEDIUM"].current_stock == 18

    oi_id = order1.items[0].id

    # Missing unit_index 1 -> rejected with 422
    with pytest.raises(ValidationAppError):
        await service.cancel_order(
            order1.id,
            OrderCancelRequest(
                reason="Cliente se retiró",
                pizza_dispositions=[
                    PizzaUnitDispositionInput(
                        order_item_id=oi_id,
                        unit_index=0,
                        action="RESELLABLE_POOL",
                        prep_state="UNBAKED",
                    )
                ],
            ),
            _actor(),
        )

    # Cancel sending both units to RESELLABLE_POOL (1 UNBAKED, 1 BAKED) & returning boxes
    cancelled = await service.cancel_order(
        order1.id,
        OrderCancelRequest(
            reason="Cliente canceló antes de entrega",
            pizza_dispositions=[
                PizzaUnitDispositionInput(
                    order_item_id=oi_id,
                    unit_index=0,
                    action="RESELLABLE_POOL",
                    prep_state="UNBAKED",
                ),
                PizzaUnitDispositionInput(
                    order_item_id=oi_id,
                    unit_index=1,
                    action="RESELLABLE_POOL",
                    prep_state="BAKED",
                ),
            ],
            return_boxes=True,
        ),
        _actor(),
    )

    assert cancelled.operational_status == "CANCELLED"
    assert cancelled.payments[0].status == "VOIDED"
    assert world.box_stocks["MEDIUM"].current_stock == 20  # 2 boxes returned

    available_pool = await service.list_resellables(status="AVAILABLE")
    assert len(available_pool) == 2
    assert {r.prep_state for r in available_pool} == {"UNBAKED", "BAKED"}

    first_pool = available_pool[0]
    second_pool = available_pool[1]

    # Reselling with quantity = 2 must fail with 422
    with pytest.raises(ValidationAppError):
        await service.create_order(
            OrderCreateRequest(
                order_type="DINE_IN",
                items=[
                    OrderItemCreateInput(
                        product_variant_id=world.pepperoni_variants["MEDIUM"].id,
                        resellable_item_id=first_pool.id,
                        quantity=2,
                    )
                ],
            ),
            _actor(),
        )

    # Resell 1 row in TAKEOUT order -> NO dough/cheese deducted, box deducted, 2nd stays AVAILABLE
    dough_before_resale = medium_dough.current_stock
    cheese_before_resale = world.cheese.current_stock

    resale_order, _ = await service.create_order(
        OrderCreateRequest(
            order_type="TAKEOUT",
            items=[
                OrderItemCreateInput(
                    product_variant_id=world.pepperoni_variants["MEDIUM"].id,
                    resellable_item_id=first_pool.id,
                    quantity=1,
                )
            ],
        ),
        _actor(),
    )

    assert medium_dough.current_stock == dough_before_resale
    assert world.cheese.current_stock == cheese_before_resale
    assert world.box_stocks["MEDIUM"].current_stock == 19  # 1 takeout box deducted
    assert world.resellables[first_pool.id].status == "SOLD"
    assert world.resellables[first_pool.id].resold_order_item_id == resale_order.items[0].id
    assert world.resellables[second_pool.id].status == "AVAILABLE"
    assert world.resellables[second_pool.id].resold_order_item_id is None

    # Trying to resell the already SOLD row fails with 409
    with pytest.raises(ConflictError):
        await service.create_order(
            OrderCreateRequest(
                order_type="DINE_IN",
                items=[
                    OrderItemCreateInput(
                        product_variant_id=world.pepperoni_variants["MEDIUM"].id,
                        resellable_item_id=first_pool.id,
                        quantity=1,
                    )
                ],
            ),
            _actor(),
        )

    # Discard the remaining AVAILABLE row at end of shift
    discard_res = await service.discard_resellable(
        second_pool.id,
        ResellableDiscardRequest(reason="Fin de turno sin venta"),
        _actor(),
    )
    assert discard_res.resellable_item.status == "DISCARDED"
    assert world.waste_logs[-1].waste_type == "RESELLABLE_DISCARD"
    assert world.waste_logs[-1].resellable_item_id == second_pool.id


# 7. RETURN_STOCK dough & cheese reversal preserving ADR-004 invariant + status transitions
@pytest.mark.asyncio
async def test_cancel_return_stock_preserves_batch_invariant_and_status_transitions() -> None:
    service, world, _, _, _ = _build_order_service()
    personal_dough = next(s for s in world.dough_stocks.values() if s.size_code == "PERSONAL")
    # Drain personal stock to 1 so an order of 2 goes to -1 deficit
    personal_dough.current_stock = 1
    world.dough_batches = [
        b for b in world.dough_batches if b.dough_stock_id != personal_dough.id
    ]
    batch = DoughBatch(
        id=uuid4(),
        dough_stock_id=personal_dough.id,
        produced_date=TODAY,
        original_expires_at=TODAY + timedelta(days=3),
        expires_at=TODAY + timedelta(days=3),
        initial_qty=5,
        remaining_qty=1,
        status="ACTIVE",
        created_by=uuid4(),
        created_at=NOW,
    )
    world.dough_batches.append(batch)

    order, _ = await service.create_order(
        OrderCreateRequest(
            order_type="DINE_IN",
            items=[
                OrderItemCreateInput(
                    product_variant_id=world.americana_variants["PERSONAL"].id,
                    quantity=2,
                )
            ],
        ),
        _actor(),
    )
    assert personal_dough.current_stock == -1
    assert batch.status == "DEPLETED"
    assert batch.remaining_qty == 0
    assert "NEGATIVE_STOCK" in order.warnings
    _assert_dough_invariant(world)

    # Mark printed and update operational status to READY
    printed = await service.mark_printed(order.id, _actor("WAITER"))
    assert printed.is_printed is True
    ready = await service.update_operational_status(
        order.id,
        OrderOperationalStatusUpdateRequest(operational_status="READY"),
        _actor("WAITER"),
    )
    assert ready.operational_status == "READY"

    # Cancel: unit 0 RETURN_STOCK (-1 -> 0), unit 1 RETURN_STOCK (batch 0 -> 1 ACTIVE)
    oi_id = order.items[0].id
    await service.cancel_order(
        order.id,
        OrderCancelRequest(
            reason="Error de digitación",
            pizza_dispositions=[
                PizzaUnitDispositionInput(order_item_id=oi_id, unit_index=0, action="RETURN_STOCK"),
                PizzaUnitDispositionInput(order_item_id=oi_id, unit_index=1, action="RETURN_STOCK"),
            ],
        ),
        _actor(),
    )

    assert personal_dough.current_stock == 1
    assert batch.status == "ACTIVE"
    assert batch.remaining_qty == 1
    assert world.cheese.current_stock == 5000
    _assert_dough_invariant(world)

    # Transitioning a CANCELLED order fails with 409
    with pytest.raises(ConflictError):
        await service.update_operational_status(
            order.id,
            OrderOperationalStatusUpdateRequest(operational_status="DELIVERED"),
            _actor(),
        )


# 8. HTTP router verification (201 vs 200 idempotency, RBAC 403, /api/v1/resellables)
def test_orders_and_resellables_http_router_status_codes_and_rbac() -> None:
    service, world, _, _, _ = _build_order_service()
    app = create_app()
    app.state.skip_bootstrap = True
    current_actor = _actor("CASHIER")

    app.dependency_overrides[get_order_service] = lambda: service
    app.dependency_overrides[get_current_user] = lambda: current_actor

    op_id = str(uuid4())
    payload = {
        "client_operation_id": op_id,
        "order_type": "TAKEOUT",
        "items": [
            {
                "product_variant_id": str(world.americana_variants["PERSONAL"].id),
                "quantity": 1,
            }
        ],
        "initial_payments": [
            {
                "payment_method": "CASH",
                "amount": "12.00",
                "cash_received": "12.00",
                "change_via_yape": "0.00",
            }
        ],
    }

    with TestClient(app) as client:
        r1 = client.post("/api/v1/orders", json=payload)
        assert r1.status_code == 201
        body = r1.json()
        assert body["total_amount"] == "12.00"
        assert body["customer_ticket"]["payment_stamp"] == "PAGADO"

        # Idempotent replay returns 200 OK
        r2 = client.post("/api/v1/orders", json=payload)
        assert r2.status_code == 200
        assert r2.json()["id"] == body["id"]

        # List orders and resellables
        r_list = client.get(f"/api/v1/orders?business_date={TODAY.isoformat()}&order_number=1")
        assert r_list.status_code == 200
        assert len(r_list.json()) == 1

        r_pool = client.get("/api/v1/resellables?status=AVAILABLE")
        assert r_pool.status_code == 200
        assert r_pool.json() == []

        # Switch actor to WAITER -> 403 on order with payment or POST /orders/{id}/cancel
        current_actor = _actor("WAITER")
        r_waiter_pay = client.post(
            "/api/v1/orders",
            json={**payload, "client_operation_id": str(uuid4())},
        )
        assert r_waiter_pay.status_code == 403

        r_waiter_cancel = client.post(
            f"/api/v1/orders/{body['id']}/cancel",
            json={"reason": "No permitido", "pizza_dispositions": []},
        )
        assert r_waiter_cancel.status_code == 403


def test_extra_cheese_qty_limited_to_binary_in_rest_and_mcp() -> None:
    from app.mcp_server.tools_write import _build_order_item_input
    from app.modules.catalog.schemas import (
        CatalogResponse,
        ProductResponse,
        VariantResponse,
    )

    service, world, _, _, _ = _build_order_service()
    variant = world.americana_variants["PERSONAL"]

    # Pydantic schema accepts only 0 or 1
    assert (
        OrderItemCreateInput(product_variant_id=variant.id, extra_cheese_qty=0).extra_cheese_qty
        == 0
    )
    assert (
        OrderItemCreateInput(product_variant_id=variant.id, extra_cheese_qty=1).extra_cheese_qty
        == 1
    )
    with pytest.raises(ValidationError):
        OrderItemCreateInput(product_variant_id=variant.id, extra_cheese_qty=2)
    with pytest.raises(ValidationError):
        OrderItemCreateInput(product_variant_id=variant.id, extra_cheese_qty=-1)

    # REST endpoint returns 422 when extra_cheese_qty >= 2
    app = create_app()
    app.state.skip_bootstrap = True
    app.dependency_overrides[get_order_service] = lambda: service
    app.dependency_overrides[get_current_user] = lambda: _actor("CASHIER")

    with TestClient(app) as client:
        res = client.post(
            "/api/v1/orders",
            json={
                "order_type": "DINE_IN",
                "items": [
                    {
                        "product_variant_id": str(variant.id),
                        "quantity": 1,
                        "extra_cheese_qty": 2,
                    }
                ],
                "initial_payments": [],
            },
        )
        assert res.status_code == 422

    # MCP item builder rejects extra_cheese_qty >= 2, < 0 or bool
    catalog = CatalogResponse(
        products=[
            ProductResponse(
                id=variant.product_id,
                name="Americana",
                category="PIZZA",
                is_customizable=False,
                included_ingredients_limit=0,
                sort_order=1,
                is_active=True,
                base_ingredient_ids=[],
                variants=[
                    VariantResponse(
                        id=variant.id,
                        product_id=variant.product_id,
                        size_code="PERSONAL",
                        price=Decimal("12.00"),
                        dough_stock_id=variant.dough_stock_id,
                        is_active=True,
                    )
                ],
            )
        ],
        ingredients=[],
        extra_cheese_price=Decimal("5.00"),
    )
    for invalid_qty in (2, -1, True):
        with pytest.raises(ValidationAppError):
            _build_order_item_input(
                {"product_variant_id": str(variant.id), "extra_cheese_qty": invalid_qty},
                catalog,
                {},
            )
    valid_mcp_item = _build_order_item_input(
        {"product_variant_id": str(variant.id), "extra_cheese_qty": 1},
        catalog,
        {},
    )
    assert valid_mcp_item.extra_cheese_qty == 1
