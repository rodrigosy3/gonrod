from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from app.mcp_server import tools_read, tools_write
from app.mcp_server.server import bind_mcp_runtime
from app.modules.orders.schemas import (
    OrderCreateRequest,
    OrderItemCreateInput,
)
from app.modules.orders.service import OrderService
from test_mcp_auth_and_confirmation import FakeMcpDatabase, mcp_env  # noqa: F401

START_TIME = datetime(2026, 12, 30, 22, 0, tzinfo=UTC)


async def _seed_order(
    db: FakeMcpDatabase,
    actor: Any,
    *,
    order_type: str = "TAKEOUT",
    customer_name: str | None = None,
    items: list[tuple[UUID, int]],
) -> Any:
    async with db.session_factory() as session:  # type: ignore[attr-defined]
        service = OrderService(
            session,
            websocket_manager=db.ws_manager,
            clock=lambda: db.harness.now,
        )
        detail, _ = await service.create_order(
            OrderCreateRequest(
                order_type=order_type,  # type: ignore[arg-type]
                customer_name=customer_name,
                items=[
                    OrderItemCreateInput(product_variant_id=var_id, quantity=qty)
                    for var_id, qty in items
                ],
            ),
            actor,
            source_channel="PWA",
        )
        return detail


@pytest.mark.asyncio
async def test_unique_exact_match_updates_directly_to_ready_and_delivered_with_mcp_audit_and_ws(
    mcp_env: FakeMcpDatabase,  # noqa: F811
) -> None:
    _u, _p, _pl, waiter_ctx = mcp_env.issue_user_and_pat(role="WAITER")

    pep_fam = mcp_env.harness.pepperoni_variants["FAMILIAR"].id
    amer_pers = mcp_env.harness.americana_variants["PERSONAL"].id

    order1 = await _seed_order(
        mcp_env,
        waiter_ctx.user,
        order_type="DINE_IN",
        customer_name="Carlos Mendoza",
        items=[(pep_fam, 1)],
    )
    order2 = await _seed_order(
        mcp_env,
        waiter_ctx.user,
        order_type="TAKEOUT",
        customer_name="Lucía Rojas",
        items=[(amer_pers, 1)],
    )
    mcp_env.audit_entries.clear()
    mcp_env.ws_events.clear()

    with bind_mcp_runtime(
        auth_context=waiter_ctx,
        session_factory=mcp_env.session_factory,  # type: ignore[attr-defined]
        clock=lambda: mcp_env.harness.now,
        websocket_manager=mcp_env.ws_manager,
    ):
        # 1. Exact unique match by variety & size transitions #1 directly to READY
        res_ready = await tools_write.update_order_operational_status(
            target_status="READY",
            mentioned_items=["Pepperoni Familiar"],
        )
        assert res_ready["status"] == "UPDATED"
        assert res_ready["updated"] is True
        assert res_ready["match_type"] == "EXACT_UNIQUE"
        assert res_ready["order"]["order_number"] == order1.order_number
        assert res_ready["order"]["operational_status"] == "READY"
        assert len(mcp_env.pending_actions) == 0

        assert len(mcp_env.audit_entries) == 1
        assert mcp_env.audit_entries[0]["action"] == "ORDER_STATUS_UPDATED"
        assert mcp_env.audit_entries[0]["source_channel"] == "MCP"
        assert any(
            ev["event"] == "order.updated"
            and ev["data"]["order_number"] == order1.order_number
            and ev["data"]["operational_status"] == "READY"
            for ev in mcp_env.ws_events
        )

        # 2. Exact unique match by accent-insensitive customer name transitions #2 to DELIVERED
        res_delivered = await tools_write.update_order_operational_status(
            target_status="DELIVERED",
            customer_name="Lucia",
            mentioned_items=["Americana Personal"],
        )
        assert res_delivered["status"] == "UPDATED"
        assert res_delivered["order"]["order_number"] == order2.order_number
        assert res_delivered["order"]["operational_status"] == "DELIVERED"

        # 3. Once #2 is DELIVERED, searching active orders for Americana returns NO_MATCH
        res_after = await tools_write.update_order_operational_status(
            target_status="DELIVERED",
            mentioned_items=["Americana Personal"],
        )
        assert res_after["status"] == "NO_MATCH"
        assert res_after["updated"] is False


@pytest.mark.asyncio
async def test_two_active_orders_with_same_variety_without_ticket_require_clarification(
    mcp_env: FakeMcpDatabase,  # noqa: F811
) -> None:
    _u, _p, _pl, cashier_ctx = mcp_env.issue_user_and_pat(role="CASHIER")
    pep_fam = mcp_env.harness.pepperoni_variants["FAMILIAR"].id
    pep_med = mcp_env.harness.pepperoni_variants["MEDIUM"].id

    o1 = await _seed_order(
        mcp_env,
        cashier_ctx.user,
        order_type="TAKEOUT",
        customer_name="Cliente Uno",
        items=[(pep_fam, 1)],
    )
    o2 = await _seed_order(
        mcp_env,
        cashier_ctx.user,
        order_type="PICKUP",
        customer_name="Cliente Dos",
        items=[(pep_med, 1)],
    )
    mcp_env.audit_entries.clear()
    mcp_env.ws_events.clear()

    with bind_mcp_runtime(
        auth_context=cashier_ctx,
        session_factory=mcp_env.session_factory,  # type: ignore[attr-defined]
        clock=lambda: mcp_env.harness.now,
        websocket_manager=mcp_env.ws_manager,
    ):
        # Mentioning only "Pepperoni" matches both #1 and #2 -> must NOT mutate
        ambiguous = await tools_write.update_order_operational_status(
            target_status="READY",
            mentioned_items=["Pepperoni"],
        )
        assert ambiguous["status"] == "CLARIFICATION_REQUIRED"
        assert ambiguous["updated"] is False
        assert len(ambiguous["candidates"]) == 2
        assert f"#{o1.order_number}" in ambiguous["numbered_candidates"][0]
        assert f"#{o2.order_number}" in ambiguous["numbered_candidates"][1]
        assert mcp_env.harness.orders[o1.id].operational_status == "PREPARING"
        assert mcp_env.harness.orders[o2.id].operational_status == "PREPARING"
        assert len(mcp_env.audit_entries) == 0
        assert len(mcp_env.ws_events) == 0

        # Specifying #order_number resolves ambiguity and updates directly
        resolved = await tools_write.update_order_operational_status(
            target_status="READY",
            order_number=o2.order_number,
            mentioned_items=["Pepperoni"],
        )
        assert resolved["status"] == "UPDATED"
        assert resolved["order"]["order_number"] == o2.order_number
        assert mcp_env.harness.orders[o1.id].operational_status == "PREPARING"
        assert mcp_env.harness.orders[o2.id].operational_status == "READY"


@pytest.mark.asyncio
async def test_partial_item_omission_or_ticket_discrepancy_opens_pending_confirmation_draft(
    mcp_env: FakeMcpDatabase,  # noqa: F811
) -> None:
    _u, _p, _pl, cashier_ctx = mcp_env.issue_user_and_pat(role="CASHIER")
    pep_fam = mcp_env.harness.pepperoni_variants["FAMILIAR"].id
    amer_pers = mcp_env.harness.americana_variants["PERSONAL"].id

    multi_order = await _seed_order(
        mcp_env,
        cashier_ctx.user,
        order_type="TAKEOUT",
        customer_name="Roberto Díaz",
        items=[(pep_fam, 1), (amer_pers, 1)],
    )
    mcp_env.audit_entries.clear()
    mcp_env.ws_events.clear()

    with bind_mcp_runtime(
        auth_context=cashier_ctx,
        session_factory=mcp_env.session_factory,  # type: ignore[attr-defined]
        clock=lambda: mcp_env.harness.now,
        websocket_manager=mcp_env.ws_manager,
    ):
        # 1. Omitting Americana on a 2-item order -> partial match -> CONFIRMATION_REQUIRED
        partial_resp = await tools_write.update_order_operational_status(
            target_status="READY",
            mentioned_items=["Pepperoni Familiar"],
        )
        assert partial_resp["status"] == "CONFIRMATION_REQUIRED"
        assert partial_resp["updated"] is False
        assert f"#{multi_order.order_number}" in partial_resp["summary"]
        assert mcp_env.harness.orders[multi_order.id].operational_status == "PREPARING"
        assert len(mcp_env.audit_entries) == 0

        # 2. Explicit #order_number with contradictory mentioned_items -> also CONFIRMATION_REQUIRED
        contradict_resp = await tools_write.update_order_operational_status(
            target_status="READY",
            order_number=multi_order.order_number,
            mentioned_items=["Personalizada Mediana"],
        )
        assert contradict_resp["status"] == "CONFIRMATION_REQUIRED"
        assert mcp_env.harness.orders[multi_order.id].operational_status == "PREPARING"

        # 3. Confirming the partial-match draft after cooldown updates the order to READY
        mcp_env.harness.now = START_TIME + timedelta(seconds=5)
        confirmed = await tools_write.confirm_action(partial_resp["pending_action_id"])
        assert confirmed["status"] == "EXECUTED"
        assert mcp_env.harness.orders[multi_order.id].operational_status == "READY"
        assert mcp_env.audit_entries[-1]["source_channel"] == "MCP"

        # 4. list_active_orders returns the active order in READY state
        listed = await tools_read.list_active_orders(order_number=multi_order.order_number)
        assert listed["count"] == 1
        assert listed["orders"][0]["operational_status"] == "READY"
