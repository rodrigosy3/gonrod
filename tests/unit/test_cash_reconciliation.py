from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from app.core.exceptions import ConflictError, ValidationAppError
from app.main import create_app
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.billing_reminders.models import InvoiceReminder
from app.modules.billing_reminders.router import get_billing_reminder_service
from app.modules.billing_reminders.schemas import (
    InvoiceReminderCreateRequest,
    InvoiceReminderUpdateRequest,
)
from app.modules.billing_reminders.service import BillingReminderService
from app.modules.cash.models import Expense
from app.modules.cash.router import get_cash_service
from app.modules.cash.schemas import ExpenseCreateRequest, PaymentVoidRequest
from app.modules.cash.service import CashService
from app.modules.inventory.schemas import WasteLogCreateRequest
from app.modules.lookup.schemas import DocumentLookupResult
from app.modules.orders.schemas import (
    OrderCreateRequest,
    OrderItemCreateInput,
    PaymentCreateInput,
)
from app.modules.orders.service import OrderService
from app.modules.store.models import StoreSession
from app.realtime.ws_manager import WebSocketManager
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_orders_and_resellables import InMemoryWorld

DAY_D = date(2026, 12, 30)
DAY_D_PLUS_1 = date(2026, 12, 31)
TIME_DAY_D = datetime(2026, 12, 30, 22, 0, tzinfo=UTC)  # 17:00 Lima -> 2026-12-30
TIME_DAY_D_PLUS_1 = datetime(2026, 12, 31, 22, 0, tzinfo=UTC)  # 17:00 Lima -> 2026-12-31


def _actor(role: str = "CASHIER") -> CurrentUserDTO:
    return CurrentUserDTO(
        id=uuid4(),
        username=role.lower(),
        full_name=role.title(),
        role=role,  # type: ignore[arg-type]
        is_active=True,
    )


class CashHarness(InMemoryWorld):
    """Extends InMemoryWorld with CashRepository and BillingReminderRepository methods."""

    def __init__(self) -> None:
        super().__init__()
        self.sessions_by_date: dict[date, list[StoreSession]] = {
            DAY_D: [self.active_session] if self.active_session else []
        }
        self.expenses: list[Expense] = []
        self.reminders: dict[UUID, InvoiceReminder] = {}

    async def get_session_for_daily_cash(self, business_date: date) -> StoreSession | None:
        sessions = self.sessions_by_date.get(business_date, [])
        for s in sessions:
            if s.closed_at is None:
                return s
        return sessions[-1] if sessions else None

    async def list_active_payments_by_business_date(self, business_date: date):
        rows = []
        for p in sorted(self.payments.values(), key=lambda x: x.created_at):
            if p.business_date == business_date and p.status == "ACTIVE":
                order = self.orders[p.order_id]
                if order.order_type != "INTERNAL_CONSUMPTION":
                    rows.append((p, order))
        return rows

    async def list_orders_by_business_date(self, business_date: date):
        return sorted(
            [o for o in self.orders.values() if o.business_date == business_date],
            key=lambda o: o.order_number,
        )

    async def list_order_items_with_catalog(self, order_ids):
        wanted = set(order_ids)
        out = []
        for oi in self.order_items.values():
            if oi.order_id in wanted:
                v = self.variants[oi.product_variant_id]
                p = self.products[v.product_id]
                out.append((oi, v, p))
        return out

    async def list_order_items_for_orders(self, order_ids):
        wanted = set(order_ids)
        return [oi for oi in self.order_items.values() if oi.order_id in wanted]

    async def list_active_payments_for_orders(self, order_ids, *, for_update: bool = False):
        wanted = set(order_ids)
        return [
            p
            for p in self.payments.values()
            if p.order_id in wanted and p.status == "ACTIVE"
        ]

    async def get_payment(self, payment_id: UUID, *, for_update: bool = False):
        return self.payments.get(payment_id)

    async def list_expenses(self, business_date: date | None = None):
        rows = self.expenses
        if business_date is not None:
            rows = [e for e in rows if e.business_date == business_date]
        return sorted(rows, key=lambda e: e.created_at, reverse=True)

    async def add_expense(self, *, created_at: datetime, **values):
        exp = Expense(id=uuid4(), created_at=created_at, **values)
        self.expenses.append(exp)
        return exp

    # BillingReminderRepository methods
    async def list_reminders(self, *, status=None, business_date=None):
        rows = list(self.reminders.values())
        if status is not None:
            rows = [r for r in rows if r.status == status]
        if business_date is not None:
            rows = [r for r in rows if r.business_date == business_date]
        return sorted(rows, key=lambda r: r.created_at, reverse=True)

    async def get_reminder(self, reminder_id: UUID, *, for_update: bool = False):
        return self.reminders.get(reminder_id)

    async def add_reminder(self, *, created_at: datetime, **values):
        rem = InvoiceReminder(id=uuid4(), created_at=created_at, **values)
        self.reminders[rem.id] = rem
        return rem


def _build_services() -> tuple[OrderService, CashService, BillingReminderService, CashHarness, MagicMock]:
    harness = CashHarness()
    harness.now = TIME_DAY_D
    session = AsyncMock()
    ws_mgr = MagicMock(spec=WebSocketManager)
    ws_mgr.broadcast_event = AsyncMock()
    audit = MagicMock()
    audit.record = AsyncMock()
    lookup = MagicMock()
    lookup.resolve_document = AsyncMock(
        return_value=DocumentLookupResult(
            document_type="RUC",
            document_number="20123456789",
            display_name="INVERSIONES GONROD SAC",
            source="DECOLECTA",
        )
    )

    from app.modules.inventory.service import InventoryService

    inv_service = InventoryService(session, websocket_manager=ws_mgr, clock=lambda: harness.now)
    inv_service._repo = harness  # type: ignore[assignment]
    inv_service._store_repo = harness  # type: ignore[assignment]
    inv_service._audit = audit

    order_service = OrderService(
        session,
        websocket_manager=ws_mgr,
        clock=lambda: harness.now,
        lookup_service=lookup,
        inventory_service=inv_service,
    )
    order_service._repo = harness  # type: ignore[assignment]
    order_service._catalog_repo = harness  # type: ignore[assignment]
    order_service._inventory_repo = harness  # type: ignore[assignment]
    order_service._store_repo = harness  # type: ignore[assignment]
    order_service._audit = audit

    cash_service = CashService(session, websocket_manager=ws_mgr, clock=lambda: harness.now)
    cash_service._repo = harness  # type: ignore[assignment]
    cash_service._store_repo = harness  # type: ignore[assignment]
    cash_service._audit = audit

    reminder_service = BillingReminderService(
        session,
        clock=lambda: harness.now,
        lookup_service=lookup,
    )
    reminder_service._repo = harness  # type: ignore[assignment]
    reminder_service._store_repo = harness  # type: ignore[assignment]
    reminder_service._audit = audit

    return order_service, cash_service, reminder_service, harness, lookup


# 1. Payment DTO validation (including mandatory change_via_yape => cash_received check)
def test_payment_input_enforces_cash_received_for_yape_change_and_balance() -> None:
    # Mandatory check: change_via_yape > 0 without cash_received must fail
    with pytest.raises(ValidationError):
        PaymentCreateInput(
            payment_method="CASH",
            amount=Decimal("35.00"),
            cash_received=None,
            change_via_yape=Decimal("15.00"),
        )

    # Non-CASH cannot set cash_received or change_via_yape
    with pytest.raises(ValidationError):
        PaymentCreateInput(
            payment_method="YAPE",
            amount=Decimal("35.00"),
            cash_received=Decimal("35.00"),
        )
    with pytest.raises(ValidationError):
        PaymentCreateInput(
            payment_method="CARD",
            amount=Decimal("35.00"),
            change_via_yape=Decimal("5.00"),
        )

    # cash_received < amount + change_via_yape must fail
    with pytest.raises(ValidationError):
        PaymentCreateInput(
            payment_method="CASH",
            amount=Decimal("35.00"),
            cash_received=Decimal("45.00"),
            change_via_yape=Decimal("15.00"),
        )

    valid = PaymentCreateInput(
        payment_method="CASH",
        amount=Decimal("35.00"),
        cash_received=Decimal("50.00"),
        change_via_yape=Decimal("15.00"),
    )
    assert valid.change_via_yape == Decimal("15.00")


# 2. QA Checklist Criterion #3: PICKUP created on Day D (PENDING) and paid on Day D+1
@pytest.mark.asyncio
async def test_pickup_order_created_day_d_and_paid_day_d_plus_1_splits_volume_and_cash() -> None:
    order_service, cash_service, _, harness, _ = _build_services()

    # Day D: Create PICKUP order for 2 Familiar Americanas (2 * 38.00 = 76.00) with 0 payments
    order_d, _ = await order_service.create_order(
        OrderCreateRequest(
            order_type="PICKUP",
            customer_name="Carlos",
            items=[
                OrderItemCreateInput(
                    product_variant_id=harness.americana_variants["FAMILIAR"].id,
                    quantity=2,
                )
            ],
        ),
        _actor(),
    )
    assert order_d.business_date == DAY_D
    assert order_d.payment_status == "PENDING"

    summary_d_before = await cash_service.get_daily_summary(DAY_D)
    assert summary_d_before.volume_metrics.commercial_orders_count == 1
    assert summary_d_before.volume_metrics.pizzas_sold_count == 2
    assert summary_d_before.volume_metrics.pizzas_by_size["FAMILIAR"] == 2
    assert Decimal(summary_d_before.total_net_sales) == Decimal("0.00")
    assert Decimal(summary_d_before.expected_physical_cash) == Decimal("50.00")  # Opening cash only
    assert len(summary_d_before.unpaid_orders) == 1

    # Advance clock to Day D+1 and open session on D+1 with S/ 50.00 opening cash
    harness.now = TIME_DAY_D_PLUS_1
    harness.sessions_by_date[DAY_D_PLUS_1] = [
        StoreSession(
            id=uuid4(),
            business_date=DAY_D_PLUS_1,
            opening_cash_amount=Decimal("50.00"),
            opened_at=TIME_DAY_D_PLUS_1 - timedelta(hours=1),
            opened_by=uuid4(),
        )
    ]

    # Collect S/ 76.00 in CASH on Day D+1
    paid_order = await order_service.add_order_payment(
        order_d.id,
        PaymentCreateInput(payment_method="CASH", amount=Decimal("76.00")),
        _actor(),
    )
    assert paid_order.payment_status == "PAID"
    assert paid_order.payments[0].business_date == DAY_D_PLUS_1

    # Re-check Day D: volume remains on Day D, cash sales on Day D remain 0.00
    summary_d_after = await cash_service.get_daily_summary(DAY_D)
    assert summary_d_after.volume_metrics.pizzas_sold_count == 2
    assert Decimal(summary_d_after.total_net_sales) == Decimal("0.00")
    assert Decimal(summary_d_after.expected_physical_cash) == Decimal("50.00")
    assert len(summary_d_after.unpaid_orders) == 0  # Order is now PAID

    # Check Day D+1: volume is 0 pizzas on D+1, money (+76.00) is in D+1's cash box
    summary_d1 = await cash_service.get_daily_summary(DAY_D_PLUS_1)
    assert summary_d1.volume_metrics.pizzas_sold_count == 0
    assert summary_d1.volume_metrics.commercial_orders_count == 0
    assert Decimal(summary_d1.cash_sales) == Decimal("76.00")
    assert Decimal(summary_d1.total_net_sales) == Decimal("76.00")
    assert Decimal(summary_d1.expected_physical_cash) == Decimal("126.00")  # 50 + 76


# 3. QA Checklist Criterion #4: CASH 35.00 with cash_received=50.00 and change_via_yape=15.00
@pytest.mark.asyncio
async def test_cash_payment_with_yape_change_adds_50_to_physical_cash_and_subtracts_15_from_yape() -> None:
    order_service, cash_service, _, harness, _ = _build_services()

    baseline = await cash_service.get_daily_summary(DAY_D)
    base_cash = Decimal(baseline.expected_physical_cash)
    base_yape = Decimal(baseline.expected_net_yape)

    # Americana Familiar (38.00) with 3.00 discount = 35.00 paid with S/ 50 bill and S/ 15 Yape change
    await order_service.create_order(
        OrderCreateRequest(
            order_type="TAKEOUT",
            discount_amount=Decimal("3.00"),
            items=[OrderItemCreateInput(product_variant_id=harness.americana_variants["FAMILIAR"].id)],
            initial_payments=[
                PaymentCreateInput(
                    payment_method="CASH",
                    amount=Decimal("35.00"),
                    cash_received=Decimal("50.00"),
                    change_via_yape=Decimal("15.00"),
                )
            ],
        ),
        _actor(),
    )

    after = await cash_service.get_daily_summary(DAY_D)
    assert Decimal(after.expected_physical_cash) - base_cash == Decimal("50.00")
    assert Decimal(after.expected_net_yape) - base_yape == Decimal("-15.00")
    assert Decimal(after.total_net_sales) == Decimal("35.00")
    assert Decimal(after.yape_change_out) == Decimal("15.00")


# 4. QA Checklist Criterion #5: VOIDED payments, INTERNAL_CONSUMPTION, and waste_logs never alter cash
@pytest.mark.asyncio
async def test_voided_payments_internal_consumption_and_waste_logs_do_not_alter_cash_totals() -> None:
    order_service, cash_service, _, harness, _ = _build_services()

    # Valid paid order: S/ 20.00 Yape (pending)
    valid_order, _ = await order_service.create_order(
        OrderCreateRequest(
            order_type="DINE_IN",
            items=[OrderItemCreateInput(product_variant_id=harness.americana_variants["MEDIUM"].id)],
            initial_payments=[
                PaymentCreateInput(payment_method="YAPE", amount=Decimal("20.00"))
            ],
        ),
        _actor(),
    )
    # Overpayment attempt fails with 409
    with pytest.raises(ConflictError):
        await order_service.add_order_payment(
            valid_order.id,
            PaymentCreateInput(payment_method="CASH", amount=Decimal("1.00")),
            _actor(),
        )

    expected_summary = await cash_service.get_daily_summary(DAY_D)

    # 1) Create a second order paid in CASH (12.00) and then VOID its payment
    second_order, _ = await order_service.create_order(
        OrderCreateRequest(
            order_type="DINE_IN",
            items=[OrderItemCreateInput(product_variant_id=harness.americana_variants["PERSONAL"].id)],
            initial_payments=[
                PaymentCreateInput(payment_method="CASH", amount=Decimal("12.00"))
            ],
        ),
        _actor(),
    )
    voided_payment = await cash_service.void_payment(
        second_order.payments[0].id,
        PaymentVoidRequest(reason="Cobro duplicado"),
        _actor(),
    )
    assert voided_payment.status == "VOIDED"
    assert harness.orders[second_order.id].payment_status == "PENDING"

    # 2) Create an INTERNAL_CONSUMPTION order
    await order_service.create_order(
        OrderCreateRequest(
            order_type="INTERNAL_CONSUMPTION",
            items=[OrderItemCreateInput(product_variant_id=harness.pepperoni_variants["FAMILIAR"].id)],
        ),
        _actor("OWNER"),
    )

    # 3) Create informational waste_log
    await order_service._inventory.create_waste_log(
        WasteLogCreateRequest(
            waste_type="OTHER",
            quantity=Decimal("2.00"),
            reason="Masa caída",
            estimated_cost=Decimal("18.00"),
        ),
        _actor(),
    )

    after = await cash_service.get_daily_summary(DAY_D)
    assert after.expected_physical_cash == expected_summary.expected_physical_cash
    assert after.expected_net_yape == expected_summary.expected_net_yape
    assert after.total_net_sales == expected_summary.total_net_sales
    assert after.volume_metrics.internal_consumption_pizzas_count == 1


# 5. Yape verification, CASH -> YAPE reclassification & expenses
@pytest.mark.asyncio
async def test_verify_yape_reclassify_cash_to_yape_and_deduct_expenses() -> None:
    order_service, cash_service, _, harness, _ = _build_services()

    # Order 1: YAPE 20.00 (PENDING)
    o1, _ = await order_service.create_order(
        OrderCreateRequest(
            order_type="DINE_IN",
            items=[OrderItemCreateInput(product_variant_id=harness.americana_variants["MEDIUM"].id)],
            initial_payments=[
                PaymentCreateInput(payment_method="YAPE", amount=Decimal("20.00"))
            ],
        ),
        _actor(),
    )
    # Order 2: Mistakenly recorded as CASH 27.00 (change_via_yape == 0)
    o2, _ = await order_service.create_order(
        OrderCreateRequest(
            order_type="DINE_IN",
            items=[OrderItemCreateInput(product_variant_id=harness.pepperoni_variants["MEDIUM"].id)],
            initial_payments=[
                PaymentCreateInput(
                    payment_method="CASH",
                    amount=Decimal("27.00"),
                    cash_received=Decimal("27.00"),
                )
            ],
        ),
        _actor(),
    )
    # Order 3: CASH with change_via_yape > 0 (cannot be reclassified to YAPE)
    o3, _ = await order_service.create_order(
        OrderCreateRequest(
            order_type="DINE_IN",
            items=[OrderItemCreateInput(product_variant_id=harness.americana_variants["FAMILIAR"].id)],
            initial_payments=[
                PaymentCreateInput(
                    payment_method="CASH",
                    amount=Decimal("38.00"),
                    cash_received=Decimal("40.00"),
                    change_via_yape=Decimal("2.00"),
                )
            ],
        ),
        _actor(),
    )

    pre = await cash_service.get_daily_summary(DAY_D)
    assert len(pre.pending_yape_payments) == 1
    assert Decimal(pre.yape_sales_pending) == Decimal("20.00")
    assert Decimal(pre.yape_sales_verified) == Decimal("0.00")

    # Verify o1's YAPE
    v1 = await cash_service.verify_or_reclassify_yape(o1.payments[0].id, _actor())
    assert v1.verification_status == "VERIFIED"

    # Reclassify o2's CASH -> YAPE VERIFIED
    v2 = await cash_service.verify_or_reclassify_yape(o2.payments[0].id, _actor())
    assert v2.payment_method == "YAPE"
    assert v2.verification_status == "VERIFIED"
    assert v2.reclassified_from_method == "CASH"
    assert v2.cash_received is None

    # Reject reclassifying o3's CASH with change_via_yape > 0
    with pytest.raises(ConflictError):
        await cash_service.verify_or_reclassify_yape(o3.payments[0].id, _actor())

    # Register CASH expense (10.00) and YAPE expense (5.00)
    await cash_service.register_expense(
        ExpenseCreateRequest(
            category="SUPPLIES",
            description="Servilletas",
            amount=Decimal("10.00"),
            payment_method="CASH",
        ),
        _actor(),
    )
    await cash_service.register_expense(
        ExpenseCreateRequest(
            category="UTILITIES",
            description="Recarga gas",
            amount=Decimal("5.00"),
            payment_method="YAPE",
        ),
        _actor(),
    )

    post = await cash_service.get_daily_summary(DAY_D)
    assert len(post.pending_yape_payments) == 0
    assert Decimal(post.yape_sales_verified) == Decimal("47.00")  # 20 + 27
    # Physical cash: 50 opening + 38 cash_sales + 2 yape_change_out - 10 cash_expenses = 80.00
    assert Decimal(post.expected_physical_cash) == Decimal("80.00")
    # Net Yape: 47 yape_sales - 2 yape_change_out - 5 yape_expenses = 40.00
    assert Decimal(post.expected_net_yape) == Decimal("40.00")


# 6. Billing reminders with LookupService & fallback "CLIENTE <doc>"
@pytest.mark.asyncio
async def test_billing_reminders_resolve_ruc_and_fallback_when_decolecta_unavailable() -> None:
    _, _, reminder_service, _, lookup = _build_services()

    # FACTURA resolves RUC via LookupService
    fac = await reminder_service.create_reminder(
        InvoiceReminderCreateRequest(
            document_type="FACTURA",
            customer_document_number="20123456789",
            amount=Decimal("90.00"),
            notes="Enviar al correo",
        ),
        _actor(),
    )
    assert fac.customer_name == "INVERSIONES GONROD SAC"
    assert fac.status == "PENDING"

    # FACTURA rejects 8-digit DNI
    with pytest.raises(ValidationAppError):
        await reminder_service.create_reminder(
            InvoiceReminderCreateRequest(
                document_type="FACTURA",
                customer_document_number="12345678",
                amount=Decimal("40.00"),
            ),
            _actor(),
        )

    # BOLETA fallback when Decolecta unavailable -> "CLIENTE <dni>"
    lookup.resolve_document = AsyncMock(
        return_value=DocumentLookupResult(
            document_type="DNI",
            document_number="87654321",
            display_name=None,
            source="FALLBACK_MANUAL",
        )
    )
    bol = await reminder_service.create_reminder(
        InvoiceReminderCreateRequest(
            document_type="BOLETA",
            customer_document_number="87654321",
            amount=Decimal("38.00"),
        ),
        _actor(),
    )
    assert bol.customer_name == "CLIENTE 87654321"

    # Mark FACTURA as ISSUED; second resolution attempt fails with 409
    issued = await reminder_service.update_reminder(
        fac.id,
        InvoiceReminderUpdateRequest(status="ISSUED"),
        _actor(),
    )
    assert issued.status == "ISSUED"
    assert issued.resolved_at is not None

    with pytest.raises(ConflictError):
        await reminder_service.update_reminder(
            fac.id,
            InvoiceReminderUpdateRequest(status="CANCELLED"),
            _actor(),
        )


# 7. HTTP router verification for /api/v1/cash and /api/v1/billing-reminders
def test_cash_and_billing_reminders_http_endpoints_and_waiter_403() -> None:
    _, cash_service, reminder_service, _, _ = _build_services()
    app = create_app()
    app.state.skip_bootstrap = True
    current_actor = _actor("CASHIER")

    app.dependency_overrides[get_cash_service] = lambda: cash_service
    app.dependency_overrides[get_billing_reminder_service] = lambda: reminder_service
    app.dependency_overrides[get_current_user] = lambda: current_actor

    with TestClient(app) as client:
        r_sum = client.get(f"/api/v1/cash/daily-summary?business_date={DAY_D.isoformat()}")
        assert r_sum.status_code == 200
        assert r_sum.json()["expected_physical_cash"] == "50.00"

        r_exp = client.post(
            "/api/v1/cash/expenses",
            json={
                "category": "INGREDIENTS",
                "description": "Albahaca fresca",
                "amount": "6.50",
                "payment_method": "CASH",
            },
        )
        assert r_exp.status_code == 201
        assert r_exp.json()["amount"] == "6.50"

        r_rem = client.post(
            "/api/v1/billing-reminders",
            json={
                "document_type": "FACTURA",
                "customer_document_number": "20123456789",
                "amount": "45.00",
            },
        )
        assert r_rem.status_code == 201
        assert r_rem.json()["customer_name"] == "INVERSIONES GONROD SAC"

        r_rem_list = client.get("/api/v1/billing-reminders?status=PENDING")
        assert r_rem_list.status_code == 200
        assert len(r_rem_list.json()) == 1

        # WAITER must receive 403 on cash & billing-reminders endpoints
        current_actor = _actor("WAITER")
        assert client.get("/api/v1/cash/daily-summary").status_code == 403
        assert client.get("/api/v1/billing-reminders").status_code == 403
