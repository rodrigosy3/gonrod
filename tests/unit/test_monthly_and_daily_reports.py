from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from app.core.config import Settings
from app.main import create_app
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.billing_reminders.models import InvoiceReminder
from app.modules.cash.models import Expense, Payment
from app.modules.catalog.models import Ingredient, Product, ProductVariant
from app.modules.inventory.models import BoxStock, DoughBatch, DoughStock, WasteLog
from app.modules.orders.models import Order, OrderItem, ResellableItem
from app.modules.reporting.models import ReportDelivery
from app.modules.reporting.router import get_reporting_service
from app.modules.reporting.schemas import MonthlyReportDTO
from app.modules.reporting.service import ReportingService
from app.modules.reporting.telegram_client import TelegramClient
from app.modules.store.models import BusinessSettings, StorePause, StoreSession
from fastapi.testclient import TestClient

DAY_D = date(2026, 12, 30)
DAY_D_PLUS_1 = date(2026, 12, 31)


def _lima_utc(y: int, m: int, d: int, hh: int, mm: int) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=UTC) + timedelta(hours=5)


def _actor(role: str = "OWNER") -> CurrentUserDTO:
    return CurrentUserDTO(
        id=uuid4(),
        username=role.lower(),
        full_name=role.title(),
        role=role,  # type: ignore[arg-type]
        is_active=True,
    )


class InMemoryReportingWorld:
    """In-memory data fixture for DailyReportDTO and MonthlyReportDTO tests."""

    def __init__(self) -> None:
        self.biz_settings = BusinessSettings(
            id=1,
            timezone="America/Lima",
            business_day_cutoff_time=time(2, 0),
            reference_open_time=time(16, 0),
            reference_close_time=time(23, 0),
            post_close_grace_minutes=30,
            non_working_days=[],
            default_opening_cash=Decimal("50.00"),
            dough_shelf_life_days=3,
            telegram_reports_enabled=True,
            negative_stock_alert_hours=6,
            mcp_enabled=True,
            mcp_confirm_cooldown_seconds=4,
            updated_at=_lima_utc(2026, 12, 1, 10, 0),
        )
        self.sessions: list[StoreSession] = []
        self.pauses: list[StorePause] = []
        self.products: dict[UUID, Product] = {}
        self.variants: dict[UUID, ProductVariant] = {}
        self.orders: dict[UUID, Order] = {}
        self.order_items: list[OrderItem] = []
        self.payments: list[Payment] = []
        self.expenses: list[Expense] = []
        self.resellables: list[ResellableItem] = []
        self.reminders: list[InvoiceReminder] = []
        self.waste_logs: list[WasteLog] = []
        self.dough_stocks: list[DoughStock] = []
        self.dough_batches: list[DoughBatch] = []
        self.box_stocks: list[BoxStock] = []
        self.ingredients: list[Ingredient] = []
        self.deliveries: dict[UUID, ReportDelivery] = {}
        self.audit_records: list[dict] = []

        # Seed two pizza products & variants
        self.p_pep = Product(id=uuid4(), category="PIZZA", name="Pepperoni", sort_order=1)
        self.p_haw = Product(id=uuid4(), category="PIZZA", name="Hawaiana", sort_order=2)
        self.products[self.p_pep.id] = self.p_pep
        self.products[self.p_haw.id] = self.p_haw

        self.v_pep_fam = ProductVariant(
            id=uuid4(),
            product_id=self.p_pep.id,
            size_code="FAMILIAR",
            price=Decimal("40.00"),
        )
        self.v_haw_fam = ProductVariant(
            id=uuid4(),
            product_id=self.p_haw.id,
            size_code="FAMILIAR",
            price=Decimal("38.00"),
        )
        self.v_pep_med = ProductVariant(
            id=uuid4(),
            product_id=self.p_pep.id,
            size_code="MEDIUM",
            price=Decimal("26.00"),
        )
        for v in (self.v_pep_fam, self.v_haw_fam, self.v_pep_med):
            self.variants[v.id] = v

    # --- StoreRepository methods ---
    async def ensure_default_settings(self) -> BusinessSettings:
        return self.biz_settings

    # --- ReportingRepository methods ---
    async def get_latest_session_for_business_date(self, business_date: date):
        matches = [s for s in self.sessions if s.business_date == business_date]
        return max(matches, key=lambda s: s.opened_at) if matches else None

    async def list_store_sessions_in_range(self, start_date: date, end_date: date):
        return [s for s in self.sessions if start_date <= s.business_date <= end_date]

    async def list_store_pauses_overlapping_range(self, start_dt: datetime, end_dt: datetime):
        return [
            p
            for p in self.pauses
            if p.started_at <= end_dt and (p.ended_at is None or p.ended_at >= start_dt)
        ]

    async def list_active_payments_in_range(self, start_date: date, end_date: date):
        return [
            (p, self.orders[p.order_id])
            for p in sorted(self.payments, key=lambda x: x.created_at)
            if start_date <= p.business_date <= end_date and p.status == "ACTIVE"
        ]

    async def list_expenses_in_range(self, start_date: date, end_date: date):
        return [e for e in self.expenses if start_date <= e.business_date <= end_date]

    async def list_orders_in_range(self, start_date: date, end_date: date):
        return [
            o
            for o in self.orders.values()
            if start_date <= o.business_date <= end_date
        ]

    async def list_order_items_for_orders(self, order_ids):
        wanted = set(order_ids)
        return [oi for oi in self.order_items if oi.order_id in wanted]

    async def list_order_items_with_catalog_for_orders(self, order_ids):
        wanted = set(order_ids)
        out = []
        for oi in self.order_items:
            if oi.order_id in wanted:
                v = self.variants[oi.product_variant_id]
                p = self.products[v.product_id]
                out.append((oi, v, p))
        return out

    async def get_product_names_by_variant_ids(self, variant_ids):
        return {
            vid: self.products[self.variants[vid].product_id].name
            for vid in variant_ids
            if vid in self.variants
        }

    async def list_active_payments_for_orders(self, order_ids):
        wanted = set(order_ids)
        return [p for p in self.payments if p.order_id in wanted and p.status == "ACTIVE"]

    async def list_available_resellables(self):
        return [r for r in self.resellables if r.status == "AVAILABLE"]

    async def list_resellables_in_range(self, start_date: date, end_date: date):
        return [r for r in self.resellables if start_date <= r.business_date <= end_date]

    async def list_pending_invoice_reminders(self):
        return [r for r in self.reminders if r.status == "PENDING"]

    async def list_waste_logs_in_range(self, start_date: date, end_date: date):
        return [w for w in self.waste_logs if start_date <= w.business_date <= end_date]

    async def list_dough_stocks(self):
        return list(self.dough_stocks)

    async def list_active_dough_batches(self):
        return [b for b in self.dough_batches if b.status == "ACTIVE" and b.remaining_qty > 0]

    async def list_box_stocks(self):
        return list(self.box_stocks)

    async def list_tracked_ingredients(self):
        return [i for i in self.ingredients if i.tracks_stock and i.is_active]

    async def claim_delivery(
        self, *, delivery_type: str, business_date: date, slot_key: str, now: datetime
    ):
        d = ReportDelivery(
            id=uuid4(),
            delivery_type=delivery_type,
            business_date=business_date,
            slot_key=slot_key,
            status="PENDING",
            retry_count=0,
            telegram_message_id=None,
            error_detail=None,
            created_at=now,
            sent_at=None,
        )
        self.deliveries[d.id] = d
        return d

    async def mark_delivery_sent(
        self, delivery_id: UUID, *, telegram_message_id: str | None, sent_at: datetime
    ):
        d = self.deliveries[delivery_id]
        d.status = "SENT"
        d.telegram_message_id = telegram_message_id
        d.sent_at = sent_at
        return d

    async def mark_delivery_failed(self, delivery_id: UUID, *, error_detail: str):
        d = self.deliveries[delivery_id]
        d.status = "FAILED"
        d.error_detail = error_detail
        return d

    async def record(self, **kwargs):
        self.audit_records.append(kwargs)


def _make_service(
    monkeypatch: pytest.MonkeyPatch,
    world: InMemoryReportingWorld,
    *,
    now: datetime,
    telegram_client: TelegramClient | None = None,
) -> ReportingService:
    monkeypatch.setattr(
        "app.modules.reporting.service.ReportingRepository",
        lambda _session: world,
    )
    monkeypatch.setattr(
        "app.modules.reporting.service.StoreRepository",
        lambda _session: world,
    )
    monkeypatch.setattr(
        "app.modules.reporting.service.AuditService",
        lambda _session: world,
    )
    session = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    tg = telegram_client or AsyncMock(spec=TelegramClient)
    if isinstance(tg, AsyncMock):
        tg.send_message = AsyncMock(return_value="777")
    return ReportingService(
        session,
        telegram_client=tg,
        settings=Settings(),
        clock=lambda: now,
    )


def test_report_delivery_model_and_monthly_dto_contract():
    table = ReportDelivery.__table__
    assert table.name == "report_deliveries"
    constraint_names = {c.name for c in table.constraints if getattr(c, "name", None)}
    assert "uq_report_deliveries_type_date_slot" in constraint_names
    assert any("delivery_type" in name for name in constraint_names)
    assert any("status" in name for name in constraint_names)

    # Contract adjustment: field name without typographical space
    ops_fields = MonthlyReportDTO.model_fields["operations"].annotation.model_fields
    assert "resellable_recovered_vs_discarded" in ops_fields


@pytest.mark.asyncio
async def test_daily_report_separates_payments_and_orders_dates_and_excludes_voided_and_waste(
    monkeypatch,
):
    world = InMemoryReportingWorld()
    user_id = uuid4()

    # Session opened on Day D with S/ 50.00, no session opened on Day D+1
    world.sessions.append(
        StoreSession(
            id=uuid4(),
            business_date=DAY_D,
            opening_cash_amount=Decimal("50.00"),
            opened_at=_lima_utc(2026, 12, 30, 16, 0),
            opened_by=user_id,
            closed_at=_lima_utc(2026, 12, 30, 22, 0),
            closed_by=user_id,
            close_type="MANUAL",
            notes=None,
        )
    )

    # Order 1 on Day D: S/ 40.00, paid on Day D+1 (deferred payment) + VOIDED payment on Day D
    o1 = Order(
        id=uuid4(),
        order_number=1,
        business_date=DAY_D,
        order_type="TAKEOUT",
        operational_status="DELIVERED",
        payment_status="PAID",
        customer_name="Ana",
        subtotal_amount=Decimal("40.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("40.00"),
        source_channel="PWA",
        created_by=user_id,
        created_at=_lima_utc(2026, 12, 30, 18, 0),
    )
    world.orders[o1.id] = o1
    world.order_items.append(
        OrderItem(
            id=uuid4(),
            order_id=o1.id,
            product_variant_id=world.v_pep_fam.id,
            item_name_snapshot="Pepperoni Familiar",
            unit_price_snapshot=Decimal("40.00"),
            quantity=1,
            line_total=Decimal("40.00"),
        )
    )
    # Voided payment on Day D (must be excluded)
    world.payments.append(
        Payment(
            id=uuid4(),
            order_id=o1.id,
            business_date=DAY_D,
            payment_method="CASH",
            status="VOIDED",
            amount=Decimal("40.00"),
            cash_received=Decimal("40.00"),
            change_via_yape=Decimal("0.00"),
            verification_status="NOT_APPLICABLE",
            created_at=_lima_utc(2026, 12, 30, 18, 5),
        )
    )
    # Active deferred payment on Day D+1 (cash 50, change_via_yape 10)
    world.payments.append(
        Payment(
            id=uuid4(),
            order_id=o1.id,
            business_date=DAY_D_PLUS_1,
            payment_method="CASH",
            status="ACTIVE",
            amount=Decimal("40.00"),
            cash_received=Decimal("50.00"),
            change_via_yape=Decimal("10.00"),
            verification_status="NOT_APPLICABLE",
            created_at=_lima_utc(2026, 12, 31, 17, 0),
        )
    )

    # Order 2 on Day D: YAPE PENDING S/ 26.00
    o2 = Order(
        id=uuid4(),
        order_number=2,
        business_date=DAY_D,
        order_type="DINE_IN",
        operational_status="DELIVERED",
        payment_status="PAID",
        customer_name="Luis",
        subtotal_amount=Decimal("26.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("26.00"),
        source_channel="PWA",
        created_by=user_id,
        created_at=_lima_utc(2026, 12, 30, 19, 0),
    )
    world.orders[o2.id] = o2
    world.order_items.append(
        OrderItem(
            id=uuid4(),
            order_id=o2.id,
            product_variant_id=world.v_pep_med.id,
            item_name_snapshot="Pepperoni Mediana",
            unit_price_snapshot=Decimal("26.00"),
            quantity=1,
            line_total=Decimal("26.00"),
        )
    )
    world.payments.append(
        Payment(
            id=uuid4(),
            order_id=o2.id,
            business_date=DAY_D,
            payment_method="YAPE",
            status="ACTIVE",
            amount=Decimal("26.00"),
            cash_received=None,
            change_via_yape=Decimal("0.00"),
            verification_status="PENDING",
            created_at=_lima_utc(2026, 12, 30, 19, 5),
        )
    )

    # Order 3 on Day D: INTERNAL_CONSUMPTION (S/ 0.00)
    o3 = Order(
        id=uuid4(),
        order_number=3,
        business_date=DAY_D,
        order_type="INTERNAL_CONSUMPTION",
        operational_status="DELIVERED",
        payment_status="PAID",
        subtotal_amount=Decimal("0.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("0.00"),
        source_channel="PWA",
        created_by=user_id,
        created_at=_lima_utc(2026, 12, 30, 20, 0),
    )
    world.orders[o3.id] = o3
    world.order_items.append(
        OrderItem(
            id=uuid4(),
            order_id=o3.id,
            product_variant_id=world.v_pep_med.id,
            item_name_snapshot="Pepperoni Mediana",
            unit_price_snapshot=Decimal("0.00"),
            quantity=1,
            line_total=Decimal("0.00"),
        )
    )

    # Expense on Day D: S/ 10.00 CASH; WasteLog informative: S/ 15.00 (must NOT touch cash!)
    world.expenses.append(
        Expense(
            id=uuid4(),
            business_date=DAY_D,
            category="SUPPLIES",
            description="Servilletas",
            amount=Decimal("10.00"),
            payment_method="CASH",
            source_channel="PWA",
            created_by=user_id,
            created_at=_lima_utc(2026, 12, 30, 17, 0),
        )
    )
    world.waste_logs.append(
        WasteLog(
            id=uuid4(),
            business_date=DAY_D,
            waste_type="DOUGH_EXPIRED",
            quantity=Decimal("2.00"),
            estimated_cost=Decimal("15.00"),
            reason="Lote vencido",
            source_channel="PWA",
            created_by=user_id,
            created_at=_lima_utc(2026, 12, 30, 17, 30),
        )
    )

    service = _make_service(monkeypatch, world, now=_lima_utc(2026, 12, 30, 22, 30))

    # Check Day D report
    rep_d = await service.get_daily_report(DAY_D)
    assert rep_d.has_session_opened is True
    assert rep_d.opening_cash_amount == Decimal("50.00")
    assert rep_d.sales_by_method["CASH"] == Decimal("0.00")
    assert rep_d.yape_pending_amount == Decimal("26.00")
    assert rep_d.total_sales == Decimal("26.00")
    assert rep_d.expenses_total == Decimal("10.00")
    assert rep_d.expected_physical_cash == Decimal("40.00")  # 50 + 0 + 0 - 10 (waste excluded)
    assert rep_d.expected_net_yape == Decimal("26.00")
    assert rep_d.net_operating_balance == Decimal("16.00")  # 26 - 10
    assert len(rep_d.pending_yape_list) == 1
    assert rep_d.completed_orders_count == 2  # o1 + o2 (o3 is internal)
    assert rep_d.pizzas_sold_by_size == {"PERSONAL": 0, "MEDIUM": 1, "FAMILIAR": 1}
    assert rep_d.internal_consumption_summary.orders_count == 1
    assert rep_d.internal_consumption_summary.total_amount == Decimal("0.00")
    assert rep_d.waste_summary.count == 1
    assert rep_d.waste_summary.estimated_cost_total == Decimal("15.00")

    # Check Day D+1 report (deferred payment hits cash on D+1, volume = 0 on D+1)
    rep_d1 = await service.get_daily_report(DAY_D_PLUS_1)
    assert rep_d1.has_session_opened is False
    assert rep_d1.opening_cash_amount == Decimal("0.00")
    assert rep_d1.sales_by_method["CASH"] == Decimal("40.00")
    assert rep_d1.yape_change_given_total == Decimal("10.00")
    assert rep_d1.expected_physical_cash == Decimal("50.00")  # 0 + 40 + 10 - 0
    assert rep_d1.expected_net_yape == Decimal("-10.00")  # 0 - 10 - 0
    assert rep_d1.completed_orders_count == 0


@pytest.mark.asyncio
async def test_monthly_report_aggregates_and_excludes_auto_timeout_and_paused_sessions(
    monkeypatch,
):
    world = InMemoryReportingWorld()
    user_id = uuid4()

    # 3 store sessions in Dec 2026:
    # - Dec 10: MANUAL 16:00 -> 22:00 (360 min) [INCLUDED]
    # - Dec 11: MANUAL 17:00 -> 23:00 (360 min) [INCLUDED]
    # - Dec 12: AUTO_TIMEOUT 16:00 -> 23:30 [EXCLUDED]
    # - Dec 15: MANUAL 16:00 -> 20:00 during a StorePause [EXCLUDED]
    world.sessions.extend(
        [
            StoreSession(
                id=uuid4(),
                business_date=date(2026, 12, 10),
                opening_cash_amount=Decimal("50.00"),
                opened_at=_lima_utc(2026, 12, 10, 16, 0),
                opened_by=user_id,
                closed_at=_lima_utc(2026, 12, 10, 22, 0),
                closed_by=user_id,
                close_type="MANUAL",
            ),
            StoreSession(
                id=uuid4(),
                business_date=date(2026, 12, 11),
                opening_cash_amount=Decimal("50.00"),
                opened_at=_lima_utc(2026, 12, 11, 17, 0),
                opened_by=user_id,
                closed_at=_lima_utc(2026, 12, 11, 23, 0),
                closed_by=user_id,
                close_type="MANUAL",
            ),
            StoreSession(
                id=uuid4(),
                business_date=date(2026, 12, 12),
                opening_cash_amount=Decimal("50.00"),
                opened_at=_lima_utc(2026, 12, 12, 16, 0),
                opened_by=user_id,
                closed_at=_lima_utc(2026, 12, 12, 23, 30),
                closed_by=None,
                close_type="AUTO_TIMEOUT",
            ),
            StoreSession(
                id=uuid4(),
                business_date=date(2026, 12, 15),
                opening_cash_amount=Decimal("50.00"),
                opened_at=_lima_utc(2026, 12, 15, 16, 0),
                opened_by=user_id,
                closed_at=_lima_utc(2026, 12, 15, 20, 0),
                closed_by=user_id,
                close_type="MANUAL",
            ),
        ]
    )
    world.pauses.append(
        StorePause(
            id=uuid4(),
            started_at=_lima_utc(2026, 12, 15, 10, 0),
            ended_at=_lima_utc(2026, 12, 16, 10, 0),
            reason="Mantenimiento",
            started_by=user_id,
            ended_by=user_id,
        )
    )

    # Commercial half-and-half order with S/ 5.00 discount
    o_half = Order(
        id=uuid4(),
        order_number=1,
        business_date=date(2026, 12, 10),
        order_type="PICKUP",
        operational_status="DELIVERED",
        payment_status="PAID",
        subtotal_amount=Decimal("40.00"),
        discount_amount=Decimal("5.00"),
        total_amount=Decimal("35.00"),
        source_channel="PWA",
        created_by=user_id,
        created_at=_lima_utc(2026, 12, 10, 18, 0),
    )
    world.orders[o_half.id] = o_half
    oi_half = OrderItem(
        id=uuid4(),
        order_id=o_half.id,
        product_variant_id=world.v_pep_fam.id,
        second_product_variant_id=world.v_haw_fam.id,
        item_name_snapshot="Mitad Pepperoni / Mitad Hawaiana Familiar",
        unit_price_snapshot=Decimal("40.00"),
        quantity=1,
        line_total=Decimal("40.00"),
    )
    world.order_items.append(oi_half)
    world.payments.append(
        Payment(
            id=uuid4(),
            order_id=o_half.id,
            business_date=date(2026, 12, 10),
            payment_method="YAPE",
            status="ACTIVE",
            amount=Decimal("35.00"),
            change_via_yape=Decimal("0.00"),
            verification_status="VERIFIED",
            created_at=_lima_utc(2026, 12, 10, 18, 5),
        )
    )

    # Cancelled order + resellable recovery (1 SOLD, 1 DISCARDED -> 50.00%)
    o_cancel = Order(
        id=uuid4(),
        order_number=2,
        business_date=date(2026, 12, 10),
        order_type="TAKEOUT",
        operational_status="CANCELLED",
        payment_status="PENDING",
        subtotal_amount=Decimal("26.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("26.00"),
        source_channel="PWA",
        created_by=user_id,
        created_at=_lima_utc(2026, 12, 10, 19, 0),
    )
    world.orders[o_cancel.id] = o_cancel
    world.resellables.extend(
        [
            ResellableItem(
                id=uuid4(),
                source_order_item_id=oi_half.id,
                resold_order_item_id=oi_half.id,
                business_date=date(2026, 12, 10),
                size_code="MEDIUM",
                item_description_snapshot="Pepperoni Mediana",
                suggested_price=Decimal("26.00"),
                prep_state="BAKED",
                status="SOLD",
                created_by=user_id,
                created_at=_lima_utc(2026, 12, 10, 19, 5),
            ),
            ResellableItem(
                id=uuid4(),
                source_order_item_id=oi_half.id,
                resold_order_item_id=None,
                business_date=date(2026, 12, 10),
                size_code="MEDIUM",
                item_description_snapshot="Hawaiana Mediana",
                suggested_price=Decimal("24.00"),
                prep_state="UNBAKED",
                status="DISCARDED",
                created_by=user_id,
                created_at=_lima_utc(2026, 12, 10, 19, 6),
            ),
        ]
    )

    world.expenses.append(
        Expense(
            id=uuid4(),
            business_date=date(2026, 12, 10),
            category="INGREDIENTS",
            description="Queso",
            amount=Decimal("15.00"),
            payment_method="CASH",
            source_channel="PWA",
            created_by=user_id,
            created_at=_lima_utc(2026, 12, 10, 17, 0),
        )
    )

    service = _make_service(monkeypatch, world, now=_lima_utc(2027, 1, 1, 9, 0))
    report = await service.get_monthly_report(2026, 12)

    assert report.period.start_date == date(2026, 12, 1)
    assert report.period.end_date == date(2026, 12, 31)
    assert len(report.daily_breakdown) == 31

    assert report.financials.gross_sales_before_discounts == Decimal("40.00")
    assert report.financials.discounts_granted_total == Decimal("5.00")
    assert report.financials.net_sales_collected == Decimal("35.00")
    assert report.financials.expenses_total == Decimal("15.00")
    assert report.financials.net_cashflow == Decimal("20.00")

    assert report.operations.total_orders == 1
    assert report.operations.orders_by_type == {"DINE_IN": 0, "TAKEOUT": 0, "PICKUP": 1}
    assert report.operations.half_and_half_count == 1
    assert report.operations.cancelled_orders_count == 1
    assert report.operations.top_varieties[0].name == "Pepperoni / Hawaiana"
    assert report.operations.resellable_recovered_vs_discarded.recovered_sold_count == 1
    assert report.operations.resellable_recovered_vs_discarded.discarded_count == 1
    assert report.operations.resellable_recovered_vs_discarded.recovered_amount == Decimal("26.00")
    assert report.operations.resellable_recovered_vs_discarded.recovery_rate_pct == Decimal("50.00")

    # Real hours: average of (16:00-22:00) and (17:00-23:00) => 16:30 to 22:30, 360 min
    assert report.real_hours_metrics.manual_sessions_count == 2
    assert report.real_hours_metrics.excluded_auto_timeout_count == 1
    assert report.real_hours_metrics.excluded_paused_sessions_count == 1
    assert report.real_hours_metrics.avg_open_time_local == "16:30"
    assert report.real_hours_metrics.avg_close_time_local == "22:30"
    assert report.real_hours_metrics.avg_duration_minutes == 360.0

    # Dec 15 and Dec 16 flagged was_paused=True
    by_day = {row.business_date: row for row in report.daily_breakdown}
    assert by_day[date(2026, 12, 15)].was_paused is True
    assert by_day[date(2026, 12, 16)].was_paused is True
    assert by_day[date(2026, 12, 10)].was_paused is False


def test_reporting_endpoints_rbac_and_manual_telegram_slot_key(monkeypatch):
    world = InMemoryReportingWorld()
    service = _make_service(monkeypatch, world, now=_lima_utc(2026, 12, 30, 20, 0))

    app = create_app()
    app.state.skip_bootstrap = True
    app.state.skip_scheduler = True

    active_user = [_actor("OWNER")]
    app.dependency_overrides[get_current_user] = lambda: active_user[0]
    app.dependency_overrides[get_reporting_service] = lambda: service

    with TestClient(app) as client:
        # OWNER can access daily, monthly, and manual telegram send
        r_daily = client.get("/api/v1/reports/daily?business_date=2026-12-30")
        assert r_daily.status_code == 200
        r_monthly = client.get("/api/v1/reports/monthly?year=2026&month=12")
        assert r_monthly.status_code == 200
        assert "resellable_recovered_vs_discarded" in r_monthly.json()["operations"]

        r_send = client.post(
            "/api/v1/reports/telegram/send-daily",
            json={"business_date": "2026-12-30"},
        )
        assert r_send.status_code == 200
        assert r_send.json()["slot_key"].startswith("MANUAL_")
        assert r_send.json()["status"] == "SENT"

        # ADMIN can access daily and monthly, but NOT manual telegram send
        active_user[0] = _actor("ADMIN")
        assert client.get("/api/v1/reports/daily").status_code == 200
        assert client.get("/api/v1/reports/monthly?year=2026&month=12").status_code == 200
        assert client.post("/api/v1/reports/telegram/send-daily").status_code == 403

        # CASHIER can access daily, but NOT monthly or manual telegram send
        active_user[0] = _actor("CASHIER")
        assert client.get("/api/v1/reports/daily").status_code == 200
        assert client.get("/api/v1/reports/monthly?year=2026&month=12").status_code == 403
        assert client.post("/api/v1/reports/telegram/send-daily").status_code == 403

        # WAITER gets 403 on all reporting endpoints
        active_user[0] = _actor("WAITER")
        assert client.get("/api/v1/reports/daily").status_code == 403
        assert client.get("/api/v1/reports/monthly?year=2026&month=12").status_code == 403
        assert client.post("/api/v1/reports/telegram/send-daily").status_code == 403
