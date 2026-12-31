from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
from app.core.config import Settings
from app.core.ws_tickets import WsTicketStore
from app.modules.billing_reminders.models import InvoiceReminder
from app.modules.cash.models import Expense, Payment
from app.modules.catalog.models import Ingredient
from app.modules.inventory.models import BoxStock, DoughBatch, DoughStock, WasteLog
from app.modules.orders.models import Order, OrderItem, ResellableItem
from app.modules.reporting.models import ReportDelivery
from app.modules.reporting.repository import MAX_DELIVERY_RETRIES, RETRY_BACKOFF_MINUTES
from app.modules.reporting.scheduler import ReportingScheduler
from app.modules.reporting.telegram_client import TelegramClient, TelegramDeliveryError
from app.modules.store.models import (
    BusinessSettings,
    ReportSchedule,
    StorePause,
    StoreSession,
)
from app.realtime.ws_manager import WebSocketManager

DAY_D = date(2026, 12, 30)  # Wednesday (isoweekday = 3)
DAY_NEXT = date(2026, 12, 31)


class InMemorySchedulerWorld:
    """In-memory fake for ReportingRepository, StoreRepository, and AuditService."""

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
            updated_at=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
        )
        self.schedules: list[ReportSchedule] = [
            ReportSchedule(
                id=uuid4(),
                slot_code="CLOSING",
                trigger_mode="HYBRID_CLOSE",
                scheduled_time=None,
                report_scope="CURRENT_DAY",
                is_active=True,
            ),
            ReportSchedule(
                id=uuid4(),
                slot_code="MORNING",
                trigger_mode="FIXED_TIME",
                scheduled_time=time(9, 0),
                report_scope="PREVIOUS_DAY",
                is_active=False,
            ),
        ]
        self.sessions: list[StoreSession] = []
        self.pauses: list[StorePause] = []
        self.deliveries: dict[tuple[str, date, str], ReportDelivery] = {}
        self.deliveries_by_id: dict[UUID, ReportDelivery] = {}
        self.dough_stocks: list[DoughStock] = []
        self.dough_batches: list[DoughBatch] = []
        self.box_stocks: list[BoxStock] = []
        self.ingredients: list[Ingredient] = []
        self.orders: list[Order] = []
        self.order_items: list[OrderItem] = []
        self.payments: list[tuple[Payment, Order]] = []
        self.expenses: list[Expense] = []
        self.resellables: list[ResellableItem] = []
        self.reminders: list[InvoiceReminder] = []
        self.waste_logs: list[WasteLog] = []
        self.audit_records: list[dict] = []
        self.purged_cutoffs: list[datetime] = []

    # --- StoreRepository fake methods ---
    async def ensure_default_settings(self) -> BusinessSettings:
        return self.biz_settings

    async def get_active_pause(self, *, for_update: bool = False) -> StorePause | None:
        for p in self.pauses:
            if p.ended_at is None:
                return p
        return None

    async def get_active_session(self, *, for_update: bool = False) -> StoreSession | None:
        for s in self.sessions:
            if s.closed_at is None:
                return s
        return None

    async def list_report_schedules(self) -> list[ReportSchedule]:
        return list(self.schedules)

    # --- ReportingRepository fake methods ---
    async def claim_delivery(
        self,
        *,
        delivery_type: str,
        business_date: date,
        slot_key: str,
        now: datetime,
    ) -> ReportDelivery | None:
        key = (delivery_type, business_date, slot_key)
        existing = self.deliveries.get(key)
        if existing is None:
            created = ReportDelivery(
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
            self.deliveries[key] = created
            self.deliveries_by_id[created.id] = created
            return created

        if existing.status != "FAILED":
            return None
        if existing.retry_count >= MAX_DELIVERY_RETRIES:
            return None
        required_wait = timedelta(minutes=RETRY_BACKOFF_MINUTES * (existing.retry_count + 1))
        if now - existing.created_at < required_wait:
            return None

        existing.status = "PENDING"
        existing.retry_count += 1
        existing.error_detail = None
        return existing

    async def mark_delivery_sent(
        self,
        delivery_id: UUID,
        *,
        telegram_message_id: str | None,
        sent_at: datetime,
    ) -> ReportDelivery:
        d = self.deliveries_by_id[delivery_id]
        d.status = "SENT"
        d.telegram_message_id = telegram_message_id
        d.error_detail = None
        d.sent_at = sent_at
        return d

    async def mark_delivery_failed(
        self,
        delivery_id: UUID,
        *,
        error_detail: str,
    ) -> ReportDelivery:
        d = self.deliveries_by_id[delivery_id]
        d.status = "FAILED"
        d.error_detail = error_detail
        return d

    async def purge_expired_mcp_pending_actions(self, *, older_than: datetime) -> int:
        self.purged_cutoffs.append(older_than)
        return 0

    async def get_latest_session_for_business_date(
        self, business_date: date
    ) -> StoreSession | None:
        matches = [s for s in self.sessions if s.business_date == business_date]
        if not matches:
            return None
        return max(matches, key=lambda s: s.opened_at)

    async def has_activity_on_business_date(self, business_date: date) -> bool:
        return (
            any(s.business_date == business_date for s in self.sessions)
            or any(o.business_date == business_date for o in self.orders)
            or any(p.business_date == business_date for p, _ in self.payments)
            or any(e.business_date == business_date for e in self.expenses)
        )

    async def has_activity_in_date_range(self, start_date: date, end_date: date) -> bool:
        return any(start_date <= o.business_date <= end_date for o in self.orders) or any(
            start_date <= e.business_date <= end_date for e in self.expenses
        )

    async def list_store_sessions_in_range(self, start_date: date, end_date: date):
        return [s for s in self.sessions if start_date <= s.business_date <= end_date]

    async def list_store_pauses_overlapping_range(self, start_dt: datetime, end_dt: datetime):
        return [
            p
            for p in self.pauses
            if p.started_at <= end_dt and (p.ended_at is None or p.ended_at >= start_dt)
        ]

    async def get_latest_ended_pause(self) -> StorePause | None:
        ended = [p for p in self.pauses if p.ended_at is not None]
        if not ended:
            return None
        return max(ended, key=lambda p: p.ended_at or datetime.min.replace(tzinfo=UTC))

    async def list_active_payments_in_range(self, start_date: date, end_date: date):
        return [
            (p, o)
            for p, o in self.payments
            if start_date <= p.business_date <= end_date and p.status == "ACTIVE"
        ]

    async def list_expenses_in_range(self, start_date: date, end_date: date):
        return [e for e in self.expenses if start_date <= e.business_date <= end_date]

    async def list_orders_in_range(self, start_date: date, end_date: date):
        return [o for o in self.orders if start_date <= o.business_date <= end_date]

    async def list_order_items_for_orders(self, order_ids):
        wanted = set(order_ids)
        return [oi for oi in self.order_items if oi.order_id in wanted]

    async def list_order_items_with_catalog_for_orders(self, order_ids):
        return []

    async def get_product_names_by_variant_ids(self, variant_ids):
        return {}

    async def list_active_payments_for_orders(self, order_ids):
        wanted = set(order_ids)
        return [p for p, _ in self.payments if p.order_id in wanted and p.status == "ACTIVE"]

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

    # --- AuditService fake ---
    async def record(self, **kwargs):
        self.audit_records.append(kwargs)


def _wire_scheduler(
    monkeypatch: pytest.MonkeyPatch,
    world: InMemorySchedulerWorld,
    *,
    telegram_mock: AsyncMock,
    ws_mock: WebSocketManager | None = None,
    ticket_store: WsTicketStore | None = None,
) -> tuple[ReportingScheduler, AsyncMock]:
    monkeypatch.setattr(
        "app.modules.reporting.scheduler.ReportingRepository",
        lambda _session: world,
    )
    monkeypatch.setattr(
        "app.modules.reporting.scheduler.StoreRepository",
        lambda _session: world,
    )
    monkeypatch.setattr(
        "app.modules.reporting.scheduler.AuditService",
        lambda _session: world,
    )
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
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()

    ws = ws_mock or AsyncMock(spec=WebSocketManager)
    if isinstance(ws, AsyncMock):
        ws.broadcast_event = AsyncMock()

    scheduler = ReportingScheduler(
        session_factory=AsyncMock(),  # unused when calling run_cycle_with_session
        telegram_client=telegram_mock,
        websocket_manager=ws,
        ticket_store=ticket_store or WsTicketStore(),
        app_settings=Settings(),
    )
    return scheduler, session


def _lima_utc(y: int, m: int, d: int, hh: int, mm: int) -> datetime:
    """Convert America/Lima (UTC-5) wall time to UTC datetime."""
    return datetime(y, m, d, hh, mm, tzinfo=UTC) + timedelta(hours=5)


@pytest.mark.asyncio
async def test_ten_consecutive_cycles_send_at_most_one_message_per_key(monkeypatch):
    world = InMemorySchedulerWorld()
    world.dough_stocks.append(
        DoughStock(
            id=uuid4(),
            size_code="FAMILIAR",
            name="Masa Familiar",
            slices_count=8,
            current_stock=-2,
            min_stock_alert=5,
        )
    )
    world.box_stocks.append(
        BoxStock(
            id=uuid4(),
            size_code="FAMILIAR",
            name="Caja Familiar",
            current_stock=5,
            min_stock_alert=20,
        )
    )
    ing_id = uuid4()
    world.ingredients.append(
        Ingredient(
            id=ing_id,
            name="Queso Mozzarella",
            tracks_stock=True,
            stock_unit="GRAMS",
            current_stock=900,
            min_stock_alert=1500,
            notify_low_stock=True,
            is_active=True,
        )
    )
    world.dough_batches.append(
        DoughBatch(
            id=uuid4(),
            dough_stock_id=world.dough_stocks[0].id,
            produced_date=date(2026, 12, 27),
            original_expires_at=DAY_D,
            expires_at=DAY_D,
            initial_qty=10,
            remaining_qty=4,
            status="ACTIVE",
            created_by=uuid4(),
            created_at=_lima_utc(2026, 12, 27, 15, 0),
        )
    )

    tg = AsyncMock(spec=TelegramClient)
    tg.send_message = AsyncMock(return_value="101")
    scheduler, session = _wire_scheduler(monkeypatch, world, telegram_mock=tg)

    # 17:00 Lima -> inside [16:00, 23:00], bucket = 17 // 6 = 2
    base_now = _lima_utc(2026, 12, 30, 17, 0)
    for i in range(10):
        await scheduler.run_cycle_with_session(session, now=base_now + timedelta(seconds=i * 5))

    # Exactly 4 distinct alert keys sent ONCE each across 10 cycles
    assert tg.send_message.await_count == 4
    expected_keys = {
        ("NEGATIVE_STOCK_ALERT", DAY_D, "BUCKET_2"),
        ("DOUGH_EXPIRY_ALERT", DAY_D, "EXPIRY_DAILY"),
        ("LOW_BOX_ALERT", DAY_D, "LOW_BOX_DAILY"),
        ("LOW_INGREDIENT_ALERT", DAY_D, f"LOW_ING_{ing_id}"),
    }
    assert set(world.deliveries.keys()) == expected_keys
    assert all(d.status == "SENT" for d in world.deliveries.values())

    # Moving to next bucket (18:00 Lima -> 18 // 6 = 3) triggers NEGATIVE_STOCK_ALERT once more
    await scheduler.run_cycle_with_session(session, now=_lima_utc(2026, 12, 30, 18, 0))
    assert tg.send_message.await_count == 5
    assert ("NEGATIVE_STOCK_ALERT", DAY_D, "BUCKET_3") in world.deliveries


@pytest.mark.asyncio
async def test_manual_close_at_2200_sends_closing_at_2230_and_not_again_at_2330(monkeypatch):
    world = InMemorySchedulerWorld()
    world.sessions.append(
        StoreSession(
            id=uuid4(),
            business_date=DAY_D,
            opening_cash_amount=Decimal("50.00"),
            opened_at=_lima_utc(2026, 12, 30, 16, 0),
            opened_by=uuid4(),
            closed_at=_lima_utc(2026, 12, 30, 22, 0),
            closed_by=uuid4(),
            close_type="MANUAL",
            notes=None,
        )
    )

    tg = AsyncMock(spec=TelegramClient)
    tg.send_message = AsyncMock(return_value="201")
    scheduler, session = _wire_scheduler(monkeypatch, world, telegram_mock=tg)

    # 22:29 Lima -> grace window (30m) not elapsed yet
    await scheduler.run_cycle_with_session(session, now=_lima_utc(2026, 12, 30, 22, 29))
    assert tg.send_message.await_count == 0

    # 22:30 Lima -> CLOSING sent once
    await scheduler.run_cycle_with_session(session, now=_lima_utc(2026, 12, 30, 22, 30))
    assert tg.send_message.await_count == 1
    assert ("DAILY_SCHEDULED", DAY_D, "CLOSING") in world.deliveries
    assert world.deliveries[("DAILY_SCHEDULED", DAY_D, "CLOSING")].status == "SENT"

    # 23:30 Lima (reference_close_time 23:00 + 30m) -> must NOT send a second report
    await scheduler.run_cycle_with_session(session, now=_lima_utc(2026, 12, 30, 23, 30))
    assert tg.send_message.await_count == 1


@pytest.mark.asyncio
async def test_forgot_to_close_triggers_auto_timeout_and_sends_closing_once(monkeypatch):
    world = InMemorySchedulerWorld()
    open_session = StoreSession(
        id=uuid4(),
        business_date=DAY_D,
        opening_cash_amount=Decimal("50.00"),
        opened_at=_lima_utc(2026, 12, 30, 16, 0),
        opened_by=uuid4(),
        closed_at=None,
        closed_by=None,
        close_type=None,
        notes=None,
    )
    world.sessions.append(open_session)

    tg = AsyncMock(spec=TelegramClient)
    tg.send_message = AsyncMock(return_value="301")
    ws = AsyncMock(spec=WebSocketManager)
    ws.broadcast_event = AsyncMock()
    scheduler, session = _wire_scheduler(monkeypatch, world, telegram_mock=tg, ws_mock=ws)

    # 23:29 Lima -> still open
    await scheduler.run_cycle_with_session(session, now=_lima_utc(2026, 12, 30, 23, 29))
    assert open_session.closed_at is None
    assert tg.send_message.await_count == 0

    # 23:30 Lima -> AUTO_TIMEOUT closes session, audits SYSTEM, broadcasts WS, sends CLOSING
    await scheduler.run_cycle_with_session(session, now=_lima_utc(2026, 12, 30, 23, 30))
    assert open_session.close_type == "AUTO_TIMEOUT"
    assert open_session.closed_by is None
    assert open_session.closed_at == _lima_utc(2026, 12, 30, 23, 30)
    assert len(world.audit_records) == 1
    assert world.audit_records[0]["action"] == "STORE_AUTO_CLOSED"
    assert world.audit_records[0]["source_channel"] == "SYSTEM"
    ws.broadcast_event.assert_awaited_once()
    assert ws.broadcast_event.await_args.kwargs["event"] == "store.state_changed"
    assert tg.send_message.await_count == 1
    assert ("DAILY_SCHEDULED", DAY_D, "CLOSING") in world.deliveries

    # Next cycle at 23:31 -> idempotent, zero duplicate messages
    await scheduler.run_cycle_with_session(session, now=_lima_utc(2026, 12, 30, 23, 31))
    assert tg.send_message.await_count == 1


@pytest.mark.asyncio
async def test_pause_and_outside_window_silence_alerts_but_monthly_runs_if_activity(monkeypatch):
    world = InMemorySchedulerWorld()
    world.dough_stocks.append(
        DoughStock(
            id=uuid4(),
            size_code="PERSONAL",
            name="Masa Personal",
            slices_count=4,
            current_stock=-5,
            min_stock_alert=5,
        )
    )
    tg = AsyncMock(spec=TelegramClient)
    tg.send_message = AsyncMock(return_value="401")
    scheduler, session = _wire_scheduler(monkeypatch, world, telegram_mock=tg)

    # 1. Outside [16:00, 23:00] at 10:00 Lima -> negative stock alert silenced
    await scheduler.run_cycle_with_session(session, now=_lima_utc(2026, 12, 30, 10, 0))
    assert tg.send_message.await_count == 0

    # 2. Active StorePause inside [16:00, 23:00] -> negative stock alert silenced
    world.pauses.append(
        StorePause(
            id=uuid4(),
            started_at=_lima_utc(2026, 12, 30, 12, 0),
            ended_at=None,
            reason="Feriado",
            started_by=uuid4(),
            ended_by=None,
        )
    )
    await scheduler.run_cycle_with_session(session, now=_lima_utc(2026, 12, 30, 17, 0))
    assert tg.send_message.await_count == 0

    # 3. Day 1 of next month (2027-01-01 09:00 Lima) during pause with NO Dec activity -> skipped
    await scheduler.run_cycle_with_session(session, now=_lima_utc(2027, 1, 1, 9, 0))
    assert tg.send_message.await_count == 0

    # 4. Adding an expense in Dec 2026 -> MONTHLY_SUMMARY runs even during pause
    world.expenses.append(
        Expense(
            id=uuid4(),
            business_date=date(2026, 12, 15),
            category="UTILITIES",
            description="Luz",
            amount=Decimal("120.00"),
            payment_method="YAPE",
            source_channel="PWA",
            created_by=uuid4(),
            created_at=_lima_utc(2026, 12, 15, 18, 0),
        )
    )
    await scheduler.run_cycle_with_session(session, now=_lima_utc(2027, 1, 1, 9, 5))
    assert tg.send_message.await_count == 1
    assert ("MONTHLY_SUMMARY", date(2027, 1, 1), "MONTH_2026_12") in world.deliveries


@pytest.mark.asyncio
async def test_non_working_day_silences_when_idle_and_runs_when_active(monkeypatch):
    world = InMemorySchedulerWorld()
    world.biz_settings.non_working_days = [3]  # Wednesday = 2026-12-30
    world.dough_stocks.append(
        DoughStock(
            id=uuid4(),
            size_code="MEDIUM",
            name="Masa Mediana",
            slices_count=6,
            current_stock=-1,
            min_stock_alert=5,
        )
    )
    tg = AsyncMock(spec=TelegramClient)
    tg.send_message = AsyncMock(return_value="501")
    scheduler, session = _wire_scheduler(monkeypatch, world, telegram_mock=tg)

    # Zero activity on non-working day -> silenced
    await scheduler.run_cycle_with_session(session, now=_lima_utc(2026, 12, 30, 17, 0))
    assert tg.send_message.await_count == 0

    # Store opened manually on non-working day -> alerts work normally
    world.sessions.append(
        StoreSession(
            id=uuid4(),
            business_date=DAY_D,
            opening_cash_amount=Decimal("50.00"),
            opened_at=_lima_utc(2026, 12, 30, 16, 30),
            opened_by=uuid4(),
            closed_at=None,
            closed_by=None,
            close_type=None,
            notes=None,
        )
    )
    await scheduler.run_cycle_with_session(session, now=_lima_utc(2026, 12, 30, 17, 5))
    assert tg.send_message.await_count == 1


@pytest.mark.asyncio
async def test_failed_delivery_backoff_and_max_retries_plus_ephemeral_purge(monkeypatch):
    world = InMemorySchedulerWorld()
    world.box_stocks.append(
        BoxStock(
            id=uuid4(),
            size_code="PERSONAL",
            name="Caja Personal",
            current_stock=2,
            min_stock_alert=20,
        )
    )
    tg = AsyncMock(spec=TelegramClient)
    tg.send_message = AsyncMock(side_effect=TelegramDeliveryError("Error de red"))

    clock_ticks = [100.0]
    ticket_store = WsTicketStore(clock=lambda: clock_ticks[0])
    ticket_store.issue_ticket(user_id=uuid4(), username="u", role="OWNER", ttl_seconds=10)
    clock_ticks[0] = 120.0  # ticket expired

    scheduler, session = _wire_scheduler(
        monkeypatch, world, telegram_mock=tg, ticket_store=ticket_store
    )

    t0 = _lima_utc(2026, 12, 30, 17, 0)
    await scheduler.run_cycle_with_session(session, now=t0)
    key = ("LOW_BOX_ALERT", DAY_D, "LOW_BOX_DAILY")
    assert world.deliveries[key].status == "FAILED"
    assert world.deliveries[key].retry_count == 0
    assert len(ticket_store._tickets) == 0
    assert world.purged_cutoffs[-1] == t0 - timedelta(hours=24)

    # +2 minutes -> inside 5m backoff, no retry
    await scheduler.run_cycle_with_session(session, now=t0 + timedelta(minutes=2))
    assert tg.send_message.await_count == 1

    # +5 minutes -> retry #1, now succeeds
    tg.send_message = AsyncMock(return_value="601")
    scheduler._telegram_client = tg
    await scheduler.run_cycle_with_session(session, now=t0 + timedelta(minutes=5))
    assert tg.send_message.await_count == 1
    assert world.deliveries[key].status == "SENT"
    assert world.deliveries[key].retry_count == 1
    assert world.deliveries[key].telegram_message_id == "601"


@pytest.mark.asyncio
async def test_telegram_client_never_leaks_bot_token_in_errors():
    secret_token = "123456:SUPER_SECRET_TELEGRAM_TOKEN"

    def _fail_transport(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"Connection failed for {request.url}", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_fail_transport)) as client:
        tg = TelegramClient(bot_token=secret_token, chat_id="99999", http_client=client)
        with pytest.raises(TelegramDeliveryError) as exc_info:
            await tg.send_message("Hola")
        assert secret_token not in str(exc_info.value)

    unconfigured = TelegramClient(bot_token="", chat_id="")
    with pytest.raises(TelegramDeliveryError):
        await unconfigured.send_message("Hola")
