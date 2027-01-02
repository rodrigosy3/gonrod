from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from app.core.exceptions import ConflictError
from app.core.security import generate_mcp_pat, hash_password
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.audit.repository import AuditRepository
from app.modules.auth.models import McpApiToken, RefreshToken, User
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.auth.service import AuthService
from app.modules.catalog.models import (
    Ingredient,
    IngredientSizeStandard,
    ProductVariant,
)
from app.modules.lookup.models import DocumentLookup
from app.modules.orders.models import Order, OrderItem, ResellableItem
from conftest import EditableClock, auth_headers_for
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.websockets import WebSocketDisconnect

EXPECTED_30_TABLES = {
    "alembic_version",
    "audit_logs",
    "box_movements",
    "box_stocks",
    "business_settings",
    "document_lookups",
    "dough_batches",
    "dough_movements",
    "dough_stocks",
    "expenses",
    "ingredient_movements",
    "ingredient_size_standards",
    "ingredients",
    "invoice_reminders",
    "mcp_api_tokens",
    "mcp_pending_actions",
    "order_item_ingredients",
    "order_items",
    "orders",
    "payments",
    "pizza_ingredients",
    "product_variants",
    "products",
    "refresh_tokens",
    "report_deliveries",
    "report_schedules",
    "resellable_items",
    "store_pauses",
    "store_sessions",
    "users",
    "waste_logs",
}


@pytest.mark.asyncio
async def test_ddl_integrity_constraints_and_zero_create_all(
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
) -> None:
    """Section 2.1.1: Verify Alembic-only DDL, partial indexes, uniques, and zero circular FKs."""
    # 1. Zero create_all in production backend code
    backend_app_dir = Path(__file__).resolve().parents[2] / "backend" / "app"
    for py_file in backend_app_dir.rglob("*.py"):
        source = py_file.read_text(encoding="utf-8")
        assert "create_all" not in source, f"Forbidden create_all found in {py_file}"

    async with session_factory() as session:
        # 2. Verify Alembic head revision and exact public table set
        version = (
            await session.execute(text("SELECT version_num FROM alembic_version"))
        ).scalar_one()
        assert version == "0005_limit_extra_cheese_qty"

        tables = {
            row[0]
            for row in (
                await session.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                )
            ).all()
        }
        assert tables == EXPECTED_30_TABLES

        # 3. Verify box_stocks has NO price column
        box_cols = {
            row[0]
            for row in (
                await session.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = 'box_stocks'"
                    )
                )
            ).all()
        }
        assert box_cols == {"id", "size_code", "name", "current_stock", "min_stock_alert"}
        assert not any("price" in col for col in box_cols)

        # 4. Verify order_items has ZERO foreign keys referencing resellable_items
        fk_targets = {
            row[0]
            for row in (
                await session.execute(
                    text(
                        """
                        SELECT ccu.table_name
                        FROM information_schema.table_constraints AS tc
                        JOIN information_schema.constraint_column_usage AS ccu
                          ON ccu.constraint_name = tc.constraint_name
                         AND ccu.table_schema = tc.table_schema
                        WHERE tc.constraint_type = 'FOREIGN KEY'
                          AND tc.table_schema = 'public'
                          AND tc.table_name = 'order_items'
                        """
                    )
                )
            ).all()
        }
        assert "resellable_items" not in fk_targets
        assert fk_targets == {"orders", "product_variants"}

        # 5. Verify partial index definitions in pg_indexes
        idx_rows = {
            row[0]: row[1]
            for row in (
                await session.execute(
                    text(
                        """
                        SELECT indexname, indexdef
                        FROM pg_indexes
                        WHERE schemaname = 'public'
                          AND indexname IN (
                            'uq_users_username_active',
                            'uq_resellable_items_resold_order_item'
                          )
                        """
                    )
                )
            ).all()
        }
        assert "WHERE (deleted_at IS NULL)" in idx_rows["uq_users_username_active"]
        assert "lower((username)::text)" in idx_rows["uq_users_username_active"].lower()
        assert (
            "WHERE (resold_order_item_id IS NOT NULL)"
            in idx_rows["uq_resellable_items_resold_order_item"]
        )

    # 6. Enforce uq_users_username_active (case-insensitive active unique, reusable on soft-delete)
    owner = await user_factory("CajaPrincipal", role="OWNER")
    async with session_factory() as session:
        session.add(
            User(
                username="cajaprincipal",
                password_hash=hash_password("DupPass!1"),
                full_name="Duplicate Case",
                role="CASHIER",
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

    # 7. Enforce uq_ingredient_size_standards_ing_portion
    async with session_factory() as session:
        cheese = (
            await session.execute(
                select(Ingredient).where(Ingredient.name == "Queso Mozzarella")
            )
        ).scalar_one()
        session.add(
            IngredientSizeStandard(
                ingredient_id=cheese.id,
                portion_code="FAMILIAR",
                standard_qty=300,
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

    # 8. Enforce uq_document_lookups_type_number
    now = datetime(2026, 7, 15, 22, 0, tzinfo=UTC)
    async with session_factory() as session:
        session.add(
            DocumentLookup(
                document_type="DNI",
                document_number="44556677",
                display_name="MARIA LOPEZ",
                raw_payload={},
                fetched_at=now,
                expires_at=now + timedelta(days=90),
            )
        )
        await session.commit()

        session.add(
            DocumentLookup(
                document_type="DNI",
                document_number="44556677",
                display_name="DUPLICATE DNI",
                raw_payload={},
                fetched_at=now,
                expires_at=now + timedelta(days=90),
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

    # 9. Enforce uq_resellable_items_resold_order_item partial uniqueness
    async with session_factory() as session:
        variant = (
            await session.execute(
                select(ProductVariant).where(ProductVariant.size_code == "FAMILIAR").limit(1)
            )
        ).scalar_one()
        src_order = Order(
            order_number=1,
            business_date=now.date(),
            order_type="TAKEOUT",
            operational_status="CANCELLED",
            payment_status="PENDING",
            subtotal_amount=Decimal("40.00"),
            discount_amount=Decimal("0.00"),
            total_amount=Decimal("40.00"),
            is_printed=False,
            source_channel="PWA",
            created_by=owner.id,
            created_at=now,
        )
        resold_order = Order(
            order_number=2,
            business_date=now.date(),
            order_type="TAKEOUT",
            operational_status="PREPARING",
            payment_status="PAID",
            subtotal_amount=Decimal("40.00"),
            discount_amount=Decimal("0.00"),
            total_amount=Decimal("40.00"),
            is_printed=False,
            source_channel="PWA",
            created_by=owner.id,
            created_at=now,
        )
        session.add_all([src_order, resold_order])
        await session.flush()

        src_item = OrderItem(
            order_id=src_order.id,
            product_variant_id=variant.id,
            item_name_snapshot="Americana (Familiar)",
            unit_price_snapshot=Decimal("38.00"),
            quantity=2,
            line_total=Decimal("76.00"),
        )
        resold_item = OrderItem(
            order_id=resold_order.id,
            product_variant_id=variant.id,
            item_name_snapshot="Americana (Familiar)",
            unit_price_snapshot=Decimal("38.00"),
            quantity=1,
            line_total=Decimal("38.00"),
        )
        session.add_all([src_item, resold_item])
        await session.flush()

        # Two AVAILABLE rows with NULL resold_order_item_id must succeed
        r1 = ResellableItem(
            source_order_item_id=src_item.id,
            resold_order_item_id=None,
            business_date=now.date(),
            size_code="FAMILIAR",
            item_description_snapshot="Americana (Familiar)",
            suggested_price=Decimal("38.00"),
            prep_state="UNBAKED",
            status="AVAILABLE",
            created_by=owner.id,
        )
        r2 = ResellableItem(
            source_order_item_id=src_item.id,
            resold_order_item_id=None,
            business_date=now.date(),
            size_code="FAMILIAR",
            item_description_snapshot="Americana (Familiar)",
            suggested_price=Decimal("38.00"),
            prep_state="BAKED",
            status="AVAILABLE",
            created_by=owner.id,
        )
        session.add_all([r1, r2])
        await session.commit()

        # Linking both to the same resold_order_item_id must violate partial unique index
        r1.status = "SOLD"
        r1.resold_order_item_id = resold_item.id
        await session.commit()

        r2.status = "SOLD"
        r2.resold_order_item_id = resold_item.id
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()


@pytest.mark.asyncio
async def test_rbac_matrix_last_owner_lock_soft_delete_and_audit_immutability(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    user_factory: Any,
) -> None:
    """Section 2.1.2: CUSTOMER/ADMIN blocks, concurrent last OWNER lock, soft-delete, audit logs."""
    owner_1 = await user_factory("owner1", role="OWNER", password="OwnerPass!1")
    admin_1 = await user_factory("admin1", role="ADMIN", password="AdminPass!1")
    customer = await user_factory("cliente1", role="CUSTOMER", password="CustPass!1")

    # 1. CUSTOMER blocked (403) on login and authenticated endpoints
    cust_login = await async_client.post(
        "/api/v1/auth/login",
        json={"username": "cliente1", "password": "CustPass!1", "device_label": "Web"},
    )
    assert cust_login.status_code == 403
    assert cust_login.json()["error"]["code"] == "FORBIDDEN"

    cust_status = await async_client.get(
        "/api/v1/store/status",
        headers=auth_headers_for(customer),
    )
    assert cust_status.status_code == 403

    # 2. ADMIN blocked (403) on creating/editing OWNER/ADMIN, DELETE /users, and mcp_enabled
    admin_headers = auth_headers_for(admin_1)

    create_cashier = await async_client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "cajero1",
            "password": "CashierPass!1",
            "full_name": "Cajero Turno",
            "role": "CASHIER",
        },
    )
    assert create_cashier.status_code == 201
    cashier_id = create_cashier.json()["id"]

    for forbidden_role in ("OWNER", "ADMIN"):
        res = await async_client.post(
            "/api/v1/users",
            headers=admin_headers,
            json={
                "username": f"illegal_{forbidden_role.lower()}",
                "password": "IllegalPass!1",
                "full_name": "Illegal Account",
                "role": forbidden_role,
            },
        )
        assert res.status_code == 403

    edit_owner_by_admin = await async_client.patch(
        f"/api/v1/users/{owner_1.id}",
        headers=admin_headers,
        json={"full_name": "Hacked Owner"},
    )
    assert edit_owner_by_admin.status_code == 403

    promote_to_admin = await async_client.patch(
        f"/api/v1/users/{cashier_id}",
        headers=admin_headers,
        json={"role": "ADMIN"},
    )
    assert promote_to_admin.status_code == 403

    delete_by_admin = await async_client.delete(
        f"/api/v1/users/{cashier_id}",
        headers=admin_headers,
    )
    assert delete_by_admin.status_code == 403

    toggle_mcp_by_admin = await async_client.put(
        "/api/v1/store/settings",
        headers=admin_headers,
        json={"mcp_enabled": False},
    )
    assert toggle_mcp_by_admin.status_code == 403

    # 3. Sequential refusal to delete the sole active OWNER (409 CONFLICT)
    owner1_headers = auth_headers_for(owner_1)
    sole_delete = await async_client.delete(
        f"/api/v1/users/{owner_1.id}",
        headers=owner1_headers,
    )
    assert sole_delete.status_code == 409
    assert sole_delete.json()["error"]["code"] == "CONFLICT"

    # 4. Two active OWNERs: concurrent delete attempt leaves 1 active OWNER via FOR UPDATE
    owner_2 = await user_factory("owner2", role="OWNER", password="OwnerPass!2")

    # Issue active refresh token & PAT for owner_2 to verify revocation on soft-delete
    login_o2 = await async_client.post(
        "/api/v1/auth/login",
        json={"username": "owner2", "password": "OwnerPass!2", "device_label": "Tablet Owner 2"},
    )
    assert login_o2.status_code == 200
    pat_o2 = await async_client.post(
        "/api/v1/mcp-tokens",
        headers=auth_headers_for(owner_2),
        json={"label": "PAT Owner 2", "expires_in_days": 30},
    )
    assert pat_o2.status_code == 201

    actor_o1 = CurrentUserDTO.model_validate(owner_1)
    actor_o2 = CurrentUserDTO.model_validate(owner_2)

    async def _delete_in_own_tx(actor: CurrentUserDTO, target_id: Any) -> str:
        async with session_factory() as tx_session:
            svc = AuthService(tx_session)
            try:
                await svc.delete_user(actor, target_id)
                return "DELETED"
            except ConflictError as exc:
                return type(exc).__name__

    # Concurrent mutual delete: PostgreSQL FOR UPDATE serializes lock_active_owner_ids()
    outcomes = await asyncio.gather(
        _delete_in_own_tx(actor_o1, owner_2.id),
        _delete_in_own_tx(actor_o2, owner_1.id),
    )
    assert sorted(outcomes) == ["ConflictError", "DELETED"]

    # Determine which owner survived and which was soft-deleted
    async with session_factory() as session:
        u1 = (await session.execute(select(User).where(User.id == owner_1.id))).scalar_one()
        u2 = (await session.execute(select(User).where(User.id == owner_2.id))).scalar_one()
        survivor, deleted_owner = (u1, u2) if u1.deleted_at is None else (u2, u1)

        assert survivor.is_active is True
        assert survivor.deleted_at is None
        assert deleted_owner.is_active is False
        assert deleted_owner.deleted_at is not None

        # If owner_1 was deleted instead of owner_2, soft-delete owner_2 after creating owner_3
        if deleted_owner.id != owner_2.id:
            owner_3 = User(
                username="owner3",
                password_hash=hash_password("OwnerPass!3"),
                full_name="Owner 3",
                role="OWNER",
                is_active=True,
            )
            session.add(owner_3)
            await session.commit()
            await session.refresh(owner_3)
            survivor = owner_3

    if deleted_owner.id != owner_2.id:
        del_o2 = await async_client.delete(
            f"/api/v1/users/{owner_2.id}",
            headers=auth_headers_for(survivor),
        )
        assert del_o2.status_code == 204

    # Verify owner_2 refresh tokens & PATs were revoked and historical audit FKs stay intact
    async with session_factory() as session:
        o2_refreshes = (
            await session.execute(
                select(RefreshToken).where(RefreshToken.user_id == owner_2.id)
            )
        ).scalars().all()
        assert len(o2_refreshes) == 1
        assert o2_refreshes[0].revoked_at is not None

        o2_pats = (
            await session.execute(
                select(McpApiToken).where(McpApiToken.user_id == owner_2.id)
            )
        ).scalars().all()
        assert len(o2_pats) == 1
        assert o2_pats[0].revoked_at is not None

    # Reuse soft-deleted username 'owner2' in a brand-new user creation without breaking FKs
    reuse_res = await async_client.post(
        "/api/v1/users",
        headers=auth_headers_for(survivor),
        json={
            "username": "owner2",
            "password": "ReusedPass!2026",
            "full_name": "Nuevo Cajero Reusando Username",
            "role": "CASHIER",
        },
    )
    assert reuse_res.status_code == 201
    assert reuse_res.json()["username"] == "owner2"

    # 5. Audit logs immutability and multi-channel recording (PWA, MCP, SYSTEM)
    assert not hasattr(AuditRepository, "update")
    assert not hasattr(AuditRepository, "delete")

    for forbidden_method in ("POST", "PUT", "PATCH", "DELETE"):
        resp = await async_client.request(
            forbidden_method,
            "/api/v1/audit-logs",
            headers=auth_headers_for(survivor),
        )
        assert resp.status_code == 405

    # Record SYSTEM bootstrap & MCP trace and verify all 3 source_channels exist in audit_logs
    async with session_factory() as session:
        repo = AuditRepository(session)
        await repo.create(
            actor_user_id=None,
            actor_username="SYSTEM",
            actor_role="SYSTEM",
            source_channel="SYSTEM",
            action="SYSTEM_PROBE",
            entity_type="system",
            entity_id="bootstrap",
            details={"probe": True},
        )
        await repo.create(
            actor_user_id=survivor.id,
            actor_username=survivor.username,
            actor_role=survivor.role,
            source_channel="MCP",
            action="MCP_PROBE",
            entity_type="order",
            entity_id=str(uuid4()),
            details={"probe": True},
        )
        await session.commit()

        channels = {
            row[0]
            for row in (
                await session.execute(select(AuditLog.source_channel).distinct())
            ).all()
        }
        assert channels == {"PWA", "MCP", "SYSTEM"}


def test_websocket_ephemeral_ticket_single_use_and_jwt_rejection(
    migrated_test_db_url: str,
    session_factory: async_sessionmaker[AsyncSession],
    clock: EditableClock,
    isolated_ws_hub: Any,
) -> None:
    """Section 2.1.2 / 1.3.3: /ws single-use ticket handshake and 1008 JWT query rejection."""
    manager, _ = isolated_ws_hub
    app: FastAPI = create_app()
    app.state.skip_bootstrap = False
    app.state.skip_scheduler = True
    app.state.mcp_session_factory = session_factory
    app.state.mcp_clock = clock
    app.state.mcp_ws_manager = manager

    # Create an active OWNER directly in gonrod_test for synchronous TestClient WebSocket test
    async def _seed_ws_owner() -> tuple[User, str]:
        async with session_factory() as session:
            u = User(
                username="ws_owner",
                password_hash=hash_password("WsOwner!2026"),
                full_name="WS Owner",
                role="OWNER",
                is_active=True,
            )
            session.add(u)
            await session.commit()
            await session.refresh(u)
            _plain_pat, prefix, pat_hash = generate_mcp_pat()
            session.add(
                McpApiToken(
                    user_id=u.id,
                    label="WS test PAT",
                    token_prefix=prefix,
                    token_hash=pat_hash,
                )
            )
            await session.commit()
            return u, auth_headers_for(u)["Authorization"].split(" ", 1)[1]

    ws_user, jwt_token = asyncio.run(_seed_ws_owner())

    with TestClient(app) as client:
        # 1. Forbidden ?token=<jwt> or ?ticket=<jwt> must be rejected with 1008 Policy Violation
        for bad_url in (f"/ws?token={jwt_token}", f"/ws?ticket={jwt_token}"):
            with (
                pytest.raises(WebSocketDisconnect) as exc_info,
                client.websocket_connect(bad_url),
            ):
                pass
            assert exc_info.value.code == 1008

        # 2. Issue ephemeral ticket -> 1st connection succeeds, 2nd reuse fails with 1008
        ticket_res = client.post(
            "/api/v1/auth/ws-ticket",
            headers={"Authorization": f"Bearer {jwt_token}"},
        )
        assert ticket_res.status_code == 201
        ticket = ticket_res.json()["ticket"]
        assert not ticket.startswith("eyJ")

        with client.websocket_connect(f"/ws?ticket={ticket}") as ws:
            ws.send_json({"type": "ping"})
            assert ws.receive_json() == {"type": "pong"}

        with (
            pytest.raises(WebSocketDisconnect) as reuse_exc,
            client.websocket_connect(f"/ws?ticket={ticket}"),
        ):
            pass
        assert reuse_exc.value.code == 1008
        assert ws_user.username == "ws_owner"
