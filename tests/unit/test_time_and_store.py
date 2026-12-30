from datetime import UTC, date, datetime, time
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from app.core.exceptions import ConflictError, ForbiddenError
from app.core.time_utils import compute_business_date, is_non_working_day
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.store.models import BusinessSettings, StorePause, StoreSession
from app.modules.store.schemas import (
    BusinessSettingsUpdateRequest,
    CloseStoreSessionRequest,
    OpenStoreSessionRequest,
    StartStorePauseRequest,
)
from app.modules.store.service import StoreService
from app.realtime.ws_manager import WebSocketManager


def _make_settings(
    *,
    default_opening_cash: Decimal = Decimal("50.00"),
    non_working_days: list[int] | None = None,
    mcp_enabled: bool = True,
) -> BusinessSettings:
    return BusinessSettings(
        id=1,
        timezone="America/Lima",
        business_day_cutoff_time=time(2, 0),
        reference_open_time=time(16, 0),
        reference_close_time=time(23, 0),
        post_close_grace_minutes=30,
        non_working_days=non_working_days or [],
        default_opening_cash=default_opening_cash,
        dough_shelf_life_days=3,
        telegram_reports_enabled=True,
        negative_stock_alert_hours=6,
        mcp_enabled=mcp_enabled,
        mcp_confirm_cooldown_seconds=4,
        updated_by=None,
        updated_at=datetime(2026, 12, 28, 21, 0, tzinfo=UTC),
    )


def _actor(role: str = "OWNER") -> CurrentUserDTO:
    return CurrentUserDTO(
        id=uuid4(),
        username=role.lower(),
        full_name=f"User {role}",
        role=role,  # type: ignore[arg-type]
        is_active=True,
    )


def test_compute_business_date_respects_lima_2am_cutoff() -> None:
    # Tuesday 2026-12-29 01:30:00 America/Lima == 2026-12-29 06:30:00 UTC -> Monday 2026-12-28
    dt_before_cutoff = datetime(2026, 12, 29, 6, 30, 0, tzinfo=UTC)
    assert compute_business_date(dt_before_cutoff) == date(2026, 12, 28)

    # Tuesday 2026-12-29 02:00:00 America/Lima == 2026-12-29 07:00:00 UTC -> Tuesday 2026-12-29
    dt_at_cutoff = datetime(2026, 12, 29, 7, 0, 0, tzinfo=UTC)
    assert compute_business_date(dt_at_cutoff) == date(2026, 12, 29)

    # Monday 2026-12-28 23:45:00 America/Lima == Tuesday 2026-12-29 04:45:00 UTC -> Monday
    dt_late_night = datetime(2026, 12, 29, 4, 45, 0, tzinfo=UTC)
    assert compute_business_date(dt_late_night) == date(2026, 12, 28)


def test_is_non_working_day_iso_weekdays() -> None:
    # 2026-12-28 is Monday (ISO 1), 2026-12-29 is Tuesday (ISO 2)
    assert is_non_working_day(date(2026, 12, 28), [1]) is True
    assert is_non_working_day(date(2026, 12, 29), [1]) is False


@pytest.mark.asyncio
async def test_reopening_store_same_business_date_inherits_first_session_opening_cash() -> None:
    session = AsyncMock()
    ws_mgr = MagicMock(spec=WebSocketManager)
    ws_mgr.broadcast_event = AsyncMock()

    def fixed_clock() -> datetime:
        return datetime(2026, 12, 28, 21, 5, 0, tzinfo=UTC)  # 16:05 Lima

    service = StoreService(session, websocket_manager=ws_mgr, clock=fixed_clock)
    repo = MagicMock()
    audit = MagicMock()
    audit.record = AsyncMock()
    service._repo = repo
    service._audit = audit

    settings = _make_settings(default_opening_cash=Decimal("50.00"))
    repo.ensure_default_settings = AsyncMock(return_value=settings)
    repo.get_active_pause = AsyncMock(return_value=None)

    sessions_in_day: list[StoreSession] = []

    async def _get_active_session(*, for_update: bool = False) -> StoreSession | None:
        for s in sessions_in_day:
            if s.closed_at is None:
                return s
        return None

    async def _get_first_session(bdate: date) -> StoreSession | None:
        matching = [s for s in sessions_in_day if s.business_date == bdate]
        return matching[0] if matching else None

    async def _create_session(
        *,
        business_date: date,
        opening_cash_amount: Decimal,
        opened_by: object,
        notes: str | None,
    ) -> StoreSession:
        created = StoreSession(
            id=uuid4(),
            business_date=business_date,
            opening_cash_amount=opening_cash_amount,
            opened_at=fixed_clock(),
            opened_by=opened_by,  # type: ignore[arg-type]
            closed_at=None,
            closed_by=None,
            close_type=None,
            notes=notes,
        )
        sessions_in_day.append(created)
        return created

    repo.get_active_session = AsyncMock(side_effect=_get_active_session)
    repo.get_first_session_for_business_date = AsyncMock(side_effect=_get_first_session)
    repo.create_session = AsyncMock(side_effect=_create_session)

    cashier = _actor("CASHIER")

    # Before first open, status suggests default_opening_cash (50.00)
    initial_status = await service.get_status()
    assert initial_status.is_open is False
    assert initial_status.suggested_opening_cash == Decimal("50.00")

    # 1st opening of the day with custom 75.00
    first_open = await service.open_session(
        cashier,
        OpenStoreSessionRequest(opening_cash_amount=Decimal("75.00"), notes="Apertura turno"),
    )
    assert first_open.opening_cash_amount == Decimal("75.00")
    assert first_open.model_dump(mode="json")["opening_cash_amount"] == "75.00"

    # Cannot open a second session while first is open -> 409 CONFLICT
    with pytest.raises(ConflictError):
        await service.open_session(cashier, OpenStoreSessionRequest())

    # Close first session
    closed = await service.close_session(
        cashier,
        CloseStoreSessionRequest(notes="Pausa cierre temporal"),
    )
    assert closed.close_type == "MANUAL"
    assert closed.closed_at is not None

    # Status on same business_date now suggests 75.00 (inherited from 1st session)
    mid_status = await service.get_status()
    assert mid_status.is_open is False
    assert mid_status.suggested_opening_cash == Decimal("75.00")

    # 2nd opening on same business_date WITHOUT opening_cash_amount inherits 75.00
    second_open = await service.open_session(cashier, OpenStoreSessionRequest())
    assert second_open.opening_cash_amount == Decimal("75.00")

    # Verify WS store.state_changed emissions occurred post-commit
    assert ws_mgr.broadcast_event.await_count == 3
    last_ws_kwargs = ws_mgr.broadcast_event.await_args.kwargs
    assert last_ws_kwargs["event"] == "store.state_changed"
    assert last_ws_kwargs["business_date"] == date(2026, 12, 28)
    assert last_ws_kwargs["data"] == {
        "is_open": True,
        "is_paused": False,
        "active_session_id": str(second_open.id),
    }


@pytest.mark.asyncio
async def test_pause_lifecycle_and_settings_mcp_kill_switch_rbac() -> None:
    session = AsyncMock()
    ws_mgr = MagicMock(spec=WebSocketManager)
    ws_mgr.broadcast_event = AsyncMock()

    def fixed_clock() -> datetime:
        return datetime(2026, 12, 28, 22, 0, 0, tzinfo=UTC)

    service = StoreService(session, websocket_manager=ws_mgr, clock=fixed_clock)
    repo = MagicMock()
    audit = MagicMock()
    audit.record = AsyncMock()
    service._repo = repo
    service._audit = audit

    settings = _make_settings(mcp_enabled=True)
    repo.ensure_default_settings = AsyncMock(return_value=settings)
    repo.get_settings = AsyncMock(return_value=settings)
    repo.get_active_session = AsyncMock(return_value=None)

    active_pause: StorePause | None = None

    async def _get_pause(*, for_update: bool = False) -> StorePause | None:
        if active_pause is not None and active_pause.ended_at is None:
            return active_pause
        return None

    async def _create_pause(*, started_by: object, reason: str | None) -> StorePause:
        nonlocal active_pause
        active_pause = StorePause(
            id=uuid4(),
            started_at=fixed_clock(),
            ended_at=None,
            reason=reason,
            started_by=started_by,  # type: ignore[arg-type]
            ended_by=None,
        )
        return active_pause

    repo.get_active_pause = AsyncMock(side_effect=_get_pause)
    repo.create_pause = AsyncMock(side_effect=_create_pause)

    admin = _actor("ADMIN")
    owner = _actor("OWNER")

    pause_resp = await service.start_pause(
        admin,
        StartStorePauseRequest(reason="Horno en mantenimiento"),
    )
    assert pause_resp.ended_at is None

    with pytest.raises(ConflictError):
        await service.start_pause(admin, StartStorePauseRequest())

    resumed = await service.resume_pause(admin)
    assert resumed.ended_at is not None

    # ADMIN can update default_opening_cash when mcp_enabled is untouched
    updated_by_admin = await service.update_settings(
        admin,
        BusinessSettingsUpdateRequest(
            default_opening_cash=Decimal("60.00"),
            mcp_enabled=True,
        ),
    )
    assert updated_by_admin.default_opening_cash == Decimal("60.00")

    # ADMIN gets 403 FORBIDDEN when trying to flip mcp_enabled
    with pytest.raises(ForbiddenError):
        await service.update_settings(
            admin,
            BusinessSettingsUpdateRequest(mcp_enabled=False),
        )

    # OWNER can flip mcp_enabled
    updated_by_owner = await service.update_settings(
        owner,
        BusinessSettingsUpdateRequest(mcp_enabled=False),
    )
    assert updated_by_owner.mcp_enabled is False
