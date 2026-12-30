from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.time_utils import compute_business_date, is_non_working_day, utc_now
from app.modules.audit.service import AuditService
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.store.models import BusinessSettings
from app.modules.store.repository import StoreRepository
from app.modules.store.schemas import (
    ActivePauseSummary,
    ActiveSessionSummary,
    BusinessSettingsResponse,
    BusinessSettingsUpdateRequest,
    CloseStoreSessionRequest,
    OpenStoreSessionRequest,
    ReportScheduleItemResponse,
    ReportSchedulesUpdateRequest,
    StartStorePauseRequest,
    StorePauseResponse,
    StoreSessionResponse,
    StoreStatusResponse,
)
from app.realtime.ws_manager import WebSocketManager, ws_manager


class StoreService:
    """Business rules for store sessions, pauses, settings, and report schedules."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        websocket_manager: WebSocketManager = ws_manager,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._session = session
        self._repo = StoreRepository(session)
        self._audit = AuditService(session)
        self._ws_manager = websocket_manager
        self._clock = clock

    async def _resolve_suggested_opening_cash(
        self,
        business_date: date,
        settings: BusinessSettings,
    ) -> tuple[Decimal, bool]:
        """Return (suggested_opening_cash, inherited_from_first_session)."""
        first_session = await self._repo.get_first_session_for_business_date(business_date)
        if first_session is not None:
            return Decimal(first_session.opening_cash_amount), True
        return Decimal(settings.default_opening_cash), False

    def _current_business_date(self, settings: BusinessSettings) -> date:
        return compute_business_date(
            self._clock(),
            timezone=settings.timezone,
            cutoff=settings.business_day_cutoff_time,
        )

    async def _emit_store_state_changed(
        self,
        *,
        business_date: date,
        timezone: str,
        is_open: bool,
        is_paused: bool,
        active_session_id: str | None,
    ) -> None:
        await self._ws_manager.broadcast_event(
            event="store.state_changed",
            business_date=business_date,
            timezone=timezone,
            data={
                "is_open": is_open,
                "is_paused": is_paused,
                "active_session_id": active_session_id,
            },
        )

    async def get_status(self) -> StoreStatusResponse:
        settings = await self._repo.ensure_default_settings()
        bdate = self._current_business_date(settings)
        active_session = await self._repo.get_active_session()
        active_pause = await self._repo.get_active_pause()
        suggested_cash, _ = await self._resolve_suggested_opening_cash(bdate, settings)

        return StoreStatusResponse(
            business_date=bdate,
            is_open=active_session is not None,
            active_session=(
                ActiveSessionSummary.model_validate(active_session)
                if active_session is not None
                else None
            ),
            suggested_opening_cash=suggested_cash,
            is_paused=active_pause is not None,
            active_pause=(
                ActivePauseSummary.model_validate(active_pause)
                if active_pause is not None
                else None
            ),
            is_non_working_day=is_non_working_day(bdate, settings.non_working_days),
            mcp_enabled=settings.mcp_enabled,
        )

    async def open_session(
        self,
        actor: CurrentUserDTO,
        payload: OpenStoreSessionRequest,
    ) -> StoreSessionResponse:
        settings = await self._repo.ensure_default_settings()
        existing_open = await self._repo.get_active_session(for_update=True)
        if existing_open is not None:
            await self._session.rollback()
            raise ConflictError("Ya existe una sesión de tienda abierta.")

        bdate = self._current_business_date(settings)
        suggested_cash, has_prior_session = await self._resolve_suggested_opening_cash(
            bdate,
            settings,
        )
        effective_cash = (
            payload.opening_cash_amount
            if payload.opening_cash_amount is not None
            else suggested_cash
        )
        manual_override = (
            payload.opening_cash_amount is not None
            and payload.opening_cash_amount != suggested_cash
        )

        try:
            created = await self._repo.create_session(
                business_date=bdate,
                opening_cash_amount=effective_cash,
                opened_by=actor.id,
                notes=payload.notes,
            )
            active_pause = await self._repo.get_active_pause()
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="STORE_OPENED",
                entity_type="store_session",
                entity_id=created.id,
                details={
                    "business_date": bdate.isoformat(),
                    "opening_cash_amount": f"{effective_cash:.2f}",
                    "inherited_from_first_session": has_prior_session and not manual_override,
                    "manual_override": manual_override,
                },
            )
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("Ya existe una sesión de tienda abierta.") from exc
        except Exception:
            await self._session.rollback()
            raise

        await self._emit_store_state_changed(
            business_date=bdate,
            timezone=settings.timezone,
            is_open=True,
            is_paused=active_pause is not None,
            active_session_id=str(created.id),
        )
        return StoreSessionResponse.model_validate(created)

    async def close_session(
        self,
        actor: CurrentUserDTO,
        payload: CloseStoreSessionRequest,
    ) -> StoreSessionResponse:
        settings = await self._repo.ensure_default_settings()
        active_session = await self._repo.get_active_session(for_update=True)
        if active_session is None:
            await self._session.rollback()
            raise ConflictError("No existe una sesión de tienda abierta para cerrar.")

        now = self._clock()
        bdate = self._current_business_date(settings)

        try:
            active_session.closed_at = now
            active_session.closed_by = actor.id
            active_session.close_type = "MANUAL"
            if payload.notes is not None:
                active_session.notes = payload.notes

            active_pause = await self._repo.get_active_pause()
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="STORE_CLOSED",
                entity_type="store_session",
                entity_id=active_session.id,
                details={
                    "business_date": active_session.business_date.isoformat(),
                    "close_type": "MANUAL",
                    "notes": payload.notes,
                },
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        await self._emit_store_state_changed(
            business_date=bdate,
            timezone=settings.timezone,
            is_open=False,
            is_paused=active_pause is not None,
            active_session_id=None,
        )
        return StoreSessionResponse.model_validate(active_session)

    async def start_pause(
        self,
        actor: CurrentUserDTO,
        payload: StartStorePauseRequest,
    ) -> StorePauseResponse:
        settings = await self._repo.ensure_default_settings()
        existing_pause = await self._repo.get_active_pause(for_update=True)
        if existing_pause is not None:
            await self._session.rollback()
            raise ConflictError("La tienda ya tiene una pausa activa.")

        bdate = self._current_business_date(settings)

        try:
            created = await self._repo.create_pause(
                started_by=actor.id,
                reason=payload.reason,
            )
            active_session = await self._repo.get_active_session()
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="STORE_PAUSE_STARTED",
                entity_type="store_pause",
                entity_id=created.id,
                details={"reason": payload.reason},
            )
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("La tienda ya tiene una pausa activa.") from exc
        except Exception:
            await self._session.rollback()
            raise

        await self._emit_store_state_changed(
            business_date=bdate,
            timezone=settings.timezone,
            is_open=active_session is not None,
            is_paused=True,
            active_session_id=str(active_session.id) if active_session else None,
        )
        return StorePauseResponse.model_validate(created)

    async def resume_pause(self, actor: CurrentUserDTO) -> StorePauseResponse:
        settings = await self._repo.ensure_default_settings()
        active_pause = await self._repo.get_active_pause(for_update=True)
        if active_pause is None:
            await self._session.rollback()
            raise ConflictError("No existe una pausa activa para reanudar.")

        bdate = self._current_business_date(settings)

        try:
            active_pause.ended_at = self._clock()
            active_pause.ended_by = actor.id
            active_session = await self._repo.get_active_session()
            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="STORE_PAUSE_RESUMED",
                entity_type="store_pause",
                entity_id=active_pause.id,
                details={},
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        await self._emit_store_state_changed(
            business_date=bdate,
            timezone=settings.timezone,
            is_open=active_session is not None,
            is_paused=False,
            active_session_id=str(active_session.id) if active_session else None,
        )
        return StorePauseResponse.model_validate(active_pause)

    async def get_settings(self) -> BusinessSettingsResponse:
        settings = await self._repo.ensure_default_settings()
        return BusinessSettingsResponse.model_validate(settings)

    async def update_settings(
        self,
        actor: CurrentUserDTO,
        payload: BusinessSettingsUpdateRequest,
    ) -> BusinessSettingsResponse:
        settings = await self._repo.get_settings(for_update=True)
        if settings is None:
            settings = await self._repo.ensure_default_settings()

        if (
            payload.mcp_enabled is not None
            and payload.mcp_enabled != settings.mcp_enabled
            and actor.role != "OWNER"
        ):
            await self._session.rollback()
            raise ForbiddenError("Solo OWNER puede modificar el interruptor global mcp_enabled.")

        changes: dict[str, object] = {}
        update_data = payload.model_dump(exclude_unset=True)

        try:
            for field_name, new_value in update_data.items():
                if new_value is None:
                    continue
                current_value = getattr(settings, field_name)
                if current_value != new_value:
                    setattr(settings, field_name, new_value)
                    changes[field_name] = (
                        str(new_value)
                        if not isinstance(new_value, (bool, int, list, str))
                        else new_value
                    )

            settings.updated_by = actor.id
            settings.updated_at = self._clock()

            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="SETTINGS_UPDATED",
                entity_type="business_settings",
                entity_id="1",
                details={"changes": changes},
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        return BusinessSettingsResponse.model_validate(settings)

    async def list_report_schedules(self) -> list[ReportScheduleItemResponse]:
        schedules = await self._repo.list_report_schedules()
        return [ReportScheduleItemResponse.model_validate(item) for item in schedules]

    async def update_report_schedules(
        self,
        actor: CurrentUserDTO,
        payload: ReportSchedulesUpdateRequest,
    ) -> list[ReportScheduleItemResponse]:
        updated_slots: list[str] = []
        try:
            for item in payload.schedules:
                schedule = await self._repo.get_report_schedule_by_slot(
                    item.slot_code,
                    for_update=True,
                )
                if schedule is None:
                    await self._session.rollback()
                    raise NotFoundError(
                        f"El horario de reporte con slot_code '{item.slot_code}' no existe."
                    )
                schedule.trigger_mode = item.trigger_mode
                schedule.scheduled_time = (
                    item.scheduled_time if item.trigger_mode == "FIXED_TIME" else None
                )
                schedule.report_scope = item.report_scope
                schedule.is_active = item.is_active
                updated_slots.append(item.slot_code)

            await self._audit.record(
                actor_user_id=actor.id,
                actor_username=actor.username,
                actor_role=actor.role,
                source_channel="PWA",
                action="REPORT_SCHEDULES_UPDATED",
                entity_type="report_schedules",
                entity_id=",".join(updated_slots),
                details={"updated_slots": updated_slots},
            )
            await self._session.commit()
        except NotFoundError:
            raise
        except Exception:
            await self._session.rollback()
            raise

        return await self.list_report_schedules()
