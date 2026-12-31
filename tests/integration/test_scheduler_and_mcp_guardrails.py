from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from app.core.exceptions import ConflictError
from app.core.security import generate_mcp_pat
from app.mcp_server import tools_read, tools_write
from app.mcp_server.confirmation import confirm_pending_action
from app.mcp_server.server import McpAuthContext, bind_mcp_runtime
from app.modules.auth.models import McpApiToken, McpPendingAction, User
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.cash.models import Expense, Payment
from app.modules.catalog.models import Ingredient, Product, ProductVariant
from app.modules.inventory.models import BoxStock, DoughBatch, DoughStock
from app.modules.lookup.models import DocumentLookup
from app.modules.orders.models import Order
from app.modules.reporting.models import ReportDelivery
from app.modules.reporting.scheduler import ReportingScheduler
from app.modules.reporting.service import ReportingService
from app.modules.reporting.telegram_client import TelegramClient, TelegramDeliveryError
from app.modules.store.models import StorePause, StoreSession
from app.realtime.ws_manager import WebSocketManager
from conftest import EditableClock, auth_headers_for
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.asyncio


async def _create_mcp_context(
    session_factory: async_sessionmaker[AsyncSession],
    user: User,
) -> McpAuthContext:
    _plain, prefix, token_hash = generate_mcp_pat()
    async with session_factory() as session:
        pat = McpApiToken(
            user_id=user.id,
            label=f"PAT {user.username}",
            token_prefix=prefix,
            token_hash=token_hash,
        )
        session.add(pat)
        await session.commit()
        await session.refresh(pat)
        return McpAuthContext(
            user=CurrentUserDTO.model_validate(user),
            mcp_token_id=pat.id,
        )


async def test_scheduler_six_delivery_types_idempotency_pause_window_and_auto_timeout(
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
    clock: EditableClock,
) -> None:
    """Section 2.1.5a: 6 delivery types idempotent, pause/window silencing, AUTO_TIMEOUT."""
    owner = await user_factory("sched_owner", role="OWNER")
    telegram_mock = AsyncMock()
    telegram_mock.is_configured = True
    telegram_mock.send_message = AsyncMock(return_value="99001")

    scheduler = ReportingScheduler(
        session_factory,
        telegram_client=telegram_mock,
        websocket_manager=WebSocketManager(),
        clock=clock,
    )

    async with session_factory() as session:
        await session.execute(
            update(DoughStock).where(DoughStock.size_code == "PERSONAL").values(current_stock=-2)
        )
        await session.execute(
            update(DoughStock).where(DoughStock.size_code == "MEDIUM").values(current_stock=10)
        )
        fam_dough = (
            await session.execute(
                select(DoughStock).where(DoughStock.size_code == "FAMILIAR")
            )
        ).scalar_one()
        fam_dough.current_stock = 4
        session.add(
            DoughBatch(
                dough_stock_id=fam_dough.id,
                produced_date=date(2026, 7, 25),
                original_expires_at=date(2026, 7, 28),
                expires_at=date(2026, 7, 28),
                initial_qty=4,
                remaining_qty=4,
                status="ACTIVE",
                created_by=owner.id,
            )
        )
        await session.execute(update(BoxStock).values(current_stock=50))
        await session.execute(
            update(BoxStock).where(BoxStock.size_code == "FAMILIAR").values(current_stock=10)
        )
        await session.execute(
            update(Ingredient)
            .where(Ingredient.name == "Queso Mozzarella")
            .values(current_stock=500)
        )
        session.add(
            Expense(
                business_date=date(2026, 7, 20),
                category="SUPPLIES",
                description="Gas",
                amount=Decimal("45.00"),
                payment_method="CASH",
                source_channel="PWA",
                created_by=owner.id,
            )
        )
        await session.commit()

    # 1. Outside alert window (11:00 Lima = 16:00 UTC on 2026-08-02): alerts silenced
    clock.now = datetime(2026, 8, 2, 16, 0, tzinfo=UTC)
    await scheduler.run_cycle()
    async with session_factory() as session:
        count_outside = (
            await session.execute(select(func.count()).select_from(ReportDelivery))
        ).scalar_one()
        assert count_outside == 0

    # 2. Active StorePause inside window (17:00 Lima = 22:00 UTC on 2026-08-02): alerts silenced
    async with session_factory() as session:
        pause = StorePause(
            started_at=datetime(2026, 8, 2, 21, 0, tzinfo=UTC),
            ended_at=None,
            reason="Mantenimiento de horno",
            started_by=owner.id,
        )
        session.add(pause)
        await session.commit()
        pause_id = pause.id

    clock.now = datetime(2026, 8, 2, 22, 0, tzinfo=UTC)
    await scheduler.run_cycle()
    async with session_factory() as session:
        count_paused = (
            await session.execute(select(func.count()).select_from(ReportDelivery))
        ).scalar_one()
        assert count_paused == 0
        await session.execute(
            update(StorePause)
            .where(StorePause.id == pause_id)
            .values(ended_at=datetime(2026, 8, 2, 22, 5, tzinfo=UTC), ended_by=owner.id)
        )
        await session.commit()

    # 3. Day 1 of month (2026-08-01) inside [16:00, 23:00] Lima + open session left past 23:30 Lima
    clock.now = datetime(2026, 8, 1, 22, 0, tzinfo=UTC)
    async with session_factory() as session:
        open_sess = StoreSession(
            business_date=date(2026, 8, 1),
            opening_cash_amount=Decimal("50.00"),
            opened_at=datetime(2026, 8, 1, 21, 0, tzinfo=UTC),
            opened_by=owner.id,
        )
        manual_sess = StoreSession(
            business_date=date(2026, 8, 3),
            opening_cash_amount=Decimal("50.00"),
            opened_at=datetime(2026, 8, 3, 21, 0, tzinfo=UTC),
            opened_by=owner.id,
            closed_at=datetime(2026, 8, 4, 3, 0, tzinfo=UTC),
            closed_by=owner.id,
            close_type="MANUAL",
        )
        session.add_all([open_sess, manual_sess])
        await session.commit()
        open_sess_id = open_sess.id

    for _ in range(5):
        await scheduler.run_cycle()

    # Advance to 23:35 Lima on 2026-08-01 (2026-08-02 04:35 UTC) -> AUTO_TIMEOUT + CLOSING
    clock.now = datetime(2026, 8, 2, 4, 35, tzinfo=UTC)
    for _ in range(5):
        await scheduler.run_cycle()

    async with session_factory() as session:
        deliveries = (await session.execute(select(ReportDelivery))).scalars().all()
        delivery_types = [d.delivery_type for d in deliveries]
        assert len(deliveries) == 6
        assert set(delivery_types) == {
            "MONTHLY_SUMMARY",
            "DAILY_SCHEDULED",
            "NEGATIVE_STOCK_ALERT",
            "DOUGH_EXPIRY_ALERT",
            "LOW_BOX_ALERT",
            "LOW_INGREDIENT_ALERT",
        }
        assert all(d.status == "SENT" for d in deliveries)

        closed_sess = (
            await session.execute(
                select(StoreSession).where(StoreSession.id == open_sess_id)
            )
        ).scalar_one()
        assert closed_sess.close_type == "AUTO_TIMEOUT"
        assert closed_sess.closed_at is not None

        report_svc = ReportingService(session, telegram_client=telegram_mock, clock=clock)
        aug_report = await report_svc.get_monthly_report(2026, 8)
        assert aug_report.real_hours_metrics.manual_sessions_count == 1
        assert aug_report.real_hours_metrics.excluded_auto_timeout_count == 1


async def test_mcp_cooldown_atomic_concurrent_confirm_exact_matching_and_lookup(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
    clock: EditableClock,
) -> None:
    """Section 2.1.5b: MCP cooldown, concurrent confirm_action, READY matching, LookupService."""
    owner = await user_factory("mcp_owner", role="OWNER")
    mcp_ctx = await _create_mcp_context(session_factory, owner)
    ws_mgr = WebSocketManager()

    clock.now = datetime(2026, 7, 20, 22, 0, tzinfo=UTC)

    async with session_factory() as session:
        session.add(
            DocumentLookup(
                document_type="RUC",
                document_number="20601234567",
                display_name="INVERSIONES CHALA SAC",
                raw_payload={"razon_social": "INVERSIONES CHALA SAC"},
                fetched_at=clock.now,
                expires_at=clock.now + timedelta(days=90),
            )
        )
        await session.commit()

    with bind_mcp_runtime(
        auth_context=mcp_ctx,
        session_factory=session_factory,
        clock=clock,
        websocket_manager=ws_mgr,
    ):
        rem_draft = await tools_write.schedule_invoice_reminder(
            document_type="FACTURA",
            customer_document_number="20601234567",
            amount="85.00",
        )
        assert rem_draft["status"] == "CONFIRMATION_REQUIRED"
        assert "INVERSIONES CHALA SAC" in rem_draft["summary"]

        exp_draft = await tools_write.register_expense(
            category="INGREDIENTS",
            description="Tomates frescos",
            amount="28.00",
            payment_method="CASH",
        )
        assert exp_draft["status"] == "CONFIRMATION_REQUIRED"
        pending_id = exp_draft["pending_action_id"]

        clock.advance(seconds=1)
        early_res = await tools_write.confirm_action(pending_id)
        assert early_res["status"] == "REJECTED"
        assert early_res["code"] == "COOLDOWN_ACTIVE"

        async with session_factory() as session:
            draft_row = (
                await session.execute(
                    select(McpPendingAction).where(McpPendingAction.id == pending_id)
                )
            ).scalar_one()
            assert draft_row.used_at is None

        clock.advance(seconds=5)
        c1, c2 = await asyncio.gather(
            confirm_pending_action(pending_id, auth_ctx=mcp_ctx),
            confirm_pending_action(pending_id, auth_ctx=mcp_ctx),
        )
        statuses = sorted([c1["status"], c2["status"]])
        assert statuses == ["EXECUTED", "REJECTED"]
        rejected = c1 if c1["status"] == "REJECTED" else c2
        assert rejected["code"] == "ACTION_ALREADY_USED"

        async with session_factory() as session:
            expense_count = (
                await session.execute(select(func.count()).select_from(Expense))
            ).scalar_one()
            assert expense_count == 1

        headers = auth_headers_for(owner)
        catalog = (await async_client.get("/api/v1/catalog", headers=headers)).json()
        pepperoni_prod = next(p for p in catalog["products"] if p["name"] == "Pepperoni")
        pep_fam_id = next(
            v["id"] for v in pepperoni_prod["variants"] if v["size_code"] == "FAMILIAR"
        )

        o1 = await async_client.post(
            "/api/v1/orders",
            headers=headers,
            json={
                "order_type": "TAKEOUT",
                "customer_name": "Lucia",
                "items": [{"product_variant_id": pep_fam_id, "quantity": 1}],
                "initial_payments": [],
            },
        )
        assert o1.status_code == 201

        direct_ready = await tools_write.update_order_operational_status(
            target_status="READY",
            mentioned_items=["1 Pepperoni Familiar"],
        )
        assert direct_ready["status"] == "UPDATED"
        assert direct_ready["order"]["operational_status"] == "READY"

        o2 = await async_client.post(
            "/api/v1/orders",
            headers=headers,
            json={
                "order_type": "TAKEOUT",
                "customer_name": "Jorge",
                "items": [{"product_variant_id": pep_fam_id, "quantity": 1}],
                "initial_payments": [],
            },
        )
        assert o2.status_code == 201

        ambiguous_res = await tools_write.update_order_operational_status(
            target_status="DELIVERED",
            mentioned_items=["1 Pepperoni Familiar"],
        )
        assert ambiguous_res["status"] == "CLARIFICATION_REQUIRED"
        assert ambiguous_res["updated"] is False
        assert len(ambiguous_res["candidates"]) == 2

        active_list = await tools_read.list_active_orders()
        assert active_list["count"] == 2


async def test_audit_confirm_action_domain_exception_rolls_back_and_persists_used_at(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
    clock: EditableClock,
) -> None:
    """Critical Check 3a.1: Domain error in confirm_action reverts mutation and sets used_at."""
    owner = await user_factory("tx_owner_exc", role="OWNER")
    headers = auth_headers_for(owner)
    mcp_ctx = await _create_mcp_context(session_factory, owner)
    ws_mgr = WebSocketManager()

    clock.now = datetime(2026, 7, 21, 22, 0, tzinfo=UTC)

    async with session_factory() as session:
        amer_med_id = str(
            (
                await session.execute(
                    select(ProductVariant.id)
                    .join(Product, ProductVariant.product_id == Product.id)
                    .where(Product.name == "Americana", ProductVariant.size_code == "MEDIUM")
                )
            ).scalar_one()
        )

    order_res = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "DINE_IN",
            "items": [{"product_variant_id": amer_med_id, "quantity": 1}],
            "initial_payments": [{"payment_method": "YAPE", "amount": "20.00"}],
        },
    )
    assert order_res.status_code == 201
    payment_id = order_res.json()["payments"][0]["id"]

    with bind_mcp_runtime(
        auth_context=mcp_ctx,
        session_factory=session_factory,
        clock=clock,
        websocket_manager=ws_mgr,
    ):
        draft = await tools_write.reconcile_yape_payment(payment_id=payment_id)
        assert draft["status"] == "CONFIRMATION_REQUIRED"
        failing_pending_id = draft["pending_action_id"]

        void_res = await async_client.post(
            f"/api/v1/cash/payments/{payment_id}/void",
            headers=headers,
            json={"reason": "Anulado antes de confirmar en MCP"},
        )
        assert void_res.status_code == 200

        clock.advance(seconds=5)
        with pytest.raises(ConflictError):
            await confirm_pending_action(failing_pending_id, auth_ctx=mcp_ctx)

    async with session_factory() as session:
        pay_row = (
            await session.execute(select(Payment).where(Payment.id == payment_id))
        ).scalar_one()
        pending_row = (
            await session.execute(
                select(McpPendingAction).where(McpPendingAction.id == failing_pending_id)
            )
        ).scalar_one()
        assert pay_row.status == "VOIDED"
        assert pay_row.verification_status == "PENDING"
        assert pending_row.used_at is not None


async def test_audit_confirm_action_idempotent_create_order_persists_used_at(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
    clock: EditableClock,
) -> None:
    """Critical Check 3a.2: EXECUTED confirm_action on idempotent order MUST commit used_at."""
    owner = await user_factory("tx_owner_idem", role="OWNER")
    headers = auth_headers_for(owner)
    mcp_ctx = await _create_mcp_context(session_factory, owner)
    ws_mgr = WebSocketManager()

    clock.now = datetime(2026, 7, 22, 22, 0, tzinfo=UTC)

    async with session_factory() as session:
        amer_med_id = str(
            (
                await session.execute(
                    select(ProductVariant.id)
                    .join(Product, ProductVariant.product_id == Product.id)
                    .where(Product.name == "Americana", ProductVariant.size_code == "MEDIUM")
                )
            ).scalar_one()
        )

    shared_op_id = "11111111-2222-4333-8444-555555555555"
    with bind_mcp_runtime(
        auth_context=mcp_ctx,
        session_factory=session_factory,
        clock=clock,
        websocket_manager=ws_mgr,
    ):
        order_draft = await tools_write.create_order(
            order_type="DINE_IN",
            items=[{"product_variant_id": amer_med_id, "quantity": 1}],
            client_operation_id=shared_op_id,
        )
        assert order_draft["status"] == "CONFIRMATION_REQUIRED"
        idem_pending_id = order_draft["pending_action_id"]

        pwa_order = await async_client.post(
            "/api/v1/orders",
            headers=headers,
            json={
                "client_operation_id": shared_op_id,
                "order_type": "DINE_IN",
                "items": [{"product_variant_id": amer_med_id, "quantity": 1}],
                "initial_payments": [],
            },
        )
        assert pwa_order.status_code == 201

        clock.advance(seconds=5)
        confirm_idem = await confirm_pending_action(idem_pending_id, auth_ctx=mcp_ctx)
        assert confirm_idem["status"] == "EXECUTED"

    async with session_factory() as session:
        orders_with_op = (
            await session.execute(
                select(Order).where(Order.client_operation_id == shared_op_id)
            )
        ).scalars().all()
        assert len(orders_with_op) == 1

        idem_pending_row = (
            await session.execute(
                select(McpPendingAction).where(McpPendingAction.id == idem_pending_id)
            )
        ).scalar_one()
        assert idem_pending_row.used_at is not None, (
            "mcp_pending_actions.used_at remained NULL after EXECUTED confirm_action on "
            "idempotent OrderService.create_order path (missing session.commit())."
        )


async def test_audit_telegram_client_html_fragmentation_preserves_open_tags() -> None:
    """Critical Check 3b (Handoff 04): Splitting >4000-char HTML must not break open tags."""
    sent_chunks: list[str] = []

    def _telegram_validator_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        chunk = body["text"]
        sent_chunks.append(chunk)

        stack: list[str] = []
        for match in re.finditer(r"<(/?)([a-zA-Z0-9]+)[^>]*>", chunk):
            is_closing, tag = bool(match.group(1)), match.group(2).lower()
            if not is_closing:
                stack.append(tag)
            else:
                if not stack or stack[-1] != tag:
                    return httpx.Response(
                        400,
                        json={
                            "ok": False,
                            "error_code": 400,
                            "description": (
                                f"Bad Request: can't parse entities: Unexpected </{tag}>"
                            ),
                        },
                    )
                stack.pop()
        if stack:
            return httpx.Response(
                400,
                json={
                    "ok": False,
                    "error_code": 400,
                    "description": (
                        f"Bad Request: can't parse entities: Can't find end of <{stack[-1]}>"
                    ),
                },
            )
        return httpx.Response(
            200,
            json={"ok": True, "result": {"message_id": len(sent_chunks)}},
        )

    mock_transport = httpx.MockTransport(_telegram_validator_handler)
    async with httpx.AsyncClient(transport=mock_transport) as http_client:
        tg = TelegramClient(
            bot_token="123456:TEST_TOKEN_SECRET",
            chat_id="-100987654321",
            http_client=http_client,
        )
        long_html = "<b>Resumen extendido: " + ("item_stock | " * 340) + "</b>"
        assert len(long_html) > 4000

        try:
            await tg.send_message(long_html, parse_mode="HTML")
        except TelegramDeliveryError as exc:
            pytest.fail(
                f"TelegramClient._split_message cut an open <b> tag across >4000 chars "
                f"provoking HTTP 400 from Telegram HTML parser: {exc}"
            )
