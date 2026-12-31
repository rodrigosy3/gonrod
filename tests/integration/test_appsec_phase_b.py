from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.security import generate_mcp_pat
from app.core.ws_tickets import WsTicketStore
from app.main import create_app
from app.mcp_server import tools_read, tools_write
from app.mcp_server.server import McpAuthContext, bind_mcp_runtime
from app.modules.auth.dependencies import get_auth_service
from app.modules.auth.models import McpApiToken, McpPendingAction, RefreshToken, User
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.auth.service import AuthService
from app.modules.catalog.models import Ingredient, Product, ProductVariant
from app.modules.orders.models import Order
from app.modules.reporting.formatter import format_daily_report
from app.modules.reporting.service import ReportingService
from app.modules.reporting.telegram_client import TelegramClient, TelegramDeliveryError
from app.modules.store.models import BusinessSettings
from app.realtime.ws_manager import WebSocketManager, handle_websocket_connection
from conftest import REPO_ROOT, DbSession, EditableClock, auth_headers_for
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastmcp.exceptions import ToolError
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.websockets import WebSocketDisconnect


async def _mint_mcp_pat_and_ctx(
    session_factory: async_sessionmaker[AsyncSession],
    user: User,
    *,
    expires_at: datetime | None = None,
    revoked_at: datetime | None = None,
) -> tuple[str, McpApiToken, McpAuthContext]:
    plain_pat, prefix, pat_hash = generate_mcp_pat()
    async with session_factory() as session:
        pat = McpApiToken(
            user_id=user.id,
            label=f"AppSec PAT {user.username}",
            token_prefix=prefix,
            token_hash=pat_hash,
            expires_at=expires_at,
            revoked_at=revoked_at,
        )
        session.add(pat)
        await session.commit()
        await session.refresh(pat)
        ctx = McpAuthContext(
            user=CurrentUserDTO.model_validate(user),
            mcp_token_id=pat.id,
        )
        return plain_pat, pat, ctx


@pytest.mark.asyncio
async def test_appsec_refresh_token_rotation_reuse_revocation_and_cookie_flags(
    app_instance: FastAPI,
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Handoff 10 Sec. 3.1: Rotated refresh token reuse revokes entire chain + cookie flags."""
    secret_pw = "AppSecOwner!98765"
    owner = await user_factory("appsec_owner", role="OWNER", password=secret_pw)
    caplog.set_level(logging.INFO)

    # 1. Login and inspect Set-Cookie security attributes
    login_res = await async_client.post(
        "/api/v1/auth/login",
        json={
            "username": owner.username,
            "password": secret_pw,
            "device_label": "AppSec Browser",
        },
    )
    assert login_res.status_code == 200
    raw_set_cookie = login_res.headers.get("set-cookie", "")
    lowered_cookie = raw_set_cookie.lower()
    assert "gonrod_refresh_token=" in raw_set_cookie
    assert "httponly" in lowered_cookie
    assert "samesite=lax" in lowered_cookie
    assert "path=/api/v1/auth" in lowered_cookie
    assert "max-age=" in lowered_cookie

    t1 = login_res.cookies.get("gonrod_refresh_token")
    assert t1 is not None and len(t1) >= 32

    # Verify Secure flag is enforced when running with production settings
    prod_settings = Settings(app_env="production", refresh_cookie_secure=True)
    app_instance.dependency_overrides[get_settings] = lambda: prod_settings
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_instance),
            base_url="https://gonrod.example.com",
        ) as prod_client:
            prod_login = await prod_client.post(
                "/api/v1/auth/login",
                json={
                    "username": owner.username,
                    "password": secret_pw,
                    "device_label": "Prod HTTPS Probe",
                },
            )
            assert prod_login.status_code == 200
            assert "secure" in prod_login.headers.get("set-cookie", "").lower()
    finally:
        app_instance.dependency_overrides.pop(get_settings, None)

    # 2. Rotate T1 -> T2 -> T3 on distinct Cookie headers
    async_client.cookies.clear()
    r1 = await async_client.post(
        "/api/v1/auth/refresh",
        headers={"Cookie": f"gonrod_refresh_token={t1}"},
    )
    assert r1.status_code == 200
    t2 = r1.cookies.get("gonrod_refresh_token")
    assert t2 is not None and t2 != t1

    async_client.cookies.clear()
    r2 = await async_client.post(
        "/api/v1/auth/refresh",
        headers={"Cookie": f"gonrod_refresh_token={t2}"},
    )
    assert r2.status_code == 200
    t3 = r2.cookies.get("gonrod_refresh_token")
    assert t3 is not None and t3 not in {t1, t2}

    # 3. Replay already-rotated T1 (theft detection) -> 401 and full chain T1->T2->T3 revoked
    async_client.cookies.clear()
    reuse_res = await async_client.post(
        "/api/v1/auth/refresh",
        headers={"Cookie": f"gonrod_refresh_token={t1}"},
    )
    assert reuse_res.status_code == 401
    assert reuse_res.json()["error"]["code"] == "UNAUTHORIZED"

    # T3 (latest active descendant in the compromised lineage) must now also fail with 401
    async_client.cookies.clear()
    t3_after_theft = await async_client.post(
        "/api/v1/auth/refresh",
        headers={"Cookie": f"gonrod_refresh_token={t3}"},
    )
    assert t3_after_theft.status_code == 401

    async with session_factory() as session:
        chain_tokens = (
            await session.execute(
                select(RefreshToken).where(
                    RefreshToken.user_id == owner.id,
                    RefreshToken.device_label == "AppSec Browser",
                )
            )
        ).scalars().all()
        assert len(chain_tokens) == 3
        assert all(tok.revoked_at is not None for tok in chain_tokens)

    # 4. Zero leakage of password or refresh tokens in logs
    log_blob = caplog.text
    for secret_val in (secret_pw, t1, t2, t3):
        assert secret_val not in log_blob


def test_appsec_ws_expired_reused_first_frame_and_jwt_query_attacks(
    migrated_test_db_url: str,
    session_factory: async_sessionmaker[AsyncSession],
    clock: EditableClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Handoff 10 Sec. 3.2: /ws rejects expired (>30s), reused, bad first-frame, and ?token=JWT."""
    import asyncio

    from app.core.security import hash_password

    mono_now = [10_000.0]
    custom_store = WsTicketStore(clock=lambda: mono_now[0])
    custom_manager = WebSocketManager()

    monkeypatch.setattr("app.core.ws_tickets.ws_ticket_store", custom_store)
    monkeypatch.setattr("app.realtime.ws_manager.ws_ticket_store", custom_store)
    monkeypatch.setattr("app.realtime.ws_manager.ws_manager", custom_manager)
    monkeypatch.setattr("app.modules.auth.service.ws_ticket_store", custom_store)
    monkeypatch.setattr("app.modules.auth.service.ws_manager", custom_manager)
    assert handle_websocket_connection.__kwdefaults__ is not None
    monkeypatch.setitem(
        handle_websocket_connection.__kwdefaults__,
        "ticket_store",
        custom_store,
    )
    monkeypatch.setitem(
        handle_websocket_connection.__kwdefaults__,
        "manager",
        custom_manager,
    )

    app = create_app()
    app.state.skip_bootstrap = True
    app.state.skip_scheduler = True
    app.state.mcp_session_factory = session_factory
    app.state.mcp_clock = clock
    app.state.mcp_ws_manager = custom_manager

    def _override_auth(session: DbSession) -> AuthService:
        return AuthService(
            session,
            ticket_store=custom_store,
            websocket_manager=custom_manager,
        )

    app.dependency_overrides[get_auth_service] = _override_auth

    async def _seed_ws_user() -> tuple[User, str]:
        async with session_factory() as session:
            u = User(
                username="ws_appsec_user",
                password_hash=hash_password("WsAppSec!2026"),
                full_name="WS AppSec User",
                role="CASHIER",
                is_active=True,
            )
            session.add(u)
            await session.commit()
            await session.refresh(u)
            return u, auth_headers_for(u)["Authorization"].split(" ", 1)[1]

    _ws_user, jwt_token = asyncio.run(_seed_ws_user())
    caplog.set_level(logging.INFO)
    issued_tickets: list[str] = []

    with TestClient(app) as client:
        # 1. Expired ticket (> 30 s) rejected on query handshake AND first-frame auth
        r_exp_q = client.post(
            "/api/v1/auth/ws-ticket",
            headers={"Authorization": f"Bearer {jwt_token}"},
        )
        assert r_exp_q.status_code == 201
        expired_query_ticket = r_exp_q.json()["ticket"]
        issued_tickets.append(expired_query_ticket)

        r_exp_f = client.post(
            "/api/v1/auth/ws-ticket",
            headers={"Authorization": f"Bearer {jwt_token}"},
        )
        expired_frame_ticket = r_exp_f.json()["ticket"]
        issued_tickets.append(expired_frame_ticket)

        mono_now[0] += 31.0  # Exceeds 30 s TTL

        with (
            pytest.raises(WebSocketDisconnect) as exp_q_exc,
            client.websocket_connect(f"/ws?ticket={expired_query_ticket}"),
        ):
            pass
        assert exp_q_exc.value.code == 1008

        with pytest.raises(WebSocketDisconnect) as exp_f_exc, client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "auth", "ticket": expired_frame_ticket})
            ws.receive_json()
        assert exp_f_exc.value.code == 1008

        # 2. Valid first-frame auth ticket succeeds once, then replay fails with 1008
        r_valid_f = client.post(
            "/api/v1/auth/ws-ticket",
            headers={"Authorization": f"Bearer {jwt_token}"},
        )
        valid_frame_ticket = r_valid_f.json()["ticket"]
        issued_tickets.append(valid_frame_ticket)

        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "auth", "ticket": valid_frame_ticket})
            ws.send_json({"type": "ping"})
            assert ws.receive_json() == {"type": "pong"}

        with (
            pytest.raises(WebSocketDisconnect) as replay_q_exc,
            client.websocket_connect(f"/ws?ticket={valid_frame_ticket}"),
        ):
            pass
        assert replay_q_exc.value.code == 1008

        with (
            pytest.raises(WebSocketDisconnect) as replay_f_exc,
            client.websocket_connect("/ws") as ws,
        ):
            ws.send_json({"type": "auth", "ticket": valid_frame_ticket})
            ws.receive_json()
        assert replay_f_exc.value.code == 1008

        # 3. Non-auth first frame and JWT inside first frame rejected with 1008
        with (
            pytest.raises(WebSocketDisconnect) as non_auth_exc,
            client.websocket_connect("/ws") as ws,
        ):
            ws.send_json({"type": "ping"})
            ws.receive_json()
        assert non_auth_exc.value.code == 1008

        with (
            pytest.raises(WebSocketDisconnect) as jwt_frame_exc,
            client.websocket_connect("/ws") as ws,
        ):
            ws.send_json({"type": "auth", "ticket": jwt_token})
            ws.receive_json()
        assert jwt_frame_exc.value.code == 1008

        # 4. Forbidden query param names or any JWT-shaped query value rejected with 1008
        for bad_url in (
            f"/ws?token={jwt_token}",
            f"/ws?access_token={jwt_token}",
            f"/ws?jwt={jwt_token}",
            f"/ws?authorization={jwt_token}",
            f"/ws?custom_param={jwt_token}",
        ):
            with (
                pytest.raises(WebSocketDisconnect) as bad_q_exc,
                client.websocket_connect(bad_url),
            ):
                pass
            assert bad_q_exc.value.code == 1008

    # 5. Zero leakage of JWT or ephemeral tickets in Python logs
    log_text = caplog.text
    assert jwt_token not in log_text
    for tok in issued_tickets:
        assert tok not in log_text


@pytest.mark.asyncio
async def test_appsec_idor_and_privilege_escalation_rest_and_mcp_pats(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
    clock: EditableClock,
) -> None:
    """Handoff 10 Sec. 3.3: IDOR & RBAC boundaries across WAITER, CASHIER, ADMIN, OWNER."""
    owner = await user_factory("sec_owner", role="OWNER", password="SecOwner!1")
    admin_1 = await user_factory("sec_admin1", role="ADMIN", password="SecAdmin!1")
    admin_2 = await user_factory("sec_admin2", role="ADMIN", password="SecAdmin!2")
    cashier = await user_factory("sec_cashier", role="CASHIER", password="SecCashier!1")
    waiter = await user_factory("sec_waiter", role="WAITER", password="SecWaiter!1")

    h_owner = auth_headers_for(owner)
    h_admin1 = auth_headers_for(admin_1)
    h_admin2 = auth_headers_for(admin_2)
    h_cashier = auth_headers_for(cashier)
    h_waiter = auth_headers_for(waiter)

    # -----------------------------------------------------------------------
    # A. Cross-user Session IDOR & MCP PAT IDOR in REST
    # -----------------------------------------------------------------------
    owner_login = await async_client.post(
        "/api/v1/auth/login",
        json={"username": owner.username, "password": "SecOwner!1", "device_label": "OwnerPhone"},
    )
    assert owner_login.status_code == 200
    owner_sessions = (
        await async_client.get("/api/v1/auth/sessions", headers=h_owner)
    ).json()
    assert len(owner_sessions) == 1
    owner_session_id = owner_sessions[0]["id"]

    for attacker_headers in (h_waiter, h_cashier, h_admin1):
        idor_del = await async_client.delete(
            f"/api/v1/auth/sessions/{owner_session_id}",
            headers=attacker_headers,
        )
        assert idor_del.status_code == 404

    # Confirm owner's session was untouched
    assert len((await async_client.get("/api/v1/auth/sessions", headers=h_owner)).json()) == 1

    # Owner and admin_2 create PATs; admin_1 must neither see nor revoke them
    owner_pat_res = await async_client.post(
        "/api/v1/mcp-tokens",
        headers=h_owner,
        json={"label": "Owner Private PAT", "expires_in_days": 30},
    )
    assert owner_pat_res.status_code == 201
    owner_pat_id = owner_pat_res.json()["id"]

    admin2_pat_res = await async_client.post(
        "/api/v1/mcp-tokens",
        headers=h_admin2,
        json={"label": "Admin2 Private PAT", "expires_in_days": 30},
    )
    assert admin2_pat_res.status_code == 201
    admin2_pat_id = admin2_pat_res.json()["id"]

    admin1_pat_res = await async_client.post(
        "/api/v1/mcp-tokens",
        headers=h_admin1,
        json={"label": "Admin1 Own PAT", "expires_in_days": 30},
    )
    assert admin1_pat_res.status_code == 201

    admin1_visible_pats = (
        await async_client.get("/api/v1/mcp-tokens", headers=h_admin1)
    ).json()
    assert [p["id"] for p in admin1_visible_pats] == [admin1_pat_res.json()["id"]]
    for item in (await async_client.get("/api/v1/mcp-tokens", headers=h_owner)).json():
        assert "plain_token" not in item
        assert "token_hash" not in item

    for foreign_pat_id in (owner_pat_id, admin2_pat_id):
        revoke_foreign = await async_client.delete(
            f"/api/v1/mcp-tokens/{foreign_pat_id}",
            headers=h_admin1,
        )
        assert revoke_foreign.status_code == 403

    # ADMIN forbidden from minting delegated PATs for subordinate or OWNER accounts
    for target_uid in (waiter.id, owner.id):
        delegated_try = await async_client.post(
            "/api/v1/mcp-tokens",
            headers=h_admin1,
            json={"label": "Illegal Delegated PAT", "user_id": str(target_uid)},
        )
        assert delegated_try.status_code == 403

    # GET /users never leaks password_hash
    users_payload = (await async_client.get("/api/v1/users", headers=h_admin1)).json()
    assert len(users_payload) >= 5
    for u_item in users_payload:
        assert "password" not in u_item
        assert "password_hash" not in u_item

    # -----------------------------------------------------------------------
    # B. REST Privilege Escalation Matrix for WAITER & CASHIER
    # -----------------------------------------------------------------------
    async with session_factory() as session:
        amer_fam_id = str(
            (
                await session.execute(
                    select(ProductVariant.id)
                    .join(Product, ProductVariant.product_id == Product.id)
                    .where(Product.name == "Americana", ProductVariant.size_code == "FAMILIAR")
                )
            ).scalar_one()
        )
        cheese_id = str(
            (
                await session.execute(
                    select(Ingredient.id).where(Ingredient.name == "Queso Mozzarella")
                )
            ).scalar_one()
        )

    # WAITER cannot open store; CASHIER can
    assert (
        await async_client.post(
            "/api/v1/store/sessions/open",
            headers=h_waiter,
            json={"opening_cash_amount": "50.00"},
        )
    ).status_code == 403

    open_ok = await async_client.post(
        "/api/v1/store/sessions/open",
        headers=h_cashier,
        json={"opening_cash_amount": "50.00"},
    )
    assert open_ok.status_code == 201

    # CASHIER creates an order with pending YAPE payment to test WAITER payment/cancel blocks
    base_order = await async_client.post(
        "/api/v1/orders",
        headers=h_cashier,
        json={
            "order_type": "DINE_IN",
            "items": [{"product_variant_id": amer_fam_id, "quantity": 1}],
            "initial_payments": [{"payment_method": "YAPE", "amount": "38.00"}],
        },
    )
    assert base_order.status_code == 201
    order_id = base_order.json()["id"]
    payment_id = base_order.json()["payments"][0]["id"]

    # WAITER forbidden operations on orders, cash, inventory, reminders, reports, admin
    waiter_forbidden_requests: list[tuple[str, str, dict[str, Any] | None]] = [
        ("POST", "/api/v1/store/sessions/close", {}),
        (
            "POST",
            "/api/v1/orders",
            {
                "order_type": "DINE_IN",
                "discount_amount": "5.00",
                "discount_reason": "Promo no autorizada",
                "items": [{"product_variant_id": amer_fam_id, "quantity": 1}],
                "initial_payments": [],
            },
        ),
        (
            "POST",
            "/api/v1/orders",
            {
                "order_type": "INTERNAL_CONSUMPTION",
                "items": [{"product_variant_id": amer_fam_id, "quantity": 1}],
                "initial_payments": [],
            },
        ),
        (
            "POST",
            "/api/v1/orders",
            {
                "order_type": "DINE_IN",
                "items": [{"product_variant_id": amer_fam_id, "quantity": 1}],
                "initial_payments": [{"payment_method": "CASH", "amount": "38.00"}],
            },
        ),
        (
            "POST",
            f"/api/v1/orders/{order_id}/cancel",
            {"cancellation_reason": "Intento mozo", "pizza_dispositions": []},
        ),
        ("GET", "/api/v1/cash/daily-summary", None),
        (
            "POST",
            "/api/v1/cash/expenses",
            {
                "category": "OTHER",
                "description": "Gasto mozo",
                "amount": "10.00",
                "payment_method": "CASH",
            },
        ),
        ("POST", f"/api/v1/cash/payments/{payment_id}/verify-yape", None),
        ("POST", f"/api/v1/cash/payments/{payment_id}/void", {"reason": "Void mozo"}),
        ("GET", "/api/v1/billing-reminders", None),
        (
            "POST",
            "/api/v1/billing-reminders",
            {
                "document_type": "BOLETA",
                "customer_document_number": "44556677",
                "customer_name": "Cliente",
                "amount": "38.00",
            },
        ),
        (
            "POST",
            "/api/v1/inventory/dough-batches",
            {"size_code": "FAMILIAR", "produced_date": "2026-07-15", "initial_qty": 5},
        ),
        (
            "POST",
            "/api/v1/inventory/waste-logs",
            {"waste_type": "OTHER", "quantity": "1.00", "reason": "Merma mozo"},
        ),
        ("GET", "/api/v1/reports/monthly?year=2026&month=7", None),
        ("POST", "/api/v1/reports/telegram/send-daily", {}),
        ("GET", "/api/v1/users", None),
        ("GET", "/api/v1/mcp-tokens", None),
        ("GET", "/api/v1/audit-logs", None),
        ("PUT", "/api/v1/store/settings", {"post_close_grace_minutes": 45}),
    ]
    for method, path, body in waiter_forbidden_requests:
        resp = await async_client.request(method, path, headers=h_waiter, json=body)
        assert resp.status_code == 403, f"Expected 403 for WAITER on {method} {path}, got {resp}"

    # WAITER cannot sneak CANCELLED through operational-status endpoint
    sneak_cancel = await async_client.patch(
        f"/api/v1/orders/{order_id}/operational-status",
        headers=h_waiter,
        json={"operational_status": "CANCELLED"},
    )
    assert sneak_cancel.status_code == 422

    # CASHIER forbidden operations on manager/owner endpoints
    cashier_forbidden_requests: list[tuple[str, str, dict[str, Any] | None]] = [
        ("GET", "/api/v1/reports/monthly?year=2026&month=7", None),
        ("POST", "/api/v1/reports/telegram/send-daily", {}),
        ("GET", "/api/v1/users", None),
        ("GET", "/api/v1/mcp-tokens", None),
        ("GET", "/api/v1/audit-logs", None),
        ("PUT", "/api/v1/store/settings", {"post_close_grace_minutes": 45}),
        ("POST", "/api/v1/store/pauses/start", {"reason": "Pausa cajero"}),
        (
            "POST",
            f"/api/v1/inventory/ingredients/{cheese_id}/reconcile",
            {"physical_weight_grams": 1000, "notes": "Ajuste cajero"},
        ),
        (
            "POST",
            "/api/v1/catalog/products",
            {
                "name": "Inca Kola",
                "category": "BEVERAGE",
                "variants": [{"price": "6.00"}],
                "base_ingredient_ids": [],
            },
        ),
    ]
    for method, path, body in cashier_forbidden_requests:
        resp = await async_client.request(method, path, headers=h_cashier, json=body)
        assert resp.status_code == 403, f"Expected 403 for CASHIER on {method} {path}, got {resp}"

    # -----------------------------------------------------------------------
    # C. /mcp ASGI PAT Guard, Kill Switch, Tool RBAC & Cross-User Action IDOR
    # -----------------------------------------------------------------------
    _pat_owner_str, _, ctx_owner = await _mint_mcp_pat_and_ctx(session_factory, owner)
    _pat_admin_str, _, ctx_admin1 = await _mint_mcp_pat_and_ctx(session_factory, admin_1)
    _pat_cashier_str, _, ctx_cashier = await _mint_mcp_pat_and_ctx(session_factory, cashier)
    pat_waiter_str, _, ctx_waiter = await _mint_mcp_pat_and_ctx(session_factory, waiter)
    revoked_pat_str, _, _ = await _mint_mcp_pat_and_ctx(
        session_factory,
        cashier,
        revoked_at=clock.now,
    )
    expired_pat_str, _, _ = await _mint_mcp_pat_and_ctx(
        session_factory,
        cashier,
        expires_at=clock.now - timedelta(minutes=1),
    )

    # 1. Missing Authorization header, JWT bearer instead of PAT, revoked PAT, expired PAT -> 401
    assert (await async_client.post("/mcp", json={})).status_code == 401
    assert (await async_client.post("/mcp", headers=h_owner, json={})).status_code == 401
    assert (
        await async_client.post(
            "/mcp",
            headers={"Authorization": f"Bearer {revoked_pat_str}"},
            json={},
        )
    ).status_code == 401
    assert (
        await async_client.post(
            "/mcp",
            headers={"Authorization": f"Bearer {expired_pat_str}"},
            json={},
        )
    ).status_code == 401

    # 2. Global kill switch business_settings.mcp_enabled = False -> immediate 503 MCP_DISABLED
    kill_off = await async_client.put(
        "/api/v1/store/settings",
        headers=h_owner,
        json={"mcp_enabled": False},
    )
    assert kill_off.status_code == 200

    killed_mcp = await async_client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {pat_waiter_str}"},
        json={},
    )
    assert killed_mcp.status_code == 503
    assert killed_mcp.json()["error"]["code"] == "MCP_DISABLED"

    await async_client.put(
        "/api/v1/store/settings",
        headers=h_owner,
        json={"mcp_enabled": True},
    )

    # 3. MCP Tool RBAC enforcement with WAITER and CASHIER PAT contexts
    ws_mgr = WebSocketManager()
    with bind_mcp_runtime(
        auth_context=ctx_waiter,
        session_factory=session_factory,
        clock=clock,
        websocket_manager=ws_mgr,
    ):
        for waiter_call in (
            lambda: tools_read.get_store_and_daily_cash_summary(),
            lambda: tools_read.get_monthly_report(year=2026, month=7),
            lambda: tools_read.find_payments_for_yape_reconciliation(amount="38.00"),
            lambda: tools_read.list_pending_invoice_reminders(),
            lambda: tools_write.register_expense(
                category="OTHER",
                description="Intento mozo MCP",
                amount="10.00",
                payment_method="CASH",
            ),
            lambda: tools_write.reconcile_yape_payment(payment_id=payment_id),
            lambda: tools_write.cancel_order(order_id=order_id, reason="Mozo MCP"),
            lambda: tools_write.register_dough_batch(size_code="FAMILIAR", initial_qty=5),
            lambda: tools_write.reconcile_ingredient_weight(
                ingredient_name="Queso Mozzarella",
                counted_stock=900,
            ),
            lambda: tools_write.schedule_invoice_reminder(
                document_type="BOLETA",
                customer_document_number="44556677",
                amount="38.00",
                customer_name="Cliente",
            ),
        ):
            with pytest.raises(ToolError, match="FORBIDDEN"):
                await waiter_call()

    with bind_mcp_runtime(
        auth_context=ctx_cashier,
        session_factory=session_factory,
        clock=clock,
        websocket_manager=ws_mgr,
    ):
        for cashier_call in (
            lambda: tools_read.get_monthly_report(year=2026, month=7),
            lambda: tools_write.reconcile_ingredient_weight(
                ingredient_name="Queso Mozzarella",
                counted_stock=900,
            ),
        ):
            with pytest.raises(ToolError, match="FORBIDDEN"):
                await cashier_call()

    # 4. Cross-user IDOR on confirm_action / cancel_pending_action
    with bind_mcp_runtime(
        auth_context=ctx_owner,
        session_factory=session_factory,
        clock=clock,
        websocket_manager=ws_mgr,
    ):
        owner_draft = await tools_write.register_expense(
            category="UTILITIES",
            description="Recibo luz local",
            amount="120.00",
            payment_method="CASH",
        )
        assert owner_draft["status"] == "CONFIRMATION_REQUIRED"
        owner_pending_id = owner_draft["pending_action_id"]

    clock.advance(seconds=5)
    for foreign_ctx in (ctx_waiter, ctx_cashier, ctx_admin1):
        with bind_mcp_runtime(
            auth_context=foreign_ctx,
            session_factory=session_factory,
            clock=clock,
            websocket_manager=ws_mgr,
        ):
            c_try = await tools_write.confirm_action(owner_pending_id)
            assert c_try["status"] == "REJECTED"
            assert c_try["code"] == "ACTION_NOT_FOUND"

            d_try = await tools_write.cancel_pending_action(owner_pending_id)
            assert d_try["status"] == "REJECTED"
            assert d_try["code"] == "ACTION_NOT_FOUND"

    async with session_factory() as session:
        owner_row = (
            await session.execute(
                select(McpPendingAction).where(McpPendingAction.id == owner_pending_id)
            )
        ).scalar_one()
        assert owner_row.used_at is None

    # 5. Privilege demotion race: CASHIER prepares expense draft -> demoted to WAITER -> FORBIDDEN
    with bind_mcp_runtime(
        auth_context=ctx_cashier,
        session_factory=session_factory,
        clock=clock,
        websocket_manager=ws_mgr,
    ):
        cashier_draft = await tools_write.register_expense(
            category="SUPPLIES",
            description="Servilletas",
            amount="15.00",
            payment_method="CASH",
        )
        demoted_pending_id = cashier_draft["pending_action_id"]

    demote_res = await async_client.patch(
        f"/api/v1/users/{cashier.id}",
        headers=h_owner,
        json={"role": "WAITER"},
    )
    assert demote_res.status_code == 200

    demoted_ctx = McpAuthContext(
        user=CurrentUserDTO(
            id=cashier.id,
            username=cashier.username,
            full_name=cashier.full_name,
            role="WAITER",
            is_active=True,
        ),
        mcp_token_id=ctx_cashier.mcp_token_id,
    )
    clock.advance(seconds=5)
    with (
        bind_mcp_runtime(
            auth_context=demoted_ctx,
            session_factory=session_factory,
            clock=clock,
            websocket_manager=ws_mgr,
        ),
        pytest.raises(ToolError, match="FORBIDDEN"),
    ):
        await tools_write.confirm_action(demoted_pending_id)


@pytest.mark.asyncio
async def test_appsec_sqli_parameterization_and_stored_xss_escaping(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
    clock: EditableClock,
) -> None:
    """Handoff 10 Sec. 3.4: SQLi resistance across REST/MCP & Stored XSS escaping in Telegram."""
    owner = await user_factory("xss_sqli_owner", role="OWNER", password="XssOwner!2026")
    headers = auth_headers_for(owner)
    _pat_str, _, ctx_owner = await _mint_mcp_pat_and_ctx(session_factory, owner)

    sqli_or = "' OR '1'='1' --"
    sqli_drop = "1; DROP TABLE orders; --"
    sqli_union = "%' UNION SELECT password_hash FROM users --"

    # 1. SQLi on login, audit-logs filter, lookup path, and order search/creation
    bad_login = await async_client.post(
        "/api/v1/auth/login",
        json={"username": sqli_or, "password": sqli_or, "device_label": sqli_drop},
    )
    assert bad_login.status_code == 401

    # Seed one real audit log by updating store grace minutes, then filter by SQLi action
    await async_client.put(
        "/api/v1/store/settings",
        headers=headers,
        json={"post_close_grace_minutes": 35},
    )
    all_audits = (await async_client.get("/api/v1/audit-logs", headers=headers)).json()
    assert all_audits["total"] >= 1

    sqli_audits = await async_client.get(
        "/api/v1/audit-logs",
        headers=headers,
        params={"action": sqli_or},
    )
    assert sqli_audits.status_code == 200
    assert sqli_audits.json()["items"] == []

    bad_lookup = await async_client.get(
        f"/api/v1/lookup/document/DNI/{sqli_or}",
        headers=headers,
    )
    assert bad_lookup.status_code == 422

    # 2. Stored XSS + SQLi payloads inside order fields, catalog/resellable snapshot, and reminders
    xss_payload = "<script>alert('xss')</script><img src=x onerror=alert(1)><b>INY</b>"
    xss_product_name = "Pizza <script>evil()</script> QA"

    async with session_factory() as session:
        old_prods = (
            await session.execute(
                select(Product.id).where(Product.name.like("Pizza <script>%"))
            )
        ).scalars().all()
        if old_prods:
            await session.execute(
                delete(ProductVariant).where(ProductVariant.product_id.in_(old_prods))
            )
            await session.execute(delete(Product).where(Product.id.in_(old_prods)))
            await session.commit()

    prod_create = await async_client.post(
        "/api/v1/catalog/products",
        headers=headers,
        json={
            "name": xss_product_name,
            "category": "PIZZA",
            "variants": [{"size_code": "FAMILIAR", "price": "42.00"}],
            "base_ingredient_ids": [],
        },
    )
    assert prod_create.status_code == 201
    xss_prod_id = prod_create.json()["id"]
    xss_variant_id = prod_create.json()["variants"][0]["id"]

    unpaid_xss_order = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "PICKUP",
            "customer_name": f"{xss_payload} {sqli_drop}",
            "customer_note": f"{xss_payload} {sqli_union}",
            "discount_amount": "2.00",
            "discount_reason": xss_payload,
            "items": [{"product_variant_id": xss_variant_id, "quantity": 1}],
            "initial_payments": [],
        },
    )
    assert unpaid_xss_order.status_code == 201
    unpaid_order_id = unpaid_xss_order.json()["id"]

    # Create a 2nd order and cancel to RESELLABLE_POOL so item_description_snapshot carries <script>
    pool_src_order = await async_client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "order_type": "TAKEOUT",
            "customer_name": sqli_or,
            "items": [{"product_variant_id": xss_variant_id, "quantity": 1}],
            "initial_payments": [],
        },
    )
    assert pool_src_order.status_code == 201
    pool_src_id = pool_src_order.json()["id"]
    pool_src_item_id = pool_src_order.json()["items"][0]["id"]

    cancel_to_pool = await async_client.post(
        f"/api/v1/orders/{pool_src_id}/cancel",
        headers=headers,
        json={
            "reason": xss_payload,
            "pizza_dispositions": [
                {
                    "order_item_id": pool_src_item_id,
                    "unit_index": 0,
                    "action": "RESELLABLE_POOL",
                    "prep_state": "BAKED",
                }
            ],
        },
    )
    assert cancel_to_pool.status_code == 200

    rem_xss = await async_client.post(
        "/api/v1/billing-reminders",
        headers=headers,
        json={
            "document_type": "BOLETA",
            "customer_document_number": "44556677",
            "customer_name": xss_payload,
            "amount": "40.00",
            "notes": xss_payload,
        },
    )
    assert rem_xss.status_code == 201

    # Verify order detail JSON endpoint (embedding 58mm tickets) uses application/json MIME
    tickets_res = await async_client.get(
        f"/api/v1/orders/{unpaid_order_id}",
        headers=headers,
    )
    assert tickets_res.status_code == 200
    assert tickets_res.headers["content-type"].startswith("application/json")
    assert tickets_res.json()["customer_ticket"]["customer_name"].startswith("<script>")

    # Verify MCP order search with SQLi string does not break or bypass filters
    with bind_mcp_runtime(
        auth_context=ctx_owner,
        session_factory=session_factory,
        clock=clock,
        websocket_manager=WebSocketManager(),
    ):
        no_match = await tools_write.update_order_operational_status(
            target_status="READY",
            customer_name=sqli_or,
        )
        assert no_match["status"] in {"NO_MATCH", "UPDATED", "CONFIRMATION_REQUIRED"}

    # Verify DB tables remain intact and parameterized values were stored literally
    async with session_factory() as session:
        order_count = (await session.execute(select(func.count()).select_from(Order))).scalar_one()
        assert order_count == 2

        # Build DailyReportDTO and format outbound Telegram HTML -> 0 unescaped XSS tags!
        bdate = (
            await session.execute(select(Order.business_date).where(Order.id == unpaid_order_id))
        ).scalar_one()
        report_dto = await ReportingService(session, clock=clock).get_daily_report(bdate)
        telegram_html = format_daily_report(report_dto)

    assert "<script>" not in telegram_html
    assert "</script>" not in telegram_html
    assert "<img" not in telegram_html
    assert "<b>INY</b>" not in telegram_html
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in telegram_html
    assert "&lt;script&gt;evil()&lt;/script&gt;" in telegram_html
    assert xss_prod_id is not None


@pytest.mark.asyncio
async def test_appsec_validation_and_telegram_error_secret_redaction(
    async_client: httpx.AsyncClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Handoff 10 Sec. 3.4: 422 SENSITIVE_KEYS redaction and Telegram bot token error redaction."""
    caplog.set_level(logging.INFO)
    leaked_candidate_pw = "Sh0rt!"

    # 1. Trigger 422 on sensitive password field -> response and logs must omit secret input
    val_res = await async_client.post(
        "/api/v1/auth/login",
        json={"username": "ab", "password": [leaked_candidate_pw]},
    )
    assert val_res.status_code == 422
    details = val_res.json()["error"]["details"]
    pw_errors = [d for d in details if "password" in [str(x).lower() for x in d["loc"]]]
    assert len(pw_errors) >= 1
    for err_item in pw_errors:
        assert "input" not in err_item
    assert leaked_candidate_pw not in val_res.text
    assert leaked_candidate_pw not in caplog.text

    # 2. Trigger Telegram HTTP 500 & network error echoing URL with bot_token -> [REDACTED]
    secret_bot_token = "888777666:AAH_SUPER_SECRET_TELEGRAM_TOKEN"

    def _failing_tg_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            502,
            text=f"Upstream proxy failed for {request.url}",
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_failing_tg_handler)) as client:
        tg = TelegramClient(
            bot_token=secret_bot_token,
            chat_id="-10012345",
            http_client=client,
        )
        with pytest.raises(TelegramDeliveryError) as tg_exc:
            await tg.send_message("<b>Prueba</b>")

    assert secret_bot_token not in str(tg_exc.value)
    assert secret_bot_token not in caplog.text
    assert "[REDACTED]" in caplog.text


def test_audit_caddyfile_redacts_query_string_in_access_logs() -> None:
    """QA-01 (Handoff 09 / AppSec): Caddyfile log filter must sanitize request>uri query strings."""
    caddyfile_text = (REPO_ROOT / "deploy" / "caddy" / "Caddyfile").read_text(encoding="utf-8")

    # Caddy 2 http.log.access emits `request>uri` (path + ?ticket=...) and has NO `uri_query` field.
    has_nonexistent_uri_query = bool(
        re.search(r"^\s*request>uri_query\s+delete\b", caddyfile_text, flags=re.MULTILINE)
    )
    sanitizes_real_request_uri = bool(
        re.search(
            r"^\s*request>uri\s+(query\b|regexp\b|delete\b|replace\b)",
            caddyfile_text,
            flags=re.MULTILINE,
        )
    )
    assert sanitizes_real_request_uri and not has_nonexistent_uri_query, (
        "deploy/caddy/Caddyfile configures 'request>uri_query delete' (non-existent field in "
        "Caddy 2 http.log.access) without sanitizing 'request>uri', leaking ?ticket= and ?token= "
        "query strings in container stdout logs."
    )


def test_audit_shell_scripts_use_lf_line_endings() -> None:
    """QA-06 (Handoff 09): Backup shell scripts must use LF endings for Linux execution."""
    backup_dir = REPO_ROOT / "deploy" / "backup"
    sh_files = sorted(backup_dir.glob("*.sh"))
    assert len(sh_files) >= 2

    crlf_offenders: list[str] = []
    for sh_path in sh_files:
        raw = sh_path.read_bytes()
        if b"\r\n" in raw:
            rel = sh_path.relative_to(REPO_ROOT).as_posix()
            crlf_offenders.append(f"{rel} ({raw.count(b'\r\n')} CRLF)")

    assert not crlf_offenders, (
        "Shell scripts contain Windows CRLF line endings incompatible with Linux "
        f"'#!/usr/bin/env bash': {', '.join(crlf_offenders)}"
    )


def test_audit_debug_logging_pins_httpcore_to_prevent_bot_token_url_leak() -> None:
    """QA-07 (AppSec / Handoff 01 & 04): configure_logging('DEBUG') must pin httpcore >= WARNING."""
    root_logger = logging.getLogger()
    prev_root_level = root_logger.level
    prev_handlers = list(root_logger.handlers)
    httpcore_logger = logging.getLogger("httpcore")
    prev_httpcore_level = httpcore_logger.level

    try:
        configure_logging("DEBUG")
        effective_httpcore_level = logging.getLogger("httpcore").getEffectiveLevel()
        assert effective_httpcore_level >= logging.WARNING, (
            "configure_logging('DEBUG') pins 'httpx' and 'uvicorn.access' to WARNING, "
            f"but leaves 'httpcore' at effective level {effective_httpcore_level} (DEBUG), "
            "exposing '/bot<TELEGRAM_BOT_TOKEN>/sendMessage' request targets in debug logs."
        )
    finally:
        root_logger.setLevel(prev_root_level)
        root_logger.handlers = prev_handlers
        httpcore_logger.setLevel(prev_httpcore_level)
        # Ensure BusinessSettings import remains referenced if needed by module conventions
        assert BusinessSettings.__tablename__ == "business_settings"
