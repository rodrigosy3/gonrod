from __future__ import annotations

import asyncio
from collections.abc import Sequence
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from app.core.security import generate_mcp_pat, hash_password
from app.main import create_app
from app.mcp_server import confirmation as confirmation_mod
from app.mcp_server import server as mcp_server_mod
from app.mcp_server import tools_read, tools_write
from app.mcp_server.confirmation import (
    COOLDOWN_ACTIVE_MESSAGE,
    ConfirmationSchema,
    McpPendingActionRepository,
)
from app.mcp_server.server import (
    McpAuthContext,
    bind_mcp_runtime,
    ensure_mcp_tools_registered,
)
from app.modules.auth.models import McpApiToken, McpPendingAction, User
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.lookup.schemas import DocumentLookupResult
from app.modules.store.models import BusinessSettings, StoreSession
from app.realtime.ws_manager import WebSocketManager
from fastapi.testclient import TestClient
from fastmcp import Client
from fastmcp.exceptions import ToolError
from sqlalchemy.dialects import postgresql
from test_cash_reconciliation import CashHarness

START_TIME = datetime(2026, 12, 30, 22, 0, tzinfo=UTC)  # 17:00 Lima -> 2026-12-30
BUSINESS_DAY = date(2026, 12, 30)


class McpHarness(CashHarness):
    """Extends CashHarness with Store, Catalog, Inventory and Reporting repository methods."""

    def __init__(self) -> None:
        super().__init__()
        self.now = START_TIME
        self.settings = BusinessSettings(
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
            updated_at=START_TIME,
        )

    # StoreRepository methods
    async def get_settings(self, *, for_update: bool = False) -> BusinessSettings | None:
        return self.settings

    async def get_first_session_for_business_date(
        self,
        business_date: date,
    ) -> StoreSession | None:
        sessions = self.sessions_by_date.get(business_date, [])
        return sessions[0] if sessions else None

    # CatalogRepository & InventoryRepository methods
    async def list_products(self) -> list[Any]:
        return sorted(
            self.products.values(),
            key=lambda p: (p.sort_order, p.name),
        )

    async def list_variants(self, product_ids: Sequence[UUID] | None = None) -> list[Any]:
        wanted = set(product_ids) if product_ids is not None else None
        return [
            v
            for v in self.variants.values()
            if wanted is None or v.product_id in wanted
        ]

    async def list_recipe_links(self, product_ids: Sequence[UUID] | None = None) -> list[Any]:
        return []

    async def list_ingredients(self) -> list[Any]:
        return sorted(self.ingredients.values(), key=lambda i: i.name)

    async def list_standards(self, ingredient_ids: Sequence[UUID] | None = None) -> list[Any]:
        if ingredient_ids is None:
            return list(self.standards)
        wanted = set(ingredient_ids)
        return [s for s in self.standards if s.ingredient_id in wanted]

    async def get_ingredient(self, ingredient_id: UUID, *, for_update: bool = False) -> Any:
        return self.ingredients.get(ingredient_id)

    async def get_ingredient_by_name(self, name: str) -> Any:
        return next((i for i in self.ingredients.values() if i.name == name), None)

    # ReportingRepository methods (so real ReportingService.get_monthly_report executes)
    async def list_active_payments_in_range(
        self,
        start_date: date,
        end_date: date,
    ) -> list[tuple[Any, Any]]:
        rows = []
        for p in sorted(self.payments.values(), key=lambda x: x.created_at):
            if start_date <= p.business_date <= end_date and p.status == "ACTIVE":
                rows.append((p, self.orders[p.order_id]))
        return rows

    async def list_expenses_in_range(self, start_date: date, end_date: date) -> list[Any]:
        return [e for e in self.expenses if start_date <= e.business_date <= end_date]

    async def list_orders_in_range(self, start_date: date, end_date: date) -> list[Any]:
        return [
            o
            for o in self.orders.values()
            if start_date <= o.business_date <= end_date
        ]

    async def list_order_items_with_catalog_for_orders(
        self,
        order_ids: Sequence[UUID],
    ) -> list[tuple[Any, Any, Any]]:
        return await self.list_order_items_with_catalog(order_ids)

    async def get_product_names_by_variant_ids(
        self,
        variant_ids: Sequence[UUID],
    ) -> dict[UUID, str]:
        return {
            vid: self.products[self.variants[vid].product_id].name
            for vid in variant_ids
            if vid in self.variants
        }

    async def list_resellables_in_range(self, start_date: date, end_date: date) -> list[Any]:
        return [
            r
            for r in self.resellables.values()
            if start_date <= r.business_date <= end_date
        ]

    async def list_store_pauses_overlapping_range(
        self,
        start_dt: datetime,
        end_dt: datetime,
    ) -> list[Any]:
        if self.active_pause is None:
            return []
        p = self.active_pause
        if p.started_at <= end_dt and (p.ended_at is None or p.ended_at >= start_dt):
            return [p]
        return []

    async def list_store_sessions_in_range(
        self,
        start_date: date,
        end_date: date,
    ) -> list[Any]:
        out = []
        for bdate, items in self.sessions_by_date.items():
            if start_date <= bdate <= end_date:
                out.extend(items)
        return out

    async def list_waste_logs_in_range(self, start_date: date, end_date: date) -> list[Any]:
        return [w for w in self.waste_logs if start_date <= w.business_date <= end_date]


class FakeMcpDatabase:
    """In-memory transactional harness for MCP PAT auth, pending actions and domain services."""

    def __init__(self) -> None:
        self.harness = McpHarness()
        self.users: dict[UUID, User] = {}
        self.pats: dict[str, McpApiToken] = {}
        self.pending_actions: dict[UUID, McpPendingAction] = {}
        self.audit_entries: list[dict[str, Any]] = []
        self.ws_events: list[dict[str, Any]] = []
        self._claim_lock = asyncio.Lock()

        self.ws_manager = MagicMock(spec=WebSocketManager)
        self.ws_manager.broadcast_event = AsyncMock(side_effect=self._record_ws_event)

        self.lookup_records: dict[tuple[str, str], DocumentLookupResult] = {
            ("RUC", "20123456789"): DocumentLookupResult(
                document_type="RUC",
                document_number="20123456789",
                display_name="INVERSIONES GONROD SAC",
                source="DECOLECTA",
            ),
            ("DNI", "12345678"): DocumentLookupResult(
                document_type="DNI",
                document_number="12345678",
                display_name="MARIA ELENA QUISPE",
                source="CACHE",
            ),
        }

    async def _record_ws_event(self, **kwargs: Any) -> int:
        self.ws_events.append(kwargs)
        return 1

    async def _resolve_doc(
        self,
        document_type: str,
        document_number: str,
        *,
        commit: bool = False,
    ) -> DocumentLookupResult:
        norm_type = document_type.strip().upper()
        norm_num = document_number.strip()
        return self.lookup_records.get(
            (norm_type, norm_num),
            DocumentLookupResult(
                document_type=norm_type,  # type: ignore[arg-type]
                document_number=norm_num,
                display_name=None,
                source="FALLBACK_MANUAL",
            ),
        )

    async def record_audit(self, **kwargs: Any) -> Any:
        self.audit_entries.append(kwargs)
        return kwargs

    def issue_user_and_pat(
        self,
        *,
        role: str = "CASHIER",
        username: str | None = None,
        is_active: bool = True,
        deleted_at: datetime | None = None,
        expires_at: datetime | None = None,
        revoked_at: datetime | None = None,
    ) -> tuple[User, McpApiToken, str, McpAuthContext]:
        uname = username or f"{role.lower()}_{len(self.users) + 1}"
        user = User(
            id=uuid4(),
            username=uname,
            password_hash=hash_password("ValidPass123!"),
            full_name=f"User {uname}",
            role=role,
            is_active=is_active,
            deleted_at=deleted_at,
            created_at=self.harness.now,
        )
        self.users[user.id] = user
        plain_pat, prefix, token_hash = generate_mcp_pat()
        token = McpApiToken(
            id=uuid4(),
            user_id=user.id,
            label=f"PAT {uname}",
            token_prefix=prefix,
            token_hash=token_hash,
            last_used_at=None,
            expires_at=expires_at,
            revoked_at=revoked_at,
            created_at=self.harness.now,
        )
        self.pats[token_hash] = token
        auth_ctx = McpAuthContext(
            user=CurrentUserDTO(
                id=user.id,
                username=user.username,
                full_name=user.full_name,
                role="CUSTOMER" if role == "CUSTOMER" else role,  # type: ignore[arg-type]
                is_active=user.is_active,
            ),
            mcp_token_id=token.id,
        )
        return user, token, plain_pat, auth_ctx


@pytest.fixture
def mcp_env(monkeypatch: pytest.MonkeyPatch) -> FakeMcpDatabase:
    db = FakeMcpDatabase()

    class _FakeExecResult:
        def __init__(self, row: tuple[McpApiToken, User] | None) -> None:
            self._row = row

        def first(self) -> tuple[McpApiToken, User] | None:
            return self._row

    class _FakeSession:
        def __init__(self) -> None:
            self.committed = False
            self.rolled_back = False

        async def execute(self, _stmt: Any) -> _FakeExecResult:
            compiled = _stmt.compile()
            params = compiled.params
            token_hash = next(
                (v for k, v in params.items() if "token_hash" in k),
                None,
            )
            now = db.harness.now
            token = db.pats.get(str(token_hash))
            if token is None:
                return _FakeExecResult(None)
            user = db.users.get(token.user_id)
            if user is None:
                return _FakeExecResult(None)
            valid = (
                token.revoked_at is None
                and (token.expires_at is None or token.expires_at > now)
                and user.is_active is True
                and user.deleted_at is None
                and user.role != "CUSTOMER"
            )
            return _FakeExecResult((token, user) if valid else None)

        async def commit(self) -> None:
            self.committed = True

        async def rollback(self) -> None:
            self.rolled_back = True

        async def flush(self) -> None:
            return None

    @asynccontextmanager
    async def session_factory():
        yield _FakeSession()

    monkeypatch.setattr(
        mcp_server_mod.StoreRepository,
        "get_settings",
        lambda _self, **_kw: db.harness.get_settings(),
    )
    monkeypatch.setattr(
        confirmation_mod.StoreRepository,
        "get_settings",
        lambda _self, **_kw: db.harness.get_settings(),
    )

    async def _pending_create(
        _self: Any,
        *,
        user_id: UUID,
        mcp_token_id: UUID,
        action_type: str,
        payload: dict[str, Any],
        preview_summary: str,
        cooldown_until: datetime,
        expires_at: datetime,
        created_at: datetime,
    ) -> McpPendingAction:
        row = McpPendingAction(
            id=uuid4(),
            user_id=user_id,
            mcp_token_id=mcp_token_id,
            action_type=action_type,
            payload=payload,
            preview_summary=preview_summary,
            cooldown_until=cooldown_until,
            expires_at=expires_at,
            used_at=None,
            created_at=created_at,
        )
        db.pending_actions[row.id] = row
        return row

    async def _pending_get(_self: Any, action_id: UUID, user_id: UUID) -> McpPendingAction | None:
        row = db.pending_actions.get(action_id)
        if row is None or row.user_id != user_id:
            return None
        return row

    async def _pending_atomic_claim(
        _self: Any,
        action_id: UUID,
        user_id: UUID,
        now: datetime,
    ) -> McpPendingAction | None:
        async with db._claim_lock:
            row = db.pending_actions.get(action_id)
            if row is None or row.user_id != user_id:
                return None
            if row.used_at is not None or row.expires_at <= now or row.cooldown_until > now:
                return None
            row.used_at = now
            return row

    async def _pending_mark_used(
        _self: Any,
        action_id: UUID,
        user_id: UUID,
        now: datetime,
    ) -> None:
        async with db._claim_lock:
            row = db.pending_actions.get(action_id)
            if row is not None and row.user_id == user_id and row.used_at is None:
                row.used_at = now

    async def _pending_delete_unused(_self: Any, action_id: UUID, user_id: UUID) -> bool:
        async with db._claim_lock:
            row = db.pending_actions.get(action_id)
            if row is None or row.user_id != user_id or row.used_at is not None:
                return False
            del db.pending_actions[action_id]
            return True

    monkeypatch.setattr(McpPendingActionRepository, "create", _pending_create)
    monkeypatch.setattr(McpPendingActionRepository, "get_for_user", _pending_get)
    monkeypatch.setattr(McpPendingActionRepository, "atomic_claim", _pending_atomic_claim)
    monkeypatch.setattr(McpPendingActionRepository, "mark_used", _pending_mark_used)
    monkeypatch.setattr(McpPendingActionRepository, "delete_unused", _pending_delete_unused)

    from app.modules.audit.service import AuditService
    from app.modules.billing_reminders.service import BillingReminderService
    from app.modules.cash.service import CashService
    from app.modules.catalog.service import CatalogService
    from app.modules.inventory.service import InventoryService
    from app.modules.lookup.service import LookupService
    from app.modules.orders.service import OrderService
    from app.modules.reporting.service import ReportingService
    from app.modules.store.service import StoreService

    monkeypatch.setattr(AuditService, "record", lambda _self, **kw: db.record_audit(**kw))
    monkeypatch.setattr(
        LookupService,
        "resolve_document",
        lambda _self, doc_type, doc_num, *, commit=False: db._resolve_doc(
            doc_type,
            doc_num,
            commit=commit,
        ),
    )

    orig_store_init = StoreService.__init__

    def _patched_store_init(self: StoreService, session: Any, **kw: Any) -> None:
        orig_store_init(self, session, **kw)
        self._repo = db.harness  # type: ignore[assignment]

    orig_catalog_init = CatalogService.__init__

    def _patched_catalog_init(self: CatalogService, session: Any) -> None:
        orig_catalog_init(self, session)
        self._repo = db.harness  # type: ignore[assignment]

    orig_inv_init = InventoryService.__init__

    def _patched_inv_init(self: InventoryService, session: Any, **kw: Any) -> None:
        orig_inv_init(self, session, **kw)
        self._repo = db.harness  # type: ignore[assignment]
        self._store_repo = db.harness  # type: ignore[assignment]

    orig_order_init = OrderService.__init__

    def _patched_order_init(self: OrderService, session: Any, **kw: Any) -> None:
        orig_order_init(self, session, **kw)
        self._repo = db.harness  # type: ignore[assignment]
        self._catalog_repo = db.harness  # type: ignore[assignment]
        self._inventory_repo = db.harness  # type: ignore[assignment]
        self._store_repo = db.harness  # type: ignore[assignment]

    orig_cash_init = CashService.__init__

    def _patched_cash_init(self: CashService, session: Any, **kw: Any) -> None:
        orig_cash_init(self, session, **kw)
        self._repo = db.harness  # type: ignore[assignment]
        self._store_repo = db.harness  # type: ignore[assignment]

    orig_rem_init = BillingReminderService.__init__

    def _patched_rem_init(self: BillingReminderService, session: Any, **kw: Any) -> None:
        orig_rem_init(self, session, **kw)
        self._repo = db.harness  # type: ignore[assignment]
        self._store_repo = db.harness  # type: ignore[assignment]

    orig_rep_init = ReportingService.__init__

    def _patched_rep_init(self: ReportingService, session: Any, **kw: Any) -> None:
        orig_rep_init(self, session, **kw)
        self._repo = db.harness  # type: ignore[assignment]
        self._store_repo = db.harness  # type: ignore[assignment]

    monkeypatch.setattr(StoreService, "__init__", _patched_store_init)
    monkeypatch.setattr(CatalogService, "__init__", _patched_catalog_init)
    monkeypatch.setattr(InventoryService, "__init__", _patched_inv_init)
    monkeypatch.setattr(OrderService, "__init__", _patched_order_init)
    monkeypatch.setattr(CashService, "__init__", _patched_cash_init)
    monkeypatch.setattr(BillingReminderService, "__init__", _patched_rem_init)
    monkeypatch.setattr(ReportingService, "__init__", _patched_rep_init)
    monkeypatch.setattr(tools_write, "CashRepository", lambda _s: db.harness)

    db.session_factory = session_factory  # type: ignore[attr-defined]
    return db


def test_atomic_claim_compiles_single_sql_update_with_cooldown_ttl_and_returning() -> None:
    """Verify atomic_claim SQL matches UPDATE mcp_pending_actions ... RETURNING * contract."""
    captured_stmts: list[Any] = []

    class _RecorderSession:
        async def execute(self, stmt: Any) -> Any:
            captured_stmts.append(stmt)
            res = MagicMock()
            res.scalar_one_or_none.return_value = None
            return res

    repo = McpPendingActionRepository(_RecorderSession())  # type: ignore[arg-type]
    asyncio.run(repo.atomic_claim(uuid4(), uuid4(), START_TIME))

    assert len(captured_stmts) == 1
    sql = str(captured_stmts[0].compile(dialect=postgresql.dialect()))
    assert "UPDATE mcp_pending_actions SET used_at=" in sql
    assert "mcp_pending_actions.used_at IS NULL" in sql
    assert "mcp_pending_actions.expires_at >" in sql
    assert "mcp_pending_actions.cooldown_until <=" in sql
    assert "RETURNING" in sql


def test_http_mcp_mount_preserves_scheduler_lifespan_enforces_kill_switch_and_pat_revocation(
    mcp_env: FakeMcpDatabase,
) -> None:
    app = create_app()
    app.state.skip_bootstrap = True
    app.state.mcp_session_factory = mcp_env.session_factory  # type: ignore[attr-defined]
    app.state.mcp_clock = lambda: mcp_env.harness.now
    app.state.mcp_ws_manager = mcp_env.ws_manager

    _owner, pat_row, plain_pat, _ctx = mcp_env.issue_user_and_pat(role="OWNER")
    _inactive_u, _inact_t, inactive_pat, _ = mcp_env.issue_user_and_pat(
        role="CASHIER",
        is_active=False,
    )
    _expired_u, _exp_t, expired_pat, _ = mcp_env.issue_user_and_pat(
        role="CASHIER",
        expires_at=START_TIME - timedelta(seconds=1),
    )

    init_payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "qa-client", "version": "1.0.0"},
        },
    }
    base_headers = {"Accept": "application/json, text/event-stream"}

    with TestClient(app) as client:
        # 1. ReportingScheduler lifespan started and active alongside /mcp
        scheduler = getattr(app.state, "reporting_scheduler", None)
        assert scheduler is not None
        assert scheduler._task is not None and not scheduler._task.done()

        # 2. Missing or malformed Bearer PAT -> 401
        r_no_auth = client.post("/mcp", json=init_payload, headers=base_headers)
        assert r_no_auth.status_code == 401
        assert r_no_auth.json()["error"]["code"] == "UNAUTHORIZED"

        r_wrong_prefix = client.post(
            "/mcp",
            json=init_payload,
            headers={**base_headers, "Authorization": "Bearer eyJhbGciOiJIUzI1NiJ9"},
        )
        assert r_wrong_prefix.status_code == 401

        # 3. Inactive user PAT and expired PAT -> 401
        assert (
            client.post(
                "/mcp",
                json=init_payload,
                headers={**base_headers, "Authorization": f"Bearer {inactive_pat}"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/mcp",
                json=init_payload,
                headers={**base_headers, "Authorization": f"Bearer {expired_pat}"},
            ).status_code
            == 401
        )

        # 4. Valid PAT succeeds directly on /mcp (zero 307 redirect) and updates last_used_at
        auth_headers = {**base_headers, "Authorization": f"Bearer {plain_pat}"}
        r_ok = client.post(
            "/mcp",
            json=init_payload,
            headers=auth_headers,
            follow_redirects=False,
        )
        assert r_ok.status_code == 200
        assert pat_row.last_used_at == START_TIME

        # 5. Global kill switch mcp_enabled = False immediately blocks /mcp with 503 MCP_DISABLED
        mcp_env.harness.settings.mcp_enabled = False
        r_disabled = client.post("/mcp", json=init_payload, headers=auth_headers)
        assert r_disabled.status_code == 503
        assert r_disabled.json() == {
            "error": {
                "code": "MCP_DISABLED",
                "message": "El canal MCP está deshabilitado en Ajustes",
            }
        }

        # 6. Re-enable mcp_enabled, then revoke PAT -> immediately blocked with 401
        mcp_env.harness.settings.mcp_enabled = True
        pat_row.revoked_at = START_TIME + timedelta(seconds=5)
        r_revoked = client.post("/mcp", json=init_payload, headers=auth_headers)
        assert r_revoked.status_code == 401
        assert r_revoked.json()["error"]["code"] == "UNAUTHORIZED"

    # Scheduler stopped cleanly after lifespan exit
    assert scheduler._task is None or scheduler._task.done()


@pytest.mark.asyncio
async def test_two_phase_cooldown_at_100ms_and_atomic_single_execution_under_concurrency(
    mcp_env: FakeMcpDatabase,
) -> None:
    _user, _pat, _plain, cashier_ctx = mcp_env.issue_user_and_pat(role="CASHIER")
    _other_u, _other_pat, _other_plain, other_ctx = mcp_env.issue_user_and_pat(role="ADMIN")

    with bind_mcp_runtime(
        auth_context=cashier_ctx,
        session_factory=mcp_env.session_factory,  # type: ignore[attr-defined]
        clock=lambda: mcp_env.harness.now,
        websocket_manager=mcp_env.ws_manager,
    ):
        # Step 1: Prepare write action without elicitation support -> creates draft
        draft_resp = await tools_write.register_expense(
            category="INGREDIENTS",
            description="Compra de harina extra",
            amount="42.50",
            payment_method="CASH",
            ctx=None,
        )
        assert draft_resp["status"] == "CONFIRMATION_REQUIRED"
        pending_id = draft_resp["pending_action_id"]
        assert "42.50" in draft_resp["summary"]
        assert len(mcp_env.harness.expenses) == 0

        stored_draft = mcp_env.pending_actions[UUID(pending_id)]
        assert stored_draft.used_at is None
        assert stored_draft.cooldown_until == START_TIME + timedelta(seconds=4)
        assert stored_draft.expires_at == START_TIME + timedelta(minutes=5)

        # Step 2: Confirm at +100 ms -> fails with COOLDOWN_ACTIVE without setting used_at
        mcp_env.harness.now = START_TIME + timedelta(milliseconds=100)
        early_resp = await tools_write.confirm_action(pending_id)
        assert early_resp["status"] == "REJECTED"
        assert early_resp["error"] == COOLDOWN_ACTIVE_MESSAGE
        assert stored_draft.used_at is None
        assert len(mcp_env.harness.expenses) == 0
        assert len(mcp_env.audit_entries) == 0

    # Another user cannot confirm cashier's draft even after cooldown
    mcp_env.harness.now = START_TIME + timedelta(seconds=5)
    with bind_mcp_runtime(
        auth_context=other_ctx,
        session_factory=mcp_env.session_factory,  # type: ignore[attr-defined]
        clock=lambda: mcp_env.harness.now,
        websocket_manager=mcp_env.ws_manager,
    ):
        foreign_resp = await tools_write.confirm_action(pending_id)
        assert foreign_resp["error"] == "ACTION_NOT_FOUND"
        assert stored_draft.used_at is None

    # Step 3: Concurrent confirm_action calls after cooldown -> executes ONCE
    with bind_mcp_runtime(
        auth_context=cashier_ctx,
        session_factory=mcp_env.session_factory,  # type: ignore[attr-defined]
        clock=lambda: mcp_env.harness.now,
        websocket_manager=mcp_env.ws_manager,
    ):
        res_a, res_b = await asyncio.gather(
            tools_write.confirm_action(pending_id),
            tools_write.confirm_action(pending_id),
        )
        outcomes = [res_a, res_b]
        executed = [r for r in outcomes if r["status"] == "EXECUTED"]
        rejected = [r for r in outcomes if r["status"] == "REJECTED"]

        assert len(executed) == 1
        assert len(rejected) == 1
        assert rejected[0]["error"] == "ACTION_ALREADY_USED"
        assert stored_draft.used_at == mcp_env.harness.now

        # Verify single expense created, source_channel == 'MCP' in table + audit_logs + WS event
        assert len(mcp_env.harness.expenses) == 1
        created_exp = mcp_env.harness.expenses[0]
        assert created_exp.amount == Decimal("42.50")
        assert created_exp.source_channel == "MCP"
        assert len(mcp_env.audit_entries) == 1
        assert mcp_env.audit_entries[0]["source_channel"] == "MCP"
        assert mcp_env.audit_entries[0]["action"] == "EXPENSE_REGISTERED"
        assert any(ev["event"] == "cash.updated" for ev in mcp_env.ws_events)

        # Sequential retry also fails with ACTION_ALREADY_USED
        seq_retry = await tools_write.confirm_action(pending_id)
        assert seq_retry["error"] == "ACTION_ALREADY_USED"


@pytest.mark.asyncio
async def test_pending_action_expiration_and_cancel_pending_action(
    mcp_env: FakeMcpDatabase,
) -> None:
    _u, _p, _pl, cashier_ctx = mcp_env.issue_user_and_pat(role="CASHIER")

    with bind_mcp_runtime(
        auth_context=cashier_ctx,
        session_factory=mcp_env.session_factory,  # type: ignore[attr-defined]
        clock=lambda: mcp_env.harness.now,
        websocket_manager=mcp_env.ws_manager,
    ):
        # 1. Expired draft returns ACTION_EXPIRED
        draft_exp = await tools_write.register_box_movement(
            size_code="FAMILIAR",
            movement_type="RESTOCK",
            quantity_delta=25,
            notes="Compra paquete cajas",
        )
        mcp_env.harness.now = START_TIME + timedelta(minutes=6)
        expired_res = await tools_write.confirm_action(draft_exp["pending_action_id"])
        assert expired_res["error"] == "ACTION_EXPIRED"

        # 2. cancel_pending_action discards an active unused draft
        draft_cancel = await tools_write.register_box_movement(
            size_code="PERSONAL",
            movement_type="DAMAGED",
            quantity_delta=-2,
            notes="Cajas húmedas",
        )
        cancel_res = await tools_write.cancel_pending_action(draft_cancel["pending_action_id"])
        assert cancel_res["status"] == "CANCELLED"
        after_cancel = await tools_write.confirm_action(draft_cancel["pending_action_id"])
        assert after_cancel["error"] == "ACTION_NOT_FOUND"

        # 3. Concurrent domain conflict during confirm_action rolls back and marks draft used
        mcp_env.harness.now = START_TIME + timedelta(minutes=10)
        order_draft = await tools_write.create_order(
            order_type="TAKEOUT",
            items=[{"product_name": "Americana", "size_code": "PERSONAL"}],
            initial_payments=[{"payment_method": "YAPE", "amount": "12.00"}],
        )
        mcp_env.harness.now += timedelta(seconds=5)
        order_exec = await tools_write.confirm_action(order_draft["pending_action_id"])
        payment_id = order_exec["result"]["order"]["payments"][0]["id"]

        reconcile_draft = await tools_write.reconcile_yape_payment(payment_id=payment_id)
        # Simulate PWA verifying the payment before MCP confirms the draft
        mcp_env.harness.payments[UUID(payment_id)].verification_status = "VERIFIED"
        mcp_env.harness.now += timedelta(seconds=5)

        with pytest.raises(ToolError, match="CONFLICT"):
            await tools_write.confirm_action(reconcile_draft["pending_action_id"])

        retry_failed = await tools_write.confirm_action(reconcile_draft["pending_action_id"])
        assert retry_failed["error"] == "ACTION_ALREADY_USED"


@pytest.mark.asyncio
async def test_schedule_invoice_reminder_resolves_ruc_via_lookup_service_in_preview(
    mcp_env: FakeMcpDatabase,
) -> None:
    _u, _p, _pl, cashier_ctx = mcp_env.issue_user_and_pat(role="CASHIER")

    with bind_mcp_runtime(
        auth_context=cashier_ctx,
        session_factory=mcp_env.session_factory,  # type: ignore[attr-defined]
        clock=lambda: mcp_env.harness.now,
        websocket_manager=mcp_env.ws_manager,
    ):
        prep = await tools_write.schedule_invoice_reminder(
            document_type="FACTURA",
            customer_document_number="20123456789",
            amount="96.00",
            customer_name=None,
            notes="Enviar factura al correo corporativo",
        )
        assert prep["status"] == "CONFIRMATION_REQUIRED"
        assert "INVERSIONES GONROD SAC" in prep["summary"]
        assert "20123456789" in prep["summary"]
        assert "96.00" in prep["summary"]
        assert len(mcp_env.harness.reminders) == 0

        mcp_env.harness.now = START_TIME + timedelta(seconds=5)
        confirmed = await tools_write.confirm_action(prep["pending_action_id"])
        assert confirmed["status"] == "EXECUTED"
        assert len(mcp_env.harness.reminders) == 1
        saved = next(iter(mcp_env.harness.reminders.values()))
        assert saved.customer_name == "INVERSIONES GONROD SAC"
        assert saved.document_type == "FACTURA"
        assert saved.amount == Decimal("96.00")
        assert mcp_env.audit_entries[-1]["action"] == "INVOICE_REMINDER_CREATED"
        assert mcp_env.audit_entries[-1]["source_channel"] == "MCP"

        pending_list = await tools_read.list_pending_invoice_reminders()
        assert pending_list["count"] == 1
        assert pending_list["reminders"][0]["customer_name"] == "INVERSIONES GONROD SAC"


@pytest.mark.asyncio
async def test_native_elicitation_order_cancel_inventory_and_real_monthly_report(
    mcp_env: FakeMcpDatabase,
) -> None:
    server = ensure_mcp_tools_registered()
    _u, _p, _pl, owner_ctx = mcp_env.issue_user_and_pat(role="OWNER")

    should_accept = True

    async def _elicitation_handler(
        message: str,
        response_type: type[ConfirmationSchema],
        _params: Any,
        _context: Any,
    ) -> ConfirmationSchema:
        assert "Confirmar" in message
        return response_type(accepted=should_accept)

    with bind_mcp_runtime(
        auth_context=owner_ctx,
        session_factory=mcp_env.session_factory,  # type: ignore[attr-defined]
        clock=lambda: mcp_env.harness.now,
        websocket_manager=mcp_env.ws_manager,
    ):
        async with Client(
            server,
            elicitation_handler=_elicitation_handler,
            mode="legacy",
        ) as client:
            tools = await client.list_tools()
            tool_names = {t.name for t in tools}
            assert {
                "get_store_and_daily_cash_summary",
                "get_inventory_status",
                "list_active_orders",
                "find_payments_for_yape_reconciliation",
                "list_pending_invoice_reminders",
                "lookup_customer_document",
                "get_monthly_report",
                "update_order_operational_status",
                "create_order",
                "cancel_order",
                "reconcile_yape_payment",
                "register_expense",
                "register_dough_batch",
                "register_cheese_molds",
                "reconcile_ingredient_weight",
                "register_box_movement",
                "register_waste_log",
                "schedule_invoice_reminder",
                "confirm_action",
                "cancel_pending_action",
            }.issubset(tool_names)

            # 1. Declined elicitation -> zero mutations
            should_accept = False
            declined_call = await client.call_tool(
                "register_cheese_molds",
                {"mold_weights_grams": [1200, 1300]},
            )
            assert declined_call.data["status"] == "CANCELLED"
            assert mcp_env.harness.cheese.current_stock == 5000

            # 2. Accepted elicitation -> executes create_order resolving product name + DNI
            should_accept = True
            created_call = await client.call_tool(
                "create_order",
                {
                    "order_type": "TAKEOUT",
                    "customer_dni": "12345678",
                    "items": [
                        {
                            "product_name": "Pepperoni",
                            "size_code": "FAMILIAR",
                            "quantity": 1,
                        }
                    ],
                    "initial_payments": [
                        {"payment_method": "CASH", "amount": "45.00"},
                    ],
                },
            )
            assert created_call.data["status"] == "EXECUTED"
            assert created_call.data["confirmation_mode"] == "ELICITATION"
            order_payload = created_call.data["result"]["order"]
            assert order_payload["customer_name"] == "MARIA ELENA QUISPE"
            assert order_payload["source_channel"] == "MCP"
            assert order_payload["total_amount"] == "45.00"
            assert any(ev["event"] == "order.created" for ev in mcp_env.ws_events)

            # 3. Find reclassifiable CASH payment for Yape reconciliation and reclassify it
            candidates_call = await client.call_tool(
                "find_payments_for_yape_reconciliation",
                {"amount": "45.00"},
            )
            assert candidates_call.data["count"] == 1
            cand = candidates_call.data["candidates"][0]
            assert cand["candidate_type"] == "RECLASSIFY_CASH_TO_YAPE"

            reconcile_call = await client.call_tool(
                "reconcile_yape_payment",
                {"payment_id": cand["payment_id"]},
            )
            assert reconcile_call.data["status"] == "EXECUTED"
            assert reconcile_call.data["result"]["payment_method"] == "YAPE"
            assert reconcile_call.data["result"]["verification_status"] == "VERIFIED"
            assert mcp_env.audit_entries[-1]["action"] == "PAYMENT_RECLASSIFIED"
            assert mcp_env.audit_entries[-1]["source_channel"] == "MCP"

            # 4. Register FIFO dough batch & informational waste log via MCP
            dough_call = await client.call_tool(
                "register_dough_batch",
                {"size_code": "FAMILIAR", "initial_qty": 6},
            )
            assert dough_call.data["status"] == "EXECUTED"
            assert mcp_env.audit_entries[-1]["action"] == "DOUGH_BATCH_REGISTERED"
            assert mcp_env.audit_entries[-1]["source_channel"] == "MCP"

            waste_call = await client.call_tool(
                "register_waste_log",
                {
                    "waste_type": "INGREDIENT_SPOILED",
                    "ingredient_name": "Piña",
                    "quantity": "1.50",
                    "reason": "Lata abierta oxidada",
                    "estimated_cost": "8.00",
                },
            )
            assert waste_call.data["status"] == "EXECUTED"
            assert waste_call.data["result"]["source_channel"] == "MCP"

            # 5. Real ReportingService.get_monthly_report reflects the order & waste log
            monthly_call = await client.call_tool(
                "get_monthly_report",
                {"year": 2026, "month": 12},
            )
            assert monthly_call.data["financials"]["net_sales_collected"] == "45.00"
            assert monthly_call.data["financials"]["sales_by_method"]["YAPE"] == "45.00"
            assert monthly_call.data["operations"]["total_orders"] == 1
            assert monthly_call.data["waste_informative_total"]["count"] == 1
            assert monthly_call.data["waste_informative_total"]["estimated_cost_total"] == "8.00"

            # 6. Cancel order sending pizza unit to RESELLABLE_POOL -> exposed in get_inventory_status
            cancel_call = await client.call_tool(
                "cancel_order",
                {
                    "order_number": order_payload["order_number"],
                    "reason": "Cliente desistió antes de recoger",
                    "pizza_dispositions": [
                        {"action": "RESELLABLE_POOL", "prep_state": "BAKED"}
                    ],
                },
            )
            assert cancel_call.data["status"] == "EXECUTED"
            assert cancel_call.data["result"]["operational_status"] == "CANCELLED"
            assert mcp_env.audit_entries[-1]["action"] == "ORDER_CANCELLED"
            assert mcp_env.audit_entries[-1]["source_channel"] == "MCP"

            inv_after = await client.call_tool("get_inventory_status", {})
            assert len(inv_after.data["available_resellable_items"]) == 1
            assert inv_after.data["available_resellable_items"][0]["prep_state"] == "BAKED"


@pytest.mark.asyncio
async def test_rbac_matrix_enforced_across_waiter_cashier_and_owner_pats(
    mcp_env: FakeMcpDatabase,
) -> None:
    _w_u, _w_p, _w_pl, waiter_ctx = mcp_env.issue_user_and_pat(role="WAITER")
    _c_u, _c_p, _c_pl, cashier_ctx = mcp_env.issue_user_and_pat(role="CASHIER")
    _o_u, _o_p, _o_pl, owner_ctx = mcp_env.issue_user_and_pat(role="OWNER")

    # 1. WAITER can read inventory and lookup DNI, but is blocked from cash, expenses & monthly report
    with bind_mcp_runtime(
        auth_context=waiter_ctx,
        session_factory=mcp_env.session_factory,  # type: ignore[attr-defined]
        clock=lambda: mcp_env.harness.now,
        websocket_manager=mcp_env.ws_manager,
    ):
        inv = await tools_read.get_inventory_status()
        assert len(inv["inventory"]["dough_stocks"]) == 3
        doc = await tools_read.lookup_customer_document("DNI", "12345678")
        assert doc["display_name"] == "MARIA ELENA QUISPE"

        with pytest.raises(ToolError, match="FORBIDDEN"):
            await tools_read.get_store_and_daily_cash_summary()
        with pytest.raises(ToolError, match="FORBIDDEN"):
            await tools_read.get_monthly_report(2026, 12)
        with pytest.raises(ToolError, match="FORBIDDEN"):
            await tools_write.register_expense("OTHER", "Taxi", "10.00", "CASH")
        with pytest.raises(ToolError, match="FORBIDDEN"):
            await tools_write.create_order(
                order_type="TAKEOUT",
                items=[{"product_name": "Americana", "size_code": "PERSONAL"}],
                discount_amount="2.00",
            )

    # 2. CASHIER can read daily cash summary, but is blocked from monthly report & weight reconciliation
    with bind_mcp_runtime(
        auth_context=cashier_ctx,
        session_factory=mcp_env.session_factory,  # type: ignore[attr-defined]
        clock=lambda: mcp_env.harness.now,
        websocket_manager=mcp_env.ws_manager,
    ):
        daily = await tools_read.get_store_and_daily_cash_summary()
        assert daily["daily_cash_summary"]["business_date"] == BUSINESS_DAY.isoformat()
        with pytest.raises(ToolError, match="FORBIDDEN"):
            await tools_read.get_monthly_report(2026, 12)
        with pytest.raises(ToolError, match="FORBIDDEN"):
            await tools_write.reconcile_ingredient_weight("Queso Mozzarella", 4800)

    # 3. OWNER can read real monthly report and prepare physical ingredient reconciliation
    with bind_mcp_runtime(
        auth_context=owner_ctx,
        session_factory=mcp_env.session_factory,  # type: ignore[attr-defined]
        clock=lambda: mcp_env.harness.now,
        websocket_manager=mcp_env.ws_manager,
    ):
        monthly = await tools_read.get_monthly_report(2026, 12)
        assert monthly["period"]["year"] == 2026
        assert monthly["period"]["month"] == 12
        assert monthly["financials"]["net_sales_collected"] == "0.00"
        reconcile_prep = await tools_write.reconcile_ingredient_weight(
            "Queso Mozzarella",
            counted_stock=4850,
            notes="Conteo cierre de turno",
        )
        assert reconcile_prep["status"] == "CONFIRMATION_REQUIRED"
        assert "-150 g" in reconcile_prep["summary"]
