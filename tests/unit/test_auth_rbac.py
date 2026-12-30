from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from app.core.config import Settings
from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    UnauthorizedError,
)
from app.core.security import hash_opaque_token, hash_password
from app.core.time_utils import utc_now
from app.core.ws_tickets import WsTicketStore
from app.main import create_app
from app.modules.audit.repository import AuditRepository
from app.modules.auth.dependencies import get_auth_service, get_current_user
from app.modules.auth.models import McpApiToken, RefreshToken, User
from app.modules.auth.schemas import (
    CurrentUserDTO,
    LoginRequest,
    McpTokenCreateRequest,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.modules.auth.service import AuthService
from app.realtime.ws_manager import WebSocketManager
from fastapi.testclient import TestClient

TEST_SETTINGS = Settings(
    jwt_secret_key="unit_test_secret_key_with_sufficient_entropy_32b",
    bootstrap_owner_username="boot_owner",
    bootstrap_owner_password="StrongBootstrapPassword123!",
)


def _make_user(
    *,
    role: str = "OWNER",
    username: str = "user1",
    password: str = "SecretPass123!",
    is_active: bool = True,
    user_id: UUID | None = None,
) -> User:
    return User(
        id=user_id or uuid4(),
        username=username,
        password_hash=hash_password(password),
        full_name=f"Full {username}",
        role=role,
        is_active=is_active,
        deleted_at=None,
        created_at=utc_now(),
    )


def _make_actor(role: str, user_id: UUID | None = None, username: str = "actor") -> CurrentUserDTO:
    return CurrentUserDTO(
        id=user_id or uuid4(),
        username=username,
        full_name=f"Actor {role}",
        role=role,  # type: ignore[arg-type]
        is_active=True,
    )


def _build_service() -> tuple[
    AuthService,
    AsyncMock,
    MagicMock,
    MagicMock,
    WsTicketStore,
    AsyncMock,
]:
    session = AsyncMock()
    ticket_store = WsTicketStore()
    ws_mgr = MagicMock(spec=WebSocketManager)
    ws_mgr.disconnect_user = AsyncMock(return_value=1)

    service = AuthService(
        session,
        settings=TEST_SETTINGS,
        ticket_store=ticket_store,
        websocket_manager=ws_mgr,
    )
    repo = MagicMock()
    audit = MagicMock()
    audit.record = AsyncMock()
    service._repo = repo
    service._audit = audit
    return service, session, repo, audit, ticket_store, ws_mgr.disconnect_user


def test_audit_repository_is_strictly_append_only() -> None:
    assert not hasattr(AuditRepository, "update")
    assert not hasattr(AuditRepository, "delete")


@pytest.mark.asyncio
async def test_customer_role_receives_403_on_login_and_bearer_check() -> None:
    service, _, repo, _, _, _ = _build_service()
    customer = _make_user(role="CUSTOMER", username="cliente1", password="CustomerPass1!")
    repo.get_user_by_username = AsyncMock(return_value=customer)
    repo.get_user_by_id = AsyncMock(return_value=customer)

    with pytest.raises(ForbiddenError):
        await service.login(
            LoginRequest(
                username="cliente1",
                password="CustomerPass1!",
                device_label="Móvil",
            )
        )

    with pytest.raises(ForbiddenError):
        await service.get_authenticated_user(customer.id)


@pytest.mark.asyncio
async def test_refresh_token_rotation_and_reuse_chain_revocation() -> None:
    service, session, repo, _, _, _ = _build_service()
    owner = _make_user(role="OWNER", username="owner")
    raw_old_token = "already_rotated_refresh_token"
    already_rotated = RefreshToken(
        id=uuid4(),
        user_id=owner.id,
        token_hash=hash_opaque_token(raw_old_token),
        replaced_by_id=uuid4(),
        device_label="Laptop Caja",
        ip_address="127.0.0.1",
        expires_at=utc_now() + timedelta(days=10),
        revoked_at=utc_now() - timedelta(minutes=5),
        created_at=utc_now() - timedelta(hours=1),
    )

    repo.get_refresh_token_by_hash_for_update = AsyncMock(return_value=already_rotated)
    repo.revoke_refresh_chain = AsyncMock(return_value=2)

    with pytest.raises(UnauthorizedError):
        await service.refresh_session(raw_old_token)

    repo.revoke_refresh_chain.assert_awaited_once()
    session.commit.assert_awaited_once()

    # Valid rotation path
    session.commit.reset_mock()
    raw_active = "active_valid_refresh_token"
    active_rt = RefreshToken(
        id=uuid4(),
        user_id=owner.id,
        token_hash=hash_opaque_token(raw_active),
        replaced_by_id=None,
        device_label="Laptop Caja",
        ip_address="127.0.0.1",
        expires_at=utc_now() + timedelta(days=10),
        revoked_at=None,
        created_at=utc_now(),
    )
    replacement_rt = RefreshToken(
        id=uuid4(),
        user_id=owner.id,
        token_hash="new_hash",
        replaced_by_id=None,
        device_label="Laptop Caja",
        ip_address="127.0.0.1",
        expires_at=utc_now() + timedelta(days=30),
        revoked_at=None,
        created_at=utc_now(),
    )
    repo.get_refresh_token_by_hash_for_update = AsyncMock(return_value=active_rt)
    repo.get_user_by_id = AsyncMock(return_value=owner)
    repo.create_refresh_token = AsyncMock(return_value=replacement_rt)

    token_resp, new_plain_refresh = await service.refresh_session(raw_active)
    assert token_resp.expires_in == 3600
    assert token_resp.user.role == "OWNER"
    assert new_plain_refresh != raw_active
    assert active_rt.replaced_by_id == replacement_rt.id
    assert active_rt.revoked_at is not None
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_admin_rbac_boundaries_on_user_create_update_and_delete() -> None:
    service, _, repo, audit, _, _ = _build_service()
    admin_actor = _make_actor("ADMIN", username="admin1")

    # ADMIN can create CASHIER and WAITER
    repo.get_user_by_username = AsyncMock(return_value=None)
    created_cashier = _make_user(role="CASHIER", username="cajero1")
    repo.create_user = AsyncMock(return_value=created_cashier)

    res = await service.create_user(
        admin_actor,
        UserCreateRequest(
            username="cajero1",
            password="CashierPassword1!",
            full_name="Cajero Turno",
            role="CASHIER",
        ),
    )
    assert res.role == "CASHIER"
    audit.record.assert_awaited_once()

    # ADMIN cannot create OWNER or ADMIN -> 403
    for forbidden_role in ("OWNER", "ADMIN"):
        with pytest.raises(ForbiddenError):
            await service.create_user(
                admin_actor,
                UserCreateRequest(
                    username=f"nuevo_{forbidden_role.lower()}",
                    password="StrongPassword123!",
                    full_name="No Permitido",
                    role=forbidden_role,  # type: ignore[arg-type]
                ),
            )

    # ADMIN cannot edit OWNER or ADMIN -> 403
    target_owner = _make_user(role="OWNER", username="dueña")
    repo.get_user_by_id = AsyncMock(return_value=target_owner)
    with pytest.raises(ForbiddenError):
        await service.update_user(
            admin_actor,
            target_owner.id,
            UserUpdateRequest(full_name="Intento Cambio"),
        )

    # ADMIN cannot promote CASHIER to ADMIN or OWNER -> 403
    repo.get_user_by_id = AsyncMock(return_value=created_cashier)
    with pytest.raises(ForbiddenError):
        await service.update_user(
            admin_actor,
            created_cashier.id,
            UserUpdateRequest(role="ADMIN"),
        )

    # ADMIN cannot invoke delete_user -> 403
    with pytest.raises(ForbiddenError):
        await service.delete_user(admin_actor, created_cashier.id)


@pytest.mark.asyncio
async def test_last_owner_lock_prevents_self_deletion_until_second_owner_exists() -> None:
    service, session, repo, audit, ticket_store, disconnect_ws = _build_service()
    owner1 = _make_user(role="OWNER", username="owner1")
    owner1_actor = _make_actor("OWNER", user_id=owner1.id, username="owner1")

    # Single active OWNER cannot delete themselves -> 409 CONFLICT
    repo.lock_active_owner_ids = AsyncMock(return_value=[owner1.id])
    repo.get_user_by_id = AsyncMock(return_value=owner1)

    with pytest.raises(ConflictError):
        await service.delete_user(owner1_actor, owner1.id)
    session.rollback.assert_awaited()
    assert owner1.deleted_at is None

    # Single active OWNER cannot deactivate themselves via PATCH -> 409 CONFLICT
    session.rollback.reset_mock()
    with pytest.raises(ConflictError):
        await service.update_user(
            owner1_actor,
            owner1.id,
            UserUpdateRequest(is_active=False),
        )
    session.rollback.assert_awaited()

    # With a second active OWNER, soft-delete succeeds, revoking tokens and WS connections
    owner2_id = uuid4()
    repo.lock_active_owner_ids = AsyncMock(return_value=[owner1.id, owner2_id])
    repo.revoke_all_user_refresh_tokens = AsyncMock(return_value=2)
    repo.revoke_all_user_mcp_tokens = AsyncMock(return_value=1)
    issued_ticket, _ = ticket_store.issue_ticket(
        user_id=owner1.id,
        username=owner1.username,
        role="OWNER",
    )

    await service.delete_user(owner1_actor, owner1.id)

    assert owner1.deleted_at is not None
    assert owner1.is_active is False
    repo.revoke_all_user_refresh_tokens.assert_awaited_once()
    repo.revoke_all_user_mcp_tokens.assert_awaited_once()
    audit.record.assert_awaited_once()
    disconnect_ws.assert_awaited_once_with(owner1.id)
    assert ticket_store.consume_ticket(issued_ticket) is None


@pytest.mark.asyncio
async def test_mcp_token_delegated_user_id_rules_for_owner_and_admin() -> None:
    service, _, repo, audit, _, _ = _build_service()
    owner_actor = _make_actor("OWNER", username="owner1")
    admin_actor = _make_actor("ADMIN", username="admin1")
    cashier_user = _make_user(role="CASHIER", username="cajero1")
    other_owner = _make_user(role="OWNER", username="owner2")

    async def _fake_create_mcp_token(**kwargs: object) -> McpApiToken:
        return McpApiToken(
            id=uuid4(),
            user_id=kwargs["user_id"],  # type: ignore[arg-type]
            label=kwargs["label"],  # type: ignore[arg-type]
            token_prefix=kwargs["token_prefix"],  # type: ignore[arg-type]
            token_hash=kwargs["token_hash"],  # type: ignore[arg-type]
            last_used_at=None,
            expires_at=kwargs["expires_at"],  # type: ignore[arg-type]
            revoked_at=None,
            created_at=utc_now(),
        )

    repo.create_mcp_token = AsyncMock(side_effect=_fake_create_mcp_token)

    # 1. OWNER issues PAT for subordinate CASHIER via optional user_id
    repo.get_user_by_id = AsyncMock(return_value=cashier_user)
    delegated = await service.create_mcp_token(
        owner_actor,
        McpTokenCreateRequest(
            label="MCP Mostrador",
            expires_in_days=90,
            user_id=cashier_user.id,
        ),
    )
    assert delegated.user_id == cashier_user.id
    assert delegated.plain_token.startswith("gonrod_pat_")
    assert len(delegated.plain_token) == len("gonrod_pat_") + 43
    assert delegated.token_prefix == delegated.plain_token[:15]
    audit.record.assert_awaited()

    # 2. OWNER cannot issue delegated PAT for another OWNER -> 403
    repo.get_user_by_id = AsyncMock(return_value=other_owner)
    with pytest.raises(ForbiddenError):
        await service.create_mcp_token(
            owner_actor,
            McpTokenCreateRequest(label="Otro Owner", user_id=other_owner.id),
        )

    # 3. ADMIN can issue PAT for themselves (user_id omitted or own id)
    own_pat = await service.create_mcp_token(
        admin_actor,
        McpTokenCreateRequest(label="Mi Asistente Admin"),
    )
    assert own_pat.user_id == admin_actor.id

    # 4. ADMIN cannot issue PAT for another user_id -> 403
    with pytest.raises(ForbiddenError):
        await service.create_mcp_token(
            admin_actor,
            McpTokenCreateRequest(label="Delegado Ilegal", user_id=cashier_user.id),
        )


@pytest.mark.asyncio
async def test_bootstrap_initial_owner_is_idempotent() -> None:
    service, session, repo, audit, _, _ = _build_service()
    boot_user = _make_user(role="OWNER", username="boot_owner")
    repo.count_owners = AsyncMock(return_value=0)
    repo.create_user = AsyncMock(return_value=boot_user)

    created = await service.bootstrap_initial_owner()
    assert created is True
    audit.record.assert_awaited_once()
    call_kwargs = audit.record.await_args.kwargs
    assert call_kwargs["source_channel"] == "SYSTEM"
    assert call_kwargs["actor_user_id"] is None
    session.commit.assert_awaited_once()

    # Second run when owner exists -> idempotent no-op
    repo.count_owners = AsyncMock(return_value=1)
    created_again = await service.bootstrap_initial_owner()
    assert created_again is False


def test_http_router_rejects_customer_creation_422_and_admin_delete_403() -> None:
    app = create_app()
    app.state.skip_bootstrap = True
    admin_actor = _make_actor("ADMIN", username="admin_http")
    mock_service = SimpleNamespace()

    app.dependency_overrides[get_current_user] = lambda: admin_actor
    app.dependency_overrides[get_auth_service] = lambda: mock_service

    with TestClient(app) as client:
        # CUSTOMER rejected with 422 in standard error envelope
        resp_422 = client.post(
            "/api/v1/users",
            json={
                "username": "cliente_nuevo",
                "password": "ValidPassword123!",
                "full_name": "Cliente",
                "role": "CUSTOMER",
            },
        )
        assert resp_422.status_code == 422
        body_422 = resp_422.json()
        assert body_422["error"]["code"] == "VALIDATION_ERROR"

        # ADMIN invoking DELETE /api/v1/users/{id} -> 403 FORBIDDEN
        resp_403 = client.delete(f"/api/v1/users/{uuid4()}")
        assert resp_403.status_code == 403
        body_403 = resp_403.json()
        assert body_403["error"]["code"] == "FORBIDDEN"
