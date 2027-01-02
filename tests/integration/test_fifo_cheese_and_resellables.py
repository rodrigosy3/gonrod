from __future__ import annotations

from typing import Any

import httpx
import pytest
from app.core.security import generate_mcp_pat
from app.mcp_server import tools_write
from app.mcp_server.server import McpAuthContext, bind_mcp_runtime
from app.modules.auth.models import McpApiToken, McpPendingAction
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.catalog.models import Ingredient, Product, ProductVariant
from app.modules.inventory.models import DoughBatch, DoughStock
from app.modules.orders.models import OrderItem, ResellableItem
from app.realtime.ws_manager import WebSocketManager
from conftest import EditableClock, auth_headers_for
from fastmcp.exceptions import ToolError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.asyncio


async def _get_variant_map(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[tuple[str, str | None], ProductVariant]:
    async with session_factory() as session:
        rows = (
            await session.execute(
                select(Product, ProductVariant).join(
                    ProductVariant,
                    ProductVariant.product_id == Product.id,
                )
            )
        ).all()
        return {(prod.name, var.size_code): var for prod, var in rows}


async def test_fifo_deficit_direct_depleted_insertion_and_invariant(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
) -> None:
    """Section 2.1.3a: Negative stock (-5) allowed; batch=5 inserts directly as DEPLETED."""
    owner = await user_factory("fifo_owner", role="OWNER")
    headers = auth_headers_for(owner)
    variants = await _get_variant_map(session_factory)
    americana_familiar = variants[("Americana", "FAMILIAR")]

    # 1. Sell 5 FAMILIAR pizzas with 0 dough stock -> HTTP 201, current_stock becomes -5
    order_res = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "DINE_IN",
            "items": [
                {
                    "product_variant_id": str(americana_familiar.id),
                    "quantity": 5,
                }
            ],
            "initial_payments": [],
        },
    )
    assert order_res.status_code == 201
    assert "NEGATIVE_STOCK" in order_res.json()["warnings"]

    async with session_factory() as session:
        fam_stock = (
            await session.execute(
                select(DoughStock).where(DoughStock.size_code == "FAMILIAR")
            )
        ).scalar_one()
        assert fam_stock.current_stock == -5

    # 2. Register dough batch initial_qty = 5 -> born directly with remaining_qty=0, status=DEPLETED
    batch_res = await async_client.post(
        "/api/v1/inventory/dough-batches",
        headers=headers,
        json={
            "size_code": "FAMILIAR",
            "produced_date": "2026-07-15",
            "initial_qty": 5,
        },
    )
    assert batch_res.status_code == 201
    body = batch_res.json()
    assert body["initial_qty"] == 5
    assert body["remaining_qty"] == 0
    assert body["status"] == "DEPLETED"
    assert body["stock_current_stock"] == 0

    async with session_factory() as session:
        batch_in_db = (
            await session.execute(select(DoughBatch).where(DoughBatch.id == body["id"]))
        ).scalar_one()
        assert batch_in_db.remaining_qty == 0
        assert batch_in_db.status == "DEPLETED"

        fam_stock = (
            await session.execute(
                select(DoughStock).where(DoughStock.size_code == "FAMILIAR")
            )
        ).scalar_one()
        active_sum = (
            await session.execute(
                select(func.coalesce(func.sum(DoughBatch.remaining_qty), 0)).where(
                    DoughBatch.dough_stock_id == fam_stock.id,
                    DoughBatch.status == "ACTIVE",
                )
            )
        ).scalar_one()
        assert fam_stock.current_stock == 0
        assert max(fam_stock.current_stock, 0) == int(active_sum)


async def test_half_and_half_familiar_pricing_cheese_grams_and_size_rejection(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
) -> None:
    """Section 2.1.3b: Half & Half Familiar MAX(p1,p2), 1 dough, 250g cheese; rejects P/M."""
    owner = await user_factory("half_owner", role="OWNER")
    headers = auth_headers_for(owner)
    variants = await _get_variant_map(session_factory)

    # Seed initial dough (10 FAMILIAR) and cheese (2000 g)
    async with session_factory() as session:
        cheese = (
            await session.execute(
                select(Ingredient).where(Ingredient.name == "Queso Mozzarella")
            )
        ).scalar_one()
        cheese_id = cheese.id

    molds_res = await async_client.post(
        f"/api/v1/inventory/ingredients/{cheese_id}/molds",
        headers=headers,
        json={"mold_weights_grams": [1000, 1000], "notes": "2 moldes base"},
    )
    assert molds_res.status_code == 201

    batch_res = await async_client.post(
        "/api/v1/inventory/dough-batches",
        headers=headers,
        json={"size_code": "FAMILIAR", "produced_date": "2026-07-15", "initial_qty": 10},
    )
    assert batch_res.status_code == 201

    # 1. Reject Half & Half on PERSONAL and MEDIUM with 422
    for invalid_size in ("PERSONAL", "MEDIUM"):
        v1 = variants[("Americana", invalid_size)]
        v2 = variants[("Pepperoni", invalid_size)]
        bad_res = await async_client.post(
            "/api/v1/orders",
            headers=headers,
            json={
                "order_type": "DINE_IN",
                "items": [
                    {
                        "product_variant_id": str(v1.id),
                        "second_product_variant_id": str(v2.id),
                        "quantity": 1,
                    }
                ],
                "initial_payments": [],
            },
        )
        assert bad_res.status_code == 422

    # 2. Valid Half & Half FAMILIAR: Americana (38.00) + Pepperoni (45.00) -> MAX = 45.00
    fam_americana = variants[("Americana", "FAMILIAR")]
    fam_pepperoni = variants[("Pepperoni", "FAMILIAR")]

    ok_res = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "DINE_IN",
            "items": [
                {
                    "product_variant_id": str(fam_americana.id),
                    "second_product_variant_id": str(fam_pepperoni.id),
                    "quantity": 1,
                }
            ],
            "initial_payments": [],
        },
    )
    assert ok_res.status_code == 201
    order_json = ok_res.json()
    assert order_json["total_amount"] == "45.00"
    assert order_json["items"][0]["unit_price_snapshot"] == "45.00"

    # Verify exactly 1 FAMILIAR dough (10 -> 9) and 250g cheese (2000 -> 1750) deducted
    inv_res = await async_client.get("/api/v1/inventory/summary", headers=headers)
    assert inv_res.status_code == 200
    inv_body = inv_res.json()
    fam_dough_summary = next(
        d for d in inv_body["dough_stocks"] if d["size_code"] == "FAMILIAR"
    )
    cheese_summary = next(
        i for i in inv_body["tracked_ingredients"] if i["name"] == "Queso Mozzarella"
    )
    assert fam_dough_summary["current_stock"] == 9
    assert cheese_summary["current_stock"] == 1750


async def test_unitary_resellable_pool_creation_and_resale_without_reconsuming_stock(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
) -> None:
    """Section 2.1.3c: Cancel qty=2 creates 2 resellable rows; resale skips base dough & cheese."""
    owner = await user_factory("pool_owner", role="OWNER")
    headers = auth_headers_for(owner)
    variants = await _get_variant_map(session_factory)
    americana_med = variants[("Americana", "MEDIUM")]

    async with session_factory() as session:
        cheese_id = (
            await session.execute(
                select(Ingredient.id).where(Ingredient.name == "Queso Mozzarella")
            )
        ).scalar_one()

    await async_client.post(
        "/api/v1/inventory/dough-batches",
        headers=headers,
        json={"size_code": "MEDIUM", "produced_date": "2026-07-15", "initial_qty": 10},
    )
    await async_client.post(
        f"/api/v1/inventory/ingredients/{cheese_id}/molds",
        headers=headers,
        json={"mold_weights_grams": [2000]},
    )

    # 1. Create order with qty=2 MEDIUM pizzas -> consumes 2 doughs (10->8) & 310g cheese
    create_res = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "DINE_IN",
            "items": [{"product_variant_id": str(americana_med.id), "quantity": 2}],
            "initial_payments": [],
        },
    )
    assert create_res.status_code == 201
    created_order = create_res.json()
    source_item_id = created_order["items"][0]["id"]

    # 2. Cancel order sending both physical units to RESELLABLE_POOL
    cancel_res = await async_client.post(
        f"/api/v1/orders/{created_order['id']}/cancel",
        headers=headers,
        json={
            "reason": "Cliente se retiró antes de entrega",
            "pizza_dispositions": [
                {
                    "order_item_id": source_item_id,
                    "unit_index": 0,
                    "action": "RESELLABLE_POOL",
                    "prep_state": "UNBAKED",
                },
                {
                    "order_item_id": source_item_id,
                    "unit_index": 1,
                    "action": "RESELLABLE_POOL",
                    "prep_state": "BAKED",
                },
            ],
            "return_boxes": False,
        },
    )
    assert cancel_res.status_code == 200

    # Verify 2 independent unitary rows in resellable_items
    pool_res = await async_client.get("/api/v1/resellables?status=AVAILABLE", headers=headers)
    assert pool_res.status_code == 200
    pool_items = pool_res.json()
    assert len(pool_items) == 2
    assert {p["prep_state"] for p in pool_items} == {"UNBAKED", "BAKED"}
    assert all(p["resold_order_item_id"] is None for p in pool_items)

    inv_before_resale = (
        await async_client.get("/api/v1/inventory/summary", headers=headers)
    ).json()
    med_dough_before = next(
        d["current_stock"] for d in inv_before_resale["dough_stocks"] if d["size_code"] == "MEDIUM"
    )
    cheese_before = next(
        i["current_stock"]
        for i in inv_before_resale["tracked_ingredients"]
        if i["name"] == "Queso Mozzarella"
    )
    assert med_dough_before == 8
    assert cheese_before == 1690

    # 3. Resell 1 row in new order -> status=SOLD, linked, ZERO dough/cheese deducted
    target_pool_item = pool_items[0]
    resale_res = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "DINE_IN",
            "items": [
                {
                    "product_variant_id": str(americana_med.id),
                    "resellable_item_id": target_pool_item["id"],
                    "quantity": 1,
                }
            ],
            "initial_payments": [
                {
                    "payment_method": "CASH",
                    "amount": "20.00",
                    "cash_received": "20.00",
                    "change_via_yape": "0.00",
                }
            ],
        },
    )
    assert resale_res.status_code == 201
    new_order = resale_res.json()
    new_order_item_id = new_order["items"][0]["id"]

    # Check DB state of both resellable rows
    async with session_factory() as session:
        sold_row = (
            await session.execute(
                select(ResellableItem).where(ResellableItem.id == target_pool_item["id"])
            )
        ).scalar_one()
        other_row = (
            await session.execute(
                select(ResellableItem).where(ResellableItem.id == pool_items[1]["id"])
            )
        ).scalar_one()
        assert sold_row.status == "SOLD"
        assert str(sold_row.resold_order_item_id) == new_order_item_id
        assert other_row.status == "AVAILABLE"
        assert other_row.resold_order_item_id is None

    inv_after_resale = (
        await async_client.get("/api/v1/inventory/summary", headers=headers)
    ).json()
    med_dough_after = next(
        d["current_stock"] for d in inv_after_resale["dough_stocks"] if d["size_code"] == "MEDIUM"
    )
    cheese_after = next(
        i["current_stock"]
        for i in inv_after_resale["tracked_ingredients"]
        if i["name"] == "Queso Mozzarella"
    )
    assert med_dough_after == med_dough_before == 8
    assert cheese_after == cheese_before == 1690


async def test_extra_cheese_qty_binary_enforced_in_rest_mcp_and_postgres(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
    clock: EditableClock,
) -> None:
    """extra_cheese_qty is strictly binary (0 or 1) across REST, MCP and PostgreSQL CHECK."""
    owner = await user_factory("cheese_limit_owner", role="OWNER")
    headers = auth_headers_for(owner)
    variants = await _get_variant_map(session_factory)
    americana_personal = variants[("Americana", "PERSONAL")]

    # 1. REST rejects extra_cheese_qty = 2 with HTTP 422
    rest_bad = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "DINE_IN",
            "items": [
                {
                    "product_variant_id": str(americana_personal.id),
                    "quantity": 1,
                    "extra_cheese_qty": 2,
                }
            ],
            "initial_payments": [],
        },
    )
    assert rest_bad.status_code == 422

    # 2. MCP create_order rejects extra_cheese_qty = 2 with ToolError and creates no draft
    _plain, prefix, token_hash = generate_mcp_pat()
    async with session_factory() as session:
        pat = McpApiToken(
            user_id=owner.id,
            label="PAT extra cheese test",
            token_prefix=prefix,
            token_hash=token_hash,
        )
        session.add(pat)
        await session.commit()
        await session.refresh(pat)
        mcp_ctx = McpAuthContext(
            user=CurrentUserDTO.model_validate(owner),
            mcp_token_id=pat.id,
        )

    with (
        bind_mcp_runtime(
            auth_context=mcp_ctx,
            session_factory=session_factory,
            clock=clock,
            websocket_manager=WebSocketManager(),
        ),
        pytest.raises(ToolError, match="extra_cheese_qty"),
    ):
        await tools_write.create_order(
            order_type="DINE_IN",
            items=[
                {
                    "product_variant_id": str(americana_personal.id),
                    "quantity": 1,
                    "extra_cheese_qty": 2,
                }
            ],
        )

    async with session_factory() as session:
        pending_count = (
            await session.execute(select(func.count()).select_from(McpPendingAction))
        ).scalar_one()
        assert pending_count == 0

    # 3. REST accepts extra_cheese_qty = 1 and PostgreSQL CHECK rejects direct UPDATE to 2
    rest_ok = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "DINE_IN",
            "items": [
                {
                    "product_variant_id": str(americana_personal.id),
                    "quantity": 1,
                    "extra_cheese_qty": 1,
                }
            ],
            "initial_payments": [],
        },
    )
    assert rest_ok.status_code == 201
    created_item_id = rest_ok.json()["items"][0]["id"]

    async with session_factory() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                update(OrderItem)
                .where(OrderItem.id == created_item_id)
                .values(extra_cheese_qty=2)
            )
            await session.flush()
        await session.rollback()
