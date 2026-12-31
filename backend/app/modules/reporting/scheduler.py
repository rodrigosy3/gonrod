import asyncio
import calendar
import logging
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.time_utils import (
    compute_business_date,
    is_non_working_day,
    to_local_datetime,
    utc_now,
)
from app.core.ws_tickets import WsTicketStore, ws_ticket_store
from app.modules.audit.service import AuditService
from app.modules.reporting.formatter import (
    format_daily_report,
    format_dough_expiry_alert,
    format_low_box_alert,
    format_low_ingredient_alert,
    format_monthly_report,
    format_negative_stock_alert,
)
from app.modules.reporting.repository import ReportingRepository
from app.modules.reporting.service import ReportingService
from app.modules.reporting.telegram_client import TelegramClient
from app.modules.store.models import BusinessSettings
from app.modules.store.repository import StoreRepository
from app.realtime.ws_manager import WebSocketManager, ws_manager

logger = logging.getLogger(__name__)

SCHEDULER_INTERVAL_SECONDS = 60
MCP_PENDING_ACTIONS_RETENTION_HOURS = 24
MONTHLY_DEFAULT_TRIGGER_TIME = time(9, 0)


def reference_close_datetime(
    business_date: date,
    *,
    settings: BusinessSettings,
) -> datetime:
    """Resolve the local timezone-aware reference_close_time datetime for a business_date."""
    tz = ZoneInfo(settings.timezone)
    target_cal_date = (
        business_date + timedelta(days=1)
        if settings.reference_close_time < settings.business_day_cutoff_time
        else business_date
    )
    return datetime.combine(target_cal_date, settings.reference_close_time, tzinfo=tz)


def is_within_alert_window(
    local_time: time,
    *,
    open_time: time,
    close_time: time,
) -> bool:
    """Return True iff local_time lies within [open_time, close_time] (supports midnight wrap)."""
    if open_time <= close_time:
        return open_time <= local_time <= close_time
    return local_time >= open_time or local_time <= close_time


def _previous_year_month(target_date: date) -> tuple[int, int]:
    if target_date.month == 1:
        return target_date.year - 1, 12
    return target_date.year, target_date.month - 1


class ReportingScheduler:
    """In-memory 60-second idempotent scheduler (--workers 1) for reports, alerts & AUTO_TIMEOUT."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        telegram_client: TelegramClient | None = None,
        websocket_manager: WebSocketManager = ws_manager,
        ticket_store: WsTicketStore = ws_ticket_store,
        app_settings: Settings | None = None,
        clock: Callable[[], datetime] = utc_now,
        interval_seconds: float = SCHEDULER_INTERVAL_SECONDS,
    ) -> None:
        self._session_factory = session_factory
        self._app_settings = app_settings or get_settings()
        self._telegram_client = telegram_client or TelegramClient(
            bot_token=self._app_settings.telegram_bot_token,
            chat_id=self._app_settings.telegram_chat_id,
            timeout_seconds=self._app_settings.telegram_timeout_seconds,
        )
        self._ws_manager = websocket_manager
        self._ticket_store = ticket_store
        self._clock = clock
        self._interval_seconds = interval_seconds
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    def start(self) -> None:
        """Start the background 60-second scheduler loop if not already running."""
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(), name="gonrod-reporting-scheduler")

    async def stop(self) -> None:
        """Gracefully cancel and await the background scheduler task."""
        self._stop_event.set()
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        finally:
            self._task = None

    async def _loop(self) -> None:
        logger.info("Reporting scheduler started (interval=%ss).", self._interval_seconds)
        while not self._stop_event.is_set():
            try:
                await self.run_cycle()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Unhandled error during reporting scheduler cycle.")

            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self._interval_seconds,
                )
            except TimeoutError:
                continue

    async def run_cycle(self, *, now: datetime | None = None) -> None:
        """Execute a single deterministic 60-second evaluation cycle."""
        effective_now = now or self._clock()
        self._ticket_store.purge_expired()

        async with self._session_factory() as session:
            await self.run_cycle_with_session(session, now=effective_now)

    async def run_cycle_with_session(
        self,
        session: AsyncSession,
        *,
        now: datetime | None = None,
    ) -> None:
        """Execute one evaluation cycle against a provided AsyncSession (test-friendly)."""
        effective_now = now or self._clock()
        self._ticket_store.purge_expired()

        reporting_repo = ReportingRepository(session)
        store_repo = StoreRepository(session)
        audit_service = AuditService(session)
        reporting_service = ReportingService(
            session,
            telegram_client=self._telegram_client,
            settings=self._app_settings,
            clock=lambda: effective_now,
        )

        # 1. Purge expired mcp_pending_actions (> 24h past expires_at)
        try:
            await reporting_repo.purge_expired_mcp_pending_actions(
                older_than=effective_now - timedelta(hours=MCP_PENDING_ACTIONS_RETENTION_HOURS)
            )
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("Failed to purge expired mcp_pending_actions.")

        biz_settings = await store_repo.ensure_default_settings()
        local_now = to_local_datetime(effective_now, timezone=biz_settings.timezone)
        local_time = local_now.time().replace(tzinfo=None)
        current_bdate = compute_business_date(
            effective_now,
            timezone=biz_settings.timezone,
            cutoff=biz_settings.business_day_cutoff_time,
        )
        active_pause = await store_repo.get_active_pause()
        is_paused = active_pause is not None

        # 2. Monthly summary (day 1 at min(reference_open_time, 09:00) Lima)
        #    Allowed even during StorePause if the previous month had orders or expenses.
        if biz_settings.telegram_reports_enabled:
            await self._evaluate_monthly_summary(
                reporting_repo=reporting_repo,
                reporting_service=reporting_service,
                biz_settings=biz_settings,
                local_now=local_now,
                local_time=local_time,
                is_paused=is_paused,
                now=effective_now,
            )

        # 3. StorePause silences DAILY_SCHEDULED, operational alerts, and AUTO_TIMEOUT
        if is_paused:
            return

        # 4. Non-working day with zero activity silences DAILY_SCHEDULED, alerts, and AUTO_TIMEOUT
        if is_non_working_day(current_bdate, biz_settings.non_working_days):
            has_activity = await reporting_repo.has_activity_on_business_date(current_bdate)
            if not has_activity:
                return

        # 5. AUTO_TIMEOUT check on any open store_session whose grace window has elapsed
        auto_closed_date = await self._evaluate_auto_timeout(
            session=session,
            store_repo=store_repo,
            audit_service=audit_service,
            biz_settings=biz_settings,
            current_bdate=current_bdate,
            now=effective_now,
        )

        # 6. Scheduled daily reports (HYBRID_CLOSE and FIXED_TIME)
        if biz_settings.telegram_reports_enabled:
            await self._evaluate_daily_schedules(
                store_repo=store_repo,
                reporting_repo=reporting_repo,
                reporting_service=reporting_service,
                biz_settings=biz_settings,
                current_bdate=current_bdate,
                local_now=local_now,
                auto_closed_date=auto_closed_date,
                now=effective_now,
            )

            # 7. Operational alerts strictly inside [reference_open_time, reference_close_time]
            if is_within_alert_window(
                local_time,
                open_time=biz_settings.reference_open_time,
                close_time=biz_settings.reference_close_time,
            ):
                await self._evaluate_operational_alerts(
                    reporting_repo=reporting_repo,
                    reporting_service=reporting_service,
                    biz_settings=biz_settings,
                    current_bdate=current_bdate,
                    local_time=local_time,
                    now=effective_now,
                )

    async def _evaluate_monthly_summary(
        self,
        *,
        reporting_repo: ReportingRepository,
        reporting_service: ReportingService,
        biz_settings: BusinessSettings,
        local_now: datetime,
        local_time: time,
        is_paused: bool,
        now: datetime,
    ) -> None:
        if local_now.day != 1:
            return
        trigger_time = min(biz_settings.reference_open_time, MONTHLY_DEFAULT_TRIGGER_TIME)
        if local_time < trigger_time:
            return

        prev_year, prev_month = _previous_year_month(local_now.date())
        prev_start = date(prev_year, prev_month, 1)
        prev_end = date(prev_year, prev_month, calendar.monthrange(prev_year, prev_month)[1])

        if is_paused:
            has_prev_activity = await reporting_repo.has_activity_in_date_range(
                prev_start, prev_end
            )
            if not has_prev_activity:
                return

        slot_key = f"MONTH_{prev_year:04d}_{prev_month:02d}"
        report = await reporting_service.get_monthly_report(prev_year, prev_month)
        message_text = format_monthly_report(report)
        await reporting_service.deliver_telegram_message(
            delivery_type="MONTHLY_SUMMARY",
            business_date=local_now.date(),
            slot_key=slot_key,
            message_text=message_text,
            now=now,
        )

    async def _evaluate_auto_timeout(
        self,
        *,
        session: AsyncSession,
        store_repo: StoreRepository,
        audit_service: AuditService,
        biz_settings: BusinessSettings,
        current_bdate: date,
        now: datetime,
    ) -> date | None:
        active_session = await store_repo.get_active_session(for_update=True)
        if active_session is None:
            return None
        if active_session.business_date > current_bdate:
            return None

        deadline = reference_close_datetime(
            active_session.business_date, settings=biz_settings
        ) + timedelta(minutes=biz_settings.post_close_grace_minutes)

        if now < deadline:
            return None

        closed_bdate = active_session.business_date
        try:
            active_session.closed_at = now
            active_session.close_type = "AUTO_TIMEOUT"
            active_session.closed_by = None
            await session.flush()

            await audit_service.record(
                actor_user_id=None,
                actor_username="system",
                actor_role="SYSTEM",
                source_channel="SYSTEM",
                action="STORE_AUTO_CLOSED",
                entity_type="store_session",
                entity_id=active_session.id,
                details={
                    "business_date": closed_bdate.isoformat(),
                    "close_type": "AUTO_TIMEOUT",
                    "deadline": deadline.isoformat(),
                },
            )
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("Failed to auto-close store session on AUTO_TIMEOUT.")
            raise

        await self._ws_manager.broadcast_event(
            event="store.state_changed",
            business_date=closed_bdate,
            timezone=biz_settings.timezone,
            data={
                "is_open": False,
                "is_paused": False,
                "active_session_id": None,
                "close_type": "AUTO_TIMEOUT",
            },
        )
        return closed_bdate

    async def _evaluate_daily_schedules(
        self,
        *,
        store_repo: StoreRepository,
        reporting_repo: ReportingRepository,
        reporting_service: ReportingService,
        biz_settings: BusinessSettings,
        current_bdate: date,
        local_now: datetime,
        auto_closed_date: date | None,
        now: datetime,
    ) -> None:
        schedules = await store_repo.list_report_schedules()
        active_session = await store_repo.get_active_session()
        latest_session = await reporting_repo.get_latest_session_for_business_date(current_bdate)
        tz = ZoneInfo(biz_settings.timezone)

        for schedule in schedules:
            if not schedule.is_active:
                continue

            if schedule.trigger_mode == "HYBRID_CLOSE":
                target_bdate: date | None = None

                # Case B: AUTO_TIMEOUT triggered in this cycle
                if auto_closed_date is not None:
                    target_bdate = auto_closed_date
                # Case A: Manual close + grace window elapsed (and no newer session open)
                elif (
                    active_session is None
                    and latest_session is not None
                    and latest_session.close_type == "MANUAL"
                    and latest_session.closed_at is not None
                    and now
                    >= latest_session.closed_at
                    + timedelta(minutes=biz_settings.post_close_grace_minutes)
                ):
                    target_bdate = current_bdate
                # Retry path if an earlier AUTO_TIMEOUT delivery failed and is eligible
                elif (
                    active_session is None
                    and latest_session is not None
                    and latest_session.close_type == "AUTO_TIMEOUT"
                    and now
                    >= reference_close_datetime(current_bdate, settings=biz_settings)
                    + timedelta(minutes=biz_settings.post_close_grace_minutes)
                ):
                    target_bdate = current_bdate

                if target_bdate is not None:
                    report = await reporting_service.get_daily_report(target_date=target_bdate)
                    text = format_daily_report(report, timezone=biz_settings.timezone)
                    await reporting_service.deliver_telegram_message(
                        delivery_type="DAILY_SCHEDULED",
                        business_date=target_bdate,
                        slot_key=schedule.slot_code,
                        message_text=text,
                        now=now,
                    )

            elif schedule.trigger_mode == "FIXED_TIME" and schedule.scheduled_time is not None:
                scheduled_dt = datetime.combine(
                    local_now.date(), schedule.scheduled_time, tzinfo=tz
                )
                if local_now < scheduled_dt:
                    continue

                report_date = (
                    current_bdate - timedelta(days=1)
                    if schedule.report_scope == "PREVIOUS_DAY"
                    else current_bdate
                )
                report = await reporting_service.get_daily_report(target_date=report_date)
                text = format_daily_report(report, timezone=biz_settings.timezone)
                await reporting_service.deliver_telegram_message(
                    delivery_type="DAILY_SCHEDULED",
                    business_date=report_date,
                    slot_key=schedule.slot_code,
                    message_text=text,
                    now=now,
                )

    async def _evaluate_operational_alerts(
        self,
        *,
        reporting_repo: ReportingRepository,
        reporting_service: ReportingService,
        biz_settings: BusinessSettings,
        current_bdate: date,
        local_time: time,
        now: datetime,
    ) -> None:
        dough_stocks = await reporting_repo.list_dough_stocks()
        box_stocks = await reporting_repo.list_box_stocks()
        tracked_ingredients = await reporting_repo.list_tracked_ingredients()

        # 1. NEGATIVE_STOCK_ALERT (bucketed by negative_stock_alert_hours)
        neg_doughs = [d for d in dough_stocks if d.current_stock < 0]
        neg_boxes = [b for b in box_stocks if b.current_stock < 0]
        neg_ingredients = [i for i in tracked_ingredients if i.current_stock < 0]
        if neg_doughs or neg_boxes or neg_ingredients:
            bucket = local_time.hour // biz_settings.negative_stock_alert_hours
            slot_key = f"BUCKET_{bucket}"
            text = format_negative_stock_alert(
                current_bdate,
                doughs=neg_doughs,
                boxes=neg_boxes,
                ingredients=neg_ingredients,
            )
            await reporting_service.deliver_telegram_message(
                delivery_type="NEGATIVE_STOCK_ALERT",
                business_date=current_bdate,
                slot_key=slot_key,
                message_text=text,
                now=now,
            )

        # 2. DOUGH_EXPIRY_ALERT (expired batches OR open batches left over across a StorePause)
        active_batches = await reporting_repo.list_active_dough_batches()
        latest_ended_pause = await reporting_repo.get_latest_ended_pause()
        dough_name_by_id = {d.id: d.name for d in dough_stocks}
        flagged_batches = []
        for batch in active_batches:
            is_expired = batch.expires_at <= current_bdate
            left_open_after_pause = (
                latest_ended_pause is not None
                and latest_ended_pause.ended_at is not None
                and compute_business_date(
                    latest_ended_pause.ended_at,
                    timezone=biz_settings.timezone,
                    cutoff=biz_settings.business_day_cutoff_time,
                )
                == current_bdate
                and batch.created_at <= latest_ended_pause.started_at
            )
            if is_expired or left_open_after_pause:
                flagged_batches.append(
                    (batch, dough_name_by_id.get(batch.dough_stock_id, "Masa"))
                )
        if flagged_batches:
            text = format_dough_expiry_alert(current_bdate, batches=flagged_batches)
            await reporting_service.deliver_telegram_message(
                delivery_type="DOUGH_EXPIRY_ALERT",
                business_date=current_bdate,
                slot_key="EXPIRY_DAILY",
                message_text=text,
                now=now,
            )

        # 3. LOW_BOX_ALERT (0 <= current_stock <= min_stock_alert)
        low_boxes = [b for b in box_stocks if 0 <= b.current_stock <= b.min_stock_alert]
        if low_boxes:
            text = format_low_box_alert(current_bdate, boxes=low_boxes)
            await reporting_service.deliver_telegram_message(
                delivery_type="LOW_BOX_ALERT",
                business_date=current_bdate,
                slot_key="LOW_BOX_DAILY",
                message_text=text,
                now=now,
            )

        # 4. LOW_INGREDIENT_ALERT (notify_low_stock=True AND 0 <= current_stock <= min_stock_alert)
        low_ingredients = [
            ing
            for ing in tracked_ingredients
            if ing.notify_low_stock and 0 <= ing.current_stock <= ing.min_stock_alert
        ]
        for ing in low_ingredients:
            text = format_low_ingredient_alert(current_bdate, ingredient=ing)
            await reporting_service.deliver_telegram_message(
                delivery_type="LOW_INGREDIENT_ALERT",
                business_date=current_bdate,
                slot_key=f"LOW_ING_{ing.id}",
                message_text=text,
                now=now,
            )
