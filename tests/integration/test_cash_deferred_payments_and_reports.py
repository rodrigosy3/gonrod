from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from app.modules.catalog.models import Product, ProductVariant
from conftest import EditableClock, auth_headers_for
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.asyncio


async def _get_variant_id(
    session_factory: async_sessionmaker[AsyncSession],
    product_name: str,
    size_code: str,
) -> str:
    async with session_factory() as session:
        vid = (
            await session.execute(
                select(ProductVariant.id)
                .join(Product, ProductVariant.product_id == Product.id)
                .where(Product.name == product_name, ProductVariant.size_code == size_code)
            )
        ).scalar_one()
        return str(vid)


async def test_deferred_pickup_payment_d_to_d_plus_1_cash_vs_volume_separation(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
    clock: EditableClock,
) -> None:
    """Section 2.1.4a: PICKUP PENDING on D paid on D+1 splits volume (D) vs cash (D+1)."""
    owner = await user_factory("cash_owner", role="OWNER")
    headers = auth_headers_for(owner)
    pepperoni_fam_id = await _get_variant_id(session_factory, "Pepperoni", "FAMILIAR")

    # Day D: 2026-07-15 18:00 Lima (23:00 UTC)
    clock.now = datetime(2026, 7, 15, 23, 0, tzinfo=UTC)
    day_d = "2026-07-15"
    day_d1 = "2026-07-16"

    open_d = await async_client.post(
        "/api/v1/store/sessions/open",
        headers=headers,
        json={"opening_cash_amount": "50.00"},
    )
    assert open_d.status_code == 201

    # Create PICKUP order on Day D with 2x Pepperoni Familiar (S/ 90.00) PENDING payment
    pickup_res = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "PICKUP",
            "customer_name": "Carlos Recojo",
            "items": [{"product_variant_id": pepperoni_fam_id, "quantity": 2}],
            "initial_payments": [],
        },
    )
    assert pickup_res.status_code == 201
    order_id = pickup_res.json()["id"]
    assert pickup_res.json()["payment_status"] == "PENDING"
    assert pickup_res.json()["total_amount"] == "90.00"

    # Verify Day D cash summary BEFORE collection: 0 sales, listed as unpaid, 2 pizzas produced
    sum_d_before = (
        await async_client.get(
            f"/api/v1/cash/daily-summary?business_date={day_d}",
            headers=headers,
        )
    ).json()
    assert sum_d_before["total_net_sales"] == "0.00"
    assert sum_d_before["expected_physical_cash"] == "50.00"
    assert len(sum_d_before["unpaid_orders"]) == 1
    assert sum_d_before["unpaid_orders"][0]["order_id"] == order_id
    assert sum_d_before["unpaid_orders"][0]["balance_due"] == "90.00"
    assert sum_d_before["volume_metrics"]["pizzas_sold_count"] == 2

    await async_client.post("/api/v1/store/sessions/close", headers=headers, json={})

    # Advance clock to Day D + 1: 2026-07-16 18:00 Lima (23:00 UTC)
    clock.now = datetime(2026, 7, 16, 23, 0, tzinfo=UTC)
    open_d1 = await async_client.post(
        "/api/v1/store/sessions/open",
        headers=headers,
        json={"opening_cash_amount": "50.00"},
    )
    assert open_d1.status_code == 201

    # Collect the S/ 90.00 payment on Day D + 1 in CASH (received 100.00, change_via_yape 10.00)
    pay_res = await async_client.post(
        f"/api/v1/orders/{order_id}/payments",
        headers=headers,
        json={
            "payment_method": "CASH",
            "amount": "90.00",
            "cash_received": "100.00",
            "change_via_yape": "10.00",
        },
    )
    assert pay_res.status_code == 201
    assert pay_res.json()["payment_status"] == "PAID"

    # Re-verify Day D: cash remains 0.00, operational pizza count stays on Day D (2 pizzas)
    sum_d_after = (
        await async_client.get(
            f"/api/v1/cash/daily-summary?business_date={day_d}",
            headers=headers,
        )
    ).json()
    assert sum_d_after["cash_sales"] == "0.00"
    assert sum_d_after["total_net_sales"] == "0.00"
    assert sum_d_after["expected_physical_cash"] == "50.00"
    assert sum_d_after["volume_metrics"]["pizzas_sold_count"] == 2

    # Verify Day D + 1: cash includes S/ 90.00 + S/ 10.00 yape_change_out, operational pizzas = 0
    sum_d1 = (
        await async_client.get(
            f"/api/v1/cash/daily-summary?business_date={day_d1}",
            headers=headers,
        )
    ).json()
    assert sum_d1["cash_sales"] == "90.00"
    assert sum_d1["yape_change_out"] == "10.00"
    assert sum_d1["expected_physical_cash"] == "150.00"  # 50.00 + 90.00 + 10.00
    assert sum_d1["expected_net_yape"] == "-10.00"
    assert sum_d1["volume_metrics"]["pizzas_sold_count"] == 0

    # Verify MonthlyReportDTO daily_breakdown aligns with cash vs operational separation
    monthly = (
        await async_client.get(
            "/api/v1/reports/monthly?year=2026&month=7",
            headers=headers,
        )
    ).json()
    row_d = next(r for r in monthly["daily_breakdown"] if r["business_date"] == day_d)
    row_d1 = next(r for r in monthly["daily_breakdown"] if r["business_date"] == day_d1)
    assert row_d["orders_count"] == 1
    assert row_d["net_sales_collected"] == "0.00"
    assert row_d1["orders_count"] == 0
    assert row_d1["net_sales_collected"] == "90.00"


async def test_physical_cash_identity_opening_cash_inheritance_and_exclusions(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
    clock: EditableClock,
) -> None:
    """Section 2.1.4b: Cash identity, 2nd session cash inheritance, VOIDED/INTERNAL/waste excl."""
    owner = await user_factory("identity_owner", role="OWNER")
    headers = auth_headers_for(owner)
    americana_med_id = await _get_variant_id(session_factory, "Americana", "MEDIUM")  # S/ 20.00
    hawaiana_fam_id = await _get_variant_id(session_factory, "Hawaiana", "FAMILIAR")  # S/ 40.00

    clock.now = datetime(2026, 7, 18, 22, 0, tzinfo=UTC)  # 2026-07-18 17:00 Lima
    bdate = "2026-07-18"

    # 1. Open 1st session with S/ 65.00, close it, and open 2nd omitting opening_cash_amount
    first_open = await async_client.post(
        "/api/v1/store/sessions/open",
        headers=headers,
        json={"opening_cash_amount": "65.00"},
    )
    assert first_open.status_code == 201
    await async_client.post("/api/v1/store/sessions/close", headers=headers, json={})

    status_between = (await async_client.get("/api/v1/store/status", headers=headers)).json()
    assert status_between["suggested_opening_cash"] == "65.00"

    second_open = await async_client.post(
        "/api/v1/store/sessions/open",
        headers=headers,
        json={},
    )
    assert second_open.status_code == 201
    assert second_open.json()["opening_cash_amount"] == "65.00"

    # 2. CASH sale S/ 40.00 with cash_received=50.00 and change_via_yape=10.00
    cash_order = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "TAKEOUT",
            "items": [{"product_variant_id": hawaiana_fam_id, "quantity": 1}],
            "initial_payments": [
                {
                    "payment_method": "CASH",
                    "amount": "40.00",
                    "cash_received": "50.00",
                    "change_via_yape": "10.00",
                }
            ],
        },
    )
    assert cash_order.status_code == 201

    # 3. YAPE sale S/ 20.00 (PENDING verification)
    yape_order = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "DINE_IN",
            "items": [{"product_variant_id": americana_med_id, "quantity": 1}],
            "initial_payments": [{"payment_method": "YAPE", "amount": "20.00"}],
        },
    )
    assert yape_order.status_code == 201

    # 4. Payment that gets VOIDED -> must NOT count toward cash or Yape
    void_target_order = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "DINE_IN",
            "items": [{"product_variant_id": americana_med_id, "quantity": 1}],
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
    assert void_target_order.status_code == 201
    void_payment_id = void_target_order.json()["payments"][0]["id"]
    void_res = await async_client.post(
        f"/api/v1/cash/payments/{void_payment_id}/void",
        headers=headers,
        json={"reason": "Cobro duplicado por error"},
    )
    assert void_res.status_code == 200

    # 5. INTERNAL_CONSUMPTION order -> S/ 0.00, must NOT alter cash
    internal_res = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "INTERNAL_CONSUMPTION",
            "items": [{"product_variant_id": hawaiana_fam_id, "quantity": 1}],
            "initial_payments": [],
        },
    )
    assert internal_res.status_code == 201
    assert internal_res.json()["total_amount"] == "0.00"

    # 6. Informative waste_log with estimated_cost=18.50 -> must NOT subtract from cash
    waste_res = await async_client.post(
        "/api/v1/inventory/waste-logs",
        headers=headers,
        json={
            "waste_type": "OTHER",
            "quantity": "1.00",
            "estimated_cost": "18.50",
            "reason": "Pizza quemada en horno",
        },
    )
    assert waste_res.status_code == 201

    # 7. CASH expense S/ 12.50
    exp_res = await async_client.post(
        "/api/v1/cash/expenses",
        headers=headers,
        json={
            "category": "SUPPLIES",
            "description": "Servilletas y bolsas",
            "amount": "12.50",
            "payment_method": "CASH",
        },
    )
    assert exp_res.status_code == 201

    # 8. Assert exact accounting identities (opening_cash_amount = 65.00 inherited once)
    summary = (
        await async_client.get(
            f"/api/v1/cash/daily-summary?business_date={bdate}",
            headers=headers,
        )
    ).json()
    assert summary["opening_cash_amount"] == "65.00"
    assert summary["cash_sales"] == "40.00"
    assert summary["yape_sales_pending"] == "20.00"
    assert summary["yape_change_out"] == "10.00"
    assert summary["cash_expenses"] == "12.50"
    assert summary["total_net_sales"] == "60.00"
    # expected_physical_cash = 65.00 + 40.00 + 10.00 - 12.50 = 102.50
    assert summary["expected_physical_cash"] == "102.50"
    # expected_net_yape = (0.00 + 20.00) - 10.00 - 0.00 = 10.00
    assert summary["expected_net_yape"] == "10.00"
