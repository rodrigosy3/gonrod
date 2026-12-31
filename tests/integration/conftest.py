from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated

import asyncpg
import httpx
import pytest
import pytest_asyncio
from app.core import database as db_mod
from app.core.config import Settings
from app.core.database import get_db_session
from app.core.security import create_access_token, hash_password
from app.core.ws_tickets import WsTicketStore
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.auth.models import McpApiToken, McpPendingAction, RefreshToken, User
from app.modules.billing_reminders.models import InvoiceReminder
from app.modules.billing_reminders.router import get_billing_reminder_service
from app.modules.billing_reminders.service import BillingReminderService
from app.modules.cash.models import Expense, Payment
from app.modules.cash.router import get_cash_service
from app.modules.cash.service import CashService
from app.modules.catalog.models import Ingredient, ProductVariant
from app.modules.inventory.models import (
    BoxMovement,
    BoxStock,
    DoughBatch,
    DoughMovement,
    DoughStock,
    IngredientMovement,
    WasteLog,
)
from app.modules.inventory.router import get_inventory_service
from app.modules.inventory.service import InventoryService
from app.modules.lookup.models import DocumentLookup
from app.modules.orders.models import (
    Order,
    OrderItem,
    OrderItemIngredient,
    ResellableItem,
)
from app.modules.orders.router import get_order_service
from app.modules.orders.service import OrderService
from app.modules.reporting.models import ReportDelivery
from app.modules.reporting.router import get_reporting_service
from app.modules.reporting.service import ReportingService
from app.modules.store.models import (
    BusinessSettings,
    ReportSchedule,
    StorePause,
    StoreSession,
)
from app.modules.store.router import get_store_service
from app.modules.store.service import StoreService
from app.realtime.ws_manager import WebSocketManager
from fastapi import Depends, FastAPI
from sqlalchemy import delete, select, update
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_DB_NAME = "gonrod_test"
DEFAULT_TEST_NOW = datetime(2026, 7, 15, 22, 0, tzinfo=UTC)  # 17:00 America/Lima
DbSession = Annotated[AsyncSession, Depends(get_db_session)]


@dataclass
class EditableClock:
    """Mutable deterministic UTC clock shared across services, scheduler, and MCP."""

    now: datetime = DEFAULT_TEST_NOW

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **timedelta_kwargs: float) -> datetime:
        self.now = self.now + timedelta(**timedelta_kwargs)
        return self.now


def build_test_db_url() -> URL:
    override = os.environ.get("TEST_DATABASE_URL")
    if override:
        parsed = make_url(override)
        if parsed.database != TEST_DB_NAME:
            raise RuntimeError(
                f"Refusing to run integration tests against DB '{parsed.database}'."
            )
        return parsed

    base_url = make_url(Settings().database_url)
    return base_url.set(database=TEST_DB_NAME, host="127.0.0.1", port=5432)


async def _ensure_test_database_exists(url: URL) -> None:
    conn = await asyncpg.connect(
        user=url.username,
        password=url.password,
        host=url.host or "127.0.0.1",
        port=url.port or 5432,
        database="postgres",
    )
    try:
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1",
            TEST_DB_NAME,
        )
        if not exists:
            await conn.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def migrated_test_db_url() -> str:
    """Create dedicated gonrod_test DB if absent and apply Alembic migrations from head."""
    url = build_test_db_url()
    asyncio.run(_ensure_test_database_exists(url))

    rendered_url = url.render_as_string(hide_password=False)
    env = dict(os.environ, DATABASE_URL=rendered_url)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(REPO_ROOT / "backend" / "alembic.ini"),
            "upgrade",
            "head",
        ],
        cwd=str(REPO_ROOT),
        env=env,
        check=True,
    )
    return rendered_url


@pytest_asyncio.fixture
async def db_engine(migrated_test_db_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_test_db_url, poolclass=NullPool)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
def session_factory(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


@pytest_asyncio.fixture(autouse=True)
async def reset_gonrod_test_state(
    db_engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[None]:
    """Isolate every integration test inside gonrod_test while preserving Alembic seeds."""
    monkeypatch.setattr(db_mod, "_engine", db_engine)
    monkeypatch.setattr(db_mod, "_session_factory", session_factory)

    async with session_factory() as session:
        await session.execute(delete(WasteLog))
        await session.execute(delete(DoughMovement))
        await session.execute(delete(BoxMovement))
        await session.execute(delete(IngredientMovement))
        await session.execute(delete(ResellableItem))
        await session.execute(delete(OrderItemIngredient))
        await session.execute(delete(Payment))
        await session.execute(delete(InvoiceReminder))
        await session.execute(delete(OrderItem))
        await session.execute(delete(Order))
        await session.execute(delete(Expense))
        await session.execute(delete(DoughBatch))
        await session.execute(delete(ReportDelivery))
        await session.execute(delete(DocumentLookup))
        await session.execute(delete(StorePause))
        await session.execute(delete(StoreSession))
        await session.execute(delete(McpPendingAction))
        await session.execute(delete(McpApiToken))
        await session.execute(delete(RefreshToken))
        await session.execute(delete(AuditLog))
        await session.execute(
            update(BusinessSettings)
            .where(BusinessSettings.id == 1)
            .values(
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
                updated_by=None,
            )
        )
        await session.execute(delete(User))

        await session.execute(update(DoughStock).values(current_stock=0, min_stock_alert=5))
        await session.execute(update(BoxStock).values(current_stock=0, min_stock_alert=20))
        await session.execute(
            update(Ingredient)
            .where(Ingredient.name == "Queso Mozzarella")
            .values(
                tracks_stock=True,
                stock_unit="GRAMS",
                current_stock=0,
                min_stock_alert=1500,
                notify_low_stock=True,
                is_active=True,
            )
        )
        await session.execute(
            update(ReportSchedule)
            .where(ReportSchedule.slot_code == "CLOSING")
            .values(
                trigger_mode="HYBRID_CLOSE",
                scheduled_time=None,
                report_scope="CURRENT_DAY",
                is_active=True,
            )
        )
        await session.execute(
            update(ReportSchedule)
            .where(ReportSchedule.slot_code == "MORNING")
            .values(
                trigger_mode="FIXED_TIME",
                scheduled_time=time(8, 0),
                report_scope="PREVIOUS_DAY",
                is_active=False,
            )
        )
        box_extra_ids = select(ProductVariant.id).where(ProductVariant.price == Decimal("0.00"))
        await session.execute(
            update(ProductVariant)
            .where(ProductVariant.id.in_(box_extra_ids))
            .values(is_active=False)
        )
        await session.commit()

    yield


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> EditableClock:
    """Provide an EditableClock and wire module-level utc_now references to it."""
    editable = EditableClock()
    for target in (
        "app.modules.auth.service.utc_now",
        "app.modules.audit.repository.utc_now",
        "app.realtime.ws_manager.utc_now",
    ):
        monkeypatch.setattr(target, editable)
    return editable


@pytest.fixture
def isolated_ws_hub(monkeypatch: pytest.MonkeyPatch) -> tuple[WebSocketManager, WsTicketStore]:
    manager = WebSocketManager()
    tickets = WsTicketStore()
    monkeypatch.setattr("app.realtime.ws_manager.ws_manager", manager)
    monkeypatch.setattr("app.core.ws_tickets.ws_ticket_store", tickets)
    monkeypatch.setattr("app.modules.auth.service.ws_manager", manager)
    monkeypatch.setattr("app.modules.auth.service.ws_ticket_store", tickets)
    return manager, tickets


@pytest.fixture
def app_instance(
    session_factory: async_sessionmaker[AsyncSession],
    clock: EditableClock,
    isolated_ws_hub: tuple[WebSocketManager, WsTicketStore],
) -> FastAPI:
    manager, _ = isolated_ws_hub
    app = create_app()
    app.state.skip_bootstrap = True
    app.state.skip_scheduler = True
    app.state.mcp_session_factory = session_factory
    app.state.mcp_clock = clock
    app.state.mcp_ws_manager = manager

    def _override_store(session: DbSession) -> StoreService:
        return StoreService(session, websocket_manager=manager, clock=clock)

    def _override_inventory(session: DbSession) -> InventoryService:
        return InventoryService(session, websocket_manager=manager, clock=clock)

    def _override_orders(session: DbSession) -> OrderService:
        return OrderService(session, websocket_manager=manager, clock=clock)

    def _override_cash(session: DbSession) -> CashService:
        return CashService(session, websocket_manager=manager, clock=clock)

    def _override_reminders(session: DbSession) -> BillingReminderService:
        return BillingReminderService(session, clock=clock)

    def _override_reporting(session: DbSession) -> ReportingService:
        return ReportingService(session, clock=clock)

    app.dependency_overrides[get_store_service] = _override_store
    app.dependency_overrides[get_inventory_service] = _override_inventory
    app.dependency_overrides[get_order_service] = _override_orders
    app.dependency_overrides[get_cash_service] = _override_cash
    app.dependency_overrides[get_billing_reminder_service] = _override_reminders
    app.dependency_overrides[get_reporting_service] = _override_reporting
    return app


@pytest_asyncio.fixture
async def async_client(app_instance: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app_instance)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


@pytest.fixture
def user_factory(
    session_factory: async_sessionmaker[AsyncSession],
) -> Callable[..., AsyncIterator[User]]:
    async def _create_user(
        username: str,
        role: str = "OWNER",
        password: str = "TestPass!2026",
        full_name: str | None = None,
        is_active: bool = True,
    ) -> User:
        async with session_factory() as session:
            user = User(
                username=username,
                password_hash=hash_password(password),
                full_name=full_name or f"User {username}",
                role=role,
                is_active=is_active,
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
            return user

    return _create_user  # type: ignore[return-value]


def auth_headers_for(user: User) -> dict[str, str]:
    token, _ = create_access_token(
        user_id=user.id,
        username=user.username,
        role=user.role,
    )
    return {"Authorization": f"Bearer {token}"}
